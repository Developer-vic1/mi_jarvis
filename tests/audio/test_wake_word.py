"""Tests del Bloque 5: Wake Word Engine."""

from __future__ import annotations

import array
import builtins
import math
import time
import wave
from pathlib import Path

import pytest


@pytest.fixture(autouse=True)
def wake_env(tmp_path, monkeypatch):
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


class FakeWakeBackend:
    backend_name = "fake"
    is_available = True

    def __init__(self, scores=None):
        self.scores = list(scores or [])
        self.calls = 0

    def predict(self, pcm: bytes, sample_rate: int = 16000):
        self.calls += 1
        if self.scores:
            score = self.scores.pop(0)
        else:
            samples = array.array("h")
            samples.frombytes(pcm[:2] if len(pcm) >= 2 else b"\x00\x00")
            score = 0.95 if samples and samples[0] > 1000 else 0.05
        return "hey jarvis", score, {"calls": self.calls}


class RejectingVerifier:
    threshold = 0.8

    def verify(self, pcm: bytes, sample_rate: int = 16000, profile_id: str = "owner"):
        from nucleo.audio.wake_word import SpeakerVerificationResult
        return SpeakerVerificationResult(score=0.2, accepted=False, threshold=self.threshold, backend="fake")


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


def test_wake_detection_typing_and_threshold():
    from nucleo.audio.wake_word import ModelRegistry, WakeDetection, WakeWordDetector

    registry = ModelRegistry()
    model = registry.ensure_base_model("owner")
    detector = WakeWordDetector(registry=registry, model=model, backend=FakeWakeBackend([0.91]), threshold=0.7)
    detection = detector.process_pcm(pcm_with_marker(1234), sample_rate=16000)

    assert isinstance(detection, WakeDetection)
    assert detection.detected is True
    assert detection.phrase == "hey jarvis"
    assert detection.score == 0.91
    assert detection.threshold == 0.7
    assert detection.model_id
    assert detection.latency_ms >= 0.0


def test_detector_rejects_below_threshold():
    from nucleo.audio.wake_word import ModelRegistry, WakeWordDetector

    registry = ModelRegistry()
    model = registry.ensure_base_model("owner")
    detector = WakeWordDetector(registry=registry, model=model, backend=FakeWakeBackend([0.2]), threshold=0.7)

    assert detector.process_pcm(pcm_with_marker(1234)).detected is False


def test_speaker_verifier_can_reject_detection():
    from nucleo.audio.wake_word import ModelRegistry, WakeWordDetector

    registry = ModelRegistry()
    model = registry.ensure_base_model("owner")
    detector = WakeWordDetector(
        registry=registry,
        model=model,
        backend=FakeWakeBackend([0.99]),
        threshold=0.7,
        speaker_verifier=RejectingVerifier(),
    )
    detection = detector.process_pcm(pcm_with_marker(1234))

    assert detection.detected is False
    assert detection.verifier_score == 0.2
    assert detection.verifier_accepted is False


def test_openwakeword_missing_is_graceful():
    from nucleo.audio.wake_word import ModelRegistry, WakeWordDetector

    registry = ModelRegistry()
    model = registry.ensure_base_model("owner")
    detector = WakeWordDetector(registry=registry, model=model)
    detection = detector.process_pcm(pcm_with_marker(1234))

    assert detector.backend_name in {"openwakeword", "unavailable"}
    if not detector.is_available:
        assert detection.detected is False


def test_model_registry_persists_and_does_not_replace_active():
    from nucleo.audio.wake_word import ModelRegistry, WakeWordModelRecord

    registry = ModelRegistry()
    first = registry.register_model(WakeWordModelRecord(name="first", backend="fake", format="onnx", threshold=0.5), activate=True)
    second = registry.register_model(WakeWordModelRecord(name="second", backend="fake", format="onnx", threshold=0.8), activate=False)

    active = registry.get_active_model("owner")
    assert active.id == first.id
    assert second.enabled is False
    assert len(registry.list_models("owner")) == 2


