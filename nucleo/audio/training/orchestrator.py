"""
nucleo/audio/training/orchestrator.py — Flujo guiado de captura de voz.

Bloque 4.5: convierte la infraestructura de Training Data en un flujo reusable
sin entrenar wake word, sin abrir micrófonos propios y sin depender de UI.
"""

from __future__ import annotations

import json
import logging
import math
import threading
import time
import uuid
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Optional

from eventos.bus import bus
from nucleo.audio.processing.vad import VADProcessor
from nucleo.audio.processing.vad_state import VADState
from nucleo.audio.preflight import AudioCaptureUnavailable, SpeechDetectionTimeout, run_audio_capture_preflight
from nucleo.audio.ring_buffer import AudioFrame, RingBuffer
from nucleo.audio.training.dataset import AudioSample, DatasetManager, ValidationStatus
from nucleo.audio.training.recorder import RecordingResult, TrainingRecorder
from nucleo.audio.training.session import (
    TrainingSession,
    TrainingSessionManager,
    TrainingSessionStatus,
)
from nucleo.audio.training.validator import SampleValidationResult, SampleValidator
from nucleo.memoria.memory_engine import MemoryEngine
from nucleo.memoria.models import MemorySource, MemoryType

logger = logging.getLogger("jarvis.audio.training.orchestrator")


class TrainingFlowStatus(str, Enum):
    IDLE = "IDLE"
    RUNNING = "RUNNING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"


class TrainingStepStatus(str, Enum):
    PENDING = "PENDING"
    RUNNING = "RUNNING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"
    SKIPPED = "SKIPPED"


class TrainingStepKind(str, Enum):
    CHECK_AUDIO_ENGINE = "check_audio_engine"
    CHECK_MICROPHONE = "check_microphone"
    PROFILE = "profile"
    SESSION = "session"
    NOISE = "noise"
    CAPTURE = "capture"
    VALIDATE_DATASET = "validate_dataset"
    READY = "ready"


@dataclass
class CaptureSpec:
    category: str
    label: str = "jarvis"
    target: int = 1
    duration_ms: int = 900
    max_attempts: int = 3
    use_vad: bool = True
    vad_timeout_ms: int = 3500
    vad_silence_ms: int = 450
    distance: str = "normal"
    volume: str = "normal"
    metadata: dict = field(default_factory=dict)
    frame_timeout_ms: int = 3000


@dataclass
class TrainingStepSpec:
    step_id: str
    title: str
    instruction: str
    kind: str
    target: int = 1
    capture: Optional[CaptureSpec] = None
    required: bool = True


@dataclass
class TrainingStepProgress:
    step_id: str
    title: str
    instruction: str
    status: str = TrainingStepStatus.PENDING.value
    progress: int = 0
    target: int = 1
    last_result: str = ""
    rejection_reason: str = ""
    accepted_count: int = 0
    rejected_count: int = 0


@dataclass
class TrainingFlowState:
    flow_id: str
    profile_id: str
    status: str = TrainingFlowStatus.IDLE.value
    session_id: Optional[int] = None
    session_uuid: str = ""
    current_step_id: str = ""
    progress: int = 0
    target: int = 0
    accepted_count: int = 0
    rejected_count: int = 0
    noise_floor_db: Optional[float] = None
    last_error: str = ""
    steps: list[TrainingStepProgress] = field(default_factory=list)


@dataclass
class TrainingFlowResult:
    flow_id: str
    profile_id: str
    status: str
    session: Optional[TrainingSession]
    steps: list[TrainingStepProgress]
    samples: list[AudioSample]
    noise_floor_db: Optional[float] = None
    error: str = ""
    stats: dict = field(default_factory=dict)
    session_stats: dict = field(default_factory=dict)
    profile_stats: dict = field(default_factory=dict)


