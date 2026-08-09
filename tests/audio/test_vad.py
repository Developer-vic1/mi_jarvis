"""
tests/audio/test_vad.py — Suite completa de tests unitarios para el BLOQUE 3: VAD.

Verifica:
- Estados VADState (SILENCE, SPEECH, UNCERTAIN) y dataclasses VADMetrics/VADEvent
- FrameAdapter: reslicing de chunks, buffers parciales, conversiones float32, RMS, Peak, SNR
- EnergyVAD: detección de voz/silencio, estimación de SNR, noise floor tracking
- SileroONNXModel: inicialización segura, fallback cuando no existe archivo, mock de sesión v4/v5
- VADProcessor: máquina de estados, hysteresis, hangover, emisión de voice.started / voice.continued / voice.ended
- VADWorker: consumo exclusivo desde RingBuffer, sin interacción con hardware
"""

from __future__ import annotations

import array
import math
import time
from unittest.mock import MagicMock
import numpy as np
import pytest

from nucleo.audio.ring_buffer import RingBuffer, AudioFrame
from nucleo.audio.processing.vad_state import VADState, VADMetrics, VADEvent
from nucleo.audio.processing.frame_adapter import FrameAdapter, NoiseFloorEstimator
from nucleo.audio.processing.energy_vad import EnergyVAD
from nucleo.audio.processing.silero_onnx import SileroONNXModel
from nucleo.audio.processing.vad import VADProcessor, VADWorker


def generate_pcm_sine(freq: float = 440.0, sample_rate: int = 16000, num_samples: int = 512, amplitude: float = 16000.0) -> bytes:
    """Genera bytes PCM 16-bit mono con una onda senoidal."""
    t = np.linspace(0, num_samples / sample_rate, num_samples, endpoint=False)
    samples = (amplitude * np.sin(2 * np.pi * freq * t)).astype(np.int16)
    return samples.tobytes()


def generate_pcm_silence(num_samples: int = 512) -> bytes:
    """Genera bytes PCM de silencio absoluto (ceros)."""
    return bytes(num_samples * 2)


# ─────────────────────────────────────────────────────────────────────────────
# 1. TESTS DE ESTADOS Y MÉTRICAS
# ─────────────────────────────────────────────────────────────────────────────

class TestVADStateAndMetrics:
    def test_vad_states_exist(self):
        assert VADState.SILENCE == "SILENCE"
        assert VADState.SPEECH == "SPEECH"
        assert VADState.UNCERTAIN == "UNCERTAIN"

    def test_metrics_defaults(self):
        m = VADMetrics()
        assert m.probability == 0.0
        assert m.state == VADState.SILENCE
        assert m.backend == "energy"
        assert m.inference_latency_ms == 0.0

    def test_vad_event_creation(self):
        m = VADMetrics(probability=0.85, state=VADState.SPEECH)
        ev = VADEvent(event_type="voice.started", state=VADState.SPEECH, metrics=m, speech_duration_ms=120.0)
        assert ev.event_type == "voice.started"
        assert ev.state == VADState.SPEECH
        assert ev.speech_duration_ms == 120.0


# ─────────────────────────────────────────────────────────────────────────────
# 2. TESTS DE FRAME ADAPTER
# ─────────────────────────────────────────────────────────────────────────────

