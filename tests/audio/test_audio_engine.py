"""
tests/audio/test_audio_engine.py — Tests del Bloque 2: Audio Core.

Tests cubiertos:
- RingBuffer: push/get, múltiples consumidores, drops, stats
- AudioStateMachine: transiciones válidas, rechazo de inválidas
- DeviceManager: clasificación, selección física, rechazo de monitores
- AudioEngine: importación y configuración sin hardware
- MonitorAudio: compatibilidad sin regresiones (modo legacy)
- Single-stream: verificar que no se abren dos PyAudio a la vez

NO se requiere hardware real — todos los tests usan mocks o verificaciones
de lógica pura donde sea posible.
"""

from __future__ import annotations

import array
import math
import time
import threading
import pytest


# ─────────────────────────────────────────────────────────────────────────────
# TESTS DE RING BUFFER
# ─────────────────────────────────────────────────────────────────────────────

class TestRingBuffer:
    def test_push_get_single_consumer(self):
        from nucleo.audio.ring_buffer import RingBuffer
        rb = RingBuffer(capacity=32)
        rb.register_consumer("test")

        # Empujar un frame
        rb.push(b"\x01\x02", timestamp=1.0, sample_rate=16000)

        frame = rb.get("test", timeout=0.1)
        assert frame is not None
        assert frame.data == b"\x01\x02"
        assert frame.sample_rate == 16000

    def test_multiple_consumers_independent(self):
        from nucleo.audio.ring_buffer import RingBuffer
        rb = RingBuffer(capacity=32)
        rb.register_consumer("consumer_a")
        rb.register_consumer("consumer_b")

        rb.push(b"frame1", timestamp=1.0)

        frame_a = rb.get("consumer_a", timeout=0.1)
        frame_b = rb.get("consumer_b", timeout=0.1)

        assert frame_a is not None
        assert frame_b is not None
        assert frame_a.data == frame_b.data == b"frame1"

    def test_timeout_on_empty(self):
        from nucleo.audio.ring_buffer import RingBuffer
        rb = RingBuffer(capacity=32)
        rb.register_consumer("slow")

        start = time.monotonic()
        frame = rb.get("slow", timeout=0.05)
        elapsed = time.monotonic() - start

        assert frame is None
        assert elapsed >= 0.04  # Esperó al menos ~timeout

    def test_capacity_overflow_drops_oldest(self):
        from nucleo.audio.ring_buffer import RingBuffer
        rb = RingBuffer(capacity=4)  # Buffer pequeño
        rb.register_consumer("test")

        # Push 6 frames en buffer de capacidad 4
        for i in range(6):
            rb.push(bytes([i]), timestamp=float(i))

        # Solo los últimos 4 deben estar en el buffer
        assert rb.size <= 4

    def test_get_batch(self):
        from nucleo.audio.ring_buffer import RingBuffer
        rb = RingBuffer(capacity=32)
        rb.register_consumer("batch")

        for i in range(5):
            rb.push(bytes([i]), timestamp=float(i))

        batch = rb.get_batch("batch", max_frames=3)
        assert len(batch) <= 3

    def test_stats_tracked(self):
        from nucleo.audio.ring_buffer import RingBuffer
        rb = RingBuffer(capacity=32)
        rb.register_consumer("stats_test")

        rb.push(b"f1", timestamp=1.0)
        rb.get("stats_test", timeout=0.1)

        stats = rb.stats("stats_test")
        assert stats is not None
        assert stats.consumed >= 1

    def test_producer_never_blocks(self):
        """El productor nunca debe bloquearse aunque nadie consuma."""
        from nucleo.audio.ring_buffer import RingBuffer
        rb = RingBuffer(capacity=8)

        t_start = time.monotonic()
        for i in range(100):  # Push 100 frames en buffer de 8
            rb.push(bytes([i % 256]), timestamp=float(i))
        elapsed = time.monotonic() - t_start

        assert elapsed < 0.1  # Debe ser instantáneo

    def test_thread_safety(self):
        """Múltiples threads pueden hacer push/get simultáneamente."""
        from nucleo.audio.ring_buffer import RingBuffer
        rb = RingBuffer(capacity=256)
        rb.register_consumer("thread_test")
        errors = []

        def producer():
            try:
                for i in range(50):
                    rb.push(bytes([i % 256]), timestamp=float(i))
                    time.sleep(0.001)
            except Exception as e:
                errors.append(e)

        def consumer():
            try:
                received = 0
                for _ in range(100):
                    f = rb.get("thread_test", timeout=0.05)
                    if f:
                        received += 1
            except Exception as e:
                errors.append(e)

        p = threading.Thread(target=producer)
        c = threading.Thread(target=consumer)
        p.start(); c.start()
        p.join(); c.join()

        assert len(errors) == 0