def test_model_registry_can_change_active_explicitly():
    from nucleo.audio.wake_word import ModelRegistry, WakeWordModelRecord

    registry = ModelRegistry()
    first = registry.register_model(WakeWordModelRecord(name="first", backend="fake", format="onnx"), activate=True)
    second = registry.register_model(WakeWordModelRecord(name="second", backend="fake", format="onnx"), activate=False)
    active = registry.set_active_model(second.id, profile_id="owner")

    assert active.id == second.id
    assert registry.get_active_model("owner").id == second.id
    assert registry.get_model(first.id).enabled is False


def test_model_registry_schema_v6_columns_exist():
    from nucleo.memoria.database import db

    with db.connection() as conn:
        cols = {row[1] for row in conn.execute("PRAGMA table_info(wakeword_models)").fetchall()}

    for col in ["backend", "phrase", "source_session_id", "false_accepts_per_hour", "last_evaluated_at"]:
        assert col in cols


def test_worker_consumes_ring_buffer_without_hardware_and_emits_events():
    from eventos.bus import bus
    from nucleo.audio.ring_buffer import AudioFrame, RingBuffer
    from nucleo.audio.wake_word import ModelRegistry, WakeWordDetector, WakeWordWorker

    events = []
    bus.suscribir("wake.detected", lambda e, d: events.append((e, d)))
    registry = ModelRegistry()
    model = registry.ensure_base_model("owner")
    detector = WakeWordDetector(registry=registry, model=model, backend=FakeWakeBackend([0.95]), threshold=0.7)
    rb = RingBuffer(capacity=8)
    worker = WakeWordWorker(ring_buffer=rb, detector=detector, require_vad_speech=False)
    frame = AudioFrame(data=pcm_with_marker(1234), timestamp=time.monotonic(), sequence=1, sample_rate=16000, channels=1)

    detection = worker.process_frame(frame)

    assert detection.detected is True
    assert events and events[0][0] == "wake.detected"


def test_worker_score_is_throttled():
    from eventos.bus import bus
    from nucleo.audio.ring_buffer import AudioFrame, RingBuffer
    from nucleo.audio.wake_word import ModelRegistry, WakeWordDetector, WakeWordWorker

    scores = []
    bus.suscribir("wake.score", lambda e, d: scores.append(d))
    registry = ModelRegistry()
    model = registry.ensure_base_model("owner")
    detector = WakeWordDetector(registry=registry, model=model, backend=FakeWakeBackend([0.1, 0.2, 0.3]), threshold=0.7)
    worker = WakeWordWorker(ring_buffer=RingBuffer(), detector=detector, require_vad_speech=False, score_emit_interval_s=60.0)
    frame = AudioFrame(data=pcm_with_marker(0), timestamp=time.monotonic(), sequence=1, sample_rate=16000, channels=1)

    worker.process_frame(frame)
    worker.process_frame(frame)
    worker.process_frame(frame)

    assert len(scores) == 1


def test_evaluator_computes_metrics_from_dataset(wake_env):
    from nucleo.audio.training import AudioSample, DatasetManager
    from nucleo.audio.wake_word import ModelRegistry, WakeWordDetector, WakeWordEvaluator

    dataset = DatasetManager()
    registry = ModelRegistry()
    model = registry.register_model(
        registry.ensure_base_model("owner"),
        activate=False,
    ) if False else registry.ensure_base_model("owner")
    detector = WakeWordDetector(registry=registry, model=model, backend=FakeWakeBackend(), threshold=0.7)

    paths = {
        "positive": write_wav(wake_env / "voice" / "profiles" / "owner" / "positive" / "p.wav", pcm_with_marker(2000, duration_ms=80)),
        "validation": write_wav(wake_env / "voice" / "profiles" / "owner" / "validation" / "v.wav", pcm_with_marker(2000, duration_ms=80)),
        "negative": write_wav(wake_env / "voice" / "profiles" / "owner" / "negative" / "n.wav", pcm_with_marker(0, duration_ms=80, amplitude=0)),
        "hard_negative": write_wav(wake_env / "voice" / "profiles" / "owner" / "hard_negative" / "h.wav", pcm_with_marker(0, duration_ms=80, amplitude=0)),
    }
    for category, path in paths.items():
        dataset.register_sample(AudioSample(filepath=str(path), category=category, sha256=category, accepted=True, validation_status="ACCEPTED", duration_ms=400))

    result = WakeWordEvaluator(dataset_manager=dataset, detector=detector, registry=registry).evaluate("owner")

    assert result.sample_count == 4
    assert result.true_positives == 2
    assert result.true_negatives == 2
    assert result.false_positives == 0
    assert result.false_negatives == 0
    assert result.precision == 1.0
    assert result.recall == 1.0
    assert result.false_accepts_per_hour == 0.0