class TestFrameAdapter:
    def test_feed_exact_chunk(self):
        adapter = FrameAdapter(target_samples=512)
        chunk_in = generate_pcm_silence(512)
        chunks_out = adapter.feed(chunk_in)
        assert len(chunks_out) == 1
        assert len(chunks_out[0]) == 1024  # 512 samples * 2 bytes
        assert adapter.buffered_samples == 0

    def test_feed_double_chunk_splits(self):
        adapter = FrameAdapter(target_samples=512)
        # 1024 samples (típico de AudioEngine)
        chunk_1024 = generate_pcm_silence(1024)
        chunks_out = adapter.feed(chunk_1024)
        assert len(chunks_out) == 2
        assert len(chunks_out[0]) == 1024
        assert len(chunks_out[1]) == 1024
        assert adapter.buffered_samples == 0

    def test_feed_partial_chunks(self):
        adapter = FrameAdapter(target_samples=512)
        # Feed 300 samples -> 0 chunks, 300 buffered
        p1 = generate_pcm_silence(300)
        out1 = adapter.feed(p1)
        assert len(out1) == 0
        assert adapter.buffered_samples == 300

        # Feed another 300 samples -> total 600 -> 1 chunk (512), 88 buffered
        p2 = generate_pcm_silence(300)
        out2 = adapter.feed(p2)
        assert len(out2) == 1
        assert len(out2[0]) == 1024
        assert adapter.buffered_samples == 88

    def test_pcm_to_float32_range(self):
        pcm = generate_pcm_sine(amplitude=32767.0)
        arr = FrameAdapter.pcm_to_float32(pcm)
        assert arr.dtype == np.float32
        assert len(arr) == 512
        assert np.max(arr) <= 1.0
        assert np.min(arr) >= -1.0

    def test_calculate_rms_and_peak(self):
        silence = generate_pcm_silence(512)
        assert FrameAdapter.calculate_rms(silence) == 0.0
        assert FrameAdapter.calculate_peak(silence) == 0.0

        # Sine wave with max amplitude ~16384 (half scale = 0.5)
        sine = generate_pcm_sine(amplitude=16384.0)
        rms = FrameAdapter.calculate_rms(sine)
        peak = FrameAdapter.calculate_peak(sine)
        # Theoretical RMS of sine with peak 0.5 is 0.5 / sqrt(2) ≈ 0.3535
        assert 0.30 <= rms <= 0.40
        assert 0.45 <= peak <= 0.55

    def test_estimate_snr_db(self):
        snr_zero = FrameAdapter.estimate_snr_db(rms=0.01, noise_floor=0.01)
        assert abs(snr_zero) < 0.1  # 0 dB

        snr_high = FrameAdapter.estimate_snr_db(rms=0.1, noise_floor=0.01)
        assert 19.0 <= snr_high <= 21.0  # ~20 dB (ratio 10)

    def test_noise_floor_estimator(self):
        est = NoiseFloorEstimator(initial_noise=0.01, alpha=0.1)
        # Update with quiet signal
        f1 = est.update(rms=0.005, is_speech=False)
        assert f1 < 0.01
        # If speech is true, noise floor should not increase towards speech level
        f2 = est.update(rms=0.5, is_speech=True)
        assert f2 <= f1


# ─────────────────────────────────────────────────────────────────────────────
# 3. TESTS DE ENERGY VAD FALLBACK
# ─────────────────────────────────────────────────────────────────────────────

class TestEnergyVAD:
    def test_silence_detection(self):
        ev = EnergyVAD()
        silence = generate_pcm_silence(512)
        prob, rms, peak, snr_db, latency_ms = ev.predict(silence)
        assert prob == 0.0
        assert rms == 0.0
        assert peak == 0.0
        assert latency_ms >= 0.0

    def test_loud_signal_detection(self):
        ev = EnergyVAD(initial_noise_floor=0.001)
        loud_signal = generate_pcm_sine(amplitude=20000.0)
        prob, rms, peak, snr_db, latency_ms = ev.predict(loud_signal)
        assert prob > 0.8
        assert rms > 0.1
        assert snr_db > 15.0

    def test_reset(self):
        ev = EnergyVAD()
        ev.predict(generate_pcm_sine(amplitude=20000.0))
        ev.reset()
        assert ev._last_probability == 0.0


# ─────────────────────────────────────────────────────────────────────────────
# 4. TESTS DE SILERO ONNX MODEL WRAPPER
# ─────────────────────────────────────────────────────────────────────────────

