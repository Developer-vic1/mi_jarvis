"""
Controlador audio-reactivo para visualizaciones JARVIS.

Convierte señales objetivas (RMS, VAD, TTS amplitude, wake score) en intensidad
visual estable 0..1. No abre micrófono: consume valores ya emitidos por
AudioEngine/TTS/EventBus.
"""

from __future__ import annotations

import math
import time
from dataclasses import dataclass, field
from typing import Optional


@dataclass
class AudioReactiveParameters:
    attack_ms: float = 45.0
    release_ms: float = 240.0
    sensitivity: float = 1.8
    minimum: float = 0.0
    maximum: float = 1.0
    noise_gate: float = 0.015


@dataclass
class AudioReactiveSnapshot:
    raw_level: float
    normalized: float
    intensity: float
    source: str
    vad_active: bool = False
    timestamp: float = field(default_factory=time.monotonic)


class AudioReactiveController:
    """Suaviza señales de audio para animación visual."""

    def __init__(self, params: Optional[AudioReactiveParameters] = None) -> None:
        self.params = params or AudioReactiveParameters()
        self._intensity = 0.0
        self._last_timestamp: Optional[float] = None
        self._last_snapshot = AudioReactiveSnapshot(0.0, 0.0, 0.0, "idle")

    @property
    def intensity(self) -> float:
        return self._intensity

    @property
    def last_snapshot(self) -> AudioReactiveSnapshot:
        return self._last_snapshot

    def reset(self) -> None:
        self._intensity = 0.0
        self._last_timestamp = None
        self._last_snapshot = AudioReactiveSnapshot(0.0, 0.0, 0.0, "idle")

    def update(
        self,
        *,
        rms: Optional[float] = None,
        level: Optional[float] = None,
        tts_amplitude: Optional[float] = None,
        wake_score: Optional[float] = None,
        vad_active: bool = False,
        source: str = "microphone",
        timestamp: Optional[float] = None,
    ) -> AudioReactiveSnapshot:
        now = timestamp if timestamp is not None else time.monotonic()
        raw = self._select_raw_level(rms, level, tts_amplitude, wake_score)
        normalized = self._normalize(raw)
        if raw < self.params.noise_gate and not vad_active and source != "tts":
            normalized = 0.0

        dt_ms = 16.0 if self._last_timestamp is None else max(0.0, (now - self._last_timestamp) * 1000.0)
        tau = self.params.attack_ms if normalized > self._intensity else self.params.release_ms
        alpha = 1.0 if tau <= 0 else 1.0 - math.exp(-dt_ms / tau)
        self._intensity += (normalized - self._intensity) * alpha
        self._intensity = self._clamp(self._intensity, 0.0, 1.0)
        self._last_timestamp = now
        self._last_snapshot = AudioReactiveSnapshot(
            raw_level=raw,
            normalized=normalized,
            intensity=self._intensity,
            source=source,
            vad_active=vad_active,
            timestamp=now,
        )
        return self._last_snapshot

    def visual_parameters(self) -> dict:
        """Valores listos para core 3D/QML/GTK renderer."""
        i = self._intensity
        return {
            "core_scale": round(1.0 + i * 0.18, 5),
            "halo_intensity": round(0.15 + i * 0.85, 5),
            "ring_displacement": round(i * 0.28, 5),
            "orbital_speed": round(0.45 + i * 1.75, 5),
            "particle_energy": round(i, 5),
            "waveform_gain": round(0.35 + i * 1.2, 5),
        }

    def _select_raw_level(self, *values: Optional[float]) -> float:
        numeric = [float(v) for v in values if v is not None]
        return self._clamp(max(numeric) if numeric else 0.0, 0.0, 1.0)

    def _normalize(self, raw: float) -> float:
        span = max(1e-6, self.params.maximum - self.params.minimum)
        normalized = (raw - self.params.minimum) / span
        normalized = self._clamp(normalized * self.params.sensitivity, 0.0, 1.0)
        return normalized

    @staticmethod
    def _clamp(value: float, minimum: float, maximum: float) -> float:
        return max(minimum, min(maximum, float(value)))