def test_evaluator_updates_registry_metrics(wake_env):
    from nucleo.audio.training import AudioSample, DatasetManager
    from nucleo.audio.wake_word import ModelRegistry, WakeWordDetector, WakeWordEvaluator, WakeWordModelRecord

    dataset = DatasetManager()
    registry = ModelRegistry()
    model = registry.register_model(WakeWordModelRecord(name="eval", backend="fake", format="onnx", threshold=0.7), activate=False)
    detector = WakeWordDetector(registry=registry, model=model, backend=FakeWakeBackend(), threshold=0.7)
    path = write_wav(wake_env / "voice" / "profiles" / "owner" / "positive" / "p.wav", pcm_with_marker(2000, duration_ms=80))
    dataset.register_sample(AudioSample(filepath=str(path), category="positive", sha256="p", accepted=True, validation_status="ACCEPTED", duration_ms=400))

    result = WakeWordEvaluator(dataset_manager=dataset, detector=detector, registry=registry).evaluate("owner", update_registry=True)
    updated = registry.get_model(model.id)

    assert result.true_positives == 1
    assert updated.precision == 1.0
    assert updated.recall == 1.0


def test_no_new_microphone_stream_imports(monkeypatch):
    real_import = builtins.__import__

    def guarded_import(name, *args, **kwargs):
        if name in {"pyaudio", "speech_recognition"}:
            raise AssertionError(f"Wake Word Engine must not import {name}")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", guarded_import)
    from nucleo.audio.wake_word import ModelRegistry, WakeWordDetector

    registry = ModelRegistry()
    model = registry.ensure_base_model("owner")
    detector = WakeWordDetector(registry=registry, model=model, backend=FakeWakeBackend([0.8]), threshold=0.7)

    assert detector.process_pcm(pcm_with_marker(2000)).detected is True


class FakeEngine:
    def __init__(self, running=False):
        from nucleo.audio.ring_buffer import RingBuffer
        self.ring_buffer = RingBuffer(capacity=8)
        self.is_running = running
        self.started = False

    def start(self):
        self.started = True
        self.is_running = True
        return True


def test_discover_openwakeword_base_model_real_installation():
    pytest.importorskip("openwakeword")
    from nucleo.audio.wake_word import discover_openwakeword_base_model

    path, name = discover_openwakeword_base_model()

    assert "jarvis" in name.lower()
    assert Path(path).exists()
    assert path.endswith(".onnx")


def test_runtime_connects_worker_to_audio_engine_controlled():
    from nucleo.audio.wake_word import ModelRegistry, WakeWordDetector, WakeWordRuntime

    engine = FakeEngine(running=False)
    registry = ModelRegistry()
    model = registry.ensure_base_model("owner")
    detector = WakeWordDetector(registry=registry, model=model, backend=FakeWakeBackend([0.8]), threshold=0.7)
    runtime = WakeWordRuntime(audio_engine=engine, detector=detector)

    assert runtime.start(start_engine=False) is False
    assert engine.started is False
    assert runtime.start(start_engine=True, require_vad_speech=False) is True
    state = runtime.state()
    runtime.stop()

    assert engine.started is True
    assert state.engine_running is True
    assert state.running is True
    assert state.backend == "fake"