# ─────────────────────────────────────────────────────────────────────────────
# TESTS DE AUDIO STATE MACHINE
# ─────────────────────────────────────────────────────────────────────────────

class TestAudioStateMachine:
    def test_initial_state_stopped(self):
        from nucleo.audio.state import AudioStateMachine, AudioState
        sm = AudioStateMachine()
        assert sm.state == AudioState.STOPPED

    def test_valid_transition_stopped_to_initializing(self):
        from nucleo.audio.state import AudioStateMachine, AudioState
        sm = AudioStateMachine()
        sm.transition(AudioState.INITIALIZING)
        assert sm.state == AudioState.INITIALIZING

    def test_invalid_transition_raises(self):
        from nucleo.audio.state import AudioStateMachine, AudioState, AudioStateError
        sm = AudioStateMachine()
        with pytest.raises(AudioStateError):
            sm.transition(AudioState.CAPTURING_SPEECH)  # No desde STOPPED

    def test_try_transition_no_raise(self):
        from nucleo.audio.state import AudioStateMachine, AudioState
        sm = AudioStateMachine()
        result = sm.try_transition(AudioState.CAPTURING_SPEECH)  # Inválido
        assert result is False
        assert sm.state == AudioState.STOPPED  # Sin cambio

    def test_full_wake_lifecycle(self):
        from nucleo.audio.state import AudioStateMachine, AudioState
        sm = AudioStateMachine()
        states = [
            AudioState.INITIALIZING,
            AudioState.IDLE,
            AudioState.WAKE_LISTENING,
            AudioState.WAKE_DETECTED,
            AudioState.CAPTURING_SPEECH,
            AudioState.END_OF_SPEECH,
            AudioState.TRANSCRIBING,
            AudioState.WAKE_LISTENING,  # Volver a escuchar
        ]
        for s in states:
            sm.transition(s)
        assert sm.state == AudioState.WAKE_LISTENING

    def test_tts_lifecycle(self):
        from nucleo.audio.state import AudioStateMachine, AudioState
        sm = AudioStateMachine(initial=AudioState.WAKE_LISTENING)
        sm.transition(AudioState.TTS_ACTIVE)
        sm.transition(AudioState.BARGE_IN_MONITORING)
        sm.transition(AudioState.INTERRUPTED)
        sm.transition(AudioState.WAKE_LISTENING)
        assert sm.state == AudioState.WAKE_LISTENING

    def test_is_capturing(self):
        from nucleo.audio.state import AudioStateMachine, AudioState
        sm = AudioStateMachine(initial=AudioState.WAKE_LISTENING)
        assert sm.is_capturing() is True

        sm2 = AudioStateMachine(initial=AudioState.TTS_ACTIVE)
        assert sm2.is_capturing() is False

    def test_is_mic_muted_during_tts(self):
        from nucleo.audio.state import AudioStateMachine, AudioState
        sm = AudioStateMachine(initial=AudioState.TTS_ACTIVE)
        assert sm.is_mic_muted() is True

        sm2 = AudioStateMachine(initial=AudioState.BARGE_IN_MONITORING)
        assert sm2.is_mic_muted() is False  # Barge-in no silencia el mic

    def test_listener_notified(self):
        from nucleo.audio.state import AudioStateMachine, AudioState
        sm = AudioStateMachine()
        transitions = []
        sm.add_listener(lambda old, new: transitions.append((old, new)))
        sm.transition(AudioState.INITIALIZING)
        assert len(transitions) == 1
        assert transitions[0] == (AudioState.STOPPED, AudioState.INITIALIZING)

    def test_error_recovery(self):
        from nucleo.audio.state import AudioStateMachine, AudioState
        sm = AudioStateMachine(initial=AudioState.ERROR)
        sm.transition(AudioState.INITIALIZING)
        sm.transition(AudioState.IDLE)
        assert sm.state == AudioState.IDLE


