"""
nucleo/audio/wake_word/personalized_runtime.py — Runtime experimental de wake word personalizado.

BLOQUE 5.10 — Personalized Wake Runtime.

Responsabilidades:
- Cargar artefacto congelado (classifier.joblib + manifest.json).
- Validar integridad del artefacto y coherencia de profile_id.
- Inicializar OpenWakeWord backend con provider CUDA→CPU configurable.
- Consumir frames EXCLUSIVAMENTE desde RingBuffer externo (nunca abre hardware).
- Aplicar VAD gate con pre-roll de ~300 ms para no perder el inicio de "Jarvis".
- Extraer el mismo vector de features usado durante el entrenamiento (288-dim).
- Calcular probabilidad personalizada e implementar cooldown/debounce.
- Emitir eventos coherentes al EventBus existente.
- Registrar métricas diagnósticas (p50/p95 latencia, max_probability, inference_count…).

RESTRICCIONES ABSOLUTAS:
- NO llama fit() ni transforma el artefacto.
- NO modifica active_model en la DB.
- NO modifica threshold productivo en la DB.
- NO abre PyAudio / sounddevice / sr.Microphone.
- NO instancia AudioEngine internamente.
- NO guarda muestras de audio capturadas.
- NO introduce datos de validación en entrenamiento.
- profile_id del argumento debe coincidir con el del artefacto.
"""

from __future__ import annotations

import bisect
import collections
import json
import logging
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

import numpy as np

from eventos.bus import bus
from nucleo.audio.processing.vad import VADProcessor
from nucleo.audio.processing.vad_state import VADState
from nucleo.audio.ring_buffer import AudioFrame, RingBuffer
from nucleo.audio.wake_word.features import (
    feature_buffer_to_context_matrix,
    feature_matrix_to_personalized_vector,
)
from nucleo.audio.wake_word.detector import (
    OPENWAKEWORD_CHUNK_SAMPLES,
    OPENWAKEWORD_SAMPLE_RATE,
    WakeWordDetector,
)
from nucleo.audio.wake_word.registry import ModelRegistry

logger = logging.getLogger("jarvis.audio.wake_word.personalized_runtime")

# ─── Constantes ──────────────────────────────────────────────────────────────

EXPERIMENTAL_LABEL = "personalized_wake_experiment"
FEATURE_VECTOR_DIM = 288   # mean(96) + std(96) + max(96) de los últimos 16 frames OWW
CONTEXT_FRAMES = 16        # frames de feature_buffer a agregar
DEFAULT_PRE_ROLL_MS = 300  # ms de audio previo al onset de habla
DEFAULT_COOLDOWN_S = 1.5   # s mínimo entre detecciones
DEFAULT_END_SILENCE_MS = 400  # ms de silencio para cerrar un utterance


# ─── Métricas ────────────────────────────────────────────────────────────────

@dataclass
class PersonalizedWakeRuntimeMetrics:
    """Métricas acumuladas de la sesión. Solo lectura; no se usa para entrenamiento."""

    runtime_duration_s: float = 0.0
    audio_frames_processed: int = 0
    speech_segments: Optional[int] = 0
    utterances_started: int = 0
    utterances_completed: int = 0
    utterances_classified: int = 0
    utterances_discarded_too_short: int = 0
    utterances_discarded_too_long: int = 0
    utterances_discarded_insufficient_features: int = 0
    utterances_aborted: int = 0
    vad_speech_frames: int = 0
    vad_silence_frames: int = 0
    personalized_inference_count: int = 0
    wake_detections: int = 0
    detections: int = 0
    inference_count: int = 0  # alias legacy de personalized_inference_count
    max_probability: float = 0.0
    max_probability_no_detection: float = 0.0
    top_scores: list[float] = field(default_factory=list)  # top-5, acotado
    mean_inference_latency_ms: float = 0.0
    p50_inference_latency_ms: float = 0.0
    p95_inference_latency_ms: float = 0.0
    provider: str = "unknown"
    vad_enabled: bool = True
    pre_roll_ms: int = DEFAULT_PRE_ROLL_MS
    cooldown_s: float = DEFAULT_COOLDOWN_S
    threshold: float = 0.5

    def as_dict(self) -> dict:
        return {
            "runtime_duration_s": round(self.runtime_duration_s, 2),
            "audio_frames_processed": self.audio_frames_processed,
            "speech_segments": self.speech_segments,
            "utterances_started": self.utterances_started,
            "utterances_completed": self.utterances_completed,
            "utterances_classified": self.utterances_classified,
            "utterances_discarded_too_short": self.utterances_discarded_too_short,
            "utterances_discarded_too_long": self.utterances_discarded_too_long,
            "utterances_discarded_insufficient_features": self.utterances_discarded_insufficient_features,
            "utterances_aborted": self.utterances_aborted,
            "vad_speech_frames": self.vad_speech_frames,
            "vad_silence_frames": self.vad_silence_frames,
            "personalized_inference_count": self.personalized_inference_count,
            "wake_detections": self.wake_detections,
            "detections": self.detections,
            "inference_count": self.inference_count,
            "max_probability": round(self.max_probability, 5),
            "max_probability_no_detection": round(self.max_probability_no_detection, 5),
            "top_scores": [round(s, 5) for s in self.top_scores],
            "mean_inference_latency_ms": round(self.mean_inference_latency_ms, 3),
            "p50_inference_latency_ms": round(self.p50_inference_latency_ms, 3),
            "p95_inference_latency_ms": round(self.p95_inference_latency_ms, 3),
            "provider": self.provider,
            "vad_enabled": self.vad_enabled,
            "pre_roll_ms": self.pre_roll_ms,
            "cooldown_s": self.cooldown_s,
            "threshold": self.threshold,
        }