def test_threshold_sweep_reports_each_threshold(wake_env):
    from nucleo.audio.training import AudioSample, DatasetManager
    from nucleo.audio.wake_word import ModelRegistry, WakeWordDetector, WakeWordEvaluator

    dataset = DatasetManager()
    registry = ModelRegistry()
    model = registry.ensure_base_model("owner")
    detector = WakeWordDetector(registry=registry, model=model, backend=FakeWakeBackend(), threshold=0.7)
    p = write_wav(wake_env / "voice" / "profiles" / "owner" / "positive" / "p.wav", pcm_with_marker(2000, duration_ms=80))
    n = write_wav(wake_env / "voice" / "profiles" / "owner" / "negative" / "n.wav", pcm_with_marker(0, duration_ms=80, amplitude=0))
    dataset.register_sample(AudioSample(filepath=str(p), category="positive", sha256="p2", accepted=True, validation_status="ACCEPTED", duration_ms=400))
    dataset.register_sample(AudioSample(filepath=str(n), category="negative", sha256="n2", accepted=True, validation_status="ACCEPTED", duration_ms=400))

    results = WakeWordEvaluator(dataset_manager=dataset, detector=detector, registry=registry).sweep_thresholds("owner", start=0.5, stop=0.7, step=0.1)

    assert [r.threshold for r in results] == [0.5, 0.6, 0.7]
    assert all(r.sample_count == 2 for r in results)


def test_cli_owner_protocol_does_not_start_recording(wake_env):
    import os
    import subprocess
    import sys

    env = dict(os.environ)
    env["JARVIS_DATA_DIR"] = str(wake_env)
    completed = subprocess.run(
        [sys.executable, "scripts/test_wake_word.py", "owner-protocol", "--profile", "owner"],
        cwd=str(Path(__file__).resolve().parents[2]),
        env=env,
        text=True,
        capture_output=True,
        check=True,
    )

    assert '"automatic_recording_started": false' in completed.stdout
    assert "positive_jarvis" in completed.stdout


def test_detector_resamples_non_16khz_input():
    from nucleo.audio.wake_word import ModelRegistry, WakeWordDetector

    class CapturingBackend(FakeWakeBackend):
        def __init__(self):
            super().__init__([0.8])
            self.sample_rates = []

        def predict(self, pcm: bytes, sample_rate: int = 16000):
            self.sample_rates.append(sample_rate)
            return super().predict(pcm, sample_rate)

    backend = CapturingBackend()
    registry = ModelRegistry()
    model = registry.ensure_base_model("owner")
    detector = WakeWordDetector(registry=registry, model=model, backend=backend, threshold=0.7)
    detection = detector.process_pcm(pcm_with_marker(2000, sample_rate=44100), sample_rate=44100)

    assert detection.detected is True
    assert backend.sample_rates == [16000]
    assert detection.metadata["resampled"] is True
    assert detection.metadata["input_sample_rate"] == 44100



def test_threshold_sweep_runs_inference_once_per_sample_not_per_threshold(wake_env):
    from nucleo.audio.training import AudioSample, DatasetManager
    from nucleo.audio.wake_word import ModelRegistry, WakeWordDetector, WakeWordEvaluator

    dataset = DatasetManager()
    registry = ModelRegistry()
    model = registry.ensure_base_model("owner")
    backend = FakeWakeBackend([0.8, 0.1])
    detector = WakeWordDetector(registry=registry, model=model, backend=backend, threshold=0.7)
    p = write_wav(wake_env / "voice" / "profiles" / "owner" / "positive" / "p_cached.wav", pcm_with_marker(2000))
    n = write_wav(wake_env / "voice" / "profiles" / "owner" / "negative" / "n_cached.wav", pcm_with_marker(0))
    dataset.register_sample(AudioSample(filepath=str(p), category="positive", sha256="p_cached", accepted=True, validation_status="ACCEPTED", duration_ms=400))
    dataset.register_sample(AudioSample(filepath=str(n), category="negative", sha256="n_cached", accepted=True, validation_status="ACCEPTED", duration_ms=400))

    results = WakeWordEvaluator(dataset_manager=dataset, detector=detector, registry=registry).sweep_thresholds(
        "owner", start=0.1, stop=1.0, step=0.05
    )

    assert backend.calls == 10
    assert len(results) == 19
    assert all(result.sample_count == 2 for result in results)