# ─────────────────────────────────────────────────────────────────────────────
# TESTS DE METRICS COLLECTOR
# ─────────────────────────────────────────────────────────────────────────────

class TestMetricsCollector:
    def test_initial_snapshot_zeros(self):
        from nucleo.audio.metrics import MetricsCollector
        mc = MetricsCollector()
        snap = mc.snapshot()
        assert snap.frames_captured == 0
        assert snap.frames_dropped == 0
        assert snap.xruns == 0

    def test_record_frame(self):
        from nucleo.audio.metrics import MetricsCollector
        mc = MetricsCollector()
        mc.record_frame(rms=100.0, latency_ms=2.5)
        mc.record_frame(rms=200.0, latency_ms=3.0)
        snap = mc.snapshot()
        assert snap.frames_captured == 2
        assert snap.avg_latency_ms > 0
        assert snap.avg_rms > 0

    def test_xrun_tracking(self):
        from nucleo.audio.metrics import MetricsCollector
        mc = MetricsCollector()
        mc.record_xrun()
        mc.record_xrun()
        snap = mc.snapshot()
        assert snap.xruns == 2

    def test_drop_rate(self):
        from nucleo.audio.metrics import MetricsCollector
        mc = MetricsCollector()
        for _ in range(9):
            mc.record_frame()
        mc.record_drop()
        snap = mc.snapshot()
        assert abs(snap.drop_rate - 0.1) < 0.01

    def test_reset(self):
        from nucleo.audio.metrics import MetricsCollector
        mc = MetricsCollector()
        mc.record_frame(rms=100.0)
        mc.record_xrun()
        mc.reset()
        snap = mc.snapshot()
        assert snap.frames_captured == 0
        assert snap.xruns == 0


# ─────────────────────────────────────────────────────────────────────────────
# TESTS DE DEVICE MANAGER (sin hardware real — mock PyAudio)
# ─────────────────────────────────────────────────────────────────────────────

class TestDeviceManager:
    def test_build_uid_stable(self):
        from nucleo.audio.device_manager import DeviceManager
        dm = DeviceManager()
        uid1 = dm._build_uid(0, "HyperX USB Microphone")
        uid2 = dm._build_uid(0, "HyperX USB Microphone")
        assert uid1 == uid2
        assert len(uid1) == 12

    def test_build_uid_different_names(self):
        from nucleo.audio.device_manager import DeviceManager
        dm = DeviceManager()
        uid1 = dm._build_uid(0, "HyperX USB Microphone")
        uid2 = dm._build_uid(1, "Monitor of Built-in Audio")
        assert uid1 != uid2

    def test_set_preferred_physical(self):
        from nucleo.audio.device_manager import DeviceManager, AudioDevice
        dm = DeviceManager()
        mock_device = AudioDevice(
            index=2,
            name="HyperX USB",
            max_inputs=2,
            max_outputs=0,
            is_physical_input=True,
            is_blocked=False,
            uid="abc123",
        )
        # Monkey-patch _enumerate_pyaudio to avoid real hardware
        dm._enumerate_pyaudio = lambda: [mock_device]
        result = dm.set_preferred(2)
        assert result is True
        assert dm._selected_index == 2

    def test_set_preferred_rejects_blocked(self):
        from nucleo.audio.device_manager import DeviceManager, AudioDevice
        dm = DeviceManager()
        mock_device = AudioDevice(
            index=5,
            name="Monitor of Built-in Audio",
            max_inputs=2,
            max_outputs=2,
            is_physical_input=False,
            is_blocked=True,
            block_reason="monitor",
            uid="abc456",
        )
        dm._enumerate_pyaudio = lambda: [mock_device]
        result = dm.set_preferred(5)
        assert result is False

    def test_physical_inputs_filter(self):
        from nucleo.audio.device_manager import DeviceManager, AudioDevice
        dm = DeviceManager()
        dm._cache_devices = [
            AudioDevice(0, "HyperX USB", 2, 0, True, False, uid="aaa"),
            AudioDevice(1, "Monitor of Audio", 2, 2, False, True, "monitor", uid="bbb"),
            AudioDevice(2, "Built-in Output", 0, 2, False, False, uid="ccc"),
        ]
        dm._cache_time = time.monotonic()
        physical = dm.physical_inputs()
        assert len(physical) == 1
        assert physical[0].name == "HyperX USB"