# ─── Errores específicos ──────────────────────────────────────────────────────

class ArtifactError(ValueError):
    """El artefacto es inválido, incompleto o incompatible."""


class ProfileMismatchError(ArtifactError):
    """El profile_id del artefacto no coincide con el solicitado."""


# ─── Helpers de selección de provider ────────────────────────────────────────

def select_onnx_providers(force_cpu: bool = False) -> list[str]:
    """
    Selecciona providers ONNX según disponibilidad real.

    Preferencia: CUDAExecutionProvider → CPUExecutionProvider.
    TensorRT excluido explícitamente (no es portable).
    Portable: en Windows/máquinas sin NVIDIA retorna solo CPU sin error.

    Args:
        force_cpu: Si True, siempre retorna CPUExecutionProvider.

    Returns:
        Lista de providers en orden de preferencia.
    """
    if force_cpu:
        logger.info("ONNX provider forzado a CPU (--cpu).")
        return ["CPUExecutionProvider"]
    try:
        import onnxruntime as ort
        available = list(ort.get_available_providers())
    except Exception as exc:
        logger.warning("No se pudo consultar onnxruntime providers: %s → usando CPU.", exc)
        return ["CPUExecutionProvider"]

    if "CUDAExecutionProvider" in available:
        logger.info("ONNX provider: CUDAExecutionProvider (fallback: CPUExecutionProvider).")
        return ["CUDAExecutionProvider", "CPUExecutionProvider"]

    if "CPUExecutionProvider" in available:
        logger.warning(
            "CUDAExecutionProvider no disponible en este sistema. "
            "Usando CPUExecutionProvider. (Disponibles: %s)",
            available,
        )
        return ["CPUExecutionProvider"]

    logger.error("Ningún ONNX provider útil disponible: %s", available)
    return list(available) or ["CPUExecutionProvider"]


# ─── Runtime principal ────────────────────────────────────────────────────────

