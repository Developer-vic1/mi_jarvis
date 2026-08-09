"""Tests del Bloque 4.5: VoiceTrainingManager."""

from __future__ import annotations

import array
import builtins
import json
import math
import threading
import time
import wave
from pathlib import Path

import pytest


@pytest.fixture(autouse=True)
def training_env(tmp_path, monkeypatch):
    monkeypatch.setenv("JARVIS_DATA_DIR", str(tmp_path))
    from eventos.bus import bus
    from nucleo.memoria.database import db

    bus.limpiar()
    db.configure(tmp_path / "jarvis.db")
    db._initialized = False
    db.cerrar()
    yield tmp_path
    bus.limpiar()
    db.cerrar()
    db._initialized = False


class FakeEngine:
    def __init__(self, running=True, produce_frames=True, max_frames=None, frame_amplitude=1200, sample_rate=16000):
        from nucleo.audio.ring_buffer import RingBuffer

        self.ring_buffer = RingBuffer(capacity=128)
        self.is_running = running
        self.stream_open = running
        self.device_name = "fake-mic"
        self.device_uid = "fake-mic-uid"
        self.active_sample_rate = sample_rate
        self.native_sample_rate = 44100
        self.preferred_sample_rate = 16000
        self.sample_rate_negotiation = {"preferred_sample_rate": 16000, "native_sample_rate": 44100, "active_sample_rate": sample_rate}
        self.state = "IDLE" if running else "STOPPED"
        self.last_capture_error = ""
        self.started = False
        self._produce_frames = produce_frames
        self._max_frames = max_frames
        self._frame_amplitude = frame_amplitude
        self._stop = threading.Event()
        self._thread = None
        if running and produce_frames:
            self._start_producer()

    def start(self):
        self.started = True
        self.is_running = True
        self.stream_open = True
        self.state = "IDLE"
        if self._produce_frames:
            self._start_producer()
        return True

    def stop(self):
        self.is_running = False
        self.stream_open = False
        self.state = "STOPPED"
        self._stop.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=0.5)

    def _start_producer(self):
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()

        def produce():
            data = array.array("h", [self._frame_amplitude] * 1024).tobytes()
            produced = 0
            while not self._stop.is_set():
                if self._max_frames is not None and produced >= self._max_frames:
                    return
                self.ring_buffer.push(data, time.monotonic(), self.active_sample_rate, 1)
                produced += 1
                time.sleep(0.01)

        self._thread = threading.Thread(target=produce, daemon=True)
        self._thread.start()


