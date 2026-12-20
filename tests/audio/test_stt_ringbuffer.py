
from __future__ import annotations

import math
import threading
import time

import pytest

from nucleo.audio.processing.vad_state import VADMetrics, VADState
from nucleo.audio.ring_buffer import RingBuffer
from nucleo.audio.stt.ringbuffer_source import RingBufferSttSource


class FakeEngine:
    def __init__(self, rb):
        self.ring_buffer = rb
        self.is_running = True
        self.active_sample_rate = 44100
        self.started = 0
        self.last_capture_error = ""

    def start(self):
        self.started += 1
        self.is_running = True
        return True


class FakeVad:
    speech_threshold = 0.5

    def __init__(self, states):
        self.states = list(states)
        self.reset_count = 0
        self.calls = 0
        self.latest = VADMetrics(state=VADState.SILENCE, probability=0.0)

    def reset(self):
        self.reset_count += 1

    def process_pcm(self, data, sample_rate=None):
        self.calls += 1
        state = self.states.pop(0) if self.states else VADState.SILENCE
        prob = 0.9 if state == VADState.SPEECH else 0.01
        self.latest = VADMetrics(state=state, probability=prob)
        return [self.latest]

    def get_latest_metrics(self):
        return self.latest


class FakeRecognizer:
    def __init__(self):
        self.audio = None

    def recognize_google(self, audio, language):
        self.audio = audio
        return "Abre Firefox"


def _pcm_frame(sample_rate=44100, samples=1024, amp=1200):
    data = bytearray()
    for i in range(samples):
        value = int(amp * math.sin(2 * math.pi * 440 * i / sample_rate))
        data.extend(int(value).to_bytes(2, "little", signed=True))
    return bytes(data)


def test_ringbuffer_stt_captures_audio_data_without_microphone():
    rb = RingBuffer(capacity=32)
    engine = FakeEngine(rb)
    source = RingBufferSttSource(
        audio_engine=engine,
        ring_buffer=rb,
        vad=FakeVad([VADState.SPEECH, VADState.SPEECH, VADState.SILENCE]),
        min_phrase_ms=1,
    )

    def producer():
        time.sleep(0.02)
        for _ in range(4):
            rb.push(_pcm_frame(), time.monotonic(), sample_rate=44100, channels=1)
            time.sleep(0.01)

    thread = threading.Thread(target=producer)
    thread.start()
    result = source.capture_phrase(timeout=1.0, phrase_time_limit=0.5)
    thread.join(timeout=1.0)

    assert result.sample_rate == 44100
    assert result.audio_data.sample_rate == 44100
    assert result.frames_captured >= 2
    assert result.duration_ms > 0
    assert engine.started == 0


def test_ringbuffer_stt_transcribes_with_existing_recognizer():
    rb = RingBuffer(capacity=32)
    recognizer = FakeRecognizer()
    source = RingBufferSttSource(
        audio_engine=FakeEngine(rb),
        ring_buffer=rb,
        recognizer=recognizer,
        vad=FakeVad([VADState.SPEECH, VADState.SILENCE]),
        min_phrase_ms=1,
    )

    def producer():
        time.sleep(0.02)
        for _ in range(3):
            rb.push(_pcm_frame(), time.monotonic(), sample_rate=44100, channels=1)
            time.sleep(0.01)

    thread = threading.Thread(target=producer)
    thread.start()
    text = source.listen_and_transcribe(timeout=1.0, phrase_time_limit=0.5)
    thread.join(timeout=1.0)

    assert text == "abre firefox"
    assert recognizer.audio is not None


def test_stt_ringbuffer_source_does_not_reference_microphone():
    source = __import__("pathlib").Path("nucleo/audio/stt/ringbuffer_source.py").read_text(encoding="utf-8")
    assert "sr.Microphone" not in source
    assert "Microphone(" not in source


def test_productive_listener_defaults_to_ringbuffer_stt(monkeypatch):
    import nucleo.audio.stt as stt
    import nucleo.cerebro as cerebro
    import nucleo.voz as voz
    from nucleo.listener_voz import ListenerVoz

    listener = ListenerVoz()
    processed = []
    calls = {"stt": 0}

    values = iter(["abre firefox", None])

    def fake_stt(*, stop_event):
        assert stop_event is listener._stop_event
        calls["stt"] += 1
        value = next(values)
        if value is None:
            listener._stop_event.set()
        return value

    monkeypatch.delenv("JARVIS_LEGACY_STT", raising=False)
    with voz._proc_lock:
        voz._tts_active = False
        voz._last_tts_text = ""
        voz._last_tts_finished_at = 0.0
    monkeypatch.setattr(stt, "escuchar_desde_audio_engine", fake_stt)
    monkeypatch.setattr(cerebro, "sesion_activa", lambda: True)

    listener.iniciar(lambda text: processed.append(text))
    deadline = time.monotonic() + 1.0
    while listener._thread and listener._thread.is_alive() and time.monotonic() < deadline:
        time.sleep(0.01)
    listener.detener()

    assert calls["stt"] >= 1
    assert processed == ["abre firefox"]
