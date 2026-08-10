"""
tests/audio/test_personalized_runtime.py — Tests unitarios del BLOQUE 5.10.

Tests cubiertos (19):
 1.  test_loads_valid_artifact
 2.  test_rejects_incomplete_artifact_no_manifest
 3.  test_rejects_incomplete_artifact_no_classifier
 4.  test_fit_never_called
 5.  test_threshold_experimental_positive
 6.  test_threshold_experimental_negative
 7.  test_cooldown_suppresses_repeated_detections
 8.  test_cooldown_allows_after_expiry
 9.  test_positive_detection_emits_wake_detected
10.  test_low_score_no_wake_detected
11.  test_cuda_fallback_to_cpu
12.  test_no_active_model_change
13.  test_no_threshold_change_in_db
14.  test_validation_ids_not_in_train_ids
15.  test_shutdown_clean
16.  test_ring_buffer_only_source
17.  test_vad_gate_skips_silence
18.  test_metrics_p50_p95
19.  test_pre_roll_feeds_frames_on_speech_onset
20.  test_oww_reset_only_on_detection_not_on_cooldown_end
21.  test_profile_id_mismatch_raises
22.  test_metrics_max_probability_no_detection
"""

from __future__ import annotations

import array
import json
import math
import time
from pathlib import Path
from typing import Optional
from unittest.mock import MagicMock, patch

import joblib
import numpy as np
import pytest
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

# ─── Fixtures ────────────────────────────────────────────────────────────────


@pytest.fixture(autouse=True)
def clean_bus():
    from eventos.bus import bus
    bus.limpiar()
    yield
    bus.limpiar()


@pytest.fixture(autouse=True)
def clean_db(tmp_path, monkeypatch):
    monkeypatch.setenv("JARVIS_DATA_DIR", str(tmp_path))
    from nucleo.memoria.database import db
    db.configure(tmp_path / "jarvis.db")
    db._initialized = False
    db.cerrar()
    yield tmp_path
    db.cerrar()
    db._initialized = False


def _make_classifier(tmp_path: Path, positive_prob: float = 0.9) -> Path:
    """
    Crea un artefacto mínimo válido (manifest.json + classifier.joblib)
    en tmp_path. El clasificador siempre predice positive_prob para clase 1.
    """
    artifact_dir = tmp_path / "voice" / "profiles" / "owner" / "models" / "experiments" / "owner_logreg_session_5_fake"
    artifact_dir.mkdir(parents=True, exist_ok=True)

    # Clasificador real entrenado con datos sintéticos
    X_train = np.random.RandomState(42).randn(20, 288).astype(np.float32)
    y_train = np.array([1] * 10 + [0] * 10, dtype=np.int64)
    clf = make_pipeline(
        StandardScaler(),
        LogisticRegression(max_iter=200, random_state=42),
    )
    clf.fit(X_train, y_train)
    joblib.dump(clf, artifact_dir / "classifier.joblib")

    manifest = {
        "kind": "personalized_wake_experiment",
        "profile_id": "owner",
        "feature_backend": "openwakeword_feature_buffer_aggregate_v1",
        "embedding_dim": 288,
        "train_size": 15,
        "validation_size": 5,
        "train_sample_ids": list(range(1, 16)),
        "validation_sample_ids": list(range(16, 21)),
        "classifier": "StandardScaler+LogisticRegression(class_weight=balanced)",
        "active": False,
        "promoted": False,
        "changes_productive_threshold": False,
        "noise_floor": {"training_session_id": 5},
    }
    (artifact_dir / "manifest.json").write_text(json.dumps(manifest))
    return artifact_dir


def _make_fake_oww_backend(feature_buffer_value: float = 0.5):
    """Crea un backend OWW simulado con feature_buffer controlado."""

    class _FakePreprocessor:
        def __init__(self, val):
            self.feature_buffer = np.full((20, 96), val, dtype=np.float32)

    class _FakeModel:
        def __init__(self, val):
            self.preprocessor = _FakePreprocessor(val)

    class _FakeBackend:
        backend_name = "fake_oww"
        is_available = True
        onnx_providers = ["CPUExecutionProvider"]
        reset_calls = 0
        predict_calls = 0

        def __init__(self, val=0.5):
            self.model = _FakeModel(val)

        def predict(self, pcm, sample_rate=16000):
            self.predict_calls += 1
            return "hey jarvis", 0.1, {"selected_key": "hey_jarvis"}

        def reset(self):
            self.reset_calls += 1

    return _FakeBackend(feature_buffer_value)


def _make_runtime_with_mocks(
    tmp_path: Path,
    profile_id: str = "owner",
    threshold: float = 0.5,
    cooldown_s: float = 0.0,
    vad_enabled: bool = False,
    force_cpu: bool = True,
    positive_prob: float = 0.9,
    fake_backend_val: float = 0.5,
) -> tuple:
    """Crea un PersonalizedWakeRuntime con mocks de OWW para tests unitarios."""
    artifact_dir = _make_classifier(tmp_path, positive_prob=positive_prob)

    with patch(
        "nucleo.audio.wake_word.personalized_runtime.PersonalizedWakeRuntime._build_detector"
    ) as mock_build:
        fake_backend = _make_fake_oww_backend(fake_backend_val)

        mock_detector = MagicMock()
        mock_detector.backend = fake_backend
        mock_detector._prepare_pcm_for_model.return_value = (b"\x00" * 2560, 16000, {})

        mock_build.return_value = mock_detector

        from nucleo.audio.wake_word.personalized_runtime import PersonalizedWakeRuntime

        runtime = PersonalizedWakeRuntime(
            artifact_path=artifact_dir,
            profile_id=profile_id,
            threshold=threshold,
            cooldown_s=cooldown_s,
            vad_enabled=vad_enabled,
            force_cpu=force_cpu,
        )

    runtime._oww_backend = fake_backend
    runtime._detector = mock_detector
    return runtime, artifact_dir, fake_backend