class TestSileroONNXModel:
    def test_fallback_when_model_missing(self):
        model = SileroONNXModel(model_path="/non_existent_dir/non_existent_model.onnx")
        assert model.is_available is False
        prob, lat = model.predict(np.zeros(512, dtype=np.float32))
        assert prob == 0.0
        assert lat == 0.0

    def test_mock_silero_v4_session(self):
        model = SileroONNXModel.__new__(SileroONNXModel)
        model.model_path = None
        model._is_v5 = False
        model._is_v4 = True
        model._is_generic = False
        model._h = np.zeros((2, 1, 64), dtype=np.float32)
        model._c = np.zeros((2, 1, 64), dtype=np.float32)
        model._input_name = "input"
        model._sr_name = "sr"
        model._is_available = True

        mock_session = MagicMock()
        # Returns [output_prob, new_h, new_c]
        mock_session.run.return_value = [
            np.array([[0.88]], dtype=np.float32),
            np.ones((2, 1, 64), dtype=np.float32),
            np.ones((2, 1, 64), dtype=np.float32),
        ]
        model._session = mock_session

        chunk = np.zeros(512, dtype=np.float32)
        prob, latency = model.predict(chunk)
        assert prob == pytest.approx(0.88, abs=1e-3)
        assert latency >= 0.0
        assert np.all(model._h == 1.0)
        assert np.all(model._c == 1.0)

    def test_mock_silero_v5_session(self):
        model = SileroONNXModel.__new__(SileroONNXModel)
        model.model_path = None
        model._is_v5 = True
        model._is_v4 = False
        model._is_generic = False
        model._state = np.zeros((2, 1, 128), dtype=np.float32)
        model._input_name = "input"
        model._sr_name = "sr"
        model._is_available = True

        mock_session = MagicMock()
        mock_session.run.return_value = [
            np.array([[0.95]], dtype=np.float32),
            np.ones((2, 1, 128), dtype=np.float32) * 2.0,
        ]
        model._session = mock_session

        chunk = np.zeros(512, dtype=np.float32)
        prob, latency = model.predict(chunk)
        assert prob == pytest.approx(0.95, abs=1e-3)
        assert np.all(model._state == 2.0)


# ─────────────────────────────────────────────────────────────────────────────
# 5. TESTS DE VAD PROCESSOR & STATE MACHINE
# ─────────────────────────────────────────────────────────────────────────────