class PersonalizedWakeRuntime:
    """
    Runtime experimental de wake word personalizado.

    Uso típico:
        runtime = PersonalizedWakeRuntime(artifact_path, profile_id="owner")
        runtime.start(ring_buffer=audio_engine.ring_buffer)
        # ... escuchar ...
        runtime.stop()
        print(runtime.metrics.as_dict())

    Nunca instancia AudioEngine ni abre hardware de audio.
    """

    CONSUMER_NAME = "personalized_wake"

    def __init__(
        self,
        artifact_path: str | Path,
        profile_id: str = "owner",
        threshold: float = 0.5,
        cooldown_s: float = DEFAULT_COOLDOWN_S,
        vad_enabled: bool = True,
        force_cpu: bool = False,
        pre_roll_ms: int = DEFAULT_PRE_ROLL_MS,
        min_speech_ms: int = 200,
        max_utterance_ms: int = 3000,
        end_silence_ms: int = DEFAULT_END_SILENCE_MS,
        vad_debug: bool = False,
        score_emit_interval_s: float = 0.5,
        consumer_name: str = CONSUMER_NAME,
    ) -> None:
        self.artifact_path = Path(artifact_path).expanduser().resolve()
        self.profile_id = profile_id
        self.threshold = threshold
        self.cooldown_s = cooldown_s
        self.vad_enabled = vad_enabled
        self.force_cpu = force_cpu
        self.pre_roll_ms = pre_roll_ms
        self.min_speech_ms = min_speech_ms
        self.max_utterance_ms = max_utterance_ms
        self.end_silence_ms = end_silence_ms
        self.vad_debug = vad_debug
        self.score_emit_interval_s = score_emit_interval_s
        self.consumer_name = consumer_name

        # Cargado en _load_artifact
        self._manifest: dict = {}
        self._classifier = None  # Pipeline scikit-learn (StandardScaler + LogisticRegression)
        self._embedding_dim: int = FEATURE_VECTOR_DIM

        # Backend OWW (se crea en _load_artifact via WakeWordDetector)
        self._detector: Optional[WakeWordDetector] = None
        self._oww_backend = None

        # Estado del runtime
        self._ring_buffer: Optional[RingBuffer] = None
        self._thread: Optional[threading.Thread] = None
        self._stop_event = threading.Event()
        self._lock = threading.Lock()
        self._start_time: float = 0.0

        # VAD
        self._vad = VADProcessor(emit_events=False)
        self._prev_vad_speech: bool = False  # para detectar flank SILENCE→SPEECH

        # Pre-roll: deque de frames recientes (se actualiza siempre)
        self._pre_roll_frames: collections.deque[AudioFrame] = collections.deque()
        self._pre_roll_flushed: bool = False  # True desde el onset hasta el fin de speech
        self._in_speech_segment: bool = False
        self._utterance_started_at: float = 0.0
        self._utterance_last_frame_at: float = 0.0
        self._utterance_frame_count: int = 0
        self._utterance_silence_ms: float = 0.0

        # Cooldown
        self._last_detection_time: float = 0.0

        # Métricas
        self._latencies: list[float] = []
        self._audio_frames_processed: int = 0
        self._utterances_started: int = 0
        self._utterances_completed: int = 0
        self._utterances_classified: int = 0
        self._utterances_discarded_too_short: int = 0
        self._utterances_discarded_too_long: int = 0
        self._utterances_discarded_insufficient_features: int = 0
        self._utterances_aborted: int = 0
        self._vad_speech_frames: int = 0
        self._vad_silence_frames: int = 0
        self._personalized_inference_count: int = 0
        self._inference_count: int = 0  # alias interno legacy
        self._max_probability: float = 0.0
        self._max_probability_no_detection: float = 0.0
        self._top_scores: list[float] = []  # ordered, max 5
        self._speech_segments: int = 0
        self._wake_detections: int = 0
        self._last_score_emit: float = 0.0

        # Provider real usado
        self._providers: list[str] = []

        # Cargar artefacto en __init__ (falla rápido si inválido)
        self._load_artifact()

    # ─────────────────────────────────────────────────────────────────────────
    # PROPIEDADES PÚBLICAS
    # ─────────────────────────────────────────────────────────────────────────

    @property
    def is_running(self) -> bool:
        with self._lock:
            return self._thread is not None and self._thread.is_alive()

    @property
    def onnx_provider(self) -> str:
        return self._providers[0] if self._providers else "unknown"

    @property
    def manifest(self) -> dict:
        return dict(self._manifest)

    @property
    def metrics(self) -> PersonalizedWakeRuntimeMetrics:
        """Snapshot de métricas actuales (thread-safe snapshot)."""
        elapsed = time.monotonic() - self._start_time if self._start_time else 0.0
        latencies = list(self._latencies)
        top = sorted(self._top_scores, reverse=True)[:5]
        return PersonalizedWakeRuntimeMetrics(
            runtime_duration_s=elapsed,
            audio_frames_processed=self._audio_frames_processed,
            speech_segments=self._utterances_started if self.vad_enabled else None,
            utterances_started=self._utterances_started,
            utterances_completed=self._utterances_completed,
            utterances_classified=self._utterances_classified,
            utterances_discarded_too_short=self._utterances_discarded_too_short,
            utterances_discarded_too_long=self._utterances_discarded_too_long,
            utterances_discarded_insufficient_features=self._utterances_discarded_insufficient_features,
            utterances_aborted=self._utterances_aborted,
            vad_speech_frames=self._vad_speech_frames,
            vad_silence_frames=self._vad_silence_frames,
            personalized_inference_count=self._personalized_inference_count,
            wake_detections=self._wake_detections,
            detections=self._wake_detections,
            inference_count=self._personalized_inference_count,
            max_probability=self._max_probability,
            max_probability_no_detection=self._max_probability_no_detection,
            top_scores=top,
            mean_inference_latency_ms=float(np.mean(latencies)) if latencies else 0.0,
            p50_inference_latency_ms=float(_percentile(latencies, 50)) if latencies else 0.0,
            p95_inference_latency_ms=float(_percentile(latencies, 95)) if latencies else 0.0,
            provider=self.onnx_provider,
            vad_enabled=self.vad_enabled,
            pre_roll_ms=self.pre_roll_ms,
            cooldown_s=self.cooldown_s,
            threshold=self.threshold,
        )

    # ─────────────────────────────────────────────────────────────────────────
    # CICLO DE VIDA
    # ─────────────────────────────────────────────────────────────────────────

    def start(self, ring_buffer: RingBuffer) -> bool:
        """
        Inicia el runtime consumiendo frames del ring_buffer dado.

        NUNCA instancia AudioEngine ni abre hardware.

        Args:
            ring_buffer: RingBuffer ya existente (de AudioEngine.ring_buffer).

        Returns:
            True si arrancó correctamente.
        """
        with self._lock:
            if self._thread and self._thread.is_alive():
                logger.warning("PersonalizedWakeRuntime ya está corriendo.")
                return True

            if ring_buffer is None:
                logger.error(
                    "PersonalizedWakeRuntime.start() requiere un RingBuffer existente. "
                    "No se abre hardware de audio."
                )
                bus.emitir("wake.personalized.error", {
                    "error": "ring_buffer_required",
                    "profile_id": self.profile_id,
                    "experimental": True,
                })
                return False

            self._ring_buffer = ring_buffer
            ring_buffer.register_consumer(self.consumer_name)

            # Calcular tamaño del pre-roll en frames
            # Usamos el consumer_name para saber cuántos frames caben en pre_roll_ms
            # Se ajustará dinámicamente al recibir el primer frame con su sample_rate
            self._pre_roll_frames.clear()
            self._pre_roll_flushed = False
            self._in_speech_segment = False
            self._utterance_started_at = 0.0
            self._utterance_last_frame_at = 0.0
            self._utterance_frame_count = 0
            self._utterance_silence_ms = 0.0
            self._prev_vad_speech = False

            # Resetear estado OWW al iniciar
            if self._oww_backend is not None:
                _reset_oww_backend(self._oww_backend)

            self._start_time = time.monotonic()
            self._stop_event.clear()
            self._thread = threading.Thread(
                target=self._run_loop,
                daemon=True,
                name="JarvisPersonalizedWakeRuntime",
            )
            self._thread.start()

        bus.emitir("wake.personalized.started", {
            "profile_id": self.profile_id,
            "threshold": self.threshold,
            "provider": self.onnx_provider,
            "vad_enabled": self.vad_enabled,
            "pre_roll_ms": self.pre_roll_ms,
            "cooldown_s": self.cooldown_s,
            "artifact": str(self.artifact_path),
            "experimental": True,
        })
        logger.info(
            "PersonalizedWakeRuntime iniciado. profile=%s threshold=%.2f provider=%s vad=%s",
            self.profile_id, self.threshold, self.onnx_provider, self.vad_enabled,
        )
        return True

    def stop(self) -> None:
        """Detiene el runtime limpiamente y desregistra el consumidor del RingBuffer."""
        with self._lock:
            self._stop_event.set()
            thread = self._thread

        if thread and thread.is_alive():
            thread.join(timeout=3.0)

        with self._lock:
            self._thread = None
            rb = self._ring_buffer
            if rb is not None:
                try:
                    rb.unregister_consumer(self.consumer_name)
                except Exception as exc:
                    logger.debug("Error desregistrando consumidor: %s", exc)
            self._ring_buffer = None

        logger.info(
            "PersonalizedWakeRuntime detenido. detecciones=%d inferencias=%d",
            self._wake_detections, self._inference_count,
        )
        bus.emitir("wake.personalized.stopped", {
            "profile_id": self.profile_id,
            "metrics": self.metrics.as_dict(),
            "experimental": True,
        })

    # ─────────────────────────────────────────────────────────────────────────
    # CARGA DE ARTEFACTO
    # ─────────────────────────────────────────────────────────────────────────

    def _load_artifact(self) -> None:
        """
        Valida y carga el artefacto congelado.

        Verifica:
        - Presencia de manifest.json y classifier.joblib.
        - Coherencia de kind / feature_backend.
        - Coincidencia de profile_id.

        Lanza ArtifactError o ProfileMismatchError si algo falla.
        NO llama fit() ni modifica el artefacto.
        """
        manifest_path = self.artifact_path / "manifest.json"
        classifier_path = self.artifact_path / "classifier.joblib"

        if not manifest_path.exists():
            raise ArtifactError(f"manifest.json no encontrado en: {self.artifact_path}")
        if not classifier_path.exists():
            raise ArtifactError(f"classifier.joblib no encontrado en: {self.artifact_path}")

        try:
            self._manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except Exception as exc:
            raise ArtifactError(f"No se pudo leer manifest.json: {exc}") from exc

        # Validar kind
        kind = self._manifest.get("kind", "")
        if kind and kind != EXPERIMENTAL_LABEL:
            logger.warning(
                "El artefacto tiene kind='%s', se esperaba '%s'. Continuando.",
                kind, EXPERIMENTAL_LABEL,
            )

        # Validar feature_backend
        feature_backend = self._manifest.get("feature_backend", "")
        if feature_backend and feature_backend != "openwakeword_feature_buffer_aggregate_v1":
            logger.warning(
                "feature_backend='%s' desconocido. El vector podría no ser compatible.",
                feature_backend,
            )

        # Validar profile_id
        self._validate_profile_id()

        # Cargar embedding_dim
        self._embedding_dim = int(self._manifest.get("embedding_dim", FEATURE_VECTOR_DIM) or FEATURE_VECTOR_DIM)

        # Cargar clasificador (read-only)
        try:
            import joblib
            self._classifier = joblib.load(classifier_path)
        except Exception as exc:
            raise ArtifactError(f"No se pudo cargar classifier.joblib: {exc}") from exc

        # Seleccionar providers ONNX
        self._providers = select_onnx_providers(force_cpu=self.force_cpu)

        # Inicializar WakeWordDetector con backend OWW
        self._detector = self._build_detector()
        self._oww_backend = getattr(self._detector, "backend", None)

        logger.info(
            "Artefacto cargado: %s | embedding_dim=%d | provider=%s",
            self.artifact_path.name, self._embedding_dim, self.onnx_provider,
        )

    def _validate_profile_id(self) -> None:
        """Verifica que el profile_id del artefacto coincide con el solicitado."""
        # 1. Intento desde manifest explícito
        manifest_profile = self._manifest.get("profile_id")

        # 2. Intento inferir desde el path (voice/profiles/<profile>/models/...)
        if not manifest_profile:
            manifest_profile = _infer_profile_from_path(self.artifact_path)

        if manifest_profile and manifest_profile != self.profile_id:
            raise ProfileMismatchError(
                f"profile_mismatch: el artefacto pertenece al profile '{manifest_profile}', "
                f"pero se solicitó '{self.profile_id}'. "
                f"Artefacto: {self.artifact_path}"
            )
        if not manifest_profile:
            logger.warning(
                "No se pudo verificar el profile_id del artefacto. "
                "Continuando con profile_id='%s'.",
                self.profile_id,
            )

    def _build_detector(self) -> WakeWordDetector:
        """
        Construye un WakeWordDetector con el backend OWW y los providers seleccionados.

        El guard de providers se aplica via _onnx_provider_guard de OpenWakeWordBackend.
        """
        from nucleo.audio.wake_word.detector import OpenWakeWordBackend
        from nucleo.audio.wake_word.registry import WakeWordModelRecord

        # Crear record minimal para el backend
        record = WakeWordModelRecord(
            name="hey_jarvis",
            phrase="Jarvis",
            backend="openwakeword",
            format="onnx",
            threshold=self.threshold,
        )

        # Inyectar providers en el backend via monkey-patch temporal
        original_available = OpenWakeWordBackend._available_onnx_providers
        providers_snapshot = list(self._providers)

        @classmethod  # type: ignore[misc]
        def _patched_providers(cls):
            return providers_snapshot

        try:
            OpenWakeWordBackend._available_onnx_providers = _patched_providers
            backend = OpenWakeWordBackend(record)
        finally:
            OpenWakeWordBackend._available_onnx_providers = original_available

        if not backend.is_available:
            logger.warning(
                "OpenWakeWord backend no disponible (%s). "
                "La extracción de features fallará.",
                backend.error,
            )

        # Usar el registry real para obtener el modelo base (sin modificar active_model)
        registry = ModelRegistry()
        model = registry.ensure_base_model(self.profile_id)
        detector = WakeWordDetector(
            registry=registry,
            model=model,
            threshold=self.threshold,
            backend=backend,
            profile_id=self.profile_id,
        )
        return detector

    # ─────────────────────────────────────────────────────────────────────────
    # LOOP PRINCIPAL
    # ─────────────────────────────────────────────────────────────────────────

    def _run_loop(self) -> None:
        """Bucle principal del runtime. Corre en hilo dedicado."""
        rb = self._ring_buffer
        if rb is None:
            return

        logger.debug("PersonalizedWakeRuntime loop iniciado.")

        while not self._stop_event.is_set():
            frame = rb.get(self.consumer_name, timeout=0.05)
            if frame is None:
                continue

            try:
                self._process_frame(frame)
            except Exception as exc:
                logger.debug("Error procesando frame: %s", exc)
                bus.emitir("wake.personalized.error", {
                    "error": str(exc),
                    "profile_id": self.profile_id,
                    "experimental": True,
                })

        if self._in_speech_segment:
            try:
                self._finalize_utterance(reason="stop")
            except Exception as exc:
                logger.debug("Error finalizando utterance al detener: %s", exc)

        logger.debug("PersonalizedWakeRuntime loop terminado.")

    def _process_frame(self, frame: AudioFrame) -> None:
        """Procesa un frame con una state machine VAD estable."""
        self._audio_frames_processed += 1
        self._update_pre_roll(frame)

        if not self.vad_enabled:
            self._process_no_vad_frame(frame)
            return

        is_speech = self._check_vad(frame)
        if is_speech:
            self._vad_speech_frames += 1
            if not self._in_speech_segment:
                self._start_utterance(frame)
            else:
                self._utterance_silence_ms = 0.0
            self._feed_frame_to_oww(frame)
            self._note_utterance_frame(frame)
            if self._utterance_elapsed_ms(frame) >= self.max_utterance_ms:
                self._finalize_utterance(reason="too_long")
            return

        self._vad_silence_frames += 1
        if self._in_speech_segment:
            self._utterance_silence_ms += self._frame_duration_ms(frame)
            if self._utterance_silence_ms < self.end_silence_ms:
                self._feed_frame_to_oww(frame)
                self._note_utterance_frame(frame)
                return
            self._finalize_utterance(reason="speech_end")

    def _process_no_vad_frame(self, frame: AudioFrame) -> None:
        """Modo diagnóstico sin VAD: clasifica ventanas fijas sin fingir speech_segments."""
        if not self._in_speech_segment:
            self._reset_utterance_backend()
            self._in_speech_segment = True
            self._utterance_started_at = frame.timestamp or time.monotonic()
            self._utterance_last_frame_at = self._utterance_started_at
            self._utterance_frame_count = 0
            self._utterance_silence_ms = 0.0
        self._feed_frame_to_oww(frame)
        self._note_utterance_frame(frame)
        if self._utterance_elapsed_ms(frame) >= self.max_utterance_ms:
            self._finalize_utterance(reason="no_vad_window")

    def _start_utterance(self, frame: AudioFrame) -> None:
        """Inicia un utterance: reset OWW + pre-roll una sola vez."""
        self._reset_utterance_backend()
        self._in_speech_segment = True
        self._pre_roll_flushed = True
        self._utterance_started_at = frame.timestamp or time.monotonic()
        self._utterance_last_frame_at = self._utterance_started_at
        self._utterance_frame_count = 0
        self._utterance_silence_ms = 0.0
        self._utterances_started += 1
        self._speech_segments = self._utterances_started
        self._emit_vad_transition("speech_start", duration_ms=0.0)
        self._flush_pre_roll_to_oww(frame.sample_rate, exclude_last=True)

    def _note_utterance_frame(self, frame: AudioFrame) -> None:
        self._utterance_frame_count += 1
        self._utterance_last_frame_at = frame.timestamp or time.monotonic()

    def _finalize_utterance(self, reason: str = "speech_end") -> Optional[float]:
        """Cierra un utterance una sola vez, clasifica o registra descarte explícito."""
        if not self._in_speech_segment:
            return None

        duration_ms = self._utterance_elapsed_ms(None)
        feature_frames = self._feature_frame_count()
        prob: Optional[float] = None
        detected = False
        discard_reason: Optional[str] = None

        self._utterances_completed += 1
        self._emit_vad_transition("speech_end", duration_ms=duration_ms, reason=reason)

        if reason == "too_long":
            self._utterances_discarded_too_long += 1
            discard_reason = "too_long"
        elif duration_ms < self.min_speech_ms:
            self._utterances_discarded_too_short += 1
            discard_reason = "too_short"
        elif feature_frames < CONTEXT_FRAMES:
            self._utterances_discarded_insufficient_features += 1
            discard_reason = "insufficient_feature_frames"

        if discard_reason is None:
            vector = self._extract_vector()
            t0 = time.perf_counter()
            prob = self._infer(vector)
            latency_ms = (time.perf_counter() - t0) * 1000.0
            self._update_metrics(prob, latency_ms, detected=False)
            self._personalized_inference_count += 1
            self._inference_count = self._personalized_inference_count
            self._utterances_classified += 1
            self._emit_vad_transition("classified", duration_ms=duration_ms, probability=prob)

            if prob >= self.threshold and not self._in_cooldown():
                detected = True
                self._on_detection(prob, latency_ms)
            elif prob < self.threshold and prob > self._max_probability_no_detection:
                self._max_probability_no_detection = prob

            self._emit_score_throttled(prob, vad_active=self.vad_enabled)
            logger.debug(
                "Utterance classified reason=%s prob=%.4f duration_ms=%.1f frames=%d feature_frames=%d",
                reason, prob, duration_ms, self._utterance_frame_count, feature_frames,
            )
        else:
            if reason == "stop":
                self._utterances_aborted += 1
            self._emit_vad_transition("discarded", duration_ms=duration_ms, reason=discard_reason, feature_frames=feature_frames)
            logger.debug(
                "Utterance discarded reason=%s duration_ms=%.1f frames=%d feature_frames=%d",
                discard_reason, duration_ms, self._utterance_frame_count, feature_frames,
            )

        self._in_speech_segment = False
        self._pre_roll_flushed = False
        self._utterance_started_at = 0.0
        self._utterance_last_frame_at = 0.0
        self._utterance_frame_count = 0
        self._utterance_silence_ms = 0.0
        if not detected:
            self._reset_utterance_backend()
        return prob

    def _utterance_elapsed_ms(self, frame: Optional[AudioFrame]) -> float:
        if not self._utterance_started_at:
            return 0.0
        if frame is not None and frame.timestamp:
            now = frame.timestamp
        elif self._utterance_last_frame_at:
            now = self._utterance_last_frame_at
        else:
            now = time.monotonic()
        return max(0.0, (now - self._utterance_started_at) * 1000.0)

    def _frame_duration_ms(self, frame: AudioFrame) -> float:
        if frame.sample_rate and frame.data:
            return max(1.0, ((len(frame.data) // 2) / frame.sample_rate) * 1000.0)
        return 20.0

    def _feature_frame_count(self) -> int:
        backend = self._oww_backend
        model = getattr(backend, "model", None)
        preprocessor = getattr(model, "preprocessor", None)
        buffer = getattr(preprocessor, "feature_buffer", None)
        try:
            return int(np.asarray(buffer).shape[0]) if buffer is not None else 0
        except Exception:
            return 0

    def _reset_utterance_backend(self) -> None:
        if self._oww_backend is not None:
            _reset_oww_backend(self._oww_backend)

    def _emit_vad_transition(self, transition: str, **payload) -> None:
        if not self.vad_debug:
            return
        data = {
            "profile_id": self.profile_id,
            "transition": transition,
            "timestamp": time.monotonic(),
            "experimental": True,
            **payload,
        }
        bus.emitir("wake.personalized.vad_transition", data)

    def extract_streaming_vector_from_pcm(
        self,
        pcm: bytes,
        sample_rate: int = OPENWAKEWORD_SAMPLE_RATE,
        *,
        reset_before: bool = True,
        reset_after: bool = True,
        chunk_samples: int = OPENWAKEWORD_CHUNK_SAMPLES,
    ) -> np.ndarray:
        """Procesa un PCM como lo haría el runtime y devuelve el vector final.

        Es una ruta diagnóstica determinista para comparar extractor offline vs
        streaming sin arrancar AudioEngine ni tocar hardware.
        """
        if self._detector is None or self._oww_backend is None:
            return np.zeros(self._embedding_dim, dtype=np.float32)
        if reset_before:
            self._reset_utterance_backend()
        model_pcm, model_rate, _ = self._detector._prepare_pcm_for_model(pcm, sample_rate)
        chunks = WakeWordDetector._chunk_pcm16(model_pcm, chunk_samples)
        for chunk in chunks:
            self._oww_backend.predict(chunk, sample_rate=model_rate)
        vector = self._extract_vector()
        if reset_after:
            self._reset_utterance_backend()
        return vector.astype(np.float32)

    def _check_vad(self, frame: AudioFrame) -> bool:
        """Retorna True si hay speech en el frame. Detecta flancos SILENCE→SPEECH."""
        try:
            vad_metrics = self._vad.process_pcm(frame.data, sample_rate=frame.sample_rate)
            is_speech = any(
                m.state == VADState.SPEECH or m.probability >= self._vad.speech_threshold
                for m in vad_metrics
            )
        except Exception:
            is_speech = True  # en caso de error, dejar pasar
        return is_speech

    def _update_pre_roll(self, frame: AudioFrame) -> None:
        """Mantiene el pre-roll buffer con los últimos pre_roll_ms de audio."""
        self._pre_roll_frames.append(frame)
        # Limitar tamaño del pre-roll (en número de frames)
        # Estimamos frames por ms basándonos en el sample_rate y chunk size
        if frame.sample_rate and len(frame.data) > 0:
            chunk_samples = len(frame.data) // 2  # int16 = 2 bytes
            chunk_ms = (chunk_samples / frame.sample_rate) * 1000.0
            max_frames = max(1, int(self.pre_roll_ms / chunk_ms)) if chunk_ms > 0 else 10
        else:
            max_frames = 10
        # Podar por el frente si excede
        while len(self._pre_roll_frames) > max_frames:
            self._pre_roll_frames.popleft()

    def _flush_pre_roll_to_oww(self, sample_rate: int, exclude_last: bool = False) -> None:
        """Inyecta frames de pre-roll al backend OWW antes del frame actual."""
        frames_to_flush = list(self._pre_roll_frames)
        if exclude_last and frames_to_flush:
            frames_to_flush = frames_to_flush[:-1]
        if not frames_to_flush:
            return
        for pf in frames_to_flush:
            try:
                rate = pf.sample_rate or sample_rate
                model_pcm, model_rate, _ = self._detector._prepare_pcm_for_model(pf.data, rate)
                chunks = WakeWordDetector._chunk_pcm16(model_pcm, OPENWAKEWORD_CHUNK_SAMPLES)
                for chunk in chunks:
                    if self._oww_backend is not None:
                        self._oww_backend.predict(chunk, sample_rate=model_rate)
            except Exception as exc:
                logger.debug("Error flushing pre-roll frame: %s", exc)

    def _feed_frame_to_oww(self, frame: AudioFrame) -> None:
        """Alimenta el frame actual al backend OWW (acumulando en su feature_buffer)."""
        try:
            model_pcm, model_rate, _ = self._detector._prepare_pcm_for_model(
                frame.data, frame.sample_rate
            )
            chunks = WakeWordDetector._chunk_pcm16(model_pcm, OPENWAKEWORD_CHUNK_SAMPLES)
            for chunk in chunks:
                if self._oww_backend is not None:
                    self._oww_backend.predict(chunk, sample_rate=model_rate)
        except Exception as exc:
            logger.debug("Error feeding frame a OWW: %s", exc)

    def _extract_vector(self) -> np.ndarray:
        """Extrae el vector 288-dim con la misma lógica compartida del extractor offline."""
        backend = self._oww_backend
        if backend is None:
            return np.zeros(self._embedding_dim, dtype=np.float32)
        model = getattr(backend, "model", None)
        preprocessor = getattr(model, "preprocessor", None)
        buffer = getattr(preprocessor, "feature_buffer", None)
        matrix = feature_buffer_to_context_matrix(buffer, window_count=CONTEXT_FRAMES)
        vector = feature_matrix_to_personalized_vector(matrix, window_count=CONTEXT_FRAMES)
        if vector.shape[0] != self._embedding_dim:
            fixed = np.zeros(self._embedding_dim, dtype=np.float32)
            limit = min(self._embedding_dim, vector.shape[0])
            fixed[:limit] = vector[:limit]
            return fixed
        return vector.astype(np.float32)

    def _infer(self, vector: np.ndarray) -> float:
        """Calcula la probabilidad personalizada. El clasificador vive en CPU."""
        try:
            X = vector.reshape(1, -1)
            prob = float(self._classifier.predict_proba(X)[0, 1])
            return max(0.0, min(1.0, prob))
        except Exception as exc:
            logger.debug("Error en inferencia del clasificador: %s", exc)
            return 0.0

    # ─────────────────────────────────────────────────────────────────────────
    # DETECCIÓN Y EVENTOS
    # ─────────────────────────────────────────────────────────────────────────

    def _on_detection(self, prob: float, latency_ms: float) -> None:
        """Procesa una detección positiva: resetea OWW, aplica cooldown, emite evento."""
        self._last_detection_time = time.monotonic()
        self._wake_detections += 1

        # Reset OWW UNA SOLA VEZ post-detección (no al expirar cooldown)
        if self._oww_backend is not None:
            _reset_oww_backend(self._oww_backend)
        self._pre_roll_flushed = False

        mic_uid = self._resolve_mic_uid()
        payload = {
            "profile_id": self.profile_id,
            "phrase": "Jarvis",
            "probability": round(prob, 5),
            "threshold": self.threshold,
            "timestamp": time.monotonic(),
            "source": "personalized",
            "model_artifact": str(self.artifact_path),
            "latency_ms": round(latency_ms, 3),
            "microphone_uid": mic_uid,
            "provider": self.onnx_provider,
            "experimental": True,
        }
        bus.emitir("wake.detected", payload)
        logger.info(
            "[WAKE] Jarvis detectado | prob=%.3f threshold=%.2f latency=%.1fms provider=%s",
            prob, self.threshold, latency_ms, self.onnx_provider,
        )

    def _emit_score_throttled(self, prob: float, vad_active: bool) -> None:
        """Emite wake.personalized.score de forma throttled."""
        now = time.monotonic()
        if now - self._last_score_emit >= self.score_emit_interval_s:
            self._last_score_emit = now
            bus.emitir("wake.personalized.score", {
                "profile_id": self.profile_id,
                "probability": round(prob, 5),
                "threshold": self.threshold,
                "timestamp": now,
                "vad_active": vad_active,
                "provider": self.onnx_provider,
                "experimental": True,
            })

        # rejected: emitir solo cuando prob es significativa pero no supera threshold
        rejection_gate = self.threshold * 0.6
        if prob >= rejection_gate and prob < self.threshold and not self._in_cooldown():
            bus.emitir("wake.personalized.rejected", {
                "profile_id": self.profile_id,
                "probability": round(prob, 5),
                "threshold": self.threshold,
                "experimental": True,
            })

    # ─────────────────────────────────────────────────────────────────────────
    # HELPERS
    # ─────────────────────────────────────────────────────────────────────────

    def _in_cooldown(self) -> bool:
        return (time.monotonic() - self._last_detection_time) < self.cooldown_s

    def _update_metrics(self, prob: float, latency_ms: float, detected: bool) -> None:
        """Actualiza contadores internos de métricas."""
        self._latencies.append(latency_ms)
        if prob > self._max_probability:
            self._max_probability = prob
        # Mantener top-5 scores ordenados
        bisect.insort(self._top_scores, prob)
        if len(self._top_scores) > 5:
            self._top_scores.pop(0)  # eliminar el más bajo

    def _resolve_mic_uid(self) -> Optional[str]:
        """Intenta obtener el uid del micrófono del RingBuffer/AudioEngine."""
        try:
            from nucleo.audio.engine import audio_engine
            return getattr(audio_engine, "device_uid", None)
        except Exception:
            return None

    @staticmethod
    def _resolve_provider_used(backend) -> str:
        """Retorna el provider activo del backend OWW."""
        providers = getattr(backend, "onnx_providers", [])
        return providers[0] if providers else "unknown"


# ─── Funciones auxiliares ─────────────────────────────────────────────────────

def _reset_oww_backend(backend) -> None:
    """Resetea el estado interno del backend OWW de forma segura."""
    reset = getattr(backend, "reset", None)
    if callable(reset):
        try:
            reset()
        except Exception as exc:
            logger.debug("Error reseteando backend OWW: %s", exc)


def _infer_profile_from_path(artifact_dir: Path) -> Optional[str]:
    """
    Intenta inferir el profile_id desde la ruta del artefacto.

    Busca el patrón: .../profiles/<profile>/models/...
    """
    parts = artifact_dir.parts
    for i, part in enumerate(parts):
        if part == "profiles" and i + 1 < len(parts):
            return parts[i + 1]
    return None


def _percentile(values: list[float], p: int) -> float:
    """Percentil usando interpolación lineal."""
    if not values:
        return 0.0
    sorted_v = sorted(values)
    n = len(sorted_v)
    if n == 1:
        return sorted_v[0]
    rank = (n - 1) * (p / 100.0)
    low = int(rank)
    high = min(low + 1, n - 1)
    weight = rank - low
    return sorted_v[low] * (1 - weight) + sorted_v[high] * weight