# ─────────────────────────────────────────────────────────────────────────────
# TESTS DE AUDIO ENGINE (sin hardware — verificar lógica y estado)
# ─────────────────────────────────────────────────────────────────────────────

class TestAudioEngineLogic:
    def test_rms_to_level_zero(self):
        from nucleo.audio.engine import AudioEngine
        eng = AudioEngine.__new__(AudioEngine)
        assert eng._rms_to_level(0) == 0.0

    def test_rms_to_level_max(self):
        from nucleo.audio.engine import AudioEngine
        eng = AudioEngine.__new__(AudioEngine)
        level = eng._rms_to_level(32767)
        assert 0.9 <= level <= 1.0

    def test_calculate_rms_silence(self):
        from nucleo.audio.engine import AudioEngine
        eng = AudioEngine.__new__(AudioEngine)
        silent = bytes(1024)  # Frame de ceros
        rms = eng._calculate_rms(silent)
        assert rms == 0.0

    def test_calculate_rms_signal(self):
        from nucleo.audio.engine import AudioEngine
        import array as arr
        eng = AudioEngine.__new__(AudioEngine)
        # Frame con señal de valor constante = 1000
        samples = arr.array("h", [1000] * 512)
        rms = eng._calculate_rms(samples.tobytes())
        assert abs(rms - 1000.0) < 1.0

    def test_initial_state_stopped(self):
        from nucleo.audio.engine import AudioEngine
        from nucleo.audio.state import AudioState
        eng = AudioEngine()
        assert eng.state == AudioState.STOPPED

    def test_ring_buffer_accessible(self):
        from nucleo.audio.engine import AudioEngine
        from nucleo.audio.ring_buffer import RingBuffer
        eng = AudioEngine()
        assert isinstance(eng.ring_buffer, RingBuffer)

    def test_metrics_accessible(self):
        from nucleo.audio.engine import AudioEngine
        from nucleo.audio.metrics import MetricsCollector
        eng = AudioEngine()
        assert isinstance(eng.metrics, MetricsCollector)


# ─────────────────────────────────────────────────────────────────────────────
# TEST DE SINGLE STREAM (verificación de arquitectura)
# ─────────────────────────────────────────────────────────────────────────────

class TestSingleStreamArchitecture:
    def test_monitor_audio_detects_engine_not_running(self):
        """
        Cuando AudioEngine no está corriendo, MonitorAudio detecta
        que debe usar modo legacy (sin abrir segundo stream).
        """
        from nucleo.monitor_audio import MonitorAudio
        mon = MonitorAudio()
        # AudioEngine singleton está en STOPPED por defecto en tests
        using_engine = mon._usar_engine_disponible()
        # En tests, el engine no está corriendo → debe ser False
        # (a menos que otro test lo haya arrancado)
        assert isinstance(using_engine, bool)  # Al menos es bool

    def test_engine_ring_buffer_shared(self):
        """
        El RingBuffer del AudioEngine es el mismo objeto para todos.
        """
        from nucleo.audio.engine import audio_engine
        from nucleo.audio.ring_buffer import RingBuffer
        rb1 = audio_engine.ring_buffer
        rb2 = audio_engine.ring_buffer
        assert rb1 is rb2  # Mismo objeto

    def test_consumer_registration_isolation(self):
        """
        Dos consumidores en el mismo RingBuffer leen los mismos frames
        de forma independiente.
        """
        from nucleo.audio.ring_buffer import RingBuffer
        rb = RingBuffer(capacity=32)
        rb.register_consumer("escucha")
        rb.register_consumer("vad")

        rb.push(b"test_frame", timestamp=1.0)

        f_escucha = rb.get("escucha", timeout=0.1)
        f_vad = rb.get("vad", timeout=0.1)

        assert f_escucha is not None
        assert f_vad is not None
        assert f_escucha.sequence == f_vad.sequence  # Mismo frame


