"""
nucleo/audio/processing/vad_state.py — Estados, métricas y eventos de Voice Activity Detection.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from enum import Enum
from typing import Optional


class VADState(str, Enum):
    """
    Estados posibles de actividad de voz.
    """
    SILENCE = "SILENCE"        # Silencio o ruido de fondo por debajo del umbral
    SPEECH = "SPEECH"          # Voz activa confirmada
    UNCERTAIN = "UNCERTAIN"    # Nivel intermedio / transición sin confirmar


@dataclass
class VADMetrics:
    """
    Telemetría y métricas de una ventana o frame de VAD.
    """
    probability: float = 0.0          # Probabilidad de voz [0.0, 1.0]
    rms: float = 0.0                  # RMS de la señal
    peak: float = 0.0                 # Valor de pico de la señal
    snr_db: float = 0.0               # SNR estimado en decibelios
    noise_floor: float = 0.0          # Piso de ruido estimado
    inference_latency_ms: float = 0.0 # Tiempo de cálculo/inferencia en ms
    state: VADState = VADState.SILENCE# Estado VAD actual
    speech_duration_ms: float = 0.0   # Duración del segmento de voz activo (ms)
    total_frames_processed: int = 0   # Contador total de frames procesados
    backend: str = "energy"           # "silero_onnx" o "energy_fallback"
    timestamp: float = field(default_factory=time.monotonic)


@dataclass
class VADEvent:
    """
    Datos estructurados emitidos en eventos de voz.
    """
    event_type: str                   # "voice.started", "voice.continued", "voice.ended"
    state: VADState                   # Estado actual
    metrics: VADMetrics               # Métricas del frame/transición
    speech_duration_ms: float = 0.0   # Duración acumulada de voz
    timestamp: float = field(default_factory=time.monotonic)
