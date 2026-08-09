"""
nucleo/audio/training/recorder.py — Grabación WAV desde RingBuffer.

No abre PyAudio, SpeechRecognition ni ningún dispositivo. El único origen de
audio permitido es el RingBuffer producido por AudioEngine.
"""

from __future__ import annotations

import threading
import time
import wave
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from eventos.bus import bus
from nucleo.audio.ring_buffer import AudioFrame, RingBuffer


@dataclass
class RecordingResult:
    filepath: Path
    sample_rate: int
    channels: int
    duration_ms: int
    frames_written: int
    bytes_written: int
    started_at: float
    stopped_at: float
    metadata: dict = field(default_factory=dict)


class TrainingRecorder:
    """Consumidor de RingBuffer que escribe muestras WAV PCM int16."""

    def __init__(
        self,
        ring_buffer: Optional[RingBuffer] = None,
        consumer_name: str = "training_recorder",
    ) -> None:
        self._ring_buffer = ring_buffer
        self.consumer_name = consumer_name
        self._lock = threading.Lock()
        self._capturing = False
        self._frames: list[AudioFrame] = []
        self._output_path: Optional[Path] = None
        self._started_at = 0.0
        self._category = "positive"
        self._label = "jarvis"

    @property
    def is_capturing(self) -> bool:
        with self._lock:
            return self._capturing

    @property
    def ring_buffer(self) -> RingBuffer:
        return self._resolve_ring_buffer()

    def _resolve_ring_buffer(self) -> RingBuffer:
        if self._ring_buffer is not None:
            return self._ring_buffer
        from nucleo.audio.engine import audio_engine
        return audio_engine.ring_buffer

    def start_capture(
        self,
        output_path: str | Path,
        category: str = "positive",
        label: str = "jarvis",
        include_preroll: bool = True,
    ) -> None:
        rb = self._resolve_ring_buffer()
        with self._lock:
            if self._capturing:
                raise RuntimeError("Ya hay una captura de entrenamiento activa")
            self._frames = []
            self._output_path = Path(output_path)
            self._output_path.parent.mkdir(parents=True, exist_ok=True)
            self._started_at = time.monotonic()
            self._category = category
            self._label = label
            rb.register_consumer(self.consumer_name)
            if include_preroll:
                self._frames.extend(self._collect_preroll(rb))
            self._capturing = True
        bus.emitir("training.recording.started", {"filepath": str(output_path), "category": category})

    def consume_available(self, max_frames: int = 64) -> int:
        rb = self._resolve_ring_buffer()
        frames = rb.get_batch(self.consumer_name, max_frames=max_frames)
        if not frames:
            return 0
        with self._lock:
            if not self._capturing:
                return 0
            self._frames.extend(frames)
        return len(frames)

    def capture_for(
        self,
        output_path: str | Path,
        duration_ms: int,
        category: str = "positive",
        label: str = "jarvis",
        timeout: float = 0.05,
    ) -> RecordingResult:
        self.start_capture(output_path, category=category, label=label)
        rb = self._resolve_ring_buffer()
        deadline = time.monotonic() + (duration_ms / 1000.0)
        while time.monotonic() < deadline:
            frame = rb.get(self.consumer_name, timeout=timeout)
            if frame is not None:
                with self._lock:
                    if self._capturing:
                        self._frames.append(frame)
        return self.stop_capture()

    def stop_capture(self) -> RecordingResult:
        rb = self._resolve_ring_buffer()
        self.consume_available()
        with self._lock:
            if not self._capturing:
                raise RuntimeError("No hay captura de entrenamiento activa")
            frames = list(self._frames)
            output_path = self._output_path
            started_at = self._started_at
            self._capturing = False
            self._frames = []
            self._output_path = None
        rb.unregister_consumer(self.consumer_name)
        if output_path is None:
            raise RuntimeError("Ruta de salida no configurada")
        result = self._write_wav(output_path, frames, started_at)
        bus.emitir(
            "training.recording.stopped",
            {
                "filepath": str(result.filepath),
                "duration_ms": result.duration_ms,
                "frames_written": result.frames_written,
            },
        )
        return result

    def cancel_capture(self) -> None:
        rb = self._resolve_ring_buffer()
        with self._lock:
            self._capturing = False
            self._frames = []
            self._output_path = None
        rb.unregister_consumer(self.consumer_name)

    def _write_wav(self, path: Path, frames: list[AudioFrame], started_at: float) -> RecordingResult:
        sample_rate = frames[0].sample_rate if frames else 16000
        channels = frames[0].channels if frames else 1
        pcm = b"".join(frame.data for frame in frames)
        with wave.open(str(path), "wb") as wf:
            wf.setnchannels(channels)
            wf.setsampwidth(2)
            wf.setframerate(sample_rate)
            wf.writeframes(pcm)
        sample_count = len(pcm) // (2 * max(channels, 1))
        duration_ms = int(round((sample_count / sample_rate) * 1000)) if sample_rate else 0
        stopped_at = time.monotonic()
        return RecordingResult(
            filepath=path,
            sample_rate=sample_rate,
            channels=channels,
            duration_ms=duration_ms,
            frames_written=len(frames),
            bytes_written=len(pcm),
            started_at=started_at,
            stopped_at=stopped_at,
            metadata={"category": self._category, "label": self._label},
        )

    def _collect_preroll(self, rb: RingBuffer) -> list[AudioFrame]:
        """Usa pre-roll sólo si RingBuffer lo expone en el futuro."""
        for attr in ("recent_frames", "snapshot"):
            candidate = getattr(rb, attr, None)
            if callable(candidate):
                try:
                    frames = candidate()
                    return list(frames or [])
                except Exception:
                    return []
        return []