def test_sweep_cached_scores_metrics_are_correct(wake_env):
    from nucleo.audio.wake_word import ModelRegistry, WakeWordDetector, WakeWordEvaluator, ScoredSample

    registry = ModelRegistry()
    model = registry.ensure_base_model("owner")
    detector = WakeWordDetector(registry=registry, model=model, backend=FakeWakeBackend(), threshold=0.5)
    evaluator = WakeWordEvaluator(detector=detector)
    scored = [
        ScoredSample(1, 10, "positive", True, 0.9, True, 0.5, 1.0, 1000, "p.wav"),
        ScoredSample(2, 10, "positive", True, 0.2, False, 0.5, 2.0, 1000, "p2.wav"),
        ScoredSample(3, 10, "negative", False, 0.7, True, 0.5, 3.0, 1000, "n.wav"),
        ScoredSample(4, 10, "negative", False, 0.1, False, 0.5, 4.0, 1000, "n2.wav"),
    ]

    result = evaluator.evaluate_scored("owner", scored, threshold=0.5)

    assert result.true_positives == 1
    assert result.false_negatives == 1
    assert result.false_positives == 1
    assert result.true_negatives == 1
    assert result.precision == 0.5
    assert result.recall == 0.5
    assert result.false_accepts_per_hour == 1800.0


def test_openwakeword_selects_cpu_provider_when_cuda_unavailable():
    from nucleo.audio.wake_word.detector import OpenWakeWordBackend

    assert OpenWakeWordBackend._select_onnx_providers(["AzureExecutionProvider", "CPUExecutionProvider"]) == ["CPUExecutionProvider"]



def test_offline_evaluator_streaming_matches_runtime_chunking(wake_env):
    from nucleo.audio.wake_word import ModelRegistry, WakeWordDetector
    from nucleo.audio.wake_word.detector import OPENWAKEWORD_CHUNK_SAMPLES

    pcm = pcm_with_marker(2000, duration_ms=240)
    chunks = WakeWordDetector._chunk_pcm16(pcm, OPENWAKEWORD_CHUNK_SAMPLES)
    registry = ModelRegistry()
    model = registry.ensure_base_model("owner")

    runtime_backend = FakeWakeBackend([0.1, 0.64, 0.22])
    runtime_detector = WakeWordDetector(registry=registry, model=model, backend=runtime_backend, threshold=0.7)
    runtime_detector.reset_backend_state()
    runtime_scores = [runtime_detector.process_pcm(chunk, sample_rate=16000).score for chunk in chunks]

    offline_backend = FakeWakeBackend([0.1, 0.64, 0.22])
    offline_detector = WakeWordDetector(registry=registry, model=model, backend=offline_backend, threshold=0.7)
    offline = offline_detector.process_pcm_streaming(pcm, sample_rate=16000, include_timeline=True)

    assert offline.score == max(runtime_scores)
    assert offline.metadata["num_chunks"] == len(chunks)
    assert offline.metadata["chunk_samples"] == 1280
    assert offline.metadata["chunk_duration_ms"] == 80.0
    assert offline.metadata["timeline"][1]["score"] == 0.64


def test_detector_state_resets_between_offline_samples(wake_env):
    from nucleo.audio.training import AudioSample, DatasetManager
    from nucleo.audio.wake_word import ModelRegistry, WakeWordDetector, WakeWordEvaluator

    class StatefulBackend:
        backend_name = "fake"
        is_available = True
        def __init__(self):
            self.state = 0
            self.reset_calls = 0
        def reset(self):
            self.state = 0
            self.reset_calls += 1
        def predict(self, pcm, sample_rate=16000):
            self.state += 1
            return "hey jarvis", 0.9 if self.state == 2 else 0.1, {"selected_key": "hey_jarvis", "prediction_keys": ["hey_jarvis"]}

    dataset = DatasetManager()
    p1 = write_wav(wake_env / "voice" / "profiles" / "owner" / "positive" / "reset_a.wav", pcm_with_marker(2000, duration_ms=160))
    p2 = write_wav(wake_env / "voice" / "profiles" / "owner" / "positive" / "reset_b.wav", pcm_with_marker(2000, duration_ms=160))
    dataset.register_sample(AudioSample(filepath=str(p1), category="positive", sha256="reset-a", accepted=True, validation_status="ACCEPTED"))
    dataset.register_sample(AudioSample(filepath=str(p2), category="positive", sha256="reset-b", accepted=True, validation_status="ACCEPTED"))
    backend = StatefulBackend()
    registry = ModelRegistry()
    detector = WakeWordDetector(registry=registry, model=registry.ensure_base_model("owner"), backend=backend, threshold=0.7)
    scored, _ = WakeWordEvaluator(dataset_manager=dataset, detector=detector).score_samples(dataset.list_samples(profile_id="owner"))

    assert [sample.score for sample in scored] == [0.9, 0.9]
    assert backend.reset_calls >= 4