class FakeRecorder:
    def __init__(self):
        self.counter = 0
        self._capturing = False
        self._path = None
        self._category = "positive"
        self._label = "jarvis"

    @property
    def is_capturing(self):
        return self._capturing

    def start_capture(self, output_path, category="positive", label="jarvis", include_preroll=True):
        self._capturing = True
        self._path = Path(output_path)
        self._category = category
        self._label = label

    def consume_available(self, max_frames=64):
        return 0

    def stop_capture(self):
        from nucleo.audio.training.recorder import RecordingResult

        self._capturing = False
        path = self._write_wav(self._path)
        return RecordingResult(
            filepath=path,
            sample_rate=16000,
            channels=1,
            duration_ms=500,
            frames_written=8,
            bytes_written=16000,
            started_at=time.monotonic(),
            stopped_at=time.monotonic(),
            metadata={"category": self._category, "label": self._label},
        )

    def cancel_capture(self):
        self._capturing = False

    def capture_for(self, output_path, duration_ms, category="positive", label="jarvis", timeout=0.05):
        self.start_capture(output_path, category=category, label=label)
        return self.stop_capture()

    def _write_wav(self, path):
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        self.counter += 1
        total = 8000
        amp = 3500 + self.counter * 20
        data = array.array("h")
        for i in range(total):
            data.append(int(amp * math.sin(2 * math.pi * (300 + self.counter) * i / 16000)))
        with wave.open(str(path), "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(16000)
            wf.writeframes(data.tobytes())
        return path



def pcm_with_marker(marker: int, duration_ms=400, sample_rate=16000, amplitude=2000):
    total = int(sample_rate * duration_ms / 1000)
    data = array.array("h", [marker])
    for i in range(1, total):
        data.append(int(amplitude * math.sin(2 * math.pi * 440 * i / sample_rate)))
    return data.tobytes()


def write_wav(path: Path, pcm: bytes, sample_rate=16000):
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(pcm)
    return path


class SequencedValidator:
    def __init__(self, statuses):
        self.statuses = list(statuses)
        self.calls = 0

    def validate(self, filepath, expected_sample_rate=None, expected_channels=None, noise_floor_db=None):
        from nucleo.audio.training.dataset import ValidationStatus
        from nucleo.audio.training.validator import SampleValidationResult, SampleValidator

        self.calls += 1
        accepted = self.statuses.pop(0) if self.statuses else True
        sha = SampleValidator.sha256(filepath)
        if accepted:
            return SampleValidationResult(
                status=ValidationStatus.ACCEPTED.value,
                accepted=True,
                sample_rate=expected_sample_rate or 16000,
                channels=expected_channels or 1,
                duration_ms=500,
                rms=0.1,
                peak=0.4,
                snr_db=25.0,
                noise_floor_db=noise_floor_db,
                sha256=sha,
                size_bytes=Path(filepath).stat().st_size,
            )
        return SampleValidationResult(
            status=ValidationStatus.REJECTED.value,
            accepted=False,
            reasons=["synthetic_reject"],
            sample_rate=expected_sample_rate or 16000,
            channels=expected_channels or 1,
            duration_ms=500,
            rms=0.0,
            peak=0.0,
            snr_db=0.0,
            noise_floor_db=noise_floor_db,
            sha256=sha,
            size_bytes=Path(filepath).stat().st_size,
        )


def fast_full_protocol(use_vad=False):
    from nucleo.audio.training.orchestrator import CaptureSpec, TrainingStepKind, TrainingStepSpec

    return [
        TrainingStepSpec("check_audio_engine", "AudioEngine", "check", TrainingStepKind.CHECK_AUDIO_ENGINE.value),
        TrainingStepSpec("check_microphone", "Mic", "check", TrainingStepKind.CHECK_MICROPHONE.value),
        TrainingStepSpec("voice_profile", "Profile", "profile", TrainingStepKind.PROFILE.value),
        TrainingStepSpec("training_session", "Session", "session", TrainingStepKind.SESSION.value),
        TrainingStepSpec("noise_floor", "Noise", "noise", TrainingStepKind.NOISE.value, target=1),
        TrainingStepSpec("normal_voice", "Normal", "normal", TrainingStepKind.CAPTURE.value, capture=CaptureSpec("validation", "normal_voice", target=1, use_vad=use_vad, duration_ms=100)),
        TrainingStepSpec("positive_jarvis", "Positive", "jarvis", TrainingStepKind.CAPTURE.value, capture=CaptureSpec("positive", "jarvis", target=1, use_vad=use_vad, duration_ms=100)),
        TrainingStepSpec("distance_volume", "Distance", "varied", TrainingStepKind.CAPTURE.value, capture=CaptureSpec("positive", "jarvis", target=1, use_vad=use_vad, duration_ms=100, distance="varied", volume="varied")),
        TrainingStepSpec("negative_samples", "Negative", "negative", TrainingStepKind.CAPTURE.value, capture=CaptureSpec("negative", "not_jarvis", target=1, use_vad=use_vad, duration_ms=100)),
        TrainingStepSpec("environment_samples", "Environment", "environment", TrainingStepKind.CAPTURE.value, capture=CaptureSpec("environment", "ambient", target=1, use_vad=False, duration_ms=100)),
        TrainingStepSpec("system_voice_samples", "System", "system", TrainingStepKind.CAPTURE.value, capture=CaptureSpec("system_voice", "system_voice", target=1, use_vad=False, duration_ms=100)),
        TrainingStepSpec("validate_dataset", "Validate", "validate", TrainingStepKind.VALIDATE_DATASET.value),
        TrainingStepSpec("mark_ready", "Ready", "ready", TrainingStepKind.READY.value),
    ]


def make_manager(protocol=None, validator=None, engine=None, recorder=None):
    from nucleo.audio.training import DatasetManager, TrainingSessionManager, VoiceTrainingManager
    from nucleo.memoria.memory_engine import MemoryEngine

    dataset = DatasetManager()
    memory = MemoryEngine()
    sessions = TrainingSessionManager(dataset_manager=dataset, memory_engine=memory, record_memory=False)
    return VoiceTrainingManager(
        audio_engine=engine or FakeEngine(running=True),
        dataset_manager=dataset,
        session_manager=sessions,
        recorder=recorder or FakeRecorder(),
        validator=validator,
        memory_engine=memory,
        protocol=protocol or fast_full_protocol(),
        auto_start_engine=True,
        preflight_timeout_s=0.5,
    )


def test_default_protocol_contains_requested_steps():
    from nucleo.audio.training import default_voice_training_protocol

    step_ids = [step.step_id for step in default_voice_training_protocol()]

    assert step_ids == [
        "check_audio_engine",
        "check_microphone",
        "voice_profile",
        "training_session",
        "noise_floor",
        "normal_voice",
        "positive_jarvis",
        "distance_volume",
        "negative_samples",
        "environment_samples",
        "system_voice_samples",
        "validate_dataset",
        "mark_ready",
    ]


def test_start_training_completes_full_capture_from_code(training_env):
    from nucleo.audio.training import TrainingFlowStatus, TrainingSessionStatus

    manager = make_manager()
    result = manager.start_training(profile="owner")

    assert result.status == TrainingFlowStatus.COMPLETED.value
    assert result.session is not None
    assert result.session.status == TrainingSessionStatus.READY.value
    assert result.stats["accepted"] >= 6
    categories = result.stats["by_category"]
    for category in ["positive", "negative", "environment", "system_voice", "validation"]:
        assert category in categories


def test_steps_expose_progress_fields(training_env):
    from nucleo.audio.training import TrainingStepStatus

    manager = make_manager()
    result = manager.start_training(profile="owner")

    assert all(step.step_id for step in result.steps)
    assert all(step.title for step in result.steps)
    assert all(step.instruction for step in result.steps)
    assert all(step.status == TrainingStepStatus.COMPLETED.value for step in result.steps)
    assert result.steps[0].progress == result.steps[0].target


def test_flow_events_are_emitted(training_env):
    from eventos.bus import bus

    received = []
    for event_name in [
        "training.flow.started",
        "training.step.started",
        "training.progress",
        "training.step.completed",
        "training.flow.completed",
    ]:
        bus.suscribir(event_name, lambda e, d: received.append(e))

    manager = make_manager()
    manager.start_training(profile="owner")

    assert "training.flow.started" in received
    assert "training.step.started" in received
    assert "training.progress" in received
    assert "training.step.completed" in received
    assert "training.flow.completed" in received


def test_rejected_sample_is_retried_automatically(training_env):
    validator = SequencedValidator([False, True, True, True, True, True, True])
    protocol = [
        step for step in fast_full_protocol()
        if step.step_id not in {"normal_voice", "distance_volume", "negative_samples", "environment_samples", "system_voice_samples"}
    ]
    protocol[5].capture.max_attempts = 2
    manager = make_manager(protocol=protocol, validator=validator)
    result = manager.start_training(profile="owner")

    positive_step = next(step for step in result.steps if step.step_id == "positive_jarvis")
    assert result.status == "COMPLETED"
    assert positive_step.accepted_count == 1
    assert positive_step.rejected_count == 1
    assert result.stats["rejected"] == 1


def test_auto_starts_audio_engine_when_needed(training_env):
    engine = FakeEngine(running=False)
    manager = make_manager(engine=engine)
    result = manager.start_training(profile="owner")

    assert engine.started is True
    assert result.status == "COMPLETED"


def test_failure_marks_flow_failed(training_env):
    validator = SequencedValidator([False, False, False])
    protocol = [
        step for step in fast_full_protocol()
        if step.step_id not in {"normal_voice", "distance_volume", "negative_samples", "environment_samples", "system_voice_samples"}
    ]
    protocol[5].capture.max_attempts = 2
    manager = make_manager(protocol=protocol, validator=validator)
    result = manager.start_training(profile="owner")

    assert result.status == "FAILED"
    assert "No se alcanzó el objetivo" in result.error


def test_async_cancel_exposes_cancelled_state(training_env):
    protocol = fast_full_protocol()
    protocol[5].capture.duration_ms = 2000
    recorder = FakeRecorder()
    manager = make_manager(protocol=protocol, recorder=recorder)

    state = manager.start_training(profile="owner", run_async=True)
    assert state.status in {"IDLE", "RUNNING"}
    manager.cancel_training("test_cancel")
    result = manager.wait(timeout=2.0) or manager.result()

    assert result.status in {"CANCELLED", "FAILED", "COMPLETED"}
    assert manager.get_state().status in {"CANCELLED", "FAILED", "COMPLETED"}


def test_manager_does_not_import_audio_devices(training_env, monkeypatch):
    real_import = builtins.__import__

    def guarded_import(name, *args, **kwargs):
        if name in {"pyaudio", "speech_recognition"}:
            raise AssertionError(f"VoiceTrainingManager must not import {name}")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", guarded_import)
    manager = make_manager()
    result = manager.start_training(profile="owner")

    assert result.status == "COMPLETED"



def test_capture_metadata_records_native_and_processed_sample_rates(training_env):
    from nucleo.audio.training.orchestrator import CaptureSpec, TrainingStepKind, TrainingStepSpec

    protocol = [
        TrainingStepSpec("check_audio_engine", "AudioEngine", "check", TrainingStepKind.CHECK_AUDIO_ENGINE.value),
        TrainingStepSpec("check_microphone", "Mic", "check", TrainingStepKind.CHECK_MICROPHONE.value),
        TrainingStepSpec("voice_profile", "Profile", "profile", TrainingStepKind.PROFILE.value),
        TrainingStepSpec("training_session", "Session", "session", TrainingStepKind.SESSION.value),
        TrainingStepSpec(
            "positive_one",
            "Positive",
            "jarvis",
            TrainingStepKind.CAPTURE.value,
            capture=CaptureSpec(
                "positive",
                "jarvis",
                target=1,
                use_vad=False,
                duration_ms=100,
                metadata={"processed_sample_rate": 16000},
            ),
        ),
        TrainingStepSpec("validate_dataset", "Validate", "validate", TrainingStepKind.VALIDATE_DATASET.value),
        TrainingStepSpec("mark_ready", "Ready", "ready", TrainingStepKind.READY.value),
    ]
    manager = make_manager(protocol=protocol)

    result = manager.start_training(profile="owner")

    sample = result.samples[0]
    assert sample.metadata["microphone_uid"] == "fake-mic-uid"
    assert sample.metadata["native_sample_rate"] == 44100
    assert sample.metadata["active_sample_rate"] == 16000
    assert sample.metadata["processed_sample_rate"] == 16000
    assert "rejection_reason" in sample.metadata


def test_owner_voice_calibration_protocol_uses_requested_counts(training_env):
    from nucleo.audio.training.calibration import OwnerCalibrationConfig, owner_voice_calibration_protocol

    config = OwnerCalibrationConfig(
        positive_normal=2,
        positive_distance=3,
        positive_soft=4,
        positive_orientation=5,
        positive_noise=6,
        negative_speech=7,
        confusing_words=8,
        environment=9,
        system_voice=10,
    )
    protocol = owner_voice_calibration_protocol(config)
    targets = {step.step_id: step.capture.target for step in protocol if step.capture}

    assert targets["positive_normal"] == 2
    assert targets["positive_distance"] == 3
    assert targets["positive_soft"] == 4
    assert targets["positive_orientation"] == 5
    assert targets["positive_noise"] == 6
    assert targets["negative_speech"] == 7
    assert targets["confusing_words"] == 8
    assert targets["environment"] == 9
    assert targets["system_voice"] == 10
    assert protocol[-1].step_id == "mark_ready"



def test_owner_calibration_evaluates_groups_and_saves_uninstalled_candidate(training_env, monkeypatch):
    from nucleo.audio.training.calibration import OwnerVoiceCalibrationManager
    from nucleo.audio.training.dataset import AudioSample, DatasetManager
    from nucleo.audio.training.validator import SampleValidator
    from nucleo.audio.wake_word.detector import WakeWordDetector as RealWakeWordDetector
    import nucleo.audio.training.calibration as calibration_module

    class MarkerBackend:
        backend_name = "fake"
        is_available = True

        def predict(self, pcm: bytes, sample_rate: int = 16000):
            data = array.array("h")
            data.frombytes(pcm[:2] if len(pcm) >= 2 else b"\x00\x00")
            score = 0.95 if data and data[0] > 1000 else 0.05
            return "hey jarvis", score, {}

    def fake_detector(registry=None, model=None, threshold=None):
        return RealWakeWordDetector(registry=registry, model=model, backend=MarkerBackend(), threshold=threshold)

    monkeypatch.setattr(calibration_module, "WakeWordDetector", fake_detector)
    dataset = DatasetManager()
    dataset.create_profile("owner")
    from nucleo.audio.training.session import TrainingSessionManager, TrainingSessionStatus
    session_manager = TrainingSessionManager(dataset_manager=dataset, record_memory=False)
    session = session_manager.create_session(profile_id="owner", microphone_uid="mic-test")
    session = session_manager.start_calibration(session.id)
    session = session_manager.start_recording(session.id)
    session = session_manager.start_validation(session.id)
    session = session_manager.mark_ready(session.id)

    def add_sample(category, marker, label="jarvis"):
        pcm = pcm_with_marker(marker)
        path = write_wav(dataset.category_dir("owner", category) / f"{category}_{marker}.wav", pcm)
        sample = AudioSample(
            profile_id="owner",
            filepath=str(path),
            category=category,
            label=label,
            sample_rate=16000,
            channels=1,
            duration_ms=400,
            rms=0.1,
            peak=0.3,
            snr_db=20.0,
            training_session_id=session.id,
            sha256=SampleValidator.sha256(path),
            accepted=True,
            metadata={"size_bytes": path.stat().st_size},
        )
        return dataset.register_sample(sample)

    add_sample("positive", 2000)
    add_sample("negative", 0, label="not_jarvis")
    add_sample("system_voice", 2000, label="piper_jarvis")

    manager = OwnerVoiceCalibrationManager(dataset_manager=dataset)
    report = manager.evaluate_base_model(
        profile="owner",
        threshold_start=0.5,
        threshold_stop=0.7,
        threshold_step=0.2,
        save_candidate=True,
        scope="session",
        session=session.id,
        min_positive=1,
        min_negative=1,
    )

    assert report.owner_positive_dataset["sample_count"] == 1
    assert report.negative_dataset["sample_count"] == 1
    assert report.system_voice_dataset["sample_count"] == 1
    assert report.system_voice_wake_activations == 1
    assert report.recommendation is not None
    assert report.recommendation_valid is False
    assert "no_threshold_separation" in report.recommendation_blockers
    assert report.candidate_path is None


def test_confirm_threshold_candidate_requires_explicit_file(training_env, monkeypatch):
    from nucleo.audio.training.calibration import ThresholdRecommendation, OwnerVoiceCalibrationManager
    from nucleo.audio.wake_word import ModelRegistry

    manager = OwnerVoiceCalibrationManager()
    registry = ModelRegistry()
    model = registry.ensure_base_model("owner")
    candidate = manager.save_threshold_candidate(
        "owner",
        model.model_id,
        ThresholdRecommendation(threshold=0.55, reason="unit_test", sample_count=3),
        aggregate=type("Aggregate", (), {"sample_count": 3, "as_metrics": lambda self: {"precision": 1.0}, "by_category": {}})(),
        sweep=[],
    )

    payload = manager.confirm_threshold_candidate(candidate)
    updated = registry.get_model(int(model.model_id))

    assert payload["installed"] is True
    assert updated.threshold == 0.55



def test_audio_preflight_fails_when_stream_open_but_zero_frames(training_env):
    from nucleo.audio.preflight import run_audio_capture_preflight

    engine = FakeEngine(running=True, produce_frames=False)
    result = run_audio_capture_preflight(engine, timeout_s=0.15, start_engine=False, require_frames=True)

    assert result.ok is False
    assert result.error == "ring_buffer_no_frames"
    assert result.stream_open is True
    assert result.ring_buffer_receives_frames is False


def test_audio_preflight_ok_when_ring_buffer_receives_frames(training_env):
    from nucleo.audio.preflight import run_audio_capture_preflight

    engine = FakeEngine(running=True, produce_frames=True)
    try:
        result = run_audio_capture_preflight(engine, timeout_s=0.5, start_engine=False, require_frames=True)
    finally:
        engine.stop()

    assert result.ok is True
    assert result.frames_received >= 1
    assert result.ring_buffer_receives_frames is True
    assert result.active_sample_rate == 16000


def test_training_does_not_advance_when_preflight_fails(training_env):
    from nucleo.audio.training import TrainingFlowStatus

    engine = FakeEngine(running=True, produce_frames=False)
    manager = make_manager(engine=engine)
    result = manager.start_training(profile="owner")

    assert result.status == TrainingFlowStatus.FAILED.value
    assert result.session is None
    assert result.steps[0].status == "FAILED"
    assert "ring_buffer_no_frames" in result.error



def test_capture_timeout_global_does_not_block_infinitely(training_env, tmp_path):
    from nucleo.audio.preflight import AudioCaptureUnavailable
    from nucleo.audio.training.orchestrator import CaptureSpec

    engine = FakeEngine(running=True, produce_frames=False)
    manager = make_manager(engine=engine)
    recorder = FakeRecorder()
    capture = CaptureSpec("positive", "jarvis", target=1, use_vad=True, duration_ms=100, vad_timeout_ms=200, frame_timeout_ms=120)
    start = time.monotonic()

    with pytest.raises(AudioCaptureUnavailable):
        manager._capture_with_vad(recorder, tmp_path / "timeout.wav", capture)

    assert time.monotonic() - start < 1.0
    assert recorder.is_capturing is False



def test_preflight_keeps_same_audio_engine_and_recorder_ring_buffer(training_env):
    from nucleo.audio.training.orchestrator import TrainingStepProgress
    from nucleo.audio.training.recorder import TrainingRecorder

    engine = FakeEngine(running=True, produce_frames=True)
    manager = make_manager(engine=engine, recorder=TrainingRecorder(ring_buffer=engine.ring_buffer))
    progress = TrainingStepProgress("check_audio_engine", "AudioEngine", "check")
    manager._state = manager._new_state("owner")

    try:
        manager._ensure_audio_engine(progress)
        recorder = manager._resolve_recorder()
        assert engine.is_running is True
        assert manager._preflight_audio_engine_id == id(engine)
        assert manager._preflight_ring_buffer_id == id(engine.ring_buffer)
        assert recorder.ring_buffer is engine.ring_buffer
    finally:
        engine.stop()


def test_frames_arrive_but_vad_no_speech_raises_speech_timeout(training_env, tmp_path):
    from nucleo.audio.preflight import SpeechDetectionTimeout
    from nucleo.audio.training.orchestrator import CaptureSpec

    engine = FakeEngine(running=True, produce_frames=True, frame_amplitude=0)
    manager = make_manager(engine=engine)
    recorder = FakeRecorder()
    capture = CaptureSpec("positive", "jarvis", target=1, use_vad=True, duration_ms=100, vad_timeout_ms=180, frame_timeout_ms=300)
    start = time.monotonic()
    try:
        with pytest.raises(SpeechDetectionTimeout) as exc:
            manager._capture_with_vad(recorder, tmp_path / "nospeech.wav", capture)
    finally:
        engine.stop()

    assert time.monotonic() - start < 1.0
    assert exc.value.details["frames_received"] > 0
    assert exc.value.details["stream_open"] is True
    assert exc.value.details["active_sample_rate"] == 16000


def test_timeout_absolute_really_terminates_with_continuous_silence(training_env, tmp_path):
    from nucleo.audio.preflight import SpeechDetectionTimeout
    from nucleo.audio.training.orchestrator import CaptureSpec

    engine = FakeEngine(running=True, produce_frames=True, frame_amplitude=0)
    manager = make_manager(engine=engine)
    capture = CaptureSpec("positive", "jarvis", target=1, use_vad=True, duration_ms=5000, vad_timeout_ms=220, frame_timeout_ms=500)
    start = time.monotonic()
    try:
        with pytest.raises(SpeechDetectionTimeout):
            manager._capture_with_vad(FakeRecorder(), tmp_path / "absolute.wav", capture)
    finally:
        engine.stop()

    assert time.monotonic() - start < 1.2


def test_vad_resamples_44100_capture_to_16000_input(training_env):
    from nucleo.audio.processing.vad import VADProcessor

    processor = VADProcessor(emit_events=False)
    pcm = pcm_with_marker(2000, duration_ms=120, sample_rate=44100, amplitude=5000)
    metrics = processor.process_pcm(pcm, sample_rate=44100)

    assert metrics
    assert processor.input_sample_rate == 44100
    assert processor.vad_input_sample_rate == 16000
    assert processor.last_resampled is True


def test_vad_check_detects_synthetic_speech(training_env):
    import importlib.util

    script_path = Path(__file__).resolve().parents[2] / "scripts" / "calibrate_owner_voice.py"
    spec = importlib.util.spec_from_file_location("calibrate_owner_voice_script", script_path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    engine = FakeEngine(running=True, produce_frames=True, frame_amplitude=0, sample_rate=44100)
    try:
        payload = module.run_vad_check(engine, timeout=2.0, synthetic_speech=True, prompt=False)
    finally:
        engine.stop()

    assert payload["ok"] is True
    assert payload["voice_started"] is True
    assert payload["capture_sample_rate"] == 44100
    assert payload["vad_input_sample_rate"] == 16000
    assert payload["resampled_for_vad"] is True


def test_keyboard_interrupt_cancels_flow_and_stops_engine(training_env):
    from nucleo.audio.training import TrainingFlowStatus
    from nucleo.audio.training.orchestrator import VoiceTrainingManager
    from nucleo.memoria.memory_engine import MemoryEngine

    class InterruptingManager(VoiceTrainingManager):
        def _run_training(self, profile):
            self._set_flow_status(TrainingFlowStatus.RUNNING.value)
            self._engine_started_by_flow = True
            raise KeyboardInterrupt()

    engine = FakeEngine(running=True, produce_frames=True)
    manager = InterruptingManager(audio_engine=engine, memory_engine=MemoryEngine(), auto_start_engine=True)
    result = manager.start_training(profile="owner")

    assert result.status == TrainingFlowStatus.CANCELLED.value
    assert result.error == "keyboard_interrupt"
    assert engine.is_running is False



def test_session_stats_do_not_mix_profile_history(training_env):
    from nucleo.audio.training import AudioSample, DatasetManager, TrainingSessionManager

    dataset = DatasetManager()
    sessions = TrainingSessionManager(dataset_manager=dataset, record_memory=False)
    s1 = sessions.create_session(profile_id="owner", microphone_uid="mic-a")
    s2 = sessions.create_session(profile_id="owner", microphone_uid="mic-a")
    p1 = write_wav(dataset.category_dir("owner", "positive") / "s1.wav", pcm_with_marker(2000))
    p2 = write_wav(dataset.category_dir("owner", "positive") / "s2.wav", pcm_with_marker(2000))
    dataset.register_sample(AudioSample(profile_id="owner", training_session_id=s1.id, filepath=str(p1), category="positive", sha256="s1", accepted=True, validation_status="ACCEPTED"))
    dataset.register_sample(AudioSample(profile_id="owner", training_session_id=s2.id, filepath=str(p2), category="positive", sha256="s2", accepted=True, validation_status="ACCEPTED"))

    assert dataset.stats_for_session(s1.id)["total"] == 1
    assert dataset.stats_for_session(s2.id)["total"] == 1
    assert dataset.stats("owner")["total"] == 2


def test_flow_result_exposes_session_and_profile_stats_separately(training_env):
    from nucleo.audio.training import AudioSample, DatasetManager, TrainingSessionManager

    dataset = DatasetManager()
    sessions = TrainingSessionManager(dataset_manager=dataset, record_memory=False)
    historic = sessions.create_session(profile_id="owner", microphone_uid="mic-a")
    historic_path = write_wav(dataset.category_dir("owner", "positive") / "historic.wav", pcm_with_marker(2000))
    dataset.register_sample(AudioSample(profile_id="owner", training_session_id=historic.id, filepath=str(historic_path), category="positive", sha256="hist", accepted=True, validation_status="ACCEPTED"))

    manager = make_manager(protocol=fast_full_protocol(use_vad=False), engine=FakeEngine(running=True), recorder=FakeRecorder())
    manager.dataset = dataset
    manager.session_manager = sessions
    result = manager.start_training(profile="owner")

    assert result.status == "COMPLETED"
    assert result.session_stats["total"] == len(result.samples)
    assert result.profile_stats["total"] == len(result.samples) + 1
    assert result.stats == result.session_stats


def test_failed_and_cancelled_sessions_do_not_generate_installable_threshold(training_env, monkeypatch):
    from nucleo.audio.training import AudioSample, DatasetManager, TrainingSessionManager
    from nucleo.audio.training.calibration import OwnerVoiceCalibrationManager
    from nucleo.audio.wake_word.detector import WakeWordDetector as RealWakeWordDetector
    import nucleo.audio.training.calibration as calibration_module

    class Backend:
        backend_name = "fake"
        is_available = True
        def predict(self, pcm, sample_rate=16000):
            return "hey jarvis", 0.9, {}

    monkeypatch.setattr(calibration_module, "WakeWordDetector", lambda registry=None, model=None, threshold=None: RealWakeWordDetector(registry=registry, model=model, backend=Backend(), threshold=threshold))
    dataset = DatasetManager()
    sessions = TrainingSessionManager(dataset_manager=dataset, record_memory=False)
    failed = sessions.fail(sessions.create_session(profile_id="owner").id, reason="unit")
    cancelled = sessions.cancel(sessions.create_session(profile_id="owner").id, reason="unit")
    for session in (failed, cancelled):
        p = write_wav(dataset.category_dir("owner", "positive") / f"{session.status}.wav", pcm_with_marker(2000))
        n = write_wav(dataset.category_dir("owner", "negative") / f"{session.status}_n.wav", pcm_with_marker(0))
        dataset.register_sample(AudioSample(profile_id="owner", training_session_id=session.id, filepath=str(p), category="positive", sha256=f"p{session.id}", accepted=True, validation_status="ACCEPTED"))
        dataset.register_sample(AudioSample(profile_id="owner", training_session_id=session.id, filepath=str(n), category="negative", sha256=f"n{session.id}", accepted=True, validation_status="ACCEPTED"))
        report = OwnerVoiceCalibrationManager(dataset_manager=dataset).evaluate_base_model(
            profile="owner", session=session.id, scope="session", allow_incomplete_diagnostic=True,
            min_positive=1, min_negative=1, save_candidate=True,
        )
        assert report.recommendation_valid is False
        assert report.candidate_path is None
        assert "incomplete_session_diagnostic_only" in report.recommendation_blockers


def test_dataset_info_lists_provenance(training_env, capsys):
    import importlib.util
    from nucleo.audio.training import AudioSample, DatasetManager, TrainingSessionManager

    dataset = DatasetManager()
    sessions = TrainingSessionManager(dataset_manager=dataset, record_memory=False)
    session = sessions.create_session(profile_id="owner", microphone_uid="mic-x")
    path = write_wav(dataset.category_dir("owner", "positive") / "audit.wav", pcm_with_marker(2000))
    dataset.register_sample(AudioSample(profile_id="owner", training_session_id=session.id, filepath=str(path), category="positive", sha256="audit", accepted=True, validation_status="ACCEPTED"))

    script_path = Path(__file__).resolve().parents[2] / "scripts" / "calibrate_owner_voice.py"
    spec = importlib.util.spec_from_file_location("calibrate_owner_voice_script", script_path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    args = type("Args", (), {"profile": "owner", "session": str(session.id), "category": "positive"})()
    assert module.cmd_dataset_info(args) == 0
    out = capsys.readouterr().out
    assert session.session_id in out
    assert "audit.wav" in out
    assert '"total_samples": 1' in out


def test_speech_detection_timeout_retries_until_max_attempts(training_env):
    from nucleo.audio.training.orchestrator import CaptureSpec, TrainingStepKind, TrainingStepSpec

    protocol = [
        TrainingStepSpec("check_audio_engine", "Audio", "check", TrainingStepKind.CHECK_AUDIO_ENGINE.value),
        TrainingStepSpec("check_microphone", "Mic", "check", TrainingStepKind.CHECK_MICROPHONE.value),
        TrainingStepSpec("voice_profile", "Profile", "profile", TrainingStepKind.PROFILE.value),
        TrainingStepSpec("training_session", "Session", "session", TrainingStepKind.SESSION.value),
        TrainingStepSpec("noise_floor", "Noise", "noise", TrainingStepKind.NOISE.value, target=1),
        TrainingStepSpec("positive", "Positive", "jarvis", TrainingStepKind.CAPTURE.value, capture=CaptureSpec("positive", "jarvis", target=1, use_vad=True, duration_ms=100, max_attempts=2, vad_timeout_ms=120, frame_timeout_ms=300)),
    ]
    engine = FakeEngine(running=True, produce_frames=True, frame_amplitude=0)
    manager = make_manager(protocol=protocol, engine=engine, recorder=FakeRecorder())
    try:
        result = manager.start_training(profile="owner")
    finally:
        engine.stop()

    step = [s for s in result.steps if s.step_id == "positive"][0]
    assert result.status == "FAILED"
    assert step.rejected_count == 2
    assert "No se alcanzó" in result.error


def test_known_snr_and_noise_floor_units_are_consistent(training_env):
    from nucleo.audio.training.validator import SampleValidator

    noise_dbfs = SampleValidator.rms_to_dbfs(0.01)
    snr = SampleValidator.estimate_snr_db(rms_linear=0.1, noise_floor_dbfs=noise_dbfs)

    assert noise_dbfs == pytest.approx(-40.0, abs=0.01)
    assert snr == pytest.approx(20.0, abs=0.01)



def test_vad_capture_duration_policy_metadata_is_recorded(training_env, tmp_path):
    from nucleo.audio.processing.vad_state import VADMetrics, VADState
    from nucleo.audio.training.orchestrator import CaptureSpec

    class ScriptedVAD:
        sample_rate = 16000
        input_sample_rate = 16000
        vad_input_sample_rate = 16000
        last_resampled = False
        def __init__(self):
            self.calls = 0
        def process_pcm(self, data, sample_rate=None):
            self.calls += 1
            state = VADState.SPEECH if 2 <= self.calls <= 4 else VADState.SILENCE
            return [VADMetrics(probability=0.9 if state == VADState.SPEECH else 0.01, rms=0.1, peak=0.2, snr_db=20.0, noise_floor=0.01, state=state)]
        def reset(self):
            pass

    engine = FakeEngine(running=True, produce_frames=True, frame_amplitude=1500)
    manager = make_manager(engine=engine, recorder=FakeRecorder())
    manager.vad_processor = ScriptedVAD()
    capture = CaptureSpec("positive", "jarvis", target=1, use_vad=True, duration_ms=1000, vad_timeout_ms=1000, vad_silence_ms=20, frame_timeout_ms=500)
    try:
        result = manager._capture_with_vad(FakeRecorder(), tmp_path / "duration_meta.wav", capture)
    finally:
        engine.stop()

    assert result.metadata["configured_duration_ms"] == 1000
    assert result.metadata["speech_duration_ms"] >= 0
    assert result.metadata["pre_speech_ms"] >= 0
    assert result.metadata["postroll_ms"] == 20
    assert "duration_policy" in result.metadata



def test_zero_tp_recommendation_is_invalid_even_for_ready_session(training_env, monkeypatch):
    from nucleo.audio.training import AudioSample, DatasetManager, TrainingSessionManager
    from nucleo.audio.training.calibration import OwnerVoiceCalibrationManager
    from nucleo.audio.wake_word.detector import WakeWordDetector as RealWakeWordDetector
    import nucleo.audio.training.calibration as calibration_module

    class LowScoreBackend:
        backend_name = "fake"
        is_available = True
        def reset(self):
            pass
        def predict(self, pcm, sample_rate=16000):
            return "hey jarvis", 0.01, {"selected_key": "hey_jarvis", "prediction_keys": ["hey_jarvis"]}

    monkeypatch.setattr(calibration_module, "WakeWordDetector", lambda registry=None, model=None, threshold=None: RealWakeWordDetector(registry=registry, model=model, backend=LowScoreBackend(), threshold=threshold))
    dataset = DatasetManager()
    sessions = TrainingSessionManager(dataset_manager=dataset, record_memory=False)
    session = sessions.create_session(profile_id="owner")
    session = sessions.start_calibration(session.id)
    session = sessions.start_recording(session.id)
    session = sessions.start_validation(session.id)
    session = sessions.mark_ready(session.id)
    for idx in range(2):
        p = write_wav(dataset.category_dir("owner", "positive") / f"zero_p{idx}.wav", pcm_with_marker(2000))
        n = write_wav(dataset.category_dir("owner", "negative") / f"zero_n{idx}.wav", pcm_with_marker(0))
        dataset.register_sample(AudioSample(profile_id="owner", training_session_id=session.id, filepath=str(p), category="positive", sha256=f"zp{idx}", accepted=True, validation_status="ACCEPTED"))
        dataset.register_sample(AudioSample(profile_id="owner", training_session_id=session.id, filepath=str(n), category="negative", sha256=f"zn{idx}", accepted=True, validation_status="ACCEPTED"))

    report = OwnerVoiceCalibrationManager(dataset_manager=dataset).evaluate_base_model(
        profile="owner", scope="session", session=session.id, min_positive=1, min_negative=1, save_candidate=True,
        threshold_start=0.3, threshold_stop=0.5, threshold_step=0.1,
    )

    assert report.recommendation_valid is False
    assert "zero_true_positives" in report.recommendation_blockers
    assert "zero_recall_all_thresholds" in report.recommendation_blockers
    assert report.candidate_path is None


def test_confirm_threshold_rejects_invalid_zero_recall_candidate(training_env):
    from nucleo.audio.training.calibration import OwnerVoiceCalibrationManager
    from nucleo.audio.training.dataset import utc_now
    from nucleo.audio.wake_word import ModelRegistry

    manager = OwnerVoiceCalibrationManager()
    model = ModelRegistry().ensure_base_model("owner")
    candidate = manager.dataset.profile_dir("owner") / "validation" / "invalid_candidate.json"
    candidate.parent.mkdir(parents=True, exist_ok=True)
    candidate.write_text(json.dumps({
        "kind": "wake_threshold_candidate",
        "profile_id": "owner",
        "model_id": model.model_id,
        "created_at": utc_now(),
        "threshold": 0.3,
        "recommendation_valid": True,
        "recommendation_blockers": [],
        "recommendation": {"recommendation_valid": True, "metrics": {"true_positives": 0, "recall": 0.0}},
        "installed": False,
    }))

    with pytest.raises(ValueError):
        manager.confirm_threshold_candidate(candidate)



def test_noise_floor_uses_only_environment_samples(training_env):
    from nucleo.audio.training import AudioSample, DatasetManager, TrainingSessionManager
    from nucleo.audio.training.quality import CalibrationQualityAnalyzer

    dataset = DatasetManager()
    sessions = TrainingSessionManager(dataset_manager=dataset, record_memory=False)
    session = sessions.create_session(profile_id="owner")
    env = write_wav(dataset.category_dir("owner", "environment") / "env.wav", pcm_with_marker(0, amplitude=230, duration_ms=400))
    voice = write_wav(dataset.category_dir("owner", "positive") / "voice.wav", pcm_with_marker(2000, amplitude=8000, duration_ms=400))
    dataset.register_sample(AudioSample(profile_id="owner", training_session_id=session.id, filepath=str(env), category="environment", sha256="env", accepted=True, validation_status="ACCEPTED"))
    dataset.register_sample(AudioSample(profile_id="owner", training_session_id=session.id, filepath=str(voice), category="positive", sha256="voice", accepted=True, validation_status="ACCEPTED"))

    report = CalibrationQualityAnalyzer(dataset).compute_environment_noise_floor(session.id, persist=True)

    assert report.sample_count == 1
    assert report.source_category == "environment"
    assert report.noise_floor_dbfs < -35.0
    updated = dataset.resolve_training_session(session.id)
    assert updated["noise_floor_db"] == pytest.approx(report.noise_floor_dbfs)


def test_system_voice_quality_flags_environment_only(training_env):
    from nucleo.audio.training import AudioSample, DatasetManager, TrainingSessionManager
    from nucleo.audio.training.quality import CalibrationQualityAnalyzer

    dataset = DatasetManager()
    sessions = TrainingSessionManager(dataset_manager=dataset, record_memory=False)
    session = sessions.create_session(profile_id="owner")
    env = write_wav(dataset.category_dir("owner", "environment") / "env_sys.wav", pcm_with_marker(0, amplitude=230, duration_ms=400))
    quiet = write_wav(dataset.category_dir("owner", "system_voice") / "quiet_sys.wav", pcm_with_marker(0, amplitude=230, duration_ms=400))
    loud = write_wav(dataset.category_dir("owner", "system_voice") / "loud_sys.wav", pcm_with_marker(2000, amplitude=8000, duration_ms=400))
    dataset.register_sample(AudioSample(profile_id="owner", training_session_id=session.id, filepath=str(env), category="environment", sha256="env-sys", accepted=True, validation_status="ACCEPTED"))
    quiet_sample = dataset.register_sample(AudioSample(profile_id="owner", training_session_id=session.id, filepath=str(quiet), category="system_voice", label="piper_jarvis", sha256="quiet-sys", accepted=True, validation_status="ACCEPTED", metadata={"source":"piper_jarvis"}))
    loud_sample = dataset.register_sample(AudioSample(profile_id="owner", training_session_id=session.id, filepath=str(loud), category="system_voice", label="piper_jarvis", sha256="loud-sys", accepted=True, validation_status="ACCEPTED", metadata={"source":"piper_jarvis"}))

    analyzer = CalibrationQualityAnalyzer(dataset)
    qualities = {q.sample_id: q for q in analyzer.analyze_system_voice_session(session.id, persist=True)}

    assert qualities[quiet_sample.id].content_present is False
    assert qualities[quiet_sample.id].likely_environment_only is True
    assert qualities[loud_sample.id].content_present is True
    assert qualities[loud_sample.id].source_confirmed is True
    refreshed = dataset.get_sample(quiet_sample.id)
    assert refreshed.metadata["system_voice_quality"]["likely_environment_only"] is True


def test_train_validation_split_reproducible_and_no_overlap(training_env):
    import numpy as np
    from nucleo.audio.wake_word.personalization import PersonalizedWakeExperiment

    exp = PersonalizedWakeExperiment(random_state=123)
    samples = [type("S", (), {"id": i, "category": "positive" if i < 10 else "negative"})() for i in range(20)]
    y = np.array([1 if s.category == "positive" else 0 for s in samples])
    a_train, a_val = exp._split_indices(samples, y, 0.25)
    b_train, b_val = exp._split_indices(samples, y, 0.25)

    assert list(a_train) == list(b_train)
    assert list(a_val) == list(b_val)
    assert not (set(a_train) & set(a_val))


def test_personalized_experiment_artifacts_not_active_and_threshold_unchanged(training_env, monkeypatch):
    import numpy as np
    from nucleo.audio.training import AudioSample, DatasetManager, TrainingSessionManager
    from nucleo.audio.training.quality import CalibrationQualityAnalyzer
    from nucleo.audio.wake_word.features import WakeFeature
    from nucleo.audio.wake_word.personalization import PersonalizedWakeExperiment
    import nucleo.audio.wake_word.personalization as module
    from nucleo.audio.wake_word import ModelRegistry

    dataset = DatasetManager()
    sessions = TrainingSessionManager(dataset_manager=dataset, record_memory=False)
    session = sessions.create_session(profile_id="owner")
    session = sessions.start_calibration(session.id)
    session = sessions.start_recording(session.id)
    session = sessions.start_validation(session.id)
    session = sessions.mark_ready(session.id)
    for idx in range(6):
        pth = write_wav(dataset.category_dir("owner", "positive") / f"p{idx}.wav", pcm_with_marker(2000, duration_ms=80))
        dataset.register_sample(AudioSample(profile_id="owner", training_session_id=session.id, filepath=str(pth), category="positive", sha256=f"p{idx}", accepted=True, validation_status="ACCEPTED"))
    for idx in range(6):
        pth = write_wav(dataset.category_dir("owner", "negative") / f"n{idx}.wav", pcm_with_marker(0, duration_ms=80, amplitude=0))
        dataset.register_sample(AudioSample(profile_id="owner", training_session_id=session.id, filepath=str(pth), category="negative", sha256=f"n{idx}", accepted=True, validation_status="ACCEPTED"))
    env = write_wav(dataset.category_dir("owner", "environment") / "env_exp.wav", pcm_with_marker(0, duration_ms=80, amplitude=20))
    dataset.register_sample(AudioSample(profile_id="owner", training_session_id=session.id, filepath=str(env), category="environment", sha256="env-exp", accepted=True, validation_status="ACCEPTED"))

    class FakeExtractor:
        backend_name = "fake_features"
        def __init__(self, *args, **kwargs):
            pass
        def extract_many(self, samples):
            out = []
            for sample in samples:
                base = 1.0 if sample.category == "positive" else -1.0
                out.append(WakeFeature(sample.id, sample.category, np.array([base, base * 0.5, 0.1], dtype=np.float32), 3, 1, self.backend_name, 0.1))
            return out
    monkeypatch.setattr(module, "OpenWakeWordFeatureExtractor", FakeExtractor)
    monkeypatch.setattr(PersonalizedWakeExperiment, "_compare_base", lambda self, sid, samples, val_idx, probabilities: ({"recall":0.0,"sample_count":len(val_idx)}, {"recall":0.0,"sample_count":len(val_idx)}))

    registry = ModelRegistry(paths=dataset.paths, database=dataset.db)
    base = registry.ensure_base_model("owner")
    before_threshold = base.threshold
    result = PersonalizedWakeExperiment(dataset_manager=dataset, registry=registry).run(session.id, validation_ratio=0.25)
    after = registry.get_model(int(base.model_id))
    manifest = json.loads((result.artifact_dir / "manifest.json").read_text())

    assert manifest["active"] is False
    assert manifest["promoted"] is False
    assert result.active_model_changed is False
    assert result.threshold_changed is False
    assert after.threshold == before_threshold
    assert result.validation_size > 0



class FrozenFakeClassifierForValidation:
    fit_called = False

    def fit(self, *_args, **_kwargs):
        self.fit_called = True
        raise AssertionError("fit must not be called during frozen evaluation")

    def predict_proba(self, X):
        import numpy as np
        positive = (X[:, 0] > 0.5).astype(float) if len(X) else np.array([], dtype=float)
        return np.vstack([1.0 - (0.1 + 0.8 * positive), 0.1 + 0.8 * positive]).T


def _ready_session(dataset, sessions, profile="owner", metadata=None):
    session = sessions.create_session(profile_id=profile, metadata=metadata or {})
    session = sessions.start_calibration(session.id)
    session = sessions.start_recording(session.id)
    session = sessions.start_validation(session.id)
    return sessions.mark_ready(session.id)


def _artifact_for_session(root: Path, train_session_id: int, embedding_dim: int = 3) -> Path:
    artifact = root / f"owner_logreg_session_{train_session_id}_frozen"
    artifact.mkdir(parents=True, exist_ok=True)
    (artifact / "manifest.json").write_text(json.dumps({
        "kind": "personalized_wake_experiment",
        "active": False,
        "promoted": False,
        "changes_productive_threshold": False,
        "feature_backend": "fake_features",
        "embedding_dim": embedding_dim,
        "noise_floor": {"training_session_id": train_session_id},
        "train_sample_ids": [1, 2],
        "validation_sample_ids": [3, 4],
    }))
    (artifact / "classifier.joblib").write_bytes(b"frozen-classifier-placeholder")
    return artifact


def _add_validation_samples(dataset, session_id: int):
    from nucleo.audio.training import AudioSample
    created = []
    variants = ["normal", "distance", "soft", "orientation", "noise"]
    for idx, variant in enumerate(variants):
        path = write_wav(dataset.category_dir("owner", "positive") / f"val_pos_{variant}.wav", pcm_with_marker(2000 + idx, duration_ms=100))
        created.append(dataset.register_sample(AudioSample(profile_id="owner", training_session_id=session_id, filepath=str(path), category="positive", sha256=f"val-pos-{variant}", accepted=True, validation_status="ACCEPTED", metadata={"variant": variant})))
    for idx, category in enumerate(["negative", "hard_negative", "environment"]):
        path = write_wav(dataset.category_dir("owner", category) / f"val_{category}.wav", pcm_with_marker(0, duration_ms=100, amplitude=30))
        created.append(dataset.register_sample(AudioSample(profile_id="owner", training_session_id=session_id, filepath=str(path), category=category, sha256=f"val-{category}", accepted=True, validation_status="ACCEPTED", metadata={"variant": category})))
    quiet = write_wav(dataset.category_dir("owner", "system_voice") / "val_sys_quiet.wav", pcm_with_marker(0, duration_ms=100, amplitude=20))
    loud = write_wav(dataset.category_dir("owner", "system_voice") / "val_sys_loud.wav", pcm_with_marker(2000, duration_ms=100, amplitude=9000))
    created.append(dataset.register_sample(AudioSample(profile_id="owner", training_session_id=session_id, filepath=str(quiet), category="system_voice", label="piper_jarvis", sha256="val-sys-quiet", accepted=True, validation_status="ACCEPTED", metadata={"source": "piper_jarvis"})))
    created.append(dataset.register_sample(AudioSample(profile_id="owner", training_session_id=session_id, filepath=str(loud), category="system_voice", label="piper_jarvis", sha256="val-sys-loud", accepted=True, validation_status="ACCEPTED", metadata={"source": "piper_jarvis"})))
    return created


def _patch_frozen_eval(monkeypatch):
    import numpy as np
    import nucleo.audio.wake_word.personalization as module
    from nucleo.audio.wake_word.features import WakeFeature

    class FakeExtractor:
        backend_name = "fake_features"
        def __init__(self, *args, **kwargs):
            pass
        def extract_many(self, samples):
            features = []
            for sample in samples:
                score = 1.0 if sample.category == "positive" else 0.0
                features.append(WakeFeature(sample.id, sample.category, np.array([score, 0.1, 0.2], dtype=np.float32), 3, 1, self.backend_name, 0.25))
            return features

    monkeypatch.setattr(module, "OpenWakeWordFeatureExtractor", FakeExtractor)
    monkeypatch.setattr(module.joblib, "load", lambda path: FrozenFakeClassifierForValidation())
    monkeypatch.setattr(module.FrozenPersonalizedWakeEvaluator, "_baseline_metrics", lambda self, samples, threshold: {
        "threshold": threshold,
        "sample_count": len(samples),
        "sample_ids": [sample.id for sample in samples],
        "true_positives": 0,
        "false_positives": 0,
        "true_negatives": len([s for s in samples if s.category != "positive"]),
        "false_negatives": len([s for s in samples if s.category == "positive"]),
        "recall": 0.0,
        "precision": 0.0,
    })


def test_independent_validation_protocol_counts_and_purpose(training_env):
    from nucleo.audio.training.calibration import OwnerVoiceCalibrationManager, independent_owner_validation_config

    manager = OwnerVoiceCalibrationManager()
    cfg = independent_owner_validation_config()
    steps = manager.build_independent_validation_protocol(cfg)
    captures = {step.step_id: step.capture for step in steps if step.capture}

    assert captures["validation_positive_normal"].target == 10
    assert captures["validation_positive_distance"].target == 5
    assert captures["validation_negative_speech"].target == 10
    assert captures["validation_confusing_words"].category == "hard_negative"
    assert captures["validation_system_voice"].target == 5
    assert captures["validation_positive_normal"].metadata["purpose"] == "independent_validation"


def test_validation_capture_session_metadata_is_independent(training_env, monkeypatch):
    from nucleo.audio.training.calibration import OwnerCalibrationConfig, OwnerVoiceCalibrationManager
    import nucleo.audio.training.orchestrator as orch

    monkeypatch.setattr(orch.SampleValidator, "validate", lambda self, path, **kwargs: type("V", (), {"status":"ACCEPTED", "accepted":True, "warnings":[], "reasons":[], "size_bytes":Path(path).stat().st_size, "duration_ms":500, "sample_rate":16000, "channels":1, "rms":0.1, "peak":0.2, "snr_db":20.0, "noise_floor_db":-40.0, "sha256":Path(path).name})())
    cfg = OwnerCalibrationConfig(positive_normal=1, positive_distance=0, positive_soft=0, positive_orientation=0, positive_noise=0, negative_speech=1, confusing_words=0, environment=1, system_voice=0, max_attempt_factor=1, speech_timeout_ms=500)
    manager = OwnerVoiceCalibrationManager(audio_engine=FakeEngine(), memory_engine=None)
    result = manager.start_independent_validation_capture(profile="owner", config=cfg, train_session_id=5, model_artifact_path="/tmp/model", interactive=False)

    row = manager.dataset.resolve_training_session(result.session.id)
    metadata = json.loads(row["metadata_json"])
    assert result.session.id != 5
    assert metadata["purpose"] == "independent_validation"
    assert metadata["train_source_session_id"] == 5
    assert metadata["model_artifact_path"] == "/tmp/model"


def test_personalized_validation_blocks_data_leakage(training_env):
    from nucleo.audio.training import DatasetManager, TrainingSessionManager
    from nucleo.audio.wake_word.personalization import DataLeakageError, FrozenPersonalizedWakeEvaluator

    dataset = DatasetManager()
    sessions = TrainingSessionManager(dataset_manager=dataset, record_memory=False)
    train = _ready_session(dataset, sessions, metadata={"purpose": "independent_validation"})
    artifact = _artifact_for_session(training_env, train.id)

    with pytest.raises(DataLeakageError):
        FrozenPersonalizedWakeEvaluator(dataset_manager=dataset).evaluate(artifact, train.id)


def test_personalized_evaluate_never_calls_fit_and_artifact_immutable(training_env, monkeypatch):
    from nucleo.audio.training import DatasetManager, TrainingSessionManager
    from nucleo.audio.wake_word.personalization import FrozenPersonalizedWakeEvaluator

    _patch_frozen_eval(monkeypatch)
    dataset = DatasetManager()
    sessions = TrainingSessionManager(dataset_manager=dataset, record_memory=False)
    train = _ready_session(dataset, sessions)
    validation = _ready_session(dataset, sessions, metadata={"purpose":"independent_validation", "requested_counts":{"system_voice":2}})
    _add_validation_samples(dataset, validation.id)
    artifact = _artifact_for_session(training_env, train.id)

    result = FrozenPersonalizedWakeEvaluator(dataset_manager=dataset).evaluate(artifact, validation.id)

    assert result.fit_called is False
    assert result.artifact_immutable is True
    assert result.classifier_state_unchanged is True
    assert result.train_session_id == train.id
    assert result.validation_session_id == validation.id
    assert result.data_leakage is False


def test_personalized_validation_metrics_by_variant_and_system_voice_filter(training_env, monkeypatch):
    from nucleo.audio.training import DatasetManager, TrainingSessionManager
    from nucleo.audio.wake_word.personalization import FrozenPersonalizedWakeEvaluator

    _patch_frozen_eval(monkeypatch)
    dataset = DatasetManager()
    sessions = TrainingSessionManager(dataset_manager=dataset, record_memory=False)
    train = _ready_session(dataset, sessions)
    validation = _ready_session(dataset, sessions, metadata={"purpose":"independent_validation", "requested_counts":{"system_voice":2}})
    all_samples = _add_validation_samples(dataset, validation.id)
    artifact = _artifact_for_session(training_env, train.id)

    result = FrozenPersonalizedWakeEvaluator(dataset_manager=dataset).evaluate(artifact, validation.id)

    assert result.system_voice_quality["captured"] == 2
    assert result.system_voice_quality["quality_valid"] == 1
    assert result.system_voice_quality["environment_like"] == 1
    assert result.sample_count == len(all_samples) - 1
    for variant in ("normal", "distance", "soft", "orientation", "noise"):
        assert result.by_variant[variant]["sample_count"] == 1
        assert result.by_variant[variant]["true_positives"] == 1
    assert result.metrics["hard_negative_false_accepts"] == 0
    assert result.metrics["system_voice_false_accepts"] == 0


def test_baseline_and_personalized_use_same_validation_set_and_no_promotion(training_env, monkeypatch):
    from nucleo.audio.training import DatasetManager, TrainingSessionManager
    from nucleo.audio.wake_word import ModelRegistry
    from nucleo.audio.wake_word.personalization import FrozenPersonalizedWakeEvaluator

    _patch_frozen_eval(monkeypatch)
    dataset = DatasetManager()
    registry = ModelRegistry(paths=dataset.paths, database=dataset.db)
    base = registry.ensure_base_model("owner")
    before_threshold = base.threshold
    before_enabled = base.enabled
    sessions = TrainingSessionManager(dataset_manager=dataset, record_memory=False)
    train = _ready_session(dataset, sessions)
    validation = _ready_session(dataset, sessions, metadata={"purpose":"independent_validation", "requested_counts":{"system_voice":2}})
    _add_validation_samples(dataset, validation.id)
    artifact = _artifact_for_session(training_env, train.id)

    result = FrozenPersonalizedWakeEvaluator(dataset_manager=dataset, registry=registry).evaluate(artifact, validation.id)
    after = registry.get_model(int(base.model_id))

    assert result.baseline_metrics["sample_ids"] == result.metrics["sample_ids"]
    assert result.metadata["same_validation_set_for_baseline"] is True
    assert result.active_model_changed is False
    assert result.threshold_changed is False
    assert after.threshold == before_threshold
    assert after.enabled == before_enabled
    assert result.metadata["promotion_allowed"] is False



class ServiceFakeFrozenClassifier:
    fit_called = False
    def fit(self, *_args, **_kwargs):
        self.fit_called = True
        raise AssertionError("service threshold analysis must not fit")
    def predict_proba(self, X):
        import numpy as np
        probs = X[:, 0].astype(float) if len(X) else np.array([], dtype=float)
        return np.vstack([1.0 - probs, probs]).T


def _patch_service_threshold_analysis(monkeypatch):
    import numpy as np
    import nucleo.audio.training.service as service_module
    from nucleo.audio.wake_word.features import WakeFeature

    class FakeExtractor:
        backend_name = "fake_features"
        def __init__(self, *args, **kwargs):
            pass
        def extract_many(self, samples):
            features = []
            for sample in samples:
                prob = float(sample.metadata.get("personalized_probability", 0.0))
                features.append(WakeFeature(sample.id, sample.category, np.array([prob, 0.1, 0.2], dtype=np.float32), 3, 1, self.backend_name, 0.2))
            return features

    monkeypatch.setattr(service_module, "OpenWakeWordFeatureExtractor", FakeExtractor)
    monkeypatch.setattr(service_module.joblib, "load", lambda path: ServiceFakeFrozenClassifier())


def _add_prob_sample(dataset, session_id, category, name, probability, variant="normal", amplitude=2000):
    from nucleo.audio.training import AudioSample
    path = write_wav(dataset.category_dir("owner", category) / f"{name}.wav", pcm_with_marker(2000 if category == "positive" else 0, duration_ms=100, amplitude=amplitude))
    return dataset.register_sample(AudioSample(
        profile_id="owner",
        training_session_id=session_id,
        filepath=str(path),
        category=category,
        sha256=f"{session_id}-{name}",
        accepted=True,
        validation_status="ACCEPTED",
        metadata={"variant": variant, "personalized_probability": probability},
    ))


def test_service_session_purposes_separated_and_history(training_env):
    from nucleo.audio.training import DatasetManager, TrainingSessionManager
    from nucleo.audio.training.service import VoiceCalibrationService, VoiceSessionType

    dataset = DatasetManager()
    sessions = TrainingSessionManager(dataset_manager=dataset, record_memory=False)
    cal = _ready_session(dataset, sessions, metadata={"session_type": "CALIBRATION", "purpose": "owner_calibration"})
    val = _ready_session(dataset, sessions, metadata={"session_type": "VALIDATION", "purpose": "independent_validation"})
    quick = _ready_session(dataset, sessions, metadata={"session_type": "QUICK_CHECK", "purpose": "quick_check"})

    service = VoiceCalibrationService(dataset_manager=dataset, memory_engine=None)
    validation_sessions = service.list_sessions("owner", VoiceSessionType.VALIDATION)
    history = service.model_data_history("owner")

    assert [s["id"] for s in validation_sessions] == [val.id]
    assert {s["id"] for s in history["calibration_sessions"]} == {cal.id}
    assert {s["id"] for s in history["validation_sessions"]} == {val.id}
    assert {s["id"] for s in history["quick_check_sessions"]} == {quick.id}


def test_validation_and_quick_check_never_enter_training_candidates(training_env):
    from nucleo.audio.training import DatasetManager, TrainingSessionManager
    from nucleo.audio.training.service import VoiceCalibrationService

    dataset = DatasetManager()
    sessions = TrainingSessionManager(dataset_manager=dataset, record_memory=False)
    cal = _ready_session(dataset, sessions, metadata={"session_type": "CALIBRATION", "purpose": "owner_calibration"})
    val = _ready_session(dataset, sessions, metadata={"session_type": "VALIDATION", "purpose": "independent_validation"})
    quick = _ready_session(dataset, sessions, metadata={"session_type": "QUICK_CHECK", "purpose": "quick_check"})
    _add_prob_sample(dataset, cal.id, "positive", "cal-pos", 0.9)
    _add_prob_sample(dataset, val.id, "positive", "val-pos", 0.9)
    _add_prob_sample(dataset, quick.id, "positive", "quick-pos", 0.9)

    candidates = VoiceCalibrationService(dataset_manager=dataset, memory_engine=None).training_candidate_samples("owner")

    assert {sample.training_session_id for sample in candidates} == {cal.id}


def test_service_context_metadata_tags_and_no_emotion_inference(training_env):
    from nucleo.audio.training.service import VoiceCalibrationService, VoiceSessionType

    service = VoiceCalibrationService(memory_engine=None)
    context = service._session_context(VoiceSessionType.CALIBRATION, "owner_calibration", ["tired", "morning", "Noisy Environment"])

    assert context["session_type"] == "CALIBRATION"
    assert isinstance(context["local_hour"], int)
    assert context["declared_user_tags"] == ["tired", "morning", "noisy_environment"]
    assert context["inferred_emotion"] is None
    assert context["emotion_inference_enabled"] is False


def test_service_recommendation_by_variants_and_false_accepts(training_env):
    from nucleo.audio.training.service import VoiceCalibrationService

    service = VoiceCalibrationService(memory_engine=None)
    recommendation = service.get_recommended_calibration(
        profile="owner",
        source_session_id=6,
        by_variant={
            "normal": {"sample_count": 10, "true_positives": 10, "false_negatives": 0, "recall": 1.0},
            "distance": {"sample_count": 5, "true_positives": 5, "false_negatives": 0, "recall": 1.0},
            "soft": {"sample_count": 5, "true_positives": 5, "false_negatives": 0, "recall": 1.0},
            "orientation": {"sample_count": 5, "true_positives": 4, "false_negatives": 1, "recall": 0.8},
            "noise": {"sample_count": 5, "true_positives": 3, "false_negatives": 2, "recall": 0.6},
        },
        metrics={"negative_false_accepts": 1, "hard_negative_false_accepts": 2},
    )
    by_target = {item.target: item for item in recommendation.recommendations}

    assert by_target["normal"].status == "sufficient_for_now"
    assert by_target["orientation"].priority == "medium"
    assert by_target["noise"].priority == "high"
    assert by_target["negative_speech"].status == "needs_hardening"
    assert by_target["confusing_words"].status == "needs_hardening"


def test_service_threshold_sweep_no_fit_and_inspects_fp_fn(training_env, monkeypatch):
    from nucleo.audio.training import DatasetManager, TrainingSessionManager
    from nucleo.audio.training.service import VoiceCalibrationService
    from nucleo.audio.wake_word import ModelRegistry

    _patch_service_threshold_analysis(monkeypatch)
    dataset = DatasetManager()
    registry = ModelRegistry(paths=dataset.paths, database=dataset.db)
    base = registry.ensure_base_model("owner")
    before_threshold = base.threshold
    before_enabled = base.enabled
    sessions = TrainingSessionManager(dataset_manager=dataset, record_memory=False)
    train = _ready_session(dataset, sessions, metadata={"session_type": "CALIBRATION", "purpose": "owner_calibration"})
    validation = _ready_session(dataset, sessions, metadata={"session_type": "VALIDATION", "purpose": "independent_validation", "requested_counts": {"system_voice": 0}})
    artifact = _artifact_for_session(training_env, train.id)

    _add_prob_sample(dataset, validation.id, "positive", "normal-ok", 0.95, "normal")
    _add_prob_sample(dataset, validation.id, "positive", "orientation-fn", 0.45, "orientation")
    _add_prob_sample(dataset, validation.id, "positive", "noise-fn", 0.35, "noise")
    _add_prob_sample(dataset, validation.id, "negative", "negative-fp", 0.8, "negative_speech")
    _add_prob_sample(dataset, validation.id, "hard_negative", "hard-fp", 0.7, "confusing_words")
    _add_prob_sample(dataset, validation.id, "environment", "env-tn", 0.1, "ambient_silence", amplitude=20)

    result = VoiceCalibrationService(dataset_manager=dataset, registry=registry, memory_engine=None).threshold_analysis(
        artifact,
        validation.id,
        threshold_current=0.5,
        threshold_start=0.1,
        threshold_stop=0.6,
        threshold_step=0.1,
    )
    after = registry.get_model(int(base.model_id))

    assert result.fit_called is False
    assert result.artifact_immutable is True
    assert result.classifier_state_unchanged is True
    assert any(row["threshold"] == 0.5 for row in result.sweep)
    assert {row["category"] for row in result.false_positives_at_current} == {"negative", "hard_negative"}
    assert [row["variant"] for row in result.false_negatives_at_current] == ["orientation", "noise"]
    assert result.recommendation.as_dict()["recommendations"]
    assert result.active_model_changed is False
    assert result.threshold_changed is False
    assert after.threshold == before_threshold
    assert after.enabled == before_enabled


def test_service_blocks_threshold_analysis_data_leakage(training_env, monkeypatch):
    from nucleo.audio.training import DatasetManager, TrainingSessionManager
    from nucleo.audio.training.service import VoiceCalibrationService
    from nucleo.audio.wake_word.personalization import DataLeakageError

    _patch_service_threshold_analysis(monkeypatch)
    dataset = DatasetManager()
    sessions = TrainingSessionManager(dataset_manager=dataset, record_memory=False)
    train = _ready_session(dataset, sessions, metadata={"session_type": "CALIBRATION"})
    artifact = _artifact_for_session(training_env, train.id)

    with pytest.raises(DataLeakageError):
        VoiceCalibrationService(dataset_manager=dataset, memory_engine=None).threshold_analysis(artifact, train.id)
