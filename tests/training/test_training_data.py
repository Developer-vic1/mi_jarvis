"""Tests del Bloque 4: infraestructura de Training Data."""

from __future__ import annotations

import array
import builtins
import math
import time
import wave
from pathlib import Path

import pytest


@pytest.fixture(autouse=True)
def training_env(tmp_path, monkeypatch):
    monkeypatch.setenv("JARVIS_DATA_DIR", str(tmp_path))
    from nucleo.memoria.database import db

    db.configure(tmp_path / "jarvis.db")
    db._initialized = False
    db.cerrar()
    yield tmp_path
    db.cerrar()
    db._initialized = False


def pcm_sine(duration_ms=500, sample_rate=16000, amplitude=5000):
    total = int(sample_rate * duration_ms / 1000)
    data = array.array("h")
    for i in range(total):
        data.append(int(amplitude * math.sin(2 * math.pi * 440 * i / sample_rate)))
    return data.tobytes()


def pcm_constant(duration_ms=500, sample_rate=16000, value=1000):
    total = int(sample_rate * duration_ms / 1000)
    return array.array("h", [value] * total).tobytes()


def write_wav(path: Path, pcm: bytes, sample_rate=16000, channels=1):
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(channels)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(pcm)
    return path


def test_voice_profile_creation(training_env):
    from nucleo.audio.training import DatasetManager

    manager = DatasetManager()
    profile = manager.create_profile("owner", name="Owner", user_id="victor", role="owner")
    loaded = manager.get_profile("owner")

    assert profile.id == "owner"
    assert loaded is not None
    assert loaded.user_id == "victor"


def test_training_session_creation(training_env):
    from nucleo.audio.training import TrainingSessionManager, TrainingSessionStatus

    manager = TrainingSessionManager(record_memory=False)
    session = manager.create_session(microphone_uid="mic-1", noise_floor_db=-52.0)

    assert session.id is not None
    assert session.status == TrainingSessionStatus.CREATED.value
    assert session.microphone_uid == "mic-1"


def test_valid_state_transition(training_env):
    from nucleo.audio.training import TrainingSessionManager, TrainingSessionStatus

    manager = TrainingSessionManager(record_memory=False)
    session = manager.create_session()
    updated = manager.start_recording(session.id)

    assert updated.status == TrainingSessionStatus.RECORDING.value


def test_invalid_state_transition(training_env):
    from nucleo.audio.training import TrainingSessionManager, TrainingSessionStateError, TrainingSessionStatus

    manager = TrainingSessionManager(record_memory=False)
    session = manager.create_session()

    with pytest.raises(TrainingSessionStateError):
        manager.transition(session.id, TrainingSessionStatus.READY.value)


def test_dataset_folders_created(training_env):
    from nucleo.audio.training.dataset import PROFILE_SUBDIRS, DatasetManager

    manager = DatasetManager()
    root = manager.ensure_profile_structure("owner")

    assert root == training_env / "voice" / "profiles" / "owner"
    for subdir in PROFILE_SUBDIRS:
        assert (root / subdir).is_dir()


def test_recorder_writes_wav_from_synthetic_ring_buffer(training_env):
    from nucleo.audio.ring_buffer import RingBuffer
    from nucleo.audio.training import TrainingRecorder

    rb = RingBuffer(capacity=32)
    recorder = TrainingRecorder(ring_buffer=rb)
    out = training_env / "voice" / "profiles" / "owner" / "positive" / "sample.wav"
    recorder.start_capture(out)
    rb.push(pcm_sine(256), timestamp=time.monotonic(), sample_rate=16000, channels=1)
    rb.push(pcm_sine(256), timestamp=time.monotonic(), sample_rate=16000, channels=1)
    result = recorder.stop_capture()

    assert out.exists()
    assert result.frames_written == 2
    assert result.bytes_written > 0


def test_recorder_preserves_sample_rate(training_env):
    from nucleo.audio.ring_buffer import RingBuffer
    from nucleo.audio.training import TrainingRecorder

    rb = RingBuffer(capacity=8)
    recorder = TrainingRecorder(ring_buffer=rb)
    out = training_env / "sample_22050.wav"
    recorder.start_capture(out)
    rb.push(pcm_sine(300, sample_rate=22050), timestamp=time.monotonic(), sample_rate=22050, channels=1)
    recorder.stop_capture()

    with wave.open(str(out), "rb") as wf:
        assert wf.getframerate() == 22050


def test_validator_duration(training_env):
    from nucleo.audio.training import SampleValidator

    path = write_wav(training_env / "duration.wav", pcm_sine(500))
    result = SampleValidator().validate(path)

    assert 490 <= result.duration_ms <= 510
    assert result.accepted


def test_validator_rms(training_env):
    from nucleo.audio.training import SampleValidator

    path = write_wav(training_env / "rms.wav", pcm_constant(value=3277))
    result = SampleValidator().validate(path)

    assert 0.09 <= result.rms <= 0.11


def test_validator_peak(training_env):
    from nucleo.audio.training import SampleValidator

    path = write_wav(training_env / "peak.wav", pcm_constant(value=8192))
    result = SampleValidator().validate(path)

    assert 0.24 <= result.peak <= 0.26


def test_validator_detects_clipping(training_env):
    from nucleo.audio.training import SampleValidator, ValidationStatus

    path = write_wav(training_env / "clip.wav", pcm_constant(value=32767))
    result = SampleValidator().validate(path)

    assert "clipping_detected" in result.warnings
    assert result.status in {ValidationStatus.WARNING.value, ValidationStatus.REJECTED.value}