def test_offline_evaluator_preserves_max_score_per_sample(wake_env):
    from nucleo.audio.training import AudioSample, DatasetManager
    from nucleo.audio.wake_word import ModelRegistry, WakeWordDetector, WakeWordEvaluator

    dataset = DatasetManager()
    path = write_wav(wake_env / "voice" / "profiles" / "owner" / "positive" / "max.wav", pcm_with_marker(2000, duration_ms=240))
    sample = dataset.register_sample(AudioSample(filepath=str(path), category="positive", sha256="max-score", accepted=True, validation_status="ACCEPTED"))
    registry = ModelRegistry()
    detector = WakeWordDetector(registry=registry, model=registry.ensure_base_model("owner"), backend=FakeWakeBackend([0.01, 0.91, 0.3]), threshold=0.7)
    scored, _ = WakeWordEvaluator(dataset_manager=dataset, detector=detector).score_samples([sample], include_timeline=True)

    assert scored[0].score == 0.91
    assert scored[0].mean_score == pytest.approx((0.01 + 0.91 + 0.3) / 3, abs=1e-5)
    assert scored[0].max_score_chunk == 2


def test_openwakeword_output_key_prefers_hey_jarvis_over_other_scores():
    from nucleo.audio.wake_word.detector import OpenWakeWordBackend
    from nucleo.audio.wake_word.registry import WakeWordModelRecord

    backend = OpenWakeWordBackend.__new__(OpenWakeWordBackend)
    backend.record = WakeWordModelRecord(name="hey_jarvis", phrase="hey jarvis")
    backend.selected_key = "hey_jarvis"

    phrase, score, key = backend._score_for_target({"alexa": 0.99, "hey_jarvis": 0.42})

    assert key == "hey_jarvis"
    assert phrase == "hey jarvis"
    assert score == 0.42


