"""
Feature extraction para adaptación personalizada wake-word.

El backend inicial reutiliza embeddings internos de openWakeWord mediante un
wrapper explícito. La API expone vectores estables y evita que el resto del
sistema dependa directamente de atributos internos del proveedor.
"""

from __future__ import annotations

import time
import wave
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional, Protocol

import numpy as np

from nucleo.audio.training.dataset import AudioSample, DatasetManager
from nucleo.audio.wake_word.detector import OPENWAKEWORD_CHUNK_SAMPLES, WakeWordDetector
from nucleo.audio.wake_word.registry import ModelRegistry


@dataclass
class WakeFeature:
    sample_id: int | None
    category: str
    vector: np.ndarray
    embedding_dim: int
    frame_count: int
    backend: str
    latency_ms: float
    metadata: dict = field(default_factory=dict)


class WakeFeatureExtractor(Protocol):
    backend_name: str

    def extract_sample(self, sample: AudioSample) -> WakeFeature:
        ...

    def reset(self) -> None:
        ...


class OpenWakeWordFeatureExtractor:
    """Extrae embeddings de openWakeWord y los agrega a un vector fijo."""

    backend_name = "openwakeword_feature_buffer_aggregate_v1"

    def __init__(
        self,
        dataset_manager: Optional[DatasetManager] = None,
        registry: Optional[ModelRegistry] = None,
        profile_id: str = "owner",
        detector: Optional[WakeWordDetector] = None,
        context_frames: int = 16,
    ) -> None:
        self.dataset = dataset_manager or DatasetManager()
        self.registry = registry or ModelRegistry(paths=self.dataset.paths, database=self.dataset.db)
        self.profile_id = profile_id
        self.detector = detector or WakeWordDetector(registry=self.registry, model=self.registry.ensure_base_model(profile_id))
        self.context_frames = context_frames
        self._last_state_signature = None

    def reset(self) -> None:
        self.detector.reset_backend_state()

    def extract_sample(self, sample: AudioSample) -> WakeFeature:
        path = self.dataset.absolute_sample_path(sample.filepath)
        pcm, sample_rate, duration_ms = self._read_wav(path)
        start = time.perf_counter()
        detection = self.detector.process_pcm_streaming(
            pcm,
            sample_rate=sample_rate,
            reset_before=True,
            reset_after=False,
            include_timeline=False,
            chunk_samples=OPENWAKEWORD_CHUNK_SAMPLES,
        )
        matrix = self._current_feature_matrix()
        vector = self._aggregate(matrix)
        latency_ms = (time.perf_counter() - start) * 1000.0
        self._last_state_signature = float(matrix[-1].sum()) if matrix.size else 0.0
        self.reset()
        return WakeFeature(
            sample_id=sample.id,
            category=sample.category,
            vector=vector.astype(np.float32),
            embedding_dim=int(vector.shape[0]),
            frame_count=int(matrix.shape[0]),
            backend=self.backend_name,
            latency_ms=round(latency_ms, 3),
            metadata={
                "filepath": sample.filepath,
                "duration_ms": duration_ms,
                "sample_rate": sample_rate,
                "context_frames": self.context_frames,
                "source_embedding_shape": list(matrix.shape),
                "wake_score": detection.score,
                "wake_selected_key": (detection.metadata or {}).get("selected_key"),
            },
        )

    def extract_many(self, samples: list[AudioSample]) -> list[WakeFeature]:
        return [self.extract_sample(sample) for sample in samples]

    def _current_feature_matrix(self) -> np.ndarray:
        backend = getattr(self.detector, "backend", None)
        model = getattr(backend, "model", None)
        preprocessor = getattr(model, "preprocessor", None)
        buffer = getattr(preprocessor, "feature_buffer", None)
        if buffer is None:
            return np.zeros((self.context_frames, 96), dtype=np.float32)
        matrix = np.asarray(buffer, dtype=np.float32)
        if matrix.ndim == 1:
            matrix = matrix.reshape(1, -1)
        if matrix.shape[0] < self.context_frames:
            pad = np.zeros((self.context_frames - matrix.shape[0], matrix.shape[1]), dtype=np.float32)
            matrix = np.vstack([pad, matrix])
        return matrix[-self.context_frames:, :]

    def _aggregate(self, matrix: np.ndarray) -> np.ndarray:
        if matrix.size == 0:
            return np.zeros(288, dtype=np.float32)
        return np.concatenate([matrix.mean(axis=0), matrix.std(axis=0), matrix.max(axis=0)])

    @staticmethod
    def _read_wav(path: Path) -> tuple[bytes, int, int]:
        with wave.open(str(path), "rb") as wf:
            sample_rate = wf.getframerate()
            frames = wf.getnframes()
            pcm = wf.readframes(frames)
        duration_ms = int(round(frames / sample_rate * 1000)) if sample_rate else 0
        return pcm, sample_rate, duration_ms
