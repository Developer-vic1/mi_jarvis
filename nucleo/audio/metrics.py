"""
nucleo/audio/metrics.py — Telemetría del AudioEngine.

Registra:
- Frames capturados, drops de buffer, xruns de PyAudio
- Latencia del pipeline (tiempo captura → entrega al consumidor)
- Uso de CPU del proceso de captura
- Reconexiones de dispositivo
- RMS/nivel promedio por ventana de tiempo

Expone los datos al EventBus para que la UI pueda mostrarlos en tiempo real.
"""

from __future__ import annotations

import threading
import time
from collections import deque
from dataclasses import dataclass, field


@dataclass
class AudioMetrics:
    """Snapshot de métricas en un momento dado."""
    frames_captured: int = 0
    frames_dropped: int = 0
    xruns: int = 0
    reconnections: int = 0
    avg_latency_ms: float = 0.0
    avg_rms: float = 0.0
    peak_rms: float = 0.0
    uptime_s: float = 0.0
    consumer_drops: dict[str, int] = field(default_factory=dict)

    @property
    def drop_rate(self) -> float:
        total = self.frames_captured + self.frames_dropped
        return self.frames_dropped / total if total > 0 else 0.0


class MetricsCollector:
    """
    Colector de métricas thread-safe para el AudioEngine.

    Diseño:
    - El productor (AudioEngine) llama a record_frame() en cada ciclo.
    - Los consumidores llaman a snapshot() cuando necesitan el estado.
    - La ventana de RMS usa una deque de longitud fija para calcular promedio
      sin acumular memoria indefinidamente.
    """

    RMS_WINDOW = 50  # Frames para calcular RMS promedio

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._frames_captured = 0
        self._frames_dropped = 0
        self._xruns = 0
        self._reconnections = 0
        self._latencies_ms: deque[float] = deque(maxlen=100)
        self._rms_window: deque[float] = deque(maxlen=self.RMS_WINDOW)
        self._peak_rms: float = 0.0
        self._start_time: float = time.monotonic()

    def record_frame(self, rms: float = 0.0, latency_ms: float = 0.0) -> None:
        """Registra un frame capturado con su RMS y latencia."""
        with self._lock:
            self._frames_captured += 1
            self._rms_window.append(rms)
            if rms > self._peak_rms:
                self._peak_rms = rms
            if latency_ms > 0:
                self._latencies_ms.append(latency_ms)

    def record_drop(self, count: int = 1) -> None:
        """Registra frames descartados (buffer overflow)."""
        with self._lock:
            self._frames_dropped += count

    def record_xrun(self) -> None:
        """Registra un xrun (overflow/underflow de PyAudio)."""
        with self._lock:
            self._xruns += 1

    def record_reconnection(self) -> None:
        """Registra una reconexión de dispositivo."""
        with self._lock:
            self._reconnections += 1

    def snapshot(self) -> AudioMetrics:
        """Devuelve un snapshot inmutable de las métricas actuales."""
        with self._lock:
            avg_latency = (
                sum(self._latencies_ms) / len(self._latencies_ms)
                if self._latencies_ms else 0.0
            )
            avg_rms = (
                sum(self._rms_window) / len(self._rms_window)
                if self._rms_window else 0.0
            )
            return AudioMetrics(
                frames_captured=self._frames_captured,
                frames_dropped=self._frames_dropped,
                xruns=self._xruns,
                reconnections=self._reconnections,
                avg_latency_ms=round(avg_latency, 2),
                avg_rms=round(avg_rms, 4),
                peak_rms=round(self._peak_rms, 4),
                uptime_s=round(time.monotonic() - self._start_time, 1),
            )

    def reset(self) -> None:
        """Resetea contadores (útil al reiniciar el engine)."""
        with self._lock:
            self._frames_captured = 0
            self._frames_dropped = 0
            self._xruns = 0
            self._reconnections = 0
            self._latencies_ms.clear()
            self._rms_window.clear()
            self._peak_rms = 0.0
            self._start_time = time.monotonic()