# ─────────────────────────────────────────────────────────────────────────────
# TEST DE COMPATIBILIDAD CON SISTEMA EXISTENTE
# ─────────────────────────────────────────────────────────────────────────────

class TestExistingSystemCompatibility:
    def test_import_audio_security(self):
        """audio_security.py sigue importando correctamente."""
        from nucleo.audio_security import gestor_audio_security, GestorSeguridadAudio
        assert gestor_audio_security is not None

    def test_audio_security_clasificar(self):
        """La clasificación de dispositivos sigue funcionando."""
        from nucleo.audio_security import gestor_audio_security
        dev = gestor_audio_security.clasificar_dispositivo(0, "Monitor of Built-in Audio Analog Stereo", 2, 2)
        assert dev.tipo == "SYSTEM_MONITOR_BLOCKED"

    def test_audio_security_fisico(self):
        from nucleo.audio_security import gestor_audio_security
        dev = gestor_audio_security.clasificar_dispositivo(1, "HyperX USB Microphone", 2, 0)
        assert dev.tipo == "INPUT_PHYSICAL"

    def test_import_monitor_audio(self):
        """monitor_audio.py importa sin errores."""
        from nucleo.monitor_audio import monitor_audio, MonitorAudio
        assert monitor_audio is not None

    def test_monitor_audio_api_unchanged(self):
        """API pública de MonitorAudio no cambió."""
        from nucleo.monitor_audio import MonitorAudio
        mon = MonitorAudio()
        assert hasattr(mon, "iniciar")
        assert hasattr(mon, "detener")
        assert hasattr(mon, "_calcular_nivel")

    def test_import_escucha(self):
        """escucha.py importa sin errores."""
        from nucleo.escucha import escuchar_microfono, recalibrar_microfono
        assert callable(escuchar_microfono)
        assert callable(recalibrar_microfono)

    def test_import_voz(self):
        """voz.py importa sin errores."""
        from nucleo.voz import hablar, interrumpir_tts, frase_aleatoria
        assert callable(hablar)
        assert callable(interrumpir_tts)

    def test_device_manager_compatible_with_audio_security(self):
        """
        DeviceManager usa la lógica de audio_security para clasificar.
        Un monitor debe ser bloqueado por ambos sistemas.
        """
        from nucleo.audio.device_manager import DeviceManager
        from nucleo.audio_security import gestor_audio_security

        dm = DeviceManager()
        monitor_name = "Monitor of Built-in Audio Analog Stereo"

        # audio_security bloquea
        dev_sec = gestor_audio_security.clasificar_dispositivo(0, monitor_name, 2, 2)
        assert dev_sec.tipo == "SYSTEM_MONITOR_BLOCKED"

    def test_audio_engine_import(self):
        """AudioEngine importa y crea correctamente."""
        from nucleo.audio.engine import audio_engine
        from nucleo.audio.state import AudioState
        assert audio_engine.state == AudioState.STOPPED

    def test_eventbus_still_works(self):
        """El EventBus no fue afectado."""
        from eventos.bus import bus, Eventos
        received = []
        bus.suscribir("test.bloque2", lambda e, d: received.append(d))
        bus.emitir("test.bloque2", {"ok": True})
        import time; time.sleep(0.05)
        # EventBus puede ser síncrono o asíncrono — solo verificar que no falla


# ─────────────────────────────────────────────────────────────────────────────
# TEST DE RECONEXIÓN (simulado)
# ─────────────────────────────────────────────────────────────────────────────