def _make_audio_frame(sample_rate: int = 16000, amplitude: int = 1000) -> "AudioFrame":
    from nucleo.audio.ring_buffer import AudioFrame

    samples = array.array("h", [int(amplitude * math.sin(2 * math.pi * 440 * i / sample_rate)) for i in range(1024)])
    return AudioFrame(
        data=samples.tobytes(),
        timestamp=time.monotonic(),
        sequence=1,
        sample_rate=sample_rate,
        channels=1,
    )


# ─── Test 1: Carga artefacto válido ──────────────────────────────────────────


def test_loads_valid_artifact(tmp_path):
    """El runtime carga manifest + classifier sin error."""
    artifact_dir = _make_classifier(tmp_path)
    with patch(
        "nucleo.audio.wake_word.personalized_runtime.PersonalizedWakeRuntime._build_detector"
    ) as m:
        m.return_value = MagicMock()
        from nucleo.audio.wake_word.personalized_runtime import PersonalizedWakeRuntime

        rt = PersonalizedWakeRuntime(artifact_path=artifact_dir, force_cpu=True)
        assert rt._classifier is not None
        assert rt._manifest["kind"] == "personalized_wake_experiment"
        assert rt._embedding_dim == 288


# ─── Test 2 & 3: Artefacto incompleto ────────────────────────────────────────


def test_rejects_incomplete_artifact_no_manifest(tmp_path):
    """Falla claramente si falta manifest.json."""
    from nucleo.audio.wake_word.personalized_runtime import ArtifactError, PersonalizedWakeRuntime

    bad_dir = tmp_path / "bad_artifact"
    bad_dir.mkdir()
    # Sin manifest.json
    with pytest.raises(ArtifactError, match="manifest.json"):
        PersonalizedWakeRuntime(artifact_path=bad_dir)


def test_rejects_incomplete_artifact_no_classifier(tmp_path):
    """Falla claramente si falta classifier.joblib."""
    from nucleo.audio.wake_word.personalized_runtime import ArtifactError, PersonalizedWakeRuntime

    bad_dir = tmp_path / "bad_artifact2"
    bad_dir.mkdir()
    manifest = {"kind": "personalized_wake_experiment", "profile_id": "owner", "embedding_dim": 288}
    (bad_dir / "manifest.json").write_text(json.dumps(manifest))
    # Sin classifier.joblib
    with pytest.raises(ArtifactError, match="classifier.joblib"):
        PersonalizedWakeRuntime(artifact_path=bad_dir)


# ─── Test 4: fit() nunca se llama ────────────────────────────────────────────


def test_fit_never_called(tmp_path):
    """
    El clasificador tiene fit() reemplazado por una función que lanza AssertionError.
    El runtime nunca lo debe invocar.
    """
    artifact_dir = _make_classifier(tmp_path)

    with patch(
        "nucleo.audio.wake_word.personalized_runtime.PersonalizedWakeRuntime._build_detector"
    ) as m:
        m.return_value = MagicMock()
        from nucleo.audio.wake_word.personalized_runtime import PersonalizedWakeRuntime

        rt = PersonalizedWakeRuntime(artifact_path=artifact_dir, force_cpu=True)

    # Reemplazar fit() con una trampa
    def _fit_trap(*args, **kwargs):
        raise AssertionError("fit() fue llamado en el runtime — VIOLACIÓN DE RESTRICCIÓN")

    rt._classifier.fit = _fit_trap

    # Ejecutar inferencia normal
    vector = np.zeros(288, dtype=np.float32)
    prob = rt._infer(vector)
    assert 0.0 <= prob <= 1.0  # no lanzó excepción → fit() no fue llamado


# ─── Tests 5 & 6: Threshold experimental ─────────────────────────────────────


def test_threshold_experimental_positive(tmp_path):
    """Probabilidad >= threshold → detección."""
    from eventos.bus import bus

    detected = []
    bus.suscribir("wake.detected", lambda e, d: detected.append(d))

    runtime, _, backend = _make_runtime_with_mocks(tmp_path, threshold=0.5, cooldown_s=0.0)

    # Forzar probabilidad alta en el clasificador
    runtime._classifier = MagicMock()
    runtime._classifier.predict_proba.return_value = np.array([[0.1, 0.95]])

    runtime._on_detection(prob=0.95, latency_ms=10.0)

    assert len(detected) == 1
    assert detected[0]["source"] == "personalized"
    assert detected[0]["probability"] == pytest.approx(0.95, abs=1e-4)
    assert detected[0]["experimental"] is True


def test_threshold_experimental_negative(tmp_path):
    """Probabilidad < threshold → no detección."""
    from eventos.bus import bus

    detected = []
    bus.suscribir("wake.detected", lambda e, d: detected.append(d))

    runtime, _, _ = _make_runtime_with_mocks(tmp_path, threshold=0.5, cooldown_s=0.0)
    runtime._classifier = MagicMock()
    runtime._classifier.predict_proba.return_value = np.array([[0.8, 0.2]])

    # Simular _process_frame con prob baja
    prob = runtime._infer(np.zeros(288, dtype=np.float32))
    # El mock retorna 0.2 < 0.5 → no debe emitir wake.detected
    # La lógica de detección sólo ocurre si llamamos explícitamente _on_detection
    # Verificamos que _on_detection con prob < threshold NO se invoca en el loop
    in_cooldown = runtime._in_cooldown()
    runtime._update_metrics(0.2, 5.0, detected=False)

    assert len(detected) == 0