class TestVADProcessor:
    def test_initial_state(self):
        proc = VADProcessor()
        assert proc.state == VADState.SILENCE
        assert proc.is_speech is False
        assert proc.backend_name in ["silero_onnx", "energy_fallback"]

    def test_silence_keeps_silence_state(self):
        proc = VADProcessor()
        silence = generate_pcm_silence(512)
        for _ in range(5):
            m = proc.process_chunk(silence)
            assert m.state == VADState.SILENCE
        assert proc.state == VADState.SILENCE

    def test_speech_trigger_and_hangover_lifecycle(self):
        """
        Ciclo completo:
        SILENCE -> 3 frames de voz -> SPEECH (voice.started)
        -> sigue voz (voice.continued)
        -> 10 frames de silencio -> SILENCE (voice.ended)
        """
        events_received: list[VADEvent] = []
        proc = VADProcessor(
            min_speech_frames=3,
            min_silence_frames=10,
            emit_events=True,
        )
        proc.add_listener(lambda ev: events_received.append(ev))

        # Forzar backend energy para predicción determinista
        proc.silero._is_available = False
        proc.energy_vad.min_rms_threshold = 0.001

        loud_frame = generate_pcm_sine(amplitude=24000.0)
        silent_frame = generate_pcm_silence(512)

        # 1. Enviar 2 frames de voz -> Aún no alcanza min_speech_frames=3
        proc.process_chunk(loud_frame)
        proc.process_chunk(loud_frame)
        assert proc.state == VADState.SILENCE
        assert len([e for e in events_received if e.event_type == "voice.started"]) == 0

        # 2. Enviar 3er frame de voz -> Transiciona a SPEECH y emite voice.started
        proc.process_chunk(loud_frame)
        assert proc.state == VADState.SPEECH
        started_events = [e for e in events_received if e.event_type == "voice.started"]
        assert len(started_events) == 1

        # 3. Enviar 2 frames más de voz -> Sigue en SPEECH y emite voice.continued
        proc.process_chunk(loud_frame)
        proc.process_chunk(loud_frame)
        assert proc.state == VADState.SPEECH
        continued_events = [e for e in events_received if e.event_type == "voice.continued"]
        assert len(continued_events) >= 2

        # 4. Enviar 9 frames de silencio -> Hangover activo, aún no emite voice.ended
        for _ in range(9):
            proc.process_chunk(silent_frame)
            assert proc.state == VADState.SPEECH

        ended_events_before = [e for e in events_received if e.event_type == "voice.ended"]
        assert len(ended_events_before) == 0

        # 5. Enviar 10º frame de silencio -> Confirma fin de voz, transiciona a SILENCE y emite voice.ended
        proc.process_chunk(silent_frame)
        assert proc.state == VADState.SILENCE
        ended_events = [e for e in events_received if e.event_type == "voice.ended"]
        assert len(ended_events) == 1
        assert ended_events[0].speech_duration_ms >= 0.0

    def test_process_pcm_arbitrary_buffer(self):
        """Verifica que process_pcm maneje buffers de tamaño arbitrario (reslicing)."""
        proc = VADProcessor()
        # Feed 1024 samples (2 frames de 512)
        pcm_1024 = generate_pcm_silence(1024)
        metrics_list = proc.process_pcm(pcm_1024)
        assert len(metrics_list) == 2
        assert all(m.state == VADState.SILENCE for m in metrics_list)

    def test_eventbus_integration(self):
        """Verifica que se emitan eventos en EventBus."""
        from eventos.bus import bus

        bus_events = []
        def bus_handler(ev, data):
            bus_events.append((ev, data))

        bus.suscribir("voice.started", bus_handler)
        bus.suscribir("voice.ended", bus_handler)

        proc = VADProcessor(min_speech_frames=1, min_silence_frames=1)
        proc.silero._is_available = False
        proc.energy_vad.min_rms_threshold = 0.001

        # Trigger speech
        proc.process_chunk(generate_pcm_sine(amplitude=25000.0))
        # Trigger silence
        proc.process_chunk(generate_pcm_silence(512))

        event_names = [e[0] for e in bus_events]
        assert "voice.started" in event_names
        assert "voice.ended" in event_names


# ─────────────────────────────────────────────────────────────────────────────
# 6. TESTS DE VAD WORKER (RINGBUFFER INTEGRATION)
# ─────────────────────────────────────────────────────────────────────────────

class TestVADWorkerRingBuffer:
    def test_worker_consumes_ring_buffer_without_audio_hardware(self):
        """
        El VADWorker consume frames exclusivamente del RingBuffer sin tocar PyAudio.
        """
        rb = RingBuffer(capacity=64)
        proc = VADProcessor(min_speech_frames=1, min_silence_frames=1)
        proc.silero._is_available = False
        proc.energy_vad.min_rms_threshold = 0.001

        worker = VADWorker(ring_buffer=rb, processor=proc, consumer_name="test_vad_worker")
        assert worker.start() is True
        assert worker.is_running is True

        # Empujar frames al RingBuffer
        loud = generate_pcm_sine(amplitude=25000.0)
        rb.push(loud, timestamp=time.monotonic())
        rb.push(loud, timestamp=time.monotonic())

        time.sleep(0.15)
        # Debe haber procesado al menos un frame y cambiado a SPEECH
        assert proc.state == VADState.SPEECH

        # Empujar silencio
        silent = generate_pcm_silence(512)
        rb.push(silent, timestamp=time.monotonic())
        rb.push(silent, timestamp=time.monotonic())

        time.sleep(0.15)
        assert proc.state == VADState.SILENCE

        worker.stop()
        assert worker.is_running is False