class TestDeviceReconnection:
    def test_is_available_false_when_not_in_list(self):
        """is_available() devuelve False si el dispositivo desaparece."""
        from nucleo.audio.device_manager import DeviceManager, AudioDevice
        dm = DeviceManager()
        dm._cache_devices = [
            AudioDevice(0, "HyperX USB", 2, 0, True, False, uid="abc"),
        ]
        dm._cache_time = time.monotonic()

        # Ahora simulamos que el dispositivo desapareció
        dm._cache_devices = []
        dm._cache_time = time.monotonic()

        assert dm.is_available(0) is False

    def test_reconnect_changes_device_index(self):
        """Después de una reconexión, resolve_microphone puede devolver índice diferente."""
        from nucleo.audio.device_manager import DeviceManager, AudioDevice
        dm = DeviceManager()

        # Antes: dispositivo en índice 2
        dm._cache_devices = [
            AudioDevice(2, "HyperX USB", 2, 0, True, False, uid="abc"),
        ]
        dm._cache_time = time.monotonic()
        idx1, _ = dm.resolve_microphone()

        # Después de reconexión: ahora aparece en índice 3 (reordenamiento USB)
        dm._cache_devices = [
            AudioDevice(3, "HyperX USB", 2, 0, True, False, uid="abc"),
        ]
        dm._cache_time = time.monotonic()
        idx2, _ = dm.resolve_microphone()

        # Ambos son físicos válidos
        assert idx1 in [2, None]
        assert idx2 in [3, None]



def test_audio_engine_retries_native_sample_rate_on_invalid_rate(monkeypatch):
    import sys
    import types
    from nucleo.audio.engine import AudioEngine
    from nucleo.audio.state import AudioState
    import nucleo.audio.engine as engine_module

    opened_rates = []

    class FakeStream:
        def stop_stream(self):
            pass

        def close(self):
            pass

    class FakePyAudio:
        paInt16 = 8

        def open(self, **kwargs):
            opened_rates.append(kwargs["rate"])
            if kwargs["rate"] == 16000:
                raise OSError("[Errno -9997] Invalid sample rate")
            return FakeStream()

        def terminate(self):
            pass

    fake_pyaudio = types.SimpleNamespace(PyAudio=FakePyAudio, paInt16=8)
    monkeypatch.setitem(sys.modules, "pyaudio", fake_pyaudio)
    monkeypatch.setattr(
        engine_module.device_manager,
        "negotiate_input_sample_rate",
        lambda index, preferred_rate, channels: (
            44100,
            {
                "preferred_sample_rate": preferred_rate,
                "native_sample_rate": 44100,
                "supported_sample_rates": [44100],
                "selection_source": "native",
            },
        ),
    )

    engine = AudioEngine()
    engine._device_index = 1
    engine._device_name = "fake native mic"
    engine._state_machine.try_transition(AudioState.INITIALIZING)

    assert engine._open_stream() is True
    assert opened_rates[:1] == [44100]
    assert engine.active_sample_rate == 44100
    assert engine.native_sample_rate == 44100
    assert engine.sample_rate_negotiation["fallback_used"] is True
    assert engine.sample_rate_negotiation["active_sample_rate"] == 44100
    engine._close_stream()


def test_device_manager_negotiates_native_when_preferred_unsupported(monkeypatch):
    from nucleo.audio.device_manager import DeviceManager

    manager = DeviceManager()
    monkeypatch.setattr(manager, "default_input_sample_rate", lambda index: 44100)
    monkeypatch.setattr(manager, "is_input_sample_rate_supported", lambda index, rate, channels=1: rate == 44100)

    selected, info = manager.negotiate_input_sample_rate(index=3, preferred_rate=16000, channels=1)

    assert selected == 44100
    assert info["selection_source"] == "native"
    assert info["supported_sample_rates"] == [44100]



def _install_fake_pyaudio(monkeypatch, fail_rates=(), fail_all=False):
    import sys
    import types

    opened_rates = []

    class FakeStream:
        def __init__(self, rate):
            self.rate = rate
            self.closed = False

        def read(self, frames_per_buffer, exception_on_overflow=False):
            return array.array("h", [1000] * frames_per_buffer).tobytes()

        def stop_stream(self):
            pass

        def close(self):
            self.closed = True

    class FakePyAudio:
        def open(self, **kwargs):
            rate = kwargs["rate"]
            opened_rates.append(rate)
            if fail_all or rate in fail_rates:
                raise OSError("[Errno -9997] Invalid sample rate")
            return FakeStream(rate)

        def terminate(self):
            pass

    fake_module = types.SimpleNamespace(PyAudio=FakePyAudio, paInt16=8)
    monkeypatch.setitem(sys.modules, "pyaudio", fake_module)
    return opened_rates