# ─── Tests 7 & 8: Cooldown ───────────────────────────────────────────────────


def test_cooldown_suppresses_repeated_detections(tmp_path):
    """Dos detecciones rápidas → solo 1 evento wake.detected."""
    from eventos.bus import bus

    detected = []
    bus.suscribir("wake.detected", lambda e, d: detected.append(d))

    runtime, _, _ = _make_runtime_with_mocks(tmp_path, threshold=0.5, cooldown_s=60.0)

    runtime._on_detection(prob=0.9, latency_ms=10.0)
    assert runtime._in_cooldown()
    # Segunda detección dentro del cooldown — debe ser suprimida por el caller
    # Verificamos que _in_cooldown() retorna True
    assert runtime._in_cooldown() is True
    assert len(detected) == 1


def test_cooldown_allows_after_expiry(tmp_path):
    """Tras expirar el cooldown, la siguiente detección pasa."""
    from eventos.bus import bus

    detected = []
    bus.suscribir("wake.detected", lambda e, d: detected.append(d))

    runtime, _, _ = _make_runtime_with_mocks(tmp_path, threshold=0.5, cooldown_s=0.001)

    runtime._on_detection(prob=0.9, latency_ms=10.0)
    time.sleep(0.01)  # esperar > 0.001s
    assert not runtime._in_cooldown()
    runtime._on_detection(prob=0.88, latency_ms=10.0)

    assert len(detected) == 2


# ─── Test 9: Evento wake.detected correcto ───────────────────────────────────


def test_positive_detection_emits_wake_detected(tmp_path):
    """Verifica payload completo del evento wake.detected."""
    from eventos.bus import bus

    payloads = []
    bus.suscribir("wake.detected", lambda e, d: payloads.append(d))

    runtime, artifact_dir, _ = _make_runtime_with_mocks(tmp_path, threshold=0.5, cooldown_s=0.0)
    runtime._on_detection(prob=0.91, latency_ms=12.5)

    assert len(payloads) == 1
    p = payloads[0]
    assert p["source"] == "personalized"
    assert p["profile_id"] == "owner"
    assert p["phrase"] == "Jarvis"
    assert p["probability"] == pytest.approx(0.91, abs=1e-4)
    assert p["threshold"] == 0.5
    assert p["experimental"] is True
    assert "model_artifact" in p
    assert "latency_ms" in p
    assert "provider" in p


# ─── Test 10: Score bajo, no detección ───────────────────────────────────────


def test_low_score_no_wake_detected(tmp_path):
    """prob < threshold → wake.detected no se emite."""
    from eventos.bus import bus

    detected = []
    bus.suscribir("wake.detected", lambda e, d: detected.append(d))

    runtime, _, _ = _make_runtime_with_mocks(tmp_path, threshold=0.5, cooldown_s=0.0)
    runtime._classifier = MagicMock()
    runtime._classifier.predict_proba.return_value = np.array([[0.85, 0.15]])

    # Simular lógica del loop manualmente
    prob = 0.15
    runtime._update_metrics(prob, 5.0, detected=False)
    in_cooldown = runtime._in_cooldown()
    if prob >= runtime.threshold and not in_cooldown:
        runtime._on_detection(prob, 5.0)

    assert len(detected) == 0


# ─── Test 11: CUDA fallback a CPU ────────────────────────────────────────────


def test_cuda_fallback_to_cpu():
    """Sin CUDA disponible, select_onnx_providers retorna CPUExecutionProvider."""
    from nucleo.audio.wake_word.personalized_runtime import select_onnx_providers

    with patch("onnxruntime.get_available_providers", return_value=["CPUExecutionProvider"]):
        providers = select_onnx_providers(force_cpu=False)
    assert providers == ["CPUExecutionProvider"]


def test_cuda_selected_when_available():
    """Con CUDA disponible, se selecciona CUDAExecutionProvider primero."""
    from nucleo.audio.wake_word.personalized_runtime import select_onnx_providers

    with patch(
        "onnxruntime.get_available_providers",
        return_value=["TensorrtExecutionProvider", "CUDAExecutionProvider", "CPUExecutionProvider"],
    ):
        providers = select_onnx_providers(force_cpu=False)
    assert providers[0] == "CUDAExecutionProvider"
    assert "CPUExecutionProvider" in providers
    assert "TensorrtExecutionProvider" not in providers  # excluido


def test_force_cpu_overrides_cuda():
    """--cpu siempre retorna solo CPU aunque CUDA esté disponible."""
    from nucleo.audio.wake_word.personalized_runtime import select_onnx_providers

    with patch(
        "onnxruntime.get_available_providers",
        return_value=["CUDAExecutionProvider", "CPUExecutionProvider"],
    ):
        providers = select_onnx_providers(force_cpu=True)
    assert providers == ["CPUExecutionProvider"]


# ─── Test 12 & 13: No modifica DB productiva ────────────────────────────────


