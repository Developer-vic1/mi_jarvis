"""
nucleo/audio/processing/energy_vad.py — Fallback de Voice Activity Detection basado en energía (RMS/SNR).

Utilizado cuando ONNX Runtime o el modelo de Silero no están disponibles.
Calcula la probabilidad de voz en base a la relación señal/ruido (SNR) y energía RMS
utilizando un estimador adaptativo de piso de ruido ambiental y una función sigmoide suave.
"""

from __future__ import annotations

import math
import time
import numpy as np
from nucleo.audio.processing.frame_adapter import FrameAdapter, NoiseFloorEstimator


class EnergyVAD:
    """
    Detector VAD basado en energía y SNR adaptable.
    """

    def __init__(
        self,
        initial_noise_floor: float = 0.005,
        target_snr_db: float = 8.0,
        slope: float = 4.0,
        min_rms_threshold: float = 0.008,
    ) -> None:
        """
        Args:
            initial_noise_floor: Estimación inicial del piso de ruido (RMS normalizado).
            target_snr_db: SNR en dB donde la probabilidad calculada es 0.5.
            slope: Pendiente de la función sigmoide para suavizar la transición.
            min_rms_threshold: RMS mínimo absoluto requerido para considerar habla.
        """
        self.noise_estimator = NoiseFloorEstimator(initial_noise=initial_noise_floor)
        self.target_snr_db = target_snr_db
        self.slope = slope
        self.min_rms_threshold = min_rms_threshold
        self._last_probability = 0.0

    @property
    def noise_floor(self) -> float:
        return self.noise_estimator.noise_floor

    def reset(self) -> None:
        """Reinicia el estado y el estimador de ruido."""
        self.noise_estimator = NoiseFloorEstimator()
        self._last_probability = 0.0

    def predict(self, audio_chunk: np.ndarray | bytes) -> tuple[float, float, float, float, float]:
        """
        Calcula la probabilidad de voz basada en RMS y SNR adaptativo.

        Returns:
            (probability: float, rms: float, peak: float, snr_db: float, latency_ms: float)
        """
        t_start = time.perf_counter()

        rms = FrameAdapter.calculate_rms(audio_chunk)
        peak = FrameAdapter.calculate_peak(audio_chunk)

        # Actualizar piso de ruido si la probabilidad anterior era baja
        is_speech = self._last_probability > 0.5
        noise_floor = self.noise_estimator.update(rms, is_speech=is_speech)

        # Calcular SNR
        snr_db = FrameAdapter.estimate_snr_db(rms, noise_floor)

        # Si el RMS absoluto es menor que el umbral mínimo de ruido del micrófono, es silencio
        if rms < self.min_rms_threshold:
            prob = 0.0
        else:
            # Función sigmoide sobre la diferencia respecto a target_snr_db
            diff = (snr_db - self.target_snr_db) / max(0.1, self.slope)
            # Evitar overflow en exp
            diff_clamped = max(-20.0, min(20.0, diff))
            prob = float(1.0 / (1.0 + math.exp(-diff_clamped)))

        self._last_probability = prob
        latency_ms = (time.perf_counter() - t_start) * 1000.0

        return prob, rms, peak, snr_db, latency_ms
