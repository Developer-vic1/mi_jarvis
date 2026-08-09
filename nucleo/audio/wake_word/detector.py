"""
nucleo/audio/wake_word/detector.py — detector especializado de wake word.

Primera implementación: openWakeWord cuando está instalado. El resto del sistema
habla con WakeWordDetector y WakeDetection, no con el proveedor concreto.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from typing import Optional, Protocol

from eventos.bus import bus
from nucleo.audio.wake_word.registry import (
    BASE_OPENWAKEWORD_MODEL_NAME,
    DEFAULT_WAKE_THRESHOLD,
    ModelRegistry,
    WakeWordModelRecord,
)
from nucleo.audio.wake_word.speaker_verifier import NoOpSpeakerVerifier, SpeakerVerifier

logger = logging.getLogger("jarvis.audio.wake_word.detector")

OPENWAKEWORD_SAMPLE_RATE = 16000
OPENWAKEWORD_CHUNK_SAMPLES = 1280
OPENWAKEWORD_CHUNK_MS = 80


@dataclass
class WakeDetection:
    detected: bool
    phrase: str
    score: float
    threshold: float
    model_id: str
    timestamp: float
    latency_ms: float
    verifier_score: Optional[float] = None
    verifier_accepted: Optional[bool] = None
    backend: str = "unknown"
    metadata: dict | None = None


class WakeBackend(Protocol):
    backend_name: str
    is_available: bool

    def predict(self, pcm: bytes, sample_rate: int = 16000) -> tuple[str, float, dict]:
        ...


class UnavailableWakeBackend:
    backend_name = "unavailable"
    is_available = False

    def __init__(self, reason: str = "openwakeword_not_available") -> None:
        self.reason = reason

    def predict(self, pcm: bytes, sample_rate: int = 16000) -> tuple[str, float, dict]:
        return BASE_OPENWAKEWORD_MODEL_NAME, 0.0, {"reason": self.reason}

    def reset(self) -> None:
        return None


class OpenWakeWordBackend:
    """Wrapper mínimo y defensivo sobre openWakeWord."""

    backend_name = "openwakeword"

    def __init__(self, record: WakeWordModelRecord) -> None:
        self.record = record
        self.model = None
        self.error = ""
        self.is_available = False
        self.onnx_providers: list[str] = []
        self.prediction_keys: list[str] = []
        self.selected_key: str = ""
        self._initial_feature_buffer = None
        self._initial_melspectrogram_buffer = None
        self._load()

    def _load(self) -> None:
        try:
            from openwakeword.model import Model
            kwargs = {}
            if self.record.filepath:
                from pathlib import Path
                from nucleo.paths import paths
                raw_path = Path(self.record.filepath)
                model_path = raw_path if raw_path.is_absolute() else (paths.data_dir / raw_path).resolve()
                if model_path.exists():
                    kwargs["wakeword_model_paths"] = [str(model_path)]
            self.onnx_providers = self._available_onnx_providers()
            with self._onnx_provider_guard(self.onnx_providers):
                try:
                    self.model = Model(**kwargs)
                except Exception:
                    self.model = Model()
            self.prediction_keys = list(getattr(self.model, "models", {}).keys())
            self.selected_key = self._select_prediction_key(self.prediction_keys)
            preprocessor = getattr(self.model, "preprocessor", None)
            if preprocessor is not None:
                self._initial_feature_buffer = getattr(preprocessor, "feature_buffer", None).copy()
                self._initial_melspectrogram_buffer = getattr(preprocessor, "melspectrogram_buffer", None).copy()
            self.is_available = True
        except Exception as exc:
            self.error = str(exc)
            self.is_available = False
            logger.info("openWakeWord no disponible para wake word: %s", exc)

    @staticmethod
    def _select_onnx_providers(available: list[str]) -> list[str]:
        if "CUDAExecutionProvider" in available:
            return ["CUDAExecutionProvider", "CPUExecutionProvider"] if "CPUExecutionProvider" in available else ["CUDAExecutionProvider"]
        if "CPUExecutionProvider" in available:
            return ["CPUExecutionProvider"]
        return list(available)

    @classmethod
    def _available_onnx_providers(cls) -> list[str]:
        try:
            import onnxruntime as ort
            return cls._select_onnx_providers(list(ort.get_available_providers()))
        except Exception:
            return []

    class _onnx_provider_guard:
        def __init__(self, providers: list[str]) -> None:
            self.providers = providers
            self._ort = None
            self._original = None

        def __enter__(self):
            if not self.providers:
                return self
            try:
                import onnxruntime as ort
            except Exception:
                return self
            self._ort = ort
            self._original = ort.InferenceSession
            allowed = set(self.providers)

            def guarded_inference_session(*args, **kwargs):
                requested = kwargs.get("providers")
                if requested:
                    filtered = [provider for provider in requested if provider in allowed]
                    kwargs["providers"] = filtered or list(self.providers)
                else:
                    kwargs["providers"] = list(self.providers)
                return self._original(*args, **kwargs)

            ort.InferenceSession = guarded_inference_session
            return self

        def __exit__(self, exc_type, exc, tb):
            if self._ort is not None and self._original is not None:
                self._ort.InferenceSession = self._original
            return False

    def predict(self, pcm: bytes, sample_rate: int = OPENWAKEWORD_SAMPLE_RATE) -> tuple[str, float, dict]:
        if not self.is_available or self.model is None:
            return self.record.phrase, 0.0, {"error": self.error or "model_unavailable"}
        try:
            import numpy as np
            samples = np.frombuffer(pcm, dtype=np.int16)
            output = self.model.predict(samples)
            if isinstance(output, dict):
                phrase, score, key = self._score_for_target(output)
                return phrase, score, {
                    "raw": output,
                    "prediction_keys": list(output.keys()),
                    "selected_key": key,
                    "model_keys": self.prediction_keys,
                }
            return self.record.phrase, float(output), {"raw": output, "selected_key": self.selected_key}
        except Exception as exc:
            logger.debug("Error en openWakeWord predict: %s", exc)
            return self.record.phrase, 0.0, {"error": str(exc)}

    def reset(self) -> None:
        if self.model is None:
            return
        try:
            reset = getattr(self.model, "reset", None)
            if callable(reset):
                reset()
            preprocessor = getattr(self.model, "preprocessor", None)
            if preprocessor is not None:
                import numpy as np
                from collections import deque
                raw_buffer = getattr(preprocessor, "raw_data_buffer", None)
                raw_maxlen = getattr(raw_buffer, "maxlen", OPENWAKEWORD_SAMPLE_RATE * 10)
                preprocessor.raw_data_buffer = deque(maxlen=raw_maxlen)
                preprocessor.accumulated_samples = 0
                if self._initial_feature_buffer is not None:
                    preprocessor.feature_buffer = np.array(self._initial_feature_buffer, copy=True)
                if self._initial_melspectrogram_buffer is not None:
                    preprocessor.melspectrogram_buffer = np.array(self._initial_melspectrogram_buffer, copy=True)
        except Exception as exc:
            logger.debug("No se pudo resetear estado openWakeWord: %s", exc)

    def _score_for_target(self, output: dict) -> tuple[str, float, str]:
        target = self.selected_key or self._select_prediction_key(list(output.keys()))
        if target in output:
            return target.replace("_", " "), self._safe_float(output[target]), target
        normalized = {str(key).replace(" ", "_").lower(): key for key in output.keys()}
        norm_target = (target or "hey_jarvis").replace(" ", "_").lower()
        if norm_target in normalized:
            key = normalized[norm_target]
            return str(key).replace("_", " "), self._safe_float(output[key]), str(key)
        if len(output) == 1:
            key = next(iter(output.keys()))
            return str(key).replace("_", " "), self._safe_float(output[key]), str(key)
        return self.record.phrase or BASE_OPENWAKEWORD_MODEL_NAME, 0.0, target

    def _select_prediction_key(self, keys: list[str]) -> str:
        candidates = [
            (self.record.name or "").replace(" ", "_"),
            (self.record.phrase or "").replace(" ", "_"),
            "hey_jarvis",
            "hey jarvis",
        ]
        normalized = {str(key).replace(" ", "_").lower(): str(key) for key in keys}
        for candidate in candidates:
            key = normalized.get(candidate.replace(" ", "_").lower())
            if key:
                return key
        return str(keys[0]) if len(keys) == 1 else "hey_jarvis"

    @staticmethod
    def _safe_float(value) -> float:
        try:
            return float(value)
        except Exception:
            return 0.0


class WakeWordDetector:
    """Detector desacoplado del backend concreto."""

    def __init__(
        self,
        registry: Optional[ModelRegistry] = None,
        model: Optional[WakeWordModelRecord] = None,
        threshold: Optional[float] = None,
        backend: Optional[WakeBackend] = None,
        speaker_verifier: Optional[SpeakerVerifier] = None,
        profile_id: str = "owner",
    ) -> None:
        self.registry = registry or ModelRegistry()
        self.profile_id = profile_id
        self.model_record = model or self.registry.get_active_model(profile_id) or self.registry.ensure_base_model(profile_id)
        self.threshold = threshold if threshold is not None else (self.model_record.threshold or DEFAULT_WAKE_THRESHOLD)
        self.speaker_verifier = speaker_verifier or NoOpSpeakerVerifier()
        self.backend: WakeBackend = backend or self._create_backend(self.model_record)
        self.is_available = bool(getattr(self.backend, "is_available", False))
        bus.emitir(
            "wake.model.loaded",
            {
                "model_id": self.model_id,
                "name": self.model_record.name,
                "backend": self.backend.backend_name,
                "available": self.is_available,
            },
        )

    @property
    def model_id(self) -> str:
        return str(self.model_record.id or self.model_record.model_id)

    @property
    def backend_name(self) -> str:
        return self.backend.backend_name

    def reload_model(self, model: WakeWordModelRecord) -> None:
        self.model_record = model
        self.threshold = model.threshold
        self.backend = self._create_backend(model)
        self.is_available = bool(getattr(self.backend, "is_available", False))
        bus.emitir("wake.model.changed", {"model_id": self.model_id, "backend": self.backend_name})

    def process_pcm(self, pcm: bytes, sample_rate: int = 16000, profile_id: Optional[str] = None) -> WakeDetection:
        start = time.perf_counter()
        timestamp = time.monotonic()
        model_pcm, model_sample_rate, prep_metadata = self._prepare_pcm_for_model(pcm, sample_rate)
        phrase, score, metadata = self.backend.predict(model_pcm, sample_rate=model_sample_rate)
        verifier_result = self.speaker_verifier.verify(model_pcm, sample_rate=model_sample_rate, profile_id=profile_id or self.profile_id)
        latency_ms = (time.perf_counter() - start) * 1000.0
        merged_metadata = {**prep_metadata, **(metadata or {})}
        detected = bool(score >= self.threshold and verifier_result.accepted and self.is_available)
        detection = WakeDetection(
            detected=detected,
            phrase=phrase or self.model_record.phrase,
            score=round(float(score), 5),
            threshold=self.threshold,
            model_id=self.model_id,
            timestamp=timestamp,
            latency_ms=round(latency_ms, 3),
            verifier_score=round(verifier_result.score, 5),
            verifier_accepted=verifier_result.accepted,
            backend=self.backend_name,
            metadata=merged_metadata,
        )
        return detection

    def reset_backend_state(self) -> None:
        reset = getattr(self.backend, "reset", None)
        if callable(reset):
            reset()

    def process_pcm_streaming(
        self,
        pcm: bytes,
        sample_rate: int = OPENWAKEWORD_SAMPLE_RATE,
        profile_id: Optional[str] = None,
        reset_before: bool = True,
        reset_after: bool = False,
        include_timeline: bool = False,
        chunk_samples: int = OPENWAKEWORD_CHUNK_SAMPLES,
    ) -> WakeDetection:
        start = time.perf_counter()
        timestamp = time.monotonic()
        if reset_before:
            self.reset_backend_state()
        model_pcm, model_sample_rate, prep_metadata = self._prepare_pcm_for_model(pcm, sample_rate)
        chunks = self._chunk_pcm16(model_pcm, chunk_samples=chunk_samples)
        best_phrase = self.model_record.phrase
        best_score = 0.0
        best_index = -1
        score_sum = 0.0
        scores: list[dict] = []
        selected_key = ""
        prediction_keys: list[str] = []
        metadata: dict = {}
        for index, chunk in enumerate(chunks):
            phrase, score, chunk_metadata = self.backend.predict(chunk, sample_rate=model_sample_rate)
            score = float(score)
            score_sum += score
            selected_key = str(chunk_metadata.get("selected_key", selected_key))
            prediction_keys = list(chunk_metadata.get("prediction_keys", prediction_keys))
            if include_timeline:
                scores.append({
                    "chunk": index + 1,
                    "start_ms": round(index * (chunk_samples / model_sample_rate) * 1000.0, 3) if model_sample_rate else 0.0,
                    "score": round(score, 5),
                    "selected_key": chunk_metadata.get("selected_key", selected_key),
                })
            if score >= best_score:
                best_score = score
                best_phrase = phrase
                best_index = index
                metadata = chunk_metadata
        verifier_result = self.speaker_verifier.verify(model_pcm, sample_rate=model_sample_rate, profile_id=profile_id or self.profile_id)
        latency_ms = (time.perf_counter() - start) * 1000.0
        if reset_after:
            self.reset_backend_state()
        mean_score = (score_sum / len(chunks)) if chunks else 0.0
        merged_metadata = {
            **prep_metadata,
            **(metadata or {}),
            "streaming": True,
            "chunk_samples": chunk_samples,
            "chunk_duration_ms": round((chunk_samples / model_sample_rate) * 1000.0, 3) if model_sample_rate else 0.0,
            "model_sample_rate": model_sample_rate,
            "processed_sample_rate": model_sample_rate,
            "num_chunks": len(chunks),
            "max_score": round(best_score, 5),
            "mean_score": round(mean_score, 5),
            "max_score_chunk": best_index + 1 if best_index >= 0 else None,
            "max_score_time_ms": round(best_index * (chunk_samples / model_sample_rate) * 1000.0, 3) if best_index >= 0 and model_sample_rate else None,
            "selected_key": selected_key or (metadata or {}).get("selected_key", ""),
            "prediction_keys": prediction_keys,
        }
        if include_timeline:
            merged_metadata["timeline"] = scores
        detected = bool(best_score >= self.threshold and verifier_result.accepted and self.is_available)
        return WakeDetection(
            detected=detected,
            phrase=best_phrase or self.model_record.phrase,
            score=round(float(best_score), 5),
            threshold=self.threshold,
            model_id=self.model_id,
            timestamp=timestamp,
            latency_ms=round(latency_ms, 3),
            verifier_score=round(verifier_result.score, 5),
            verifier_accepted=verifier_result.accepted,
            backend=self.backend_name,
            metadata=merged_metadata,
        )

    @staticmethod
    def _chunk_pcm16(pcm: bytes, chunk_samples: int = OPENWAKEWORD_CHUNK_SAMPLES) -> list[bytes]:
        bytes_per_sample = 2
        chunk_bytes = max(1, int(chunk_samples)) * bytes_per_sample
        chunks = [pcm[start:start + chunk_bytes] for start in range(0, len(pcm), chunk_bytes)]
        if chunks and len(chunks[-1]) < chunk_bytes:
            chunks[-1] = chunks[-1] + (b"\x00" * (chunk_bytes - len(chunks[-1])))
        return chunks or [b"\x00" * chunk_bytes]

    def _prepare_pcm_for_model(self, pcm: bytes, sample_rate: int) -> tuple[bytes, int, dict]:
        if sample_rate == OPENWAKEWORD_SAMPLE_RATE or not pcm:
            return pcm, sample_rate, {"input_sample_rate": sample_rate, "model_sample_rate": sample_rate, "processed_sample_rate": sample_rate, "resampled": False}
        try:
            import math
            import numpy as np
            from scipy.signal import resample_poly

            samples = np.frombuffer(pcm, dtype=np.int16)
            gcd = math.gcd(int(sample_rate), OPENWAKEWORD_SAMPLE_RATE)
            up = OPENWAKEWORD_SAMPLE_RATE // gcd
            down = int(sample_rate) // gcd
            resampled = resample_poly(samples.astype(np.float32), up, down)
            resampled = np.clip(resampled, -32768, 32767).astype(np.int16)
            return resampled.tobytes(), OPENWAKEWORD_SAMPLE_RATE, {
                "input_sample_rate": sample_rate,
                "model_sample_rate": OPENWAKEWORD_SAMPLE_RATE,
                "processed_sample_rate": OPENWAKEWORD_SAMPLE_RATE,
                "resampled": True,
            }
        except Exception as exc:
            logger.debug("No se pudo remuestrear audio wake word: %s", exc)
            return pcm, sample_rate, {
                "input_sample_rate": sample_rate,
                "model_sample_rate": sample_rate,
                "processed_sample_rate": sample_rate,
                "resampled": False,
                "resample_error": str(exc),
            }

    def _create_backend(self, record: WakeWordModelRecord) -> WakeBackend:
        if record.backend == "openwakeword":
            backend = OpenWakeWordBackend(record)
            if backend.is_available:
                return backend
            return UnavailableWakeBackend(backend.error or "openwakeword_not_available")
        return UnavailableWakeBackend(f"unsupported_backend:{record.backend}")