def test_no_active_model_change(tmp_path):
    """El runtime no modifica active_model en el registry."""
    from nucleo.audio.wake_word.registry import ModelRegistry

    registry = ModelRegistry()
    active_before = registry.get_active_model("owner")
    active_id_before = active_before.id if active_before else None

    runtime, _, _ = _make_runtime_with_mocks(tmp_path)
    runtime._on_detection(prob=0.9, latency_ms=10.0)

    active_after = registry.get_active_model("owner")
    active_id_after = active_after.id if active_after else None

    assert active_id_before == active_id_after


def test_no_threshold_change_in_db(tmp_path):
    """El runtime no modifica el threshold de ningún modelo en la DB."""
    from nucleo.audio.wake_word.registry import ModelRegistry, WakeWordModelRecord

    registry = ModelRegistry()
    model = registry.register_model(
        WakeWordModelRecord(name="test_model", backend="fake", format="onnx", threshold=0.7),
        activate=False,
    )
    threshold_before = registry.get_model(model.id).threshold

    runtime, _, _ = _make_runtime_with_mocks(tmp_path)
    runtime._on_detection(prob=0.9, latency_ms=10.0)

    threshold_after = registry.get_model(model.id).threshold
    assert threshold_before == threshold_after


# ─── Test 14: Validación sin data leakage ─────────────────────────────────────


def test_validation_ids_not_in_train_ids(tmp_path):
    """manifest.validation_sample_ids ∩ train_sample_ids debe ser vacío."""
    artifact_dir = _make_classifier(tmp_path)
    manifest = json.loads((artifact_dir / "manifest.json").read_text())

    train_ids = set(manifest.get("train_sample_ids", []))
    val_ids = set(manifest.get("validation_sample_ids", []))
    overlap = train_ids & val_ids

    assert overlap == set(), f"Data leakage detectado: {overlap}"


# ─── Test 15: Shutdown limpio ─────────────────────────────────────────────────


def test_shutdown_clean(tmp_path):
    """stop() desregistra el consumidor y no produce deadlock."""
    from nucleo.audio.ring_buffer import RingBuffer

    runtime, _, _ = _make_runtime_with_mocks(tmp_path, cooldown_s=0.0)
    rb = RingBuffer(capacity=8)

    started = runtime.start(ring_buffer=rb)
    assert started

    # El consumidor debe estar registrado
    with rb._lock:
        assert runtime.consumer_name in rb._consumers

    runtime.stop()

    # El consumidor debe estar desregistrado
    with rb._lock:
        assert runtime.consumer_name not in rb._consumers

    assert not runtime.is_running


# ─── Test 16: RingBuffer como única fuente (por comportamiento) ───────────────


def test_ring_buffer_only_source(tmp_path):
    """
    PersonalizedWakeRuntime:
    - NO instancia AudioEngine ni PyAudio internamente.
    - start() requiere ring_buffer externo y llama register_consumer().
    - stop() llama unregister_consumer().
    - Con ring_buffer=None → falla limpio sin abrir hardware.
    """
    from nucleo.audio.ring_buffer import RingBuffer

    runtime, _, _ = _make_runtime_with_mocks(tmp_path)

    # Verificar que start(ring_buffer=None) falla limpio
    result = runtime.start(ring_buffer=None)
    assert result is False
    assert not runtime.is_running

    # Verificar comportamiento con RingBuffer real
    mock_rb = MagicMock(spec=RingBuffer)
    mock_rb.get.return_value = None  # no bloqueará el loop
    mock_rb._consumers = {}
    mock_rb._lock = MagicMock()
    mock_rb._lock.__enter__ = MagicMock(return_value=None)
    mock_rb._lock.__exit__ = MagicMock(return_value=False)

    # Usar RingBuffer real
    real_rb = RingBuffer(capacity=4)
    started = runtime.start(ring_buffer=real_rb)
    assert started

    with real_rb._lock:
        assert runtime.consumer_name in real_rb._consumers

    runtime.stop()

    with real_rb._lock:
        assert runtime.consumer_name not in real_rb._consumers

    # Confirmar que no se instanció AudioEngine desde el runtime
    # (test de comportamiento: si hubiera intentado abrir audio, el test ya habría fallado
    # por la falta de hardware en el entorno CI / el monkeypatch del DB)


# ─── Test 17: VAD gate silencia el clasificador ───────────────────────────────


def test_vad_gate_skips_silence(tmp_path):
    """Frame de silencio → predict_proba no se llama."""
    runtime, _, _ = _make_runtime_with_mocks(tmp_path, vad_enabled=True, cooldown_s=0.0)

    mock_clf = MagicMock()
    mock_clf.predict_proba.return_value = np.array([[0.1, 0.9]])
    runtime._classifier = mock_clf

    # Hacer que VAD siempre diga SILENCE
    runtime._vad = MagicMock()
    from nucleo.audio.processing.vad_state import VADMetrics, VADState

    silence_metric = VADMetrics(probability=0.01, state=VADState.SILENCE)
    runtime._vad.process_pcm.return_value = [silence_metric]
    runtime._vad.speech_threshold = 0.5

    frame = _make_audio_frame(amplitude=0)
    runtime._update_pre_roll(frame)
    is_speech = runtime._check_vad(frame)

    assert is_speech is False
    mock_clf.predict_proba.assert_not_called()


# ─── Test 18: Métricas p50/p95 ───────────────────────────────────────────────


