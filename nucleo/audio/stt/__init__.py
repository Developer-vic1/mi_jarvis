"""STT adapters that consume AudioEngine/RingBuffer audio only."""

from nucleo.audio.stt.ringbuffer_source import (
    RingBufferSttSource,
    SttCaptureResult,
    SttCaptureTimeout,
    escuchar_desde_audio_engine,
)

__all__ = [
    "RingBufferSttSource",
    "SttCaptureResult",
    "SttCaptureTimeout",
    "escuchar_desde_audio_engine",
]