def test_validator_rejects_silence(training_env):
    from nucleo.audio.training import SampleValidator, ValidationStatus

    path = write_wav(training_env / "silence.wav", bytes(16000))
    result = SampleValidator().validate(path)

    assert result.status == ValidationStatus.REJECTED.value
    assert "silence_or_too_quiet" in result.reasons


def test_validator_snr(training_env):
    from nucleo.audio.training import SampleValidator

    path = write_wav(training_env / "snr.wav", pcm_constant(value=3000))
    result = SampleValidator().validate(path, noise_floor_db=-60.0)

    assert result.snr_db > 15.0
    assert result.noise_floor_db == -60.0


def test_validator_sha256(training_env):
    from nucleo.audio.training import SampleValidator

    path = write_wav(training_env / "hash.wav", pcm_sine(300))
    validator = SampleValidator()
    result = validator.validate(path)

    assert result.sha256 == validator.sha256(path)
    assert len(result.sha256) == 64


def test_register_sample_in_sqlite(training_env):
    from nucleo.audio.training import AudioSample, DatasetManager

    manager = DatasetManager()
    manager.create_profile("owner")
    sample = manager.register_sample(AudioSample(filepath=str(training_env / "a.wav"), sha256="abc", duration_ms=500))

    assert sample.id is not None


def test_read_sample_from_sqlite(training_env):
    from nucleo.audio.training import AudioSample, DatasetManager

    manager = DatasetManager()
    manager.create_profile("owner")
    sample = manager.register_sample(AudioSample(filepath=str(training_env / "b.wav"), sha256="def", duration_ms=500))
    loaded = manager.get_sample(sample.id)

    assert loaded is not None
    assert loaded.sha256 == "def"
    assert loaded.filepath.endswith("b.wav")


def test_categories_filter(training_env):
    from nucleo.audio.training import AudioSample, DatasetManager

    manager = DatasetManager()
    manager.create_profile("owner")
    manager.register_sample(AudioSample(filepath=str(training_env / "pos.wav"), category="positive", sha256="pos"))
    manager.register_sample(AudioSample(filepath=str(training_env / "neg.wav"), category="negative", sha256="neg"))

    negatives = manager.list_samples(category="negative")
    assert len(negatives) == 1
    assert negatives[0].category == "negative"


def test_duplicate_detection(training_env):
    from nucleo.audio.training import AudioSample, DatasetManager

    manager = DatasetManager()
    manager.create_profile("owner")
    manager.register_sample(AudioSample(filepath=str(training_env / "one.wav"), sha256="same"))

    duplicate = manager.find_duplicate("same", profile_id="owner")
    assert duplicate is not None
    assert duplicate.sha256 == "same"


def test_cancel_session(training_env):
    from nucleo.audio.training import TrainingSessionManager, TrainingSessionStatus

    manager = TrainingSessionManager(record_memory=False)
    session = manager.create_session()
    cancelled = manager.cancel(session.id, reason="test")

    assert cancelled.status == TrainingSessionStatus.CANCELLED.value
    assert cancelled.finished_at is not None


def test_recover_failed_session(training_env):
    from nucleo.audio.training import TrainingSessionManager, TrainingSessionStatus

    manager = TrainingSessionManager(record_memory=False)
    session = manager.create_session()
    failed = manager.fail(session.id, reason="synthetic failure")
    recovered = manager.recover_failed_session(failed.id)

    assert recovered.status == TrainingSessionStatus.CREATED.value
    assert recovered.finished_at is None
    assert "recovered_from_failed_at" in recovered.metadata


def test_gitignore_private_voice_data():
    text = Path(".gitignore").read_text()

    assert "/data/voice/" in text
    assert "*.wav" in text
    assert "*.onnx" in text


def test_recorder_does_not_open_devices(training_env, monkeypatch):
    from nucleo.audio.ring_buffer import RingBuffer
    from nucleo.audio.training import TrainingRecorder

    real_import = builtins.__import__

    def guarded_import(name, *args, **kwargs):
        if name in {"pyaudio", "speech_recognition"}:
            raise AssertionError(f"Recorder must not import {name}")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", guarded_import)
    rb = RingBuffer(capacity=8)
    recorder = TrainingRecorder(ring_buffer=rb)
    out = training_env / "no_device.wav"
    recorder.start_capture(out)
    rb.push(pcm_sine(300), timestamp=time.monotonic(), sample_rate=16000, channels=1)
    result = recorder.stop_capture()

    assert result.frames_written == 1
    assert out.exists()


def test_session_counts_after_sample_registration(training_env):
    from nucleo.audio.training import AudioSample, DatasetManager, TrainingSessionManager

    dataset = DatasetManager()
    sessions = TrainingSessionManager(dataset_manager=dataset, record_memory=False)
    session = sessions.create_session()
    dataset.register_sample(AudioSample(filepath=str(training_env / "ok.wav"), training_session_id=session.id, accepted=True, validation_status="ACCEPTED"))
    dataset.register_sample(AudioSample(filepath=str(training_env / "bad.wav"), training_session_id=session.id, accepted=False, validation_status="REJECTED"))
    refreshed = sessions.refresh_counts(session.id)

    assert refreshed.sample_count == 2
    assert refreshed.accepted_count == 1
    assert refreshed.rejected_count == 1