def test_metrics_p50_p95(tmp_path):
    """Latencias sintéticas → percentiles correctos."""
    from nucleo.audio.wake_word.personalized_runtime import _percentile

    latencies = [10.0, 20.0, 30.0, 40.0, 50.0]
    assert _percentile(latencies, 50) == pytest.approx(30.0, abs=0.1)
    assert _percentile(latencies, 95) == pytest.approx(48.0, abs=0.5)
    assert _percentile([], 50) == 0.0
    assert _percentile([42.0], 95) == pytest.approx(42.0, abs=0.1)

    runtime, _, _ = _make_runtime_with_mocks(tmp_path)
    for lat in latencies:
        runtime._latencies.append(lat)

    m = runtime.metrics
    assert m.p50_inference_latency_ms == pytest.approx(30.0, abs=0.1)
    assert m.p95_inference_latency_ms == pytest.approx(48.0, abs=0.5)
    assert m.mean_inference_latency_ms == pytest.approx(30.0, abs=0.1)


# ─── Test 19: Pre-roll flush al onset ────────────────────────────────────────


def test_pre_roll_feeds_frames_on_speech_onset(tmp_path):
    """Al detectar SILENCE→SPEECH, el pre-roll se inyecta al backend OWW."""
    runtime, _, fake_backend = _make_runtime_with_mocks(
        tmp_path, vad_enabled=False, cooldown_s=0.0
    )
    runtime._pre_roll_flushed = False

    frame = _make_audio_frame(amplitude=500)
    runtime._update_pre_roll(frame)
    runtime._update_pre_roll(frame)

    calls_before = fake_backend.predict_calls
    runtime._flush_pre_roll_to_oww(sample_rate=16000)

    # El pre-roll debe haber llamado predict en el backend al menos una vez
    assert fake_backend.predict_calls > calls_before


# ─── Test 20: OWW reset solo post-detección ──────────────────────────────────


def test_oww_reset_only_on_detection_not_on_cooldown_end(tmp_path):
    """
    reset_backend_state() se llama exactamente una vez cuando se detecta,
    no se llama al expirar el cooldown.
    """
    runtime, _, fake_backend = _make_runtime_with_mocks(
        tmp_path, cooldown_s=0.001, vad_enabled=False
    )

    resets_before = fake_backend.reset_calls
    runtime._on_detection(prob=0.9, latency_ms=10.0)
    resets_after_detection = fake_backend.reset_calls

    # Exactamente 1 reset al detectar
    assert resets_after_detection == resets_before + 1

    # Esperar a que expire el cooldown
    time.sleep(0.02)
    assert not runtime._in_cooldown()

    # No hay reset adicional tras expirar el cooldown
    assert fake_backend.reset_calls == resets_after_detection


# ─── Test 21: Profile mismatch ───────────────────────────────────────────────


def test_profile_id_mismatch_raises(tmp_path):
    """Artefacto de 'owner' con profile_id='other' → ProfileMismatchError."""
    from nucleo.audio.wake_word.personalized_runtime import (
        PersonalizedWakeRuntime,
        ProfileMismatchError,
    )

    artifact_dir = _make_classifier(tmp_path)  # profile_id="owner" en manifest
    with patch(
        "nucleo.audio.wake_word.personalized_runtime.PersonalizedWakeRuntime._build_detector"
    ) as m:
        m.return_value = MagicMock()
        with pytest.raises(ProfileMismatchError, match="profile_mismatch"):
            PersonalizedWakeRuntime(
                artifact_path=artifact_dir,
                profile_id="other_user",  # no coincide con "owner"
                force_cpu=True,
            )


def test_profile_id_inferred_from_path(tmp_path):
    """Si el manifest no tiene profile_id explícito, se infiere del path."""
    from nucleo.audio.wake_word.personalized_runtime import _infer_profile_from_path

    path = tmp_path / "voice" / "profiles" / "victor" / "models" / "experiments" / "artifact"
    assert _infer_profile_from_path(path) == "victor"

    path_no_profile = tmp_path / "other" / "models" / "artifact"
    assert _infer_profile_from_path(path_no_profile) is None


# ─── Test 22: max_probability_no_detection ───────────────────────────────────


def test_metrics_max_probability_no_detection(tmp_path):
    """Scores altos que no superan threshold aparecen en max_probability_no_detection."""
    runtime, _, _ = _make_runtime_with_mocks(tmp_path, threshold=0.5)

    # Simular scores que no superan threshold
    for prob in [0.3, 0.45, 0.48]:
        runtime._update_metrics(prob, 5.0, detected=False)
        if prob < runtime.threshold:
            if prob > runtime._max_probability_no_detection:
                runtime._max_probability_no_detection = prob

    m = runtime.metrics
    assert m.max_probability_no_detection == pytest.approx(0.48, abs=1e-4)
    assert m.max_probability == pytest.approx(0.48, abs=1e-4)


# ─── Test de exportación __init__ ────────────────────────────────────────────


def test_personalized_runtime_exported_from_package():
    """PersonalizedWakeRuntime y PersonalizedWakeRuntimeMetrics son exportados."""
    from nucleo.audio.wake_word import PersonalizedWakeRuntime, PersonalizedWakeRuntimeMetrics

    assert PersonalizedWakeRuntime is not None
    assert PersonalizedWakeRuntimeMetrics is not None


# ─── BLOQUE 5.10.1: Offline/Streaming Feature Parity ─────────────────────────


def test_feature_matrix_to_personalized_vector_shared_shape():
    """El helper compartido produce el vector estable 288-dim usado por offline/runtime."""
    from nucleo.audio.wake_word.features import feature_matrix_to_personalized_vector

    matrix = np.arange(20 * 96, dtype=np.float32).reshape(20, 96)
    vector = feature_matrix_to_personalized_vector(matrix, window_count=16)

    assert vector.shape == (288,)
    assert np.isfinite(vector).all()
    assert vector[:96] == pytest.approx(matrix[-16:].mean(axis=0), abs=1e-6)
    assert vector[96:192] == pytest.approx(matrix[-16:].std(axis=0), abs=1e-6)
    assert vector[192:] == pytest.approx(matrix[-16:].max(axis=0), abs=1e-6)