class VoiceTrainingManager:
    """Orquesta una sesión completa de captura guiada desde código."""

    def __init__(
        self,
        audio_engine=None,
        dataset_manager: Optional[DatasetManager] = None,
        session_manager: Optional[TrainingSessionManager] = None,
        recorder: Optional[TrainingRecorder] = None,
        validator: Optional[SampleValidator] = None,
        vad_processor: Optional[VADProcessor] = None,
        memory_engine: Optional[MemoryEngine] = None,
        protocol: Optional[list[TrainingStepSpec]] = None,
        auto_start_engine: bool = True,
        preflight_timeout_s: float = 3.0,
        interactive: bool = False,
        session_metadata: Optional[dict] = None,
    ) -> None:
        self.audio_engine = audio_engine
        self.dataset = dataset_manager or DatasetManager()
        self.session_manager = session_manager or TrainingSessionManager(
            dataset_manager=self.dataset,
            memory_engine=memory_engine,
        )
        self.recorder = recorder
        self.validator = validator or SampleValidator()
        self.vad_processor = vad_processor or VADProcessor(emit_events=False)
        self.memory_engine = memory_engine or MemoryEngine()
        self.protocol = protocol or default_voice_training_protocol()
        self.auto_start_engine = auto_start_engine
        self.preflight_timeout_s = preflight_timeout_s
        self.interactive = interactive
        self.session_metadata = dict(session_metadata or {})
        self._engine_started_by_flow = False
        self._preflight_audio_engine_id = 0
        self._preflight_ring_buffer_id = 0

        self._lock = threading.RLock()
        self._cancel_event = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._state: Optional[TrainingFlowState] = None
        self._session: Optional[TrainingSession] = None
        self._samples: list[AudioSample] = []
        self._noise_floor_db: Optional[float] = None

    def start_training(self, profile: str = "owner", run_async: bool = False) -> TrainingFlowResult | TrainingFlowState:
        """Inicia el flujo guiado. Por defecto ejecuta de forma síncrona."""
        with self._lock:
            if self._state and self._state.status == TrainingFlowStatus.RUNNING.value:
                raise RuntimeError("Ya hay un flujo de entrenamiento en curso")
            self._cancel_event.clear()
            self._samples = []
            self._session = None
            self._noise_floor_db = None
            self._engine_started_by_flow = False
            self._preflight_audio_engine_id = 0
            self._preflight_ring_buffer_id = 0
            self._state = self._new_state(profile)

        if run_async:
            self._thread = threading.Thread(
                target=self._run_training_safely,
                args=(profile,),
                daemon=True,
                name="JarvisVoiceTrainingManager",
            )
            self._thread.start()
            return self.get_state()
        return self._run_training_safely(profile)

    def cancel_training(self, reason: str = "cancelled") -> None:
        """Solicita cancelación del flujo activo."""
        self._cancel_event.set()
        try:
            rec = self._resolve_recorder()
            if rec.is_capturing:
                rec.cancel_capture()
        except Exception:
            pass
        with self._lock:
            if self._state:
                self._state.status = TrainingFlowStatus.CANCELLED.value
                self._state.last_error = reason
        if self._session and self._session.id is not None and self._session.status not in {
            TrainingSessionStatus.READY.value,
            TrainingSessionStatus.FAILED.value,
            TrainingSessionStatus.CANCELLED.value,
        }:
            try:
                self._session = self.session_manager.cancel(self._session.id, reason=reason)
            except Exception:
                logger.debug("No se pudo cancelar la sesión de entrenamiento", exc_info=True)
        bus.emitir("training.flow.cancelled", self._event_payload(reason=reason))

    def wait(self, timeout: Optional[float] = None) -> Optional[TrainingFlowResult]:
        thread = self._thread
        if thread is None:
            return None
        thread.join(timeout=timeout)
        if thread.is_alive():
            return None
        return self.result()

    def get_state(self) -> TrainingFlowState:
        with self._lock:
            if self._state is None:
                self._state = self._new_state("owner")
            return self._copy_state(self._state)

    def get_steps(self) -> list[TrainingStepProgress]:
        return self.get_state().steps

    def result(self) -> TrainingFlowResult:
        with self._lock:
            state = self._state or self._new_state("owner")
            session = self._session
            samples = list(self._samples)
        profile_stats = self.dataset.stats(state.profile_id) if state.profile_id else {}
        session_stats = self.dataset.stats_for_session(session.id) if session and session.id is not None else {}
        return TrainingFlowResult(
            flow_id=state.flow_id,
            profile_id=state.profile_id,
            status=state.status,
            session=session,
            steps=self._copy_steps(state.steps),
            samples=samples,
            noise_floor_db=state.noise_floor_db,
            error=state.last_error,
            stats=session_stats,
            session_stats=session_stats,
            profile_stats=profile_stats,
        )

    def _run_training_safely(self, profile: str) -> TrainingFlowResult:
        try:
            return self._run_training(profile)
        except KeyboardInterrupt:
            self.cancel_training("keyboard_interrupt")
            return self.result()
        except Exception as exc:
            logger.error("VoiceTrainingManager falló: %s", exc, exc_info=True)
            self._fail_flow(str(exc))
            return self.result()
        finally:
            self._stop_audio_engine_if_started_by_flow()

    def _run_training(self, profile: str) -> TrainingFlowResult:
        self._set_flow_status(TrainingFlowStatus.RUNNING.value)
        bus.emitir("training.flow.started", self._event_payload(profile_id=profile))

        for spec, progress in self._iter_steps():
            self._check_cancelled()
            self._start_step(progress)
            try:
                self._execute_step(spec, progress, profile)
            except _FlowCancelled:
                progress.status = TrainingStepStatus.CANCELLED.value
                progress.last_result = "cancelled"
                self.cancel_training("cancelled")
                return self.result()
            except Exception as exc:
                progress.status = TrainingStepStatus.FAILED.value
                progress.last_result = "failed"
                progress.rejection_reason = str(exc)
                self._emit_step_progress(progress)
                if isinstance(exc, AudioCaptureUnavailable):
                    self._stop_audio_engine_safely()
                self._fail_flow(str(exc))
                return self.result()
            self._complete_step(progress)

        self._set_flow_status(TrainingFlowStatus.COMPLETED.value)
        self._record_flow_memory("completed")
        bus.emitir("training.flow.completed", self._event_payload())
        return self.result()

    def _execute_step(self, spec: TrainingStepSpec, progress: TrainingStepProgress, profile: str) -> None:
        kind = TrainingStepKind(spec.kind)
        if kind == TrainingStepKind.CHECK_AUDIO_ENGINE:
            self._ensure_audio_engine(progress)
        elif kind == TrainingStepKind.CHECK_MICROPHONE:
            self._check_microphone(progress)
        elif kind == TrainingStepKind.PROFILE:
            self.dataset.create_profile(profile_id=profile)
            progress.last_result = "profile_ready"
        elif kind == TrainingStepKind.SESSION:
            mic_uid = self._microphone_uid()
            metadata = {"flow_id": self.get_state().flow_id, "protocol": "voice_training_v1"}
            metadata.update(self.session_metadata)
            self._session = self.session_manager.create_session(
                profile_id=profile,
                microphone_uid=mic_uid,
                metadata=metadata,
            )
            self._update_session_state()
            progress.last_result = "session_created"
        elif kind == TrainingStepKind.NOISE:
            self._ensure_session()
            if self._session.status == TrainingSessionStatus.CREATED.value:
                self._session = self.session_manager.start_calibration(self._session.id)
            self._noise_floor_db = self._measure_noise_floor(progress)
            self._update_noise_state(self._noise_floor_db)
            self._session = self.session_manager.update_noise_floor(self._session.id, self._noise_floor_db)
            self._update_session_state()
            progress.last_result = f"noise_floor_dbfs={self._noise_floor_db:.2f}"
        elif kind == TrainingStepKind.CAPTURE:
            self._ensure_session()
            if self._session.status == TrainingSessionStatus.CALIBRATING.value:
                self._session = self.session_manager.start_recording(self._session.id)
            elif self._session.status == TrainingSessionStatus.CREATED.value:
                self._session = self.session_manager.start_recording(self._session.id)
            self._capture_step(spec, progress, profile)
            self._session = self.session_manager.refresh_counts(self._session.id)
            self._update_session_state()
        elif kind == TrainingStepKind.VALIDATE_DATASET:
            self._ensure_session()
            if self._session.status == TrainingSessionStatus.RECORDING.value:
                self._session = self.session_manager.start_validation(self._session.id)
            self._validate_dataset_step(progress, profile)
        elif kind == TrainingStepKind.READY:
            self._ensure_session()
            if self._session.status == TrainingSessionStatus.VALIDATING.value:
                self._session = self.session_manager.mark_ready(
                    self._session.id,
                    metadata={
                        "flow_id": self.get_state().flow_id,
                        "accepted_count": self.get_state().accepted_count,
                        "rejected_count": self.get_state().rejected_count,
                        "noise_floor_db": self._noise_floor_db,
                    },
                )
            progress.last_result = "session_ready"
            self._update_session_state()

    def _capture_step(self, spec: TrainingStepSpec, progress: TrainingStepProgress, profile: str) -> None:
        capture = spec.capture
        if capture is None:
            raise RuntimeError(f"Paso de captura sin CaptureSpec: {spec.step_id}")

        attempts = 0
        while progress.accepted_count < capture.target and attempts < capture.max_attempts:
            self._check_cancelled()
            attempts += 1
            self._print_capture_prompt(spec, capture, progress, attempts)
            try:
                result, validation = self._capture_and_validate(spec, capture, profile, attempts)
            except SpeechDetectionTimeout as exc:
                progress.rejected_count += 1
                progress.last_result = "speech_timeout"
                progress.rejection_reason = str(getattr(exc, "details", None) or exc)
                self._sync_counts_from_step(False)
                self._emit_step_progress(progress)
                self._print_interactive(f"REJECTED speech_timeout attempt={attempts}/{capture.max_attempts}")
                continue
            self._print_capture_validation(validation)
            sample = self._register_capture(spec, capture, result, validation, profile, attempts)
            self._samples.append(sample)

            if sample.accepted:
                progress.accepted_count += 1
                progress.progress = progress.accepted_count
                progress.last_result = f"accepted:{sample.id}"
                progress.rejection_reason = ""
            else:
                progress.rejected_count += 1
                progress.last_result = f"rejected:{sample.id}"
                progress.rejection_reason = ",".join(validation.reasons) or validation.status

            self._sync_counts_from_step(sample.accepted)
            self._emit_step_progress(progress)

        if progress.accepted_count < capture.target:
            raise RuntimeError(
                f"No se alcanzó el objetivo del paso {spec.step_id}: "
                f"{progress.accepted_count}/{capture.target} aceptadas"
            )

    def _capture_and_validate(
        self,
        spec: TrainingStepSpec,
        capture: CaptureSpec,
        profile: str,
        attempt: int,
    ) -> tuple[RecordingResult, SampleValidationResult]:
        filepath = self._sample_path(profile, spec.step_id, capture.category, attempt)
        recorder = self._resolve_recorder()
        self._require_audio_frames(capture.frame_timeout_ms / 1000.0, context=spec.step_id)
        if capture.use_vad:
            result = self._capture_with_vad(recorder, filepath, capture)
        else:
            result = recorder.capture_for(
                filepath,
                duration_ms=capture.duration_ms,
                category=capture.category,
                label=capture.label,
            )
        validation = self.validator.validate(
            result.filepath,
            expected_sample_rate=result.sample_rate,
            expected_channels=result.channels,
            noise_floor_db=self._noise_floor_db,
        )
        return result, validation

    def _capture_with_vad(
        self,
        recorder: TrainingRecorder,
        filepath: Path,
        capture: CaptureSpec,
    ) -> RecordingResult:
        rb = self._ring_buffer()
        consumer = f"training_vad_gate_{uuid.uuid4().hex[:8]}"
        rb.register_consumer(consumer)
        recorder.start_capture(filepath, category=capture.category, label=capture.label)

        started = False
        received_frames = 0
        speech_started_at: Optional[float] = None
        last_speech_at: Optional[float] = None
        last_frame_at: Optional[float] = None
        latest_probability = 0.0
        started_at = time.monotonic()
        speech_deadline = started_at + (capture.vad_timeout_ms / 1000.0)
        no_frame_deadline = started_at + (capture.frame_timeout_ms / 1000.0)
        hard_deadline = started_at + (max(capture.vad_timeout_ms, capture.duration_ms, capture.frame_timeout_ms) / 1000.0)
        silence_seconds = capture.vad_silence_ms / 1000.0
        last_status_at = 0.0

        try:
            while True:
                now = time.monotonic()
                if now >= hard_deadline:
                    if received_frames <= 0:
                        raise AudioCaptureUnavailable(
                            "ring_buffer_no_frames_during_capture",
                            details=self._capture_error_details(started_at, received_frames, last_frame_at, latest_probability),
                        )
                    if not started:
                        raise SpeechDetectionTimeout(
                            "speech_detection_timeout",
                            details=self._capture_error_details(started_at, received_frames, last_frame_at, latest_probability),
                        )
                    break

                self._check_cancelled()
                frame = rb.get(consumer, timeout=min(0.05, max(0.0, hard_deadline - now)))
                recorder.consume_available(max_frames=32)
                now = time.monotonic()

                if frame is None:
                    if received_frames <= 0 and now >= no_frame_deadline:
                        raise AudioCaptureUnavailable(
                            "ring_buffer_no_frames_during_capture",
                            details=self._capture_error_details(started_at, received_frames, last_frame_at, latest_probability),
                        )
                    if received_frames > 0 and not started and now >= speech_deadline:
                        raise SpeechDetectionTimeout(
                            "speech_detection_timeout",
                            details=self._capture_error_details(started_at, received_frames, last_frame_at, latest_probability),
                        )
                    self._print_vad_wait_status(started_at, speech_deadline, received_frames, latest_probability, last_status_at)
                    if self.interactive and now - last_status_at >= 1.0:
                        last_status_at = now
                    continue

                received_frames += 1
                last_frame_at = frame.timestamp
                metrics_list = self.vad_processor.process_pcm(frame.data, sample_rate=frame.sample_rate)
                if metrics_list:
                    latest_probability = metrics_list[-1].probability
                is_speech = any(m.state == VADState.SPEECH for m in metrics_list)
                self._print_vad_wait_status(started_at, speech_deadline, received_frames, latest_probability, last_status_at)
                if self.interactive and now - last_status_at >= 1.0:
                    last_status_at = now

                if is_speech:
                    if not started:
                        self._print_interactive("VOZ DETECTADA")
                        speech_started_at = time.monotonic()
                    started = True
                    last_speech_at = time.monotonic()
                elif started and last_speech_at and time.monotonic() - last_speech_at >= silence_seconds:
                    break

                if received_frames > 0 and not started and time.monotonic() >= speech_deadline:
                    raise SpeechDetectionTimeout(
                        "speech_detection_timeout",
                        details=self._capture_error_details(started_at, received_frames, last_frame_at, latest_probability),
                    )

            result = recorder.stop_capture()
            self._print_interactive("CAPTURA COMPLETA")
            final_duration_ms = getattr(result, "duration_ms", 0)
            configured_duration_ms = capture.duration_ms
            result.metadata.update({
                "frames_received_by_vad": received_frames,
                "capture_sample_rate": getattr(self._audio_engine(), "active_sample_rate", result.sample_rate),
                "vad_input_sample_rate": getattr(self.vad_processor, "vad_input_sample_rate", self.vad_processor.sample_rate),
                "vad_source_sample_rate": getattr(self.vad_processor, "input_sample_rate", result.sample_rate),
                "vad_resampled": getattr(self.vad_processor, "last_resampled", False),
                "configured_duration_ms": configured_duration_ms,
                "speech_duration_ms": max(0, int(round(((last_speech_at or time.monotonic()) - (speech_started_at or last_speech_at or started_at)) * 1000))) if started else 0,
                "pre_speech_ms": max(0, int(round(((speech_started_at or started_at) - started_at) * 1000))) if started else 0,
                "preroll_ms": 0,
                "postroll_ms": capture.vad_silence_ms if started else 0,
                "final_duration_ms": final_duration_ms,
                "duration_policy": "VAD samples include wait/onset frames collected by the recorder, detected speech, and hangover/post-roll; they are not hard-truncated to configured_duration_ms.",
            })
            return result
        except BaseException:
            if recorder.is_capturing:
                recorder.cancel_capture()
            raise
        finally:
            rb.unregister_consumer(consumer)
            try:
                self.vad_processor.reset()
            except Exception:
                pass

    def _register_capture(
        self,
        spec: TrainingStepSpec,
        capture: CaptureSpec,
        result: RecordingResult,
        validation: SampleValidationResult,
        profile: str,
        attempt: int,
    ) -> AudioSample:
        status = validation.status
        accepted = validation.accepted
        engine = self._audio_engine()
        native_sample_rate = getattr(engine, "native_sample_rate", None)
        active_sample_rate = getattr(engine, "active_sample_rate", result.sample_rate)
        processed_sample_rate = capture.metadata.get("processed_sample_rate", active_sample_rate)
        metadata = {
            "flow_id": self.get_state().flow_id,
            "step_id": spec.step_id,
            "attempt": attempt,
            "warnings": validation.warnings,
            "reasons": validation.reasons,
            "rejection_reason": ",".join(validation.reasons) if validation.reasons else "",
            "size_bytes": validation.size_bytes,
            "distance": capture.distance,
            "volume": capture.volume,
            "capture": result.metadata,
            "microphone_uid": self._microphone_uid(),
            "native_sample_rate": native_sample_rate,
            "capture_sample_rate": result.sample_rate,
            "active_sample_rate": active_sample_rate,
            "processed_sample_rate": processed_sample_rate,
            "sample_rate_negotiation": getattr(engine, "sample_rate_negotiation", {}),
            "configured_duration_ms": capture.duration_ms,
            "speech_duration_ms": result.metadata.get("speech_duration_ms"),
            "pre_speech_ms": result.metadata.get("pre_speech_ms"),
            "preroll_ms": result.metadata.get("preroll_ms", 0),
            "postroll_ms": result.metadata.get("postroll_ms"),
            "final_duration_ms": validation.duration_ms or result.duration_ms,
            "rms_linear": validation.rms,
            "rms_dbfs": getattr(validation, "rms_dbfs", None),
            "noise_rms_linear": getattr(validation, "noise_rms_linear", None),
            "noise_floor_dbfs": getattr(validation, "noise_floor_dbfs", validation.noise_floor_db),
            **capture.metadata,
        }
        duplicate = self.dataset.find_duplicate(validation.sha256, profile_id=profile)
        if duplicate is not None:
            metadata["duplicate_of"] = duplicate.id

        sample = AudioSample(
            profile_id=profile,
            training_session_id=self._session.id if self._session else None,
            filepath=str(result.filepath),
            category=capture.category,
            label=capture.label,
            sample_rate=validation.sample_rate or result.sample_rate,
            channels=validation.channels or result.channels,
            duration_ms=validation.duration_ms or result.duration_ms,
            rms=validation.rms,
            peak=validation.peak,
            snr_db=validation.snr_db,
            noise_floor_db=validation.noise_floor_db,
            microphone_uid=self._microphone_uid(),
            sha256=validation.sha256,
            accepted=accepted,
            validation_status=status,
            metadata=metadata,
        )
        return self.dataset.register_sample(sample)

    def _validate_dataset_step(self, progress: TrainingStepProgress, profile: str) -> None:
        stats = self.dataset.stats(profile)
        accepted = stats.get("accepted", 0)
        progress.progress = accepted
        progress.target = max(progress.target, 1)
        progress.last_result = f"accepted={accepted}, rejected={stats.get('rejected', 0)}"
        if accepted <= 0:
            progress.rejection_reason = "dataset_without_accepted_samples"
            raise RuntimeError("El dataset no tiene muestras aceptadas")
        self._emit_step_progress(progress)

    def _measure_noise_floor(self, progress: TrainingStepProgress, duration_ms: int = 500) -> float:
        rb = self._ring_buffer()
        consumer = f"training_noise_{uuid.uuid4().hex[:8]}"
        rb.register_consumer(consumer)
        rms_values: list[float] = []
        deadline = time.monotonic() + duration_ms / 1000.0
        try:
            while time.monotonic() < deadline:
                self._check_cancelled()
                frame = rb.get(consumer, timeout=0.05)
                if frame is None:
                    continue
                rms_values.append(self._pcm_rms(frame.data))
                progress.progress = min(progress.target, progress.progress + 1)
                self._emit_step_progress(progress)
        finally:
            rb.unregister_consumer(consumer)

        if not rms_values:
            progress.last_result = "noise_default_no_frames"
            return -60.0
        rms_values.sort()
        quiet_count = max(1, len(rms_values) // 5)
        noise_rms_linear = sum(rms_values[:quiet_count]) / quiet_count
        progress.last_result = f"noise_rms_linear={noise_rms_linear:.6f}"
        return SampleValidator.rms_to_dbfs(noise_rms_linear)

    def _ensure_audio_engine(self, progress: TrainingStepProgress) -> None:
        engine = self._audio_engine()
        result = run_audio_capture_preflight(
            audio_engine=engine,
            timeout_s=self.preflight_timeout_s,
            start_engine=self.auto_start_engine,
            require_frames=True,
            stop_after=False,
            raise_on_failure=False,
            consumer_name="training_preflight",
        )
        self._engine_started_by_flow = self._engine_started_by_flow or result.started_engine
        self._preflight_audio_engine_id = result.audio_engine_id
        self._preflight_ring_buffer_id = result.ring_buffer_id
        progress.progress = progress.target if result.ok else 0
        progress.last_result = "audio_preflight_ok" if result.ok else result.error
        progress.rejection_reason = "" if result.ok else result.error
        if not result.ok:
            raise AudioCaptureUnavailable(result.error, result)


    def _require_audio_frames(self, timeout_s: float, context: str = "capture") -> None:
        result = run_audio_capture_preflight(
            audio_engine=self._audio_engine(),
            timeout_s=timeout_s,
            start_engine=False,
            require_frames=True,
            stop_after=False,
            raise_on_failure=False,
            consumer_name=f"training_capture_preflight_{uuid.uuid4().hex[:8]}",
        )
        if result.audio_engine_id and self._preflight_audio_engine_id and result.audio_engine_id != self._preflight_audio_engine_id:
            raise AudioCaptureUnavailable("audio_engine_identity_changed", result)
        if result.ring_buffer_id and self._preflight_ring_buffer_id and result.ring_buffer_id != self._preflight_ring_buffer_id:
            raise AudioCaptureUnavailable("ring_buffer_identity_changed", result)
        if not result.ok:
            raise AudioCaptureUnavailable(f"{context}:{result.error}", result)


    def _capture_error_details(
        self,
        started_at: float,
        frames_received: int,
        last_frame_at: Optional[float],
        latest_probability: float,
    ) -> dict:
        now = time.monotonic()
        engine = self._audio_engine()
        return {
            "elapsed": round(now - started_at, 3),
            "frames_received": frames_received,
            "last_frame_age": round(now - last_frame_at, 3) if last_frame_at is not None else None,
            "stream_open": bool(getattr(engine, "stream_open", False)),
            "audio_state": getattr(getattr(engine, "state", ""), "value", getattr(engine, "state", "")),
            "active_sample_rate": getattr(engine, "active_sample_rate", None),
            "capture_rate": getattr(engine, "active_sample_rate", None),
            "vad_input_rate": getattr(self.vad_processor, "vad_input_sample_rate", self.vad_processor.sample_rate),
            "vad_source_rate": getattr(self.vad_processor, "input_sample_rate", None),
            "vad_probability": latest_probability,
            "audio_engine_id": id(engine),
            "ring_buffer_id": id(getattr(engine, "ring_buffer", None)),
        }

    def _print_capture_prompt(self, spec: TrainingStepSpec, capture: CaptureSpec, progress: TrainingStepProgress, attempt: int) -> None:
        if not self.interactive:
            return
        sample_index = progress.accepted_count + 1
        print(f"[{spec.title}] muestra {sample_index}/{capture.target}", flush=True)
        print(spec.instruction, flush=True)
        print("Presiona ENTER cuando estés preparado.", flush=True)
        try:
            input()
        except EOFError:
            pass
        print("LISTO - habla ahora", flush=True)

    def _print_vad_wait_status(self, started_at: float, deadline: float, frames: int, probability: float, last_status_at: float) -> None:
        if not self.interactive:
            return
        now = time.monotonic()
        if now - last_status_at < 1.0:
            return
        elapsed = max(0.0, now - started_at)
        total = max(0.001, deadline - started_at)
        print(f"Esperando voz {elapsed:.1f}/{total:.1f}s | frames={frames} | VAD={probability:.2f}", flush=True)

    def _print_capture_validation(self, validation: SampleValidationResult) -> None:
        if not self.interactive:
            return
        status = "ACCEPTED" if validation.accepted else validation.status
        reason = ",".join(validation.reasons) or "-"
        print(status, flush=True)
        print(f"duration={validation.duration_ms}ms RMS={validation.rms} peak={validation.peak} SNR={validation.snr_db} reason={reason}", flush=True)

    def _print_interactive(self, message: str) -> None:
        if self.interactive:
            print(message, flush=True)

    def _check_microphone(self, progress: TrainingStepProgress) -> None:
        rb = self._ring_buffer()
        if rb is None:
            raise RuntimeError("RingBuffer no disponible")
        progress.progress = progress.target
        progress.last_result = self._microphone_uid() or "microphone_unknown_but_ring_buffer_available"


    def _stop_audio_engine_safely(self) -> None:
        if not self.auto_start_engine:
            return
        try:
            engine = self._audio_engine()
            stop = getattr(engine, "stop", None)
            if callable(stop):
                stop()
        except Exception:
            logger.debug("No se pudo detener AudioEngine tras fallo de captura", exc_info=True)


    def _stop_audio_engine_if_started_by_flow(self) -> None:
        if not self._engine_started_by_flow:
            return
        self._stop_audio_engine_safely()
        self._engine_started_by_flow = False

    def _audio_engine(self):
        if self.audio_engine is not None:
            return self.audio_engine
        from nucleo.audio.engine import audio_engine
        self.audio_engine = audio_engine
        return self.audio_engine

    def _ring_buffer(self) -> RingBuffer:
        engine = self._audio_engine()
        rb = getattr(engine, "ring_buffer", None)
        if rb is None:
            raise RuntimeError("AudioEngine no expone RingBuffer")
        return rb

    def _resolve_recorder(self) -> TrainingRecorder:
        expected_rb = self._ring_buffer()
        if self.recorder is None:
            self.recorder = TrainingRecorder(ring_buffer=expected_rb)
        recorder_rb = getattr(self.recorder, "ring_buffer", None)
        if recorder_rb is not None and recorder_rb is not expected_rb:
            raise AudioCaptureUnavailable("recorder_ring_buffer_identity_mismatch", details={
                "training_ring_buffer_id": id(expected_rb),
                "recorder_ring_buffer_id": id(recorder_rb),
            })
        return self.recorder

    def _microphone_uid(self) -> str:
        engine = self._audio_engine()
        for attr in ("device_uid", "device_name", "_device_name", "_device_index"):
            value = getattr(engine, attr, None)
            if value:
                return str(value)
        return ""

    def _sample_path(self, profile: str, step_id: str, category: str, attempt: int) -> Path:
        directory = self.dataset.category_dir(profile, category)
        stamp = int(time.time() * 1000)
        name = f"{self.get_state().flow_id}_{step_id}_a{attempt}_{stamp}.wav"
        return directory / name

    def _ensure_session(self) -> TrainingSession:
        if self._session is None or self._session.id is None:
            raise RuntimeError("No hay TrainingSession activa")
        return self._session

    def _check_cancelled(self) -> None:
        if self._cancel_event.is_set():
            raise _FlowCancelled()

    def _iter_steps(self):
        with self._lock:
            state = self._state
            if state is None:
                raise RuntimeError("Flow state no inicializado")
            pairs = list(zip(self.protocol, state.steps))
        return pairs

    def _new_state(self, profile: str) -> TrainingFlowState:
        steps = [
            TrainingStepProgress(
                step_id=spec.step_id,
                title=spec.title,
                instruction=spec.instruction,
                target=spec.capture.target if spec.capture else spec.target,
            )
            for spec in self.protocol
        ]
        return TrainingFlowState(
            flow_id=uuid.uuid4().hex[:12],
            profile_id=profile,
            status=TrainingFlowStatus.IDLE.value,
            target=sum(max(1, step.target) for step in steps),
            steps=steps,
        )

    def _start_step(self, progress: TrainingStepProgress) -> None:
        progress.status = TrainingStepStatus.RUNNING.value
        progress.last_result = ""
        progress.rejection_reason = ""
        with self._lock:
            self._state.current_step_id = progress.step_id
        bus.emitir("training.step.started", self._event_payload(step=progress))
        self._emit_step_progress(progress)

    def _complete_step(self, progress: TrainingStepProgress) -> None:
        progress.status = TrainingStepStatus.COMPLETED.value
        if progress.progress < progress.target:
            progress.progress = progress.target
        self._recalculate_flow_progress()
        bus.emitir("training.step.completed", self._event_payload(step=progress))
        self._emit_step_progress(progress)

    def _emit_step_progress(self, progress: TrainingStepProgress) -> None:
        self._recalculate_flow_progress()
        bus.emitir("training.progress", self._event_payload(step=progress))

    def _sync_counts_from_step(self, accepted: bool) -> None:
        with self._lock:
            if accepted:
                self._state.accepted_count += 1
            else:
                self._state.rejected_count += 1

    def _recalculate_flow_progress(self) -> None:
        with self._lock:
            if self._state is None:
                return
            self._state.progress = sum(min(step.progress, step.target) for step in self._state.steps)

    def _set_flow_status(self, status: str) -> None:
        with self._lock:
            self._state.status = status

    def _update_session_state(self) -> None:
        with self._lock:
            if self._state and self._session:
                self._state.session_id = self._session.id
                self._state.session_uuid = self._session.session_id

    def _update_noise_state(self, noise_floor_db: float) -> None:
        with self._lock:
            self._state.noise_floor_db = noise_floor_db

    def _fail_flow(self, error: str) -> None:
        with self._lock:
            if self._state:
                self._state.status = TrainingFlowStatus.FAILED.value
                self._state.last_error = error
        if self._session and self._session.id is not None and self._session.status not in {
            TrainingSessionStatus.READY.value,
            TrainingSessionStatus.FAILED.value,
            TrainingSessionStatus.CANCELLED.value,
        }:
            try:
                self._session = self.session_manager.fail(self._session.id, reason=error)
            except Exception:
                logger.debug("No se pudo marcar TrainingSession como FAILED", exc_info=True)
        self._record_flow_memory("failed", error=error)
        bus.emitir("training.flow.failed", self._event_payload(reason=error))

    def _record_flow_memory(self, event: str, error: str = "") -> None:
        try:
            state = self.get_state()
            if state.session_id:
                categories = self.dataset.stats_for_session(state.session_id).get("by_category", {})
            else:
                categories = {}
            self.memory_engine.recordar(
                content=(
                    f"Voice training flow {state.flow_id} {event} for profile {state.profile_id}. "
                    f"Accepted={state.accepted_count}, rejected={state.rejected_count}, "
                    f"noise_floor_db={state.noise_floor_db}."
                ),
                type=MemoryType.SYSTEM,
                subject=f"training_flow:{state.flow_id}",
                importance=0.45,
                confidence=1.0,
                source=MemorySource.TRAINING,
                metadata={
                    "flow_id": state.flow_id,
                    "profile_id": state.profile_id,
                    "event": event,
                    "error": error,
                    "session_id": state.session_uuid,
                    "accepted_count": state.accepted_count,
                    "rejected_count": state.rejected_count,
                    "noise_floor_db": state.noise_floor_db,
                    "categories": categories,
                },
            )
        except Exception:
            logger.debug("No se pudo registrar memoria del flujo de entrenamiento", exc_info=True)

    def _event_payload(self, step: Optional[TrainingStepProgress] = None, **extra) -> dict:
        state = self.get_state()
        payload = {
            "flow_id": state.flow_id,
            "profile_id": state.profile_id,
            "status": state.status,
            "session_id": state.session_id,
            "session_uuid": state.session_uuid,
            "current_step_id": state.current_step_id,
            "progress": state.progress,
            "target": state.target,
            "accepted_count": state.accepted_count,
            "rejected_count": state.rejected_count,
            "noise_floor_db": state.noise_floor_db,
        }
        if step is not None:
            payload["step"] = {
                "step_id": step.step_id,
                "title": step.title,
                "instruction": step.instruction,
                "status": step.status,
                "progress": step.progress,
                "target": step.target,
                "last_result": step.last_result,
                "rejection_reason": step.rejection_reason,
                "accepted_count": step.accepted_count,
                "rejected_count": step.rejected_count,
            }
        payload.update(extra)
        return payload

    def _copy_state(self, state: TrainingFlowState) -> TrainingFlowState:
        return TrainingFlowState(
            flow_id=state.flow_id,
            profile_id=state.profile_id,
            status=state.status,
            session_id=state.session_id,
            session_uuid=state.session_uuid,
            current_step_id=state.current_step_id,
            progress=state.progress,
            target=state.target,
            accepted_count=state.accepted_count,
            rejected_count=state.rejected_count,
            noise_floor_db=state.noise_floor_db,
            last_error=state.last_error,
            steps=self._copy_steps(state.steps),
        )

    def _copy_steps(self, steps: list[TrainingStepProgress]) -> list[TrainingStepProgress]:
        return [
            TrainingStepProgress(
                step_id=s.step_id,
                title=s.title,
                instruction=s.instruction,
                status=s.status,
                progress=s.progress,
                target=s.target,
                last_result=s.last_result,
                rejection_reason=s.rejection_reason,
                accepted_count=s.accepted_count,
                rejected_count=s.rejected_count,
            )
            for s in steps
        ]

    @staticmethod
    def _pcm_rms(data: bytes) -> float:
        if not data:
            return 0.0
        import array

        samples = array.array("h")
        samples.frombytes(data)
        if not samples:
            return 0.0
        return math.sqrt(sum((s / 32768.0) ** 2 for s in samples) / len(samples))


class _FlowCancelled(RuntimeError):
    pass


def default_voice_training_protocol() -> list[TrainingStepSpec]:
    """Protocolo mínimo y completo para capturar dataset local sin entrenar modelos."""
    return [
        TrainingStepSpec(
            "check_audio_engine",
            "Comprobar AudioEngine",
            "Verificando que JARVIS use el AudioEngine compartido.",
            TrainingStepKind.CHECK_AUDIO_ENGINE.value,
        ),
        TrainingStepSpec(
            "check_microphone",
            "Comprobar micrófono",
            "Confirmando RingBuffer y micrófono seleccionado.",
            TrainingStepKind.CHECK_MICROPHONE.value,
        ),
        TrainingStepSpec(
            "voice_profile",
            "Perfil de voz",
            "Preparando el perfil local de voz.",
            TrainingStepKind.PROFILE.value,
        ),
        TrainingStepSpec(
            "training_session",
            "Sesión",
            "Creando una sesión persistente de captura.",
            TrainingStepKind.SESSION.value,
        ),
        TrainingStepSpec(
            "noise_floor",
            "Ruido ambiental",
            "Guardando una medición breve del ambiente.",
            TrainingStepKind.NOISE.value,
            target=4,
        ),
        TrainingStepSpec(
            "normal_voice",
            "Voz normal",
            "Habla con tu voz normal para registrar una muestra de validación.",
            TrainingStepKind.CAPTURE.value,
            capture=CaptureSpec("validation", label="normal_voice", target=1, use_vad=True),
        ),
        TrainingStepSpec(
            "positive_jarvis",
            "Jarvis positivo",
            "Di Jarvis de forma natural.",
            TrainingStepKind.CAPTURE.value,
            capture=CaptureSpec("positive", label="jarvis", target=1, use_vad=True),
        ),
        TrainingStepSpec(
            "distance_volume",
            "Distancias y volumen",
            "Di Jarvis variando distancia o volumen.",
            TrainingStepKind.CAPTURE.value,
            capture=CaptureSpec(
                "positive",
                label="jarvis",
                target=2,
                max_attempts=4,
                use_vad=True,
                distance="varied",
                volume="varied",
                metadata={"variant": "distance_volume"},
            ),
        ),
        TrainingStepSpec(
            "negative_samples",
            "Negativos",
            "Habla sin decir Jarvis para capturar negativos.",
            TrainingStepKind.CAPTURE.value,
            capture=CaptureSpec("negative", label="not_jarvis", target=1, use_vad=True),
        ),
        TrainingStepSpec(
            "environment_samples",
            "Ambiente",
            "Capturando ambiente sin voz.",
            TrainingStepKind.CAPTURE.value,
            capture=CaptureSpec("environment", label="ambient", target=1, duration_ms=700, use_vad=False),
        ),
        TrainingStepSpec(
            "system_voice_samples",
            "Voz del sistema",
            "Registrando una muestra reservada para voz del sistema.",
            TrainingStepKind.CAPTURE.value,
            capture=CaptureSpec("system_voice", label="system_voice", target=1, duration_ms=700, use_vad=False),
        ),
        TrainingStepSpec(
            "validate_dataset",
            "Validar dataset",
            "Revisando metadatos y conteos de muestras aceptadas.",
            TrainingStepKind.VALIDATE_DATASET.value,
        ),
        TrainingStepSpec(
            "mark_ready",
            "Marcar READY",
            "La sesión queda lista para una fase futura de entrenamiento de modelo.",
            TrainingStepKind.READY.value,
        ),
    ]


voice_training_manager = VoiceTrainingManager()
