"""
nucleo/audio/ring_buffer.py — Ring buffer thread-safe para distribución de frames.

El AudioEngine captura frames de audio en un único stream PyAudio.
El RingBuffer los distribuye a múltiples consumidores independientes:

  PyAudio Stream (un solo stream)
          ↓
     [RingBuffer]
     /    |    \\
  Meter  VAD  WakeWord  STT  AEC-Reference  Monitor
    ↓     ↓     ↓       ↓       ↓              ↓
  (nivel) (vad) (detect) (text) (echo ref)  (UI level)

Características:
- Thread-safe con threading.Condition
- Soporte para múltiples consumidores con offsets independientes
- Drop de frames si el consumidor es lento (no bloquea el productor)
- Métricas de drop rate por consumidor
"""

from __future__ import annotations

import threading
from dataclasses import dataclass, field
from typing import Optional


@dataclass
class AudioFrame:
    """Un frame de audio capturado del micrófono."""
    data: bytes            # PCM raw int16 little-endian
    timestamp: float       # time.monotonic() al capturar
    sequence: int          # Número de secuencia global
    sample_rate: int       # Hz
    channels: int          # 1 = mono
    dtype: str = "int16"   # Formato de los samples


@dataclass
class ConsumerStats:
    """Estadísticas por consumidor."""
    consumed: int = 0
    dropped: int = 0

    @property
    def drop_rate(self) -> float:
        total = self.consumed + self.dropped
        return self.dropped / total if total > 0 else 0.0


class RingBuffer:
    """
    Ring buffer MPSC (multi-producer single-consumer) para frames de audio.

    Diseño:
    - Un único productor (AudioEngine) escribe frames.
    - N consumidores (Meter, VAD, STT, etc.) leen a su propio ritmo.
    - Si un consumidor es lento, sus frames más viejos se descartan (DROP),
      no se bloquea el productor.
    - El buffer se implementa como deque circular (collections.deque con maxlen).
    """

    def __init__(self, capacity: int = 256) -> None:
        """
        Args:
            capacity: Número máximo de AudioFrame que se mantienen en memoria.
                      Frames más viejos se descartan automáticamente.
        """
        import collections
        self._capacity = capacity
        self._buffer: "collections.deque[AudioFrame]" = collections.deque(maxlen=capacity)
        self._lock = threading.Lock()
        self._condition = threading.Condition(self._lock)
        self._sequence = 0  # secuencia global del productor

        # Registro de consumidores: nombre → secuencia del último frame leído
        self._consumers: dict[str, int] = {}
        self._stats: dict[str, ConsumerStats] = {}

    # ─────────────────────────────────────────────────────────────────────────
    # PRODUCTOR API
    # ─────────────────────────────────────────────────────────────────────────

    def push(self, data: bytes, timestamp: float, sample_rate: int = 16000, channels: int = 1) -> None:
        """
        Empuja un frame al buffer.

        Nunca bloquea. Si el buffer está lleno, el deque descarta
        automáticamente el frame más antiguo.
        """
        with self._condition:
            self._sequence += 1
            frame = AudioFrame(
                data=data,
                timestamp=timestamp,
                sequence=self._sequence,
                sample_rate=sample_rate,
                channels=channels,
            )
            self._buffer.append(frame)
            self._condition.notify_all()

    # ─────────────────────────────────────────────────────────────────────────
    # CONSUMIDOR API
    # ─────────────────────────────────────────────────────────────────────────

    def register_consumer(self, name: str) -> None:
        """Registra un consumidor. Debe llamarse antes de get()."""
        with self._lock:
            if name not in self._consumers:
                self._consumers[name] = self._sequence  # empieza desde ahora
                self._stats[name] = ConsumerStats()

    def unregister_consumer(self, name: str) -> None:
        """Elimina un consumidor."""
        with self._lock:
            self._consumers.pop(name, None)
            self._stats.pop(name, None)

    def get(self, consumer: str, timeout: float = 0.1) -> Optional[AudioFrame]:
        """
        Obtiene el siguiente frame disponible para el consumidor dado.

        Bloquea hasta que haya un frame nuevo o expire el timeout.

        Args:
            consumer: Nombre registrado del consumidor.
            timeout: Máximo tiempo de espera en segundos.

        Returns:
            AudioFrame, o None si timeout.
        """
        with self._condition:
            last_seq = self._consumers.get(consumer, 0)

            # Buscar frame con secuencia > last_seq
            def _find() -> Optional[AudioFrame]:
                for frame in reversed(self._buffer):
                    if frame.sequence > last_seq:
                        return frame
                return None

            frame = _find()
            if frame is None:
                # Esperar a que llegue un frame nuevo
                self._condition.wait(timeout)
                frame = _find()

            if frame is None:
                return None

            # Detectar drops: ¿cuántos frames saltamos?
            if consumer in self._consumers:
                prev_seq = self._consumers[consumer]
                if frame.sequence > prev_seq + 1:
                    # Hubo drops (frames anteriores ya fueron descartados del deque)
                    dropped_count = frame.sequence - prev_seq - 1
                    if consumer in self._stats:
                        self._stats[consumer].dropped += dropped_count

                self._consumers[consumer] = frame.sequence
                if consumer in self._stats:
                    self._stats[consumer].consumed += 1

            return frame

    def get_batch(self, consumer: str, max_frames: int = 10) -> list[AudioFrame]:
        """
        Obtiene hasta max_frames pendientes para el consumidor sin bloquear.

        Útil para consumidores batch (e.g., VAD que procesa chunks).
        """
        with self._lock:
            last_seq = self._consumers.get(consumer, 0)
            pending = [f for f in self._buffer if f.sequence > last_seq]
            pending.sort(key=lambda f: f.sequence)
            batch = pending[:max_frames]

            if batch:
                if consumer in self._consumers:
                    self._consumers[consumer] = batch[-1].sequence
                    if consumer in self._stats:
                        self._stats[consumer].consumed += len(batch)

            return batch

    def stats(self, consumer: str) -> Optional[ConsumerStats]:
        """Devuelve estadísticas de drops/consumo del consumidor."""
        with self._lock:
            return self._stats.get(consumer)

    def all_stats(self) -> dict[str, ConsumerStats]:
        """Devuelve estadísticas de todos los consumidores."""
        with self._lock:
            return dict(self._stats)

    def clear(self) -> None:
        """Vacía el buffer. No afecta los offsets de consumidores."""
        with self._condition:
            self._buffer.clear()

    @property
    def size(self) -> int:
        with self._lock:
            return len(self._buffer)

    @property
    def sequence(self) -> int:
        with self._lock:
            return self._sequence