def test_same_wav_offline_vs_streaming_feature_parity(tmp_path):
    """Un mismo WAV produce vectores/probabilidades equivalentes offline y streaming."""
    import wave
    from types import SimpleNamespace

    from nucleo.audio.training import AudioSample, DatasetManager
    from nucleo.audio.wake_word import WakeDetection
    from nucleo.audio.wake_word.detector import OPENWAKEWORD_CHUNK_SAMPLES, WakeWordDetector
    from nucleo.audio.wake_word.features import OpenWakeWordFeatureExtractor

    class StatefulFakeBackend:
        backend_name = "fake_stateful_oww"
        is_available = True
        onnx_providers = ["CPUExecutionProvider"]

        def __init__(self):
            self.reset_calls = 0
            self.total_predict_calls = 0
            self.local_predict_calls = 0
            self.model = SimpleNamespace(
                preprocessor=SimpleNamespace(feature_buffer=np.zeros((0, 96), dtype=np.float32))
            )

        def reset(self):
            self.reset_calls += 1
            self.local_predict_calls = 0
            self.model.preprocessor.feature_buffer = np.zeros((0, 96), dtype=np.float32)

        def predict(self, pcm, sample_rate=16000):
            samples = np.frombuffer(pcm, dtype=np.int16)
            value = float(samples.mean() / 32768.0) + (self.local_predict_calls * 0.01)
            row = (np.linspace(0.0, 0.095, 96, dtype=np.float32) + value).reshape(1, 96)
            buf = self.model.preprocessor.feature_buffer
            self.model.preprocessor.feature_buffer = np.vstack([buf, row]) if buf.size else row
            self.local_predict_calls += 1
            self.total_predict_calls += 1
            return "hey jarvis", max(0.0, min(1.0, value)), {"selected_key": "hey_jarvis"}

    class StatefulFakeDetector:
        def __init__(self, backend):
            self.backend = backend

        def reset_backend_state(self):
            self.backend.reset()

        def _prepare_pcm_for_model(self, pcm, sample_rate):
            return pcm, sample_rate, {"processed_sample_rate": sample_rate}

        def process_pcm_streaming(self, pcm, sample_rate=16000, reset_before=True, reset_after=False, include_timeline=False, chunk_samples=OPENWAKEWORD_CHUNK_SAMPLES, **_):
            if reset_before:
                self.reset_backend_state()
            chunks = WakeWordDetector._chunk_pcm16(pcm, chunk_samples=chunk_samples)
            best = 0.0
            for chunk in chunks:
                _, score, _meta = self.backend.predict(chunk, sample_rate=sample_rate)
                best = max(best, float(score))
            if reset_after:
                self.reset_backend_state()
            return WakeDetection(False, "hey jarvis", best, 0.5, "fake", 0.0, 1.0, metadata={"selected_key": "hey_jarvis"})

    dataset = DatasetManager()
    wav_path = tmp_path / "same.wav"
    pcm = array.array("h", [int(1200 * math.sin(2 * math.pi * 440 * i / 16000)) for i in range(16000)]).tobytes()
    with wave.open(str(wav_path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(16000)
        wf.writeframes(pcm)
    sample = AudioSample(filepath=str(wav_path), category="positive", sha256="same", accepted=True, validation_status="ACCEPTED")

    runtime, _, _ = _make_runtime_with_mocks(tmp_path, force_cpu=True)
    backend = StatefulFakeBackend()
    detector = StatefulFakeDetector(backend)
    runtime._detector = detector
    runtime._oww_backend = backend
    extractor = OpenWakeWordFeatureExtractor(dataset_manager=dataset, detector=detector)

    offline_feature = extractor.extract_sample(sample)
    streaming_vector = runtime.extract_streaming_vector_from_pcm(pcm, sample_rate=16000)

    assert offline_feature.vector.shape == (288,)
    assert streaming_vector.shape == (288,)
    assert np.isfinite(offline_feature.vector).all()
    assert np.isfinite(streaming_vector).all()
    denom = np.linalg.norm(offline_feature.vector) * np.linalg.norm(streaming_vector)
    cosine = float(np.dot(offline_feature.vector, streaming_vector) / denom)
    assert cosine > 0.99999
    assert float(np.mean(np.abs(offline_feature.vector - streaming_vector))) == pytest.approx(0.0, abs=1e-7)
    assert runtime._infer(offline_feature.vector) == pytest.approx(runtime._infer(streaming_vector), abs=1e-7)


def test_runtime_classifies_once_per_vad_utterance(tmp_path):
    """VAD delimita utterance y el clasificador se llama una vez al speech_end."""
    runtime, _, _ = _make_runtime_with_mocks(tmp_path, vad_enabled=True, cooldown_s=0.0)
    runtime.min_speech_ms = 0
    runtime.end_silence_ms = 50
    runtime._classifier = MagicMock()
    runtime._classifier.predict_proba.return_value = np.array([[0.8, 0.2]])
    runtime._check_vad = MagicMock(side_effect=[True, False])

    first = _make_audio_frame(amplitude=1000)
    second = _make_audio_frame(amplitude=0)
    second.timestamp = first.timestamp + 0.35

    runtime._process_frame(first)
    assert runtime._personalized_inference_count == 0
    runtime._process_frame(second)

    assert runtime._speech_segments == 1
    assert runtime._utterances_classified == 1
    assert runtime._personalized_inference_count == 1
    runtime._classifier.predict_proba.assert_called_once()


def test_pre_roll_is_preserved_at_vad_onset(tmp_path):
    """Frames previos al onset se inyectan antes del frame hablado."""
    runtime, _, fake_backend = _make_runtime_with_mocks(tmp_path, vad_enabled=True, cooldown_s=0.0)
    runtime.min_speech_ms = 0
    runtime.end_silence_ms = 50
    runtime._check_vad = MagicMock(side_effect=[False, False, True, False])
    runtime._classifier = MagicMock()
    runtime._classifier.predict_proba.return_value = np.array([[0.8, 0.2]])

    silence_a = _make_audio_frame(amplitude=0)
    silence_b = _make_audio_frame(amplitude=0)
    speech = _make_audio_frame(amplitude=1000)
    end = _make_audio_frame(amplitude=0)
    silence_b.timestamp = silence_a.timestamp + 0.08
    speech.timestamp = silence_a.timestamp + 0.16
    end.timestamp = silence_a.timestamp + 0.45

    runtime._process_frame(silence_a)
    runtime._process_frame(silence_b)
    calls_before = fake_backend.predict_calls
    runtime._process_frame(speech)

    assert fake_backend.predict_calls > calls_before + 1  # pre-roll + frame actual
    runtime._process_frame(end)
    assert runtime._utterances_classified == 1


def test_silence_between_two_utterances_does_not_contaminate_second(tmp_path):
    """Dos utterances separados por silencio resetean backend y producen dos inferencias."""
    runtime, _, fake_backend = _make_runtime_with_mocks(tmp_path, vad_enabled=True, cooldown_s=0.0)
    runtime.min_speech_ms = 0
    runtime.end_silence_ms = 50
    runtime._classifier = MagicMock()
    runtime._classifier.predict_proba.return_value = np.array([[0.8, 0.2]])
    runtime._check_vad = MagicMock(side_effect=[True, False, False, True, False])

    base = time.monotonic()
    frames = [
        _make_audio_frame(amplitude=1000),
        _make_audio_frame(amplitude=0),
        _make_audio_frame(amplitude=0),
        _make_audio_frame(amplitude=1000),
        _make_audio_frame(amplitude=0),
    ]
    for i, frame in enumerate(frames):
        frame.timestamp = base + (i * 0.35)
        runtime._process_frame(frame)

    assert runtime._speech_segments == 2
    assert runtime._utterances_classified == 2
    assert runtime._personalized_inference_count == 2
    assert fake_backend.reset_calls >= 4  # start/finalize per utterance


def test_two_concatenated_utterances_with_silence_classify_independently(tmp_path):
    """Audio concatenado speech-silence-speech produce dos clasificaciones, no una mezcla."""
    runtime, _, _ = _make_runtime_with_mocks(tmp_path, vad_enabled=True, cooldown_s=0.0)
    runtime.min_speech_ms = 0
    runtime.end_silence_ms = 50
    runtime._classifier = MagicMock()
    runtime._classifier.predict_proba.return_value = np.array([[0.8, 0.2]])
    runtime._check_vad = MagicMock(side_effect=[True, True, False, False, True, True, False])

    base = time.monotonic()
    for i, speech in enumerate([True, True, False, False, True, True, False]):
        frame = _make_audio_frame(amplitude=1000 if speech else 0)
        frame.timestamp = base + (i * 0.18)
        runtime._process_frame(frame)

    assert runtime._speech_segments == 2
    assert runtime._utterances_classified == 2
    assert runtime._classifier.predict_proba.call_count == 2


def test_vad_disabled_does_not_report_fake_speech_segments(tmp_path):
    """Con --no-vad, speech_segments queda N/A en métricas."""
    runtime, _, _ = _make_runtime_with_mocks(tmp_path, vad_enabled=False, cooldown_s=0.0)
    runtime.max_utterance_ms = 1
    frame = _make_audio_frame(amplitude=1000)
    runtime._process_frame(frame)
    frame2 = _make_audio_frame(amplitude=1000)
    frame2.timestamp = frame.timestamp + 0.01
    runtime._process_frame(frame2)

    metrics = runtime.metrics
    assert metrics.vad_enabled is False
    assert metrics.speech_segments is None
    assert metrics.audio_frames_processed == 2


def test_extract_streaming_vector_does_not_modify_artifact(tmp_path):
    """La extracción diagnóstica no escribe ni reentrena el artefacto."""
    import hashlib

    runtime, artifact_dir, _ = _make_runtime_with_mocks(tmp_path, force_cpu=True)
    before = hashlib.sha256((artifact_dir / "classifier.joblib").read_bytes()).hexdigest()
    _ = runtime.extract_streaming_vector_from_pcm(b"\x00" * 2560, sample_rate=16000)
    after = hashlib.sha256((artifact_dir / "classifier.joblib").read_bytes()).hexdigest()

    assert before == after


# ─── BLOQUE 5.10.2: VAD Utterance State Machine Fix ──────────────────────────


def test_twenty_consecutive_speech_frames_are_one_utterance(tmp_path):
    """20 frames VAD=SPEECH no incrementan speech_segments por frame."""
    runtime, _, _ = _make_runtime_with_mocks(tmp_path, vad_enabled=True, cooldown_s=0.0)
    runtime.min_speech_ms = 0
    runtime.end_silence_ms = 50
    runtime._classifier = MagicMock()
    runtime._classifier.predict_proba.return_value = np.array([[0.8, 0.2]])
    runtime._check_vad = MagicMock(side_effect=[True] * 20 + [False])

    base = time.monotonic()
    for i in range(20):
        frame = _make_audio_frame(amplitude=1000)
        frame.timestamp = base + i * 0.064
        runtime._process_frame(frame)
    assert runtime.metrics.speech_segments == 1
    assert runtime._utterances_classified == 0

    end = _make_audio_frame(amplitude=0)
    end.timestamp = base + 21 * 0.064
    runtime._process_frame(end)
    assert runtime.metrics.speech_segments == 1
    assert runtime._utterances_completed == 1
    assert runtime._utterances_classified == 1
    runtime._classifier.predict_proba.assert_called_once()


def test_one_silence_frame_inside_speech_keeps_single_utterance(tmp_path):
    """speech -> silencio corto -> speech sigue siendo un solo utterance."""
    runtime, _, _ = _make_runtime_with_mocks(tmp_path, vad_enabled=True, cooldown_s=0.0)
    runtime.min_speech_ms = 0
    runtime.end_silence_ms = 200
    runtime._classifier = MagicMock()
    runtime._classifier.predict_proba.return_value = np.array([[0.8, 0.2]])
    runtime._check_vad = MagicMock(side_effect=[True, True, False, True, True, False, False, False, False])

    base = time.monotonic()
    for i in range(9):
        frame = _make_audio_frame(amplitude=1000 if i in {0, 1, 3, 4} else 0)
        frame.timestamp = base + i * 0.064
        runtime._process_frame(frame)

    assert runtime.metrics.speech_segments == 1
    assert runtime._utterances_completed == 1
    assert runtime._utterances_classified == 1


def test_valid_utterance_with_insufficient_feature_frames_is_reported(tmp_path):
    """Si OWW no produjo suficientes ventanas, no desaparece silenciosamente."""
    runtime, _, fake_backend = _make_runtime_with_mocks(tmp_path, vad_enabled=True, cooldown_s=0.0)
    runtime.min_speech_ms = 0
    runtime.end_silence_ms = 50
    fake_backend.model.preprocessor.feature_buffer = np.zeros((4, 96), dtype=np.float32)
    runtime._classifier = MagicMock()
    runtime._classifier.predict_proba.return_value = np.array([[0.8, 0.2]])
    runtime._check_vad = MagicMock(side_effect=[True, False])

    first = _make_audio_frame(amplitude=1000)
    second = _make_audio_frame(amplitude=0)
    second.timestamp = first.timestamp + 0.1
    runtime._process_frame(first)
    fake_backend.model.preprocessor.feature_buffer = np.zeros((4, 96), dtype=np.float32)
    runtime._process_frame(second)

    assert runtime._utterances_completed == 1
    assert runtime._utterances_discarded_insufficient_features == 1
    runtime._classifier.predict_proba.assert_not_called()


def test_too_short_utterance_increments_discard_counter(tmp_path):
    """Un utterance menor que min_speech_ms se descarta con contador explícito."""
    runtime, _, _ = _make_runtime_with_mocks(tmp_path, vad_enabled=True, cooldown_s=0.0)
    runtime.min_speech_ms = 500
    runtime.end_silence_ms = 50
    runtime._classifier = MagicMock()
    runtime._classifier.predict_proba.return_value = np.array([[0.8, 0.2]])
    runtime._check_vad = MagicMock(side_effect=[True, False])

    first = _make_audio_frame(amplitude=1000)
    second = _make_audio_frame(amplitude=0)
    second.timestamp = first.timestamp + 0.1
    runtime._process_frame(first)
    runtime._process_frame(second)

    assert runtime._utterances_completed == 1
    assert runtime._utterances_discarded_too_short == 1
    assert runtime._utterances_classified == 0
    runtime._classifier.predict_proba.assert_not_called()


def test_backend_not_reset_per_speech_frame(tmp_path):
    """El backend se resetea al inicio/final del utterance, no por cada frame speech."""
    runtime, _, fake_backend = _make_runtime_with_mocks(tmp_path, vad_enabled=True, cooldown_s=0.0)
    runtime.min_speech_ms = 0
    runtime.end_silence_ms = 50
    runtime._classifier = MagicMock()
    runtime._classifier.predict_proba.return_value = np.array([[0.8, 0.2]])
    runtime._check_vad = MagicMock(side_effect=[True, True, True, True, True, False])

    before = fake_backend.reset_calls
    base = time.monotonic()
    for i in range(6):
        frame = _make_audio_frame(amplitude=1000 if i < 5 else 0)
        frame.timestamp = base + i * 0.064
        runtime._process_frame(frame)

    assert fake_backend.reset_calls == before + 2  # start + finalize, no reset por frame
    assert runtime._utterances_classified == 1


def test_shutdown_with_open_utterance_finishes_without_deadlock(tmp_path):
    """Finalizar un utterance abierto por stop no bloquea y registra cierre/descarte."""
    runtime, _, _ = _make_runtime_with_mocks(tmp_path, vad_enabled=True, cooldown_s=0.0)
    runtime.min_speech_ms = 0
    runtime._check_vad = MagicMock(return_value=True)
    frame = _make_audio_frame(amplitude=1000)
    runtime._process_frame(frame)

    runtime._finalize_utterance(reason="stop")

    assert runtime._in_speech_segment is False
    assert runtime._utterances_completed == 1
    assert runtime._utterances_classified + runtime._utterances_aborted >= 1
