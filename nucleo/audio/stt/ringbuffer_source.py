"""Speech-to-text source backed by AudioEngine -> RingBuffer.

This module deliberately does not open microphone hardware. It converts audio
frames already captured by AudioEngine into ``speech_recognition.AudioData`` and
uses the configured STT provider on that buffer.
"""

from __future__ import annotations

import collections
import logging
import time
import uuid
from dataclasses import dataclass
from typing import Optional

import speech_recognition as sr  # type: ignore[import]

from config import IDIOMA_STR, PHRASE_TIME_LIMIT, TIMEOUT_ESCUCHA
from eventos.bus import Eventos, bus
from nucleo.audio.processing.vad import VADProcessor
from nucleo.audio.processing.vad_state import VADState
from nucleo.audio.ring_buffer import AudioFrame, RingBuffer

logger = logging.getLogger("jarvis.audio.stt.ringbuffer")


class SttCaptureTimeout(TimeoutError):
    """Raised when RingBuffer STT does not capture a speech utterance in time."""


@dataclass
class SttCaptureResult:
    audio_data: sr.AudioData
    pcm: bytes
    sample_rate: int
    channels: int
    duration_ms: float
    frames_captured: int
    started_by_vad: bool


class RingBufferSttSource:
    """Captures utterances from an existing AudioEngine RingBuffer consumer."""

    def __init__(
        self,
        *,
        audio_engine=None,
        ring_buffer: RingBuffer | None = None,
        recognizer: sr.Recognizer | None = None,
        vad: VADProcessor | None = None,
        consumer_prefix: str = "stt",
        start_engine: bool = True,
        preroll_ms: int = 300,
        min_phrase_ms: int = 250,
    ) -> None:
        self.audio_engine = audio_engine
        self.ring_buffer = ring_buffer
        self.recognizer = recognizer or sr.Recognizer()
        self.vad = vad or VADProcessor(emit_events=False)
        self.consumer_prefix = consumer_prefix
        self.start_engine = start_engine
        self.preroll_ms = int(preroll_ms)
        self.min_phrase_ms = int(min_phrase_ms)

    def listen_and_transcribe(
        self,
        *,
        timeout: float = TIMEOUT_ESCUCHA,
        phrase_time_limit: float = PHRASE_TIME_LIMIT,
        language: str = IDIOMA_STR,
        stop_event=None,
    ) -> str | None:
        """Capture one utterance and transcribe it with the current STT provider."""
        try:
            capture = self.capture_phrase(timeout=timeout, phrase_time_limit=phrase_time_limit, stop_event=stop_event)
        except SttCaptureTimeout:
            logger.debug("Timeout: no se detectó habla en RingBuffer STT.")
            return None

        return self.transcribe(capture, language=language, stop_event=stop_event)

    def transcribe(self, capture: SttCaptureResult, *, language: str = IDIOMA_STR, stop_event=None) -> str | None:
        """Transcribe an already captured phrase through the existing provider."""
        if stop_event is not None and stop_event.is_set():
            return None
        try:
            text = self.recognizer.recognize_google(capture.audio_data, language=language)
        except sr.UnknownValueError:
            logger.debug("Audio no reconocible desde RingBuffer STT.")
            return None
        except sr.RequestError as exc:
            logger.error("Error en Google Speech API: %s", exc)
            return None

        if stop_event is not None and stop_event.is_set():
            return None
        text = text.strip().lower()
        if text:
            logger.info("Texto reconocido desde RingBuffer: '%s'", text)
            bus.emitir("stt.final", {"texto": text, "source": "audio_engine_ringbuffer"})
        return text or None

    def capture_phrase(
        self,
        *,
        timeout: float = TIMEOUT_ESCUCHA,
        phrase_time_limit: float = PHRASE_TIME_LIMIT,
        stop_event=None,
    ) -> SttCaptureResult:
        """Capture a speech phrase from RingBuffer using VAD boundaries."""
        engine = self._engine()
        if not getattr(engine, "is_running", False):
            if not self.start_engine:
                raise RuntimeError("AudioEngine no está activo para STT")
            if not engine.start():
                raise RuntimeError(f"AudioEngine no pudo iniciar para STT: {getattr(engine, 'last_capture_error', '')}")

        rb = self.ring_buffer or engine.ring_buffer
        consumer = f"{self.consumer_prefix}_{uuid.uuid4().hex[:8]}"
        rb.register_consumer(consumer)
        self.vad.reset()

        frames: list[AudioFrame] = []
        preroll: collections.deque[AudioFrame] = collections.deque(maxlen=16)
        started = False
        started_at: float | None = None
        sample_rate = int(getattr(engine, "active_sample_rate", 16000) or 16000)
        channels = 1
        deadline = time.monotonic() + float(timeout)

        try:
            while time.monotonic() < deadline:
                if stop_event is not None and stop_event.is_set():
                    raise SttCaptureTimeout("stt_capture_cancelled")
                frame = rb.get(consumer, timeout=0.05)
                if frame is None:
                    continue
                sample_rate = int(frame.sample_rate)
                channels = int(frame.channels)

                metrics = self.vad.process_pcm(frame.data, sample_rate=frame.sample_rate)
                latest = metrics[-1] if metrics else self.vad.get_latest_metrics()
                is_speech = latest.state == VADState.SPEECH or latest.probability >= self.vad.speech_threshold

                if not started:
                    preroll.append(frame)
                    if is_speech:
                        started = True
                        started_at = time.monotonic()
                        frames.extend(list(preroll))
                        bus.emitir("stt.capture.started", {"source": "audio_engine_ringbuffer"})
                    continue

                frames.append(frame)
                elapsed = time.monotonic() - (started_at or time.monotonic())
                if elapsed >= float(phrase_time_limit):
                    break
                if latest.state == VADState.SILENCE and elapsed * 1000.0 >= self.min_phrase_ms:
                    break

            if not frames:
                raise SttCaptureTimeout("stt_no_speech_detected")

            pcm = b"".join(frame.data for frame in frames)
            duration_ms = (len(pcm) / max(1, sample_rate * channels * 2)) * 1000.0
            if duration_ms < self.min_phrase_ms:
                raise SttCaptureTimeout("stt_phrase_too_short")

            audio = sr.AudioData(pcm, sample_rate, 2)
            bus.emitir(
                "stt.capture.finished",
                {
                    "source": "audio_engine_ringbuffer",
                    "duration_ms": round(duration_ms, 1),
                    "sample_rate": sample_rate,
                    "frames": len(frames),
                },
            )
            return SttCaptureResult(audio, pcm, sample_rate, channels, duration_ms, len(frames), True)
        finally:
            rb.unregister_consumer(consumer)

    def _engine(self):
        if self.audio_engine is not None:
            return self.audio_engine
        from nucleo.audio.engine import audio_engine

        self.audio_engine = audio_engine
        return self.audio_engine


_default_source: RingBufferSttSource | None = None


def escuchar_desde_audio_engine(*, stop_event=None) -> str | None:
    """Functional API used by the productive listener."""
    global _default_source
    if _default_source is None:
        _default_source = RingBufferSttSource()
        _default_source.recognizer.operation_timeout = 3
    return _default_source.listen_and_transcribe(stop_event=stop_event)