def test_score_info_distribution_and_sample_inspection_cli(wake_env):
    import importlib.util
    from nucleo.audio.training import AudioSample, DatasetManager, TrainingSessionManager

    dataset = DatasetManager()
    sessions = TrainingSessionManager(dataset_manager=dataset, record_memory=False)
    session = sessions.create_session(profile_id="owner", microphone_uid="mic")
    session = sessions.start_calibration(session.id)
    session = sessions.start_recording(session.id)
    session = sessions.start_validation(session.id)
    session = sessions.mark_ready(session.id)
    p = write_wav(dataset.category_dir("owner", "positive") / "cli_p.wav", pcm_with_marker(2000))
    n = write_wav(dataset.category_dir("owner", "negative") / "cli_n.wav", pcm_with_marker(0))
    ps = dataset.register_sample(AudioSample(profile_id="owner", training_session_id=session.id, filepath=str(p), category="positive", sha256="cli-p", accepted=True, validation_status="ACCEPTED", metadata={"variant": "normal"}))
    dataset.register_sample(AudioSample(profile_id="owner", training_session_id=session.id, filepath=str(n), category="negative", sha256="cli-n", accepted=True, validation_status="ACCEPTED"))

    script_path = Path(__file__).resolve().parents[2] / "scripts" / "calibrate_owner_voice.py"
    spec = importlib.util.spec_from_file_location("calibrate_owner_voice_script", script_path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    payload = module._score_info_payload("owner", str(session.id), top=1, timeline_sample=ps.id)
    assert payload["score_distribution"]["positive"]["count"] == 1
    assert payload["top_samples"]
    assert payload["timeline"]
    inspected = module.cmd_inspect_sample(type("Args", (), {"profile": "owner", "sample": str(ps.id), "timeline": False})())
    assert inspected == 0


def test_system_voice_quality_detection(wake_env):
    from nucleo.audio.training import AudioSample, DatasetManager
    from nucleo.audio.wake_word import WakeWordEvaluator

    dataset = DatasetManager()
    quiet = write_wav(dataset.category_dir("owner", "system_voice") / "sys_quiet.wav", pcm_with_marker(0, amplitude=10))
    loud = write_wav(dataset.category_dir("owner", "system_voice") / "sys_loud.wav", pcm_with_marker(2000, amplitude=6000))
    quiet_sample = AudioSample(filepath=str(quiet), category="system_voice", sha256="sys-q", accepted=True, validation_status="ACCEPTED")
    loud_sample = AudioSample(filepath=str(loud), category="system_voice", sha256="sys-l", accepted=True, validation_status="ACCEPTED")
    evaluator = WakeWordEvaluator(dataset_manager=dataset, detector=None)

    assert evaluator.system_voice_content_present(quiet_sample) is False
    assert evaluator.system_voice_content_present(loud_sample) is True



def test_feature_extraction_shape_stable_and_resets_between_samples(wake_env):
    import numpy as np
    from types import SimpleNamespace
    from nucleo.audio.training import AudioSample, DatasetManager
    from nucleo.audio.wake_word import OpenWakeWordFeatureExtractor, WakeDetection

    class FakeDetector:
        def __init__(self):
            self.reset_calls = 0
            self.backend = SimpleNamespace(
                model=SimpleNamespace(
                    preprocessor=SimpleNamespace(feature_buffer=np.ones((20, 96), dtype=np.float32))
                )
            )
        def reset_backend_state(self):
            self.reset_calls += 1
        def process_pcm_streaming(self, *args, **kwargs):
            value = 2.0 if self.reset_calls == 0 else 3.0
            self.backend.model.preprocessor.feature_buffer = np.ones((20, 96), dtype=np.float32) * value
            return WakeDetection(False, "hey jarvis", 0.1, 0.7, "fake", 0.0, 1.0, metadata={"selected_key": "hey_jarvis"})

    dataset = DatasetManager()
    path = write_wav(wake_env / "voice" / "profiles" / "owner" / "positive" / "feat.wav", pcm_with_marker(2000, duration_ms=80))
    sample = AudioSample(filepath=str(path), category="positive", sha256="feat", accepted=True, validation_status="ACCEPTED")
    detector = FakeDetector()
    extractor = OpenWakeWordFeatureExtractor(dataset_manager=dataset, detector=detector)

    feature_a = extractor.extract_sample(sample)
    feature_b = extractor.extract_sample(sample)

    assert feature_a.embedding_dim == 288
    assert feature_a.vector.shape == (288,)
    assert feature_a.frame_count == 16
    assert detector.reset_calls >= 2
    assert feature_b.embedding_dim == feature_a.embedding_dim



def test_wake_worker_passes_frame_sample_rate_to_vad():
    from nucleo.audio.ring_buffer import AudioFrame
    from nucleo.audio.wake_word.worker import WakeWordWorker
    from nucleo.audio.processing.vad_state import VADMetrics, VADState

    class FakeVad:
        speech_threshold = 0.5
        def __init__(self):
            self.sample_rates = []
        def process_pcm(self, data, sample_rate=None):
            self.sample_rates.append(sample_rate)
            return [VADMetrics(state=VADState.SPEECH, probability=0.9)]
        def reset(self):
            pass

    class FakeDetector:
        backend_name = "fake"
        def process_pcm(self, data, sample_rate=None):
            from nucleo.audio.wake_word.detector import WakeDetection
            return WakeDetection(False, "jarvis", 0.1, 0.5, "fake", 0.0, 1.0, backend="fake")

    vad = FakeVad()
    worker = WakeWordWorker(ring_buffer=None, detector=FakeDetector(), vad_processor=vad, require_vad_speech=True)
    worker.process_frame(AudioFrame(b"\0" * 2048, 1.0, 1, 44100, 1))
    assert vad.sample_rates == [44100]
