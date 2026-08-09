"""
nucleo/audio/preflight.py — comprobación de disponibilidad real de captura.

No abre streams propios: usa AudioEngine y verifica que su RingBuffer reciba
frames antes de iniciar flujos que dependen de audio real.
"""

from __future__ import annotations

import time
from dataclasses import asdict, dataclass, field
from typing import Optional

from nucleo.audio.device_manager import AudioDevice, device_manager


@dataclass
class AudioPreflightResult:
    ok: bool = False
    error: str = ""
    device_index: Optional[int] = None
    device_name: Optional[str] = None
    device_uid: str = ""
    device_type: str = ""
    requested_sample_rate: int = 16000
    native_sample_rate: Optional[int] = None
    active_sample_rate: Optional[int] = None
    sample_rate_negotiation: dict = field(default_factory=dict)
    stream_open: bool = False
    audio_state: str = ""
    frames_before: int = 0
    frames_after: int = 0
    frames_received: int = 0
    ring_buffer_receives_frames: bool = False
    last_capture_error: str = ""
    started_engine: bool = False
    audio_engine_id: int = 0
    ring_buffer_id: int = 0
    devices: list[dict] = field(default_factory=list)
    alsa_jack_note: str = (
        "ALSA/JACK warnings during enumeration are usually diagnostic noise; "
        "PyAudio open/read errors and zero RingBuffer frames are capture failures."
    )

    def to_dict(self) -> dict:
        return asdict(self)


class AudioCaptureUnavailable(RuntimeError):
    """AudioEngine no produjo frames reales en el RingBuffer dentro del timeout."""

    def __init__(self, message: str, result: Optional[AudioPreflightResult] = None, details: Optional[dict] = None) -> None:
        super().__init__(message)
        self.result = result
        self.details = details or (result.to_dict() if result is not None else {})


class SpeechDetectionTimeout(RuntimeError):
    """Llegaron frames, pero VAD no confirmó voz antes del timeout absoluto."""

    def __init__(self, message: str, details: Optional[dict] = None) -> None:
        super().__init__(message)
        self.details = details or {}


def run_audio_capture_preflight(
    audio_engine=None,
    timeout_s: float = 3.0,
    start_engine: bool = True,
    require_frames: bool = True,
    stop_after: bool = False,
    raise_on_failure: bool = False,
    consumer_name: str = "audio_preflight",
) -> AudioPreflightResult:
    """Comprueba dispositivo, stream y frames de AudioEngine/RingBuffer."""
    if audio_engine is None:
        from nucleo.audio.engine import audio_engine as default_engine
        audio_engine = default_engine

    result = AudioPreflightResult()
    result.devices = [_device_to_dict(device) for device in device_manager.enumerate(force=True)]

    started_here = False
    try:
        if not bool(getattr(audio_engine, "is_running", False)):
            if not start_engine:
                result.error = "audio_engine_not_running"
                _fill_engine_fields(result, audio_engine)
                return _finish(result, raise_on_failure)
            started = bool(audio_engine.start())
            started_here = started
            result.started_engine = started
            if not started:
                result.error = "audio_engine_start_failed"
                _fill_engine_fields(result, audio_engine)
                return _finish(result, raise_on_failure)

        _fill_engine_fields(result, audio_engine)
        if not result.stream_open:
            result.error = "audio_stream_not_open"
            return _finish(result, raise_on_failure)

        rb = getattr(audio_engine, "ring_buffer", None)
        if rb is None:
            result.error = "ring_buffer_missing"
            return _finish(result, raise_on_failure)

        result.frames_before = int(getattr(rb, "sequence", 0))
        if require_frames:
            received = _wait_for_frames(rb, consumer_name, timeout_s)
            result.frames_received = received
            result.frames_after = int(getattr(rb, "sequence", result.frames_before))
            result.ring_buffer_receives_frames = received > 0 or result.frames_after > result.frames_before
            _fill_engine_fields(result, audio_engine)
            if not result.ring_buffer_receives_frames:
                result.error = "ring_buffer_no_frames"
                return _finish(result, raise_on_failure)
        else:
            result.frames_after = int(getattr(rb, "sequence", result.frames_before))

        result.ok = True
        result.error = ""
        return result
    finally:
        if stop_after and started_here:
            try:
                audio_engine.stop()
            except Exception:
                pass


def _wait_for_frames(rb, consumer_name: str, timeout_s: float) -> int:
    rb.register_consumer(consumer_name)
    deadline = time.monotonic() + max(0.0, timeout_s)
    received = 0
    try:
        while time.monotonic() < deadline:
            frame = rb.get(consumer_name, timeout=min(0.05, max(0.0, deadline - time.monotonic())))
            if frame is not None:
                received += 1
                break
        return received
    finally:
        rb.unregister_consumer(consumer_name)


def _fill_engine_fields(result: AudioPreflightResult, engine) -> None:
    result.device_index = getattr(engine, "_device_index", None)
    result.device_name = getattr(engine, "device_name", None) or getattr(engine, "_device_name", None)
    result.device_uid = str(getattr(engine, "device_uid", None) or "")
    selected = _find_device(result.device_index, result.device_name)
    if selected is not None:
        result.device_type = selected.device_type
        if not result.device_uid:
            result.device_uid = selected.uid
    result.requested_sample_rate = int(getattr(engine, "preferred_sample_rate", getattr(engine, "SAMPLE_RATE", 16000)) or 16000)
    result.native_sample_rate = getattr(engine, "native_sample_rate", None)
    result.active_sample_rate = getattr(engine, "active_sample_rate", None)
    result.sample_rate_negotiation = getattr(engine, "sample_rate_negotiation", {}) or {}
    result.stream_open = bool(getattr(engine, "stream_open", getattr(engine, "_stream", None) is not None))
    state = getattr(engine, "state", "")
    result.audio_state = state.value if hasattr(state, "value") else str(state)
    result.last_capture_error = str(getattr(engine, "last_capture_error", "") or "")
    result.audio_engine_id = id(engine)
    rb = getattr(engine, "ring_buffer", None)
    result.ring_buffer_id = id(rb) if rb is not None else 0


def _finish(result: AudioPreflightResult, raise_on_failure: bool) -> AudioPreflightResult:
    result.ok = not bool(result.error)
    if raise_on_failure and not result.ok:
        raise AudioCaptureUnavailable(result.error, result)
    return result


def _find_device(index: Optional[int], name: Optional[str]) -> Optional[AudioDevice]:
    try:
        for device in device_manager.enumerate():
            if index is not None and device.index == index:
                return device
            if name and device.name == name:
                return device
    except Exception:
        return None
    return None


def _device_to_dict(device: AudioDevice) -> dict:
    return {
        "index": device.index,
        "name": device.name,
        "max_inputs": device.max_inputs,
        "max_outputs": device.max_outputs,
        "is_physical_input": device.is_physical_input,
        "is_blocked": device.is_blocked,
        "block_reason": device.block_reason,
        "device_type": device.device_type,
        "uid": device.uid,
        "native_sample_rate": device.native_sample_rate,
        "sample_rates": list(device.sample_rates),
    }