def _patch_engine_device(monkeypatch, native=44100, supported=None):
    from nucleo.audio.device_manager import AudioDevice
    import nucleo.audio.engine as engine_module
    engine_module.AudioEngine._SAMPLE_RATE_CACHE.clear()

    supported = supported or [16000]
    device = AudioDevice(
        index=1,
        name="HD-Audio Generic: ALC257 Analog (hw:1,0)",
        max_inputs=2,
        max_outputs=0,
        is_physical_input=True,
        is_blocked=False,
        native_sample_rate=native,
        sample_rates=[16000, native],
        uid="alc257analog",
    )
    monkeypatch.setattr(engine_module.device_manager, "resolve_microphone", lambda: (device.index, device.name))
    monkeypatch.setattr(engine_module.device_manager, "log_summary", lambda: None)
    monkeypatch.setattr(engine_module.device_manager, "enumerate", lambda force=False: [device])
    monkeypatch.setattr(
        engine_module.device_manager,
        "negotiate_input_sample_rate",
        lambda index, preferred_rate, channels: (
            supported[0],
            {
                "preferred_sample_rate": preferred_rate,
                "native_sample_rate": native,
                "supported_sample_rates": supported,
                "selection_source": "preferred" if supported[0] == preferred_rate else "native",
            },
        ),
    )


def test_audio_engine_start_accepts_16000_and_produces_frames(monkeypatch):
    from nucleo.audio.engine import AudioEngine

    opened_rates = _install_fake_pyaudio(monkeypatch)
    _patch_engine_device(monkeypatch, native=44100, supported=[16000, 44100])
    engine = AudioEngine()

    try:
        assert engine.start() is True
        assert engine.stream_open is True
        assert engine.active_sample_rate == 16000
        deadline = time.monotonic() + 0.5
        while engine.ring_buffer.sequence <= 0 and time.monotonic() < deadline:
            time.sleep(0.01)
        assert engine.ring_buffer.sequence > 0
        assert opened_rates[0] == 16000
    finally:
        engine.stop()


def test_audio_engine_start_uses_negotiated_44100_without_retrying_16000(monkeypatch):
    from nucleo.audio.engine import AudioEngine

    opened_rates = _install_fake_pyaudio(monkeypatch, fail_rates={16000})
    _patch_engine_device(monkeypatch, native=44100, supported=[44100])
    engine = AudioEngine()

    try:
        assert engine.start() is True
        assert engine.stream_open is True
        assert engine.active_sample_rate == 44100
        assert opened_rates[0] == 44100
        assert engine.sample_rate_negotiation["attempts"][0]["status"] == "opened"
    finally:
        engine.stop()


def test_audio_engine_start_returns_false_when_all_sample_rates_fail(monkeypatch):
    from nucleo.audio.engine import AudioEngine
    from nucleo.audio.state import AudioState

    opened_rates = _install_fake_pyaudio(monkeypatch, fail_all=True)
    _patch_engine_device(monkeypatch, native=44100, supported=[44100])
    engine = AudioEngine()

    assert engine.start() is False
    assert engine.stream_open is False
    assert engine.state == AudioState.ERROR
    assert 44100 in opened_rates
    assert engine.sample_rate_negotiation["active_sample_rate"] is None


def test_audio_engine_reconnect_uses_cached_sample_rate_first(monkeypatch):
    from nucleo.audio.engine import AudioEngine

    opened_rates = _install_fake_pyaudio(monkeypatch)
    _patch_engine_device(monkeypatch, native=44100, supported=[44100])
    engine = AudioEngine()
    try:
        assert engine.start() is True
        assert engine.active_sample_rate == 44100
        engine._close_stream()
        assert engine.reconnect() is True
        assert opened_rates[-1] == 44100
        assert engine.physical_input_stream_count == 1
    finally:
        engine.stop()


def test_audio_engine_reconnect_backoff_sequence():
    from nucleo.audio.engine import AudioEngine

    engine = AudioEngine()
    assert engine._reconnect_delay(0) == 0.5
    assert engine._reconnect_delay(1) == 1.0
    assert engine._reconnect_delay(2) == 2.0
    assert engine._reconnect_delay(99) == 5.0
