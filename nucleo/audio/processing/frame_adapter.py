"""
nucleo/audio/processing/frame_adapter.py — Adaptación y reslicing de frames de audio para VAD.

Silero VAD requiere tamaños de ventana específicos (512 muestras = 32ms a 16kHz),
mientras que AudioEngine captura en chunks de 1024 muestras u otros tamaños.
Este módulo garantiza que el flujo de PCM se convierta y fragmente exactamente
al tamaño esperado por los modelos sin perder ni desfasar muestras.
"""

from __future__ import annotations

import array
import math
from typing import Generator, List, Optional
import numpy as np


def resample_pcm16_mono(pcm_bytes: bytes, input_sample_rate: int, output_sample_rate: int) -> bytes:
    """Resamplea PCM int16 mono preservando amplitud para VAD/wake-word."""
    if not pcm_bytes or input_sample_rate <= 0 or output_sample_rate <= 0 or input_sample_rate == output_sample_rate:
        return pcm_bytes
    data = np.frombuffer(pcm_bytes, dtype=np.int16)
    if data.size == 0:
        return b""
    try:
        from math import gcd
        from scipy.signal import resample_poly

        divisor = gcd(input_sample_rate, output_sample_rate)
        up = output_sample_rate // divisor
        down = input_sample_rate // divisor
        resampled = resample_poly(data.astype(np.float32), up, down)
    except Exception:
        ratio = output_sample_rate / float(input_sample_rate)
        new_size = max(1, int(round(data.size * ratio)))
        src = np.arange(data.size, dtype=np.float32)
        dst = np.linspace(0, data.size - 1, new_size, dtype=np.float32)
        resampled = np.interp(dst, src, data.astype(np.float32))
    resampled = np.clip(np.rint(resampled), -32768, 32767).astype(np.int16)
    return resampled.tobytes()


class NoiseFloorEstimator:
    """
    Estimador adaptativo de piso de ruido mediante media móvil exponencial (EMA).
    """

    def __init__(self, initial_noise: float = 0.005, alpha: float = 0.02, min_floor: float = 0.0001) -> None:
        self.noise_floor = initial_noise
        self.alpha = alpha
        self.min_floor = min_floor

    def update(self, rms: float, is_speech: bool = False) -> float:
        """
        Actualiza el piso de ruido solo en frames que no son voz activa
        o cuando el nivel es inferior al piso actual.
        """
        if not is_speech or rms < self.noise_floor:
            self.noise_floor = (1.0 - self.alpha) * self.noise_floor + self.alpha * rms
            self.noise_floor = max(self.min_floor, self.noise_floor)
        return self.noise_floor


class FrameAdapter:
    """
    Acumula y fracciona bytes PCM int16 en chunks de tamaño exacto para VAD.
    """

    def __init__(self, target_samples: int = 512, sample_rate: int = 16000, channels: int = 1) -> None:
        self.target_samples = target_samples
        self.sample_rate = sample_rate
        self.channels = channels
        self.bytes_per_sample = 2  # 16-bit PCM = 2 bytes
        self.target_bytes = self.target_samples * self.channels * self.bytes_per_sample
        self._buffer = bytearray()

    def feed(self, pcm_bytes: bytes) -> list[bytes]:
        """
        Agrega bytes al buffer interno y extrae todos los chunks completos de tamaño target_bytes.
        Cualquier resto permanece en el buffer para el siguiente frame.

        Returns:
            Lista de chunks de bytes de tamaño exacto self.target_bytes.
        """
        if not pcm_bytes:
            return []

        self._buffer.extend(pcm_bytes)
        chunks: list[bytes] = []

        while len(self._buffer) >= self.target_bytes:
            chunk = bytes(self._buffer[:self.target_bytes])
            del self._buffer[:self.target_bytes]
            chunks.append(chunk)

        return chunks

    def reset(self) -> None:
        """Limpia el buffer residual."""
        self._buffer.clear()

    @property
    def buffered_samples(self) -> int:
        return len(self._buffer) // (self.channels * self.bytes_per_sample)

    @staticmethod
    def pcm_to_float32(pcm_bytes: bytes) -> np.ndarray:
        """
        Convierte bytes PCM 16-bit little-endian a un array numpy float32 normalizado [-1.0, 1.0].
        """
        int16_arr = np.frombuffer(pcm_bytes, dtype=np.int16)
        return (int16_arr.astype(np.float32) / 32768.0).copy()

    @staticmethod
    def calculate_rms(samples: np.ndarray | bytes) -> float:
        """
        Calcula el valor RMS de muestras (en float32 normalizado o bytes PCM).
        """
        if isinstance(samples, bytes):
            if not samples:
                return 0.0
            int16_arr = np.frombuffer(samples, dtype=np.int16)
            if len(int16_arr) == 0:
                return 0.0
            float_arr = int16_arr.astype(np.float32) / 32768.0
        else:
            float_arr = samples

        if len(float_arr) == 0:
            return 0.0
        return float(np.sqrt(np.mean(float_arr ** 2)))

    @staticmethod
    def calculate_peak(samples: np.ndarray | bytes) -> float:
        """
        Calcula el valor absoluto pico en rango [0.0, 1.0].
        """
        if isinstance(samples, bytes):
            if not samples:
                return 0.0
            int16_arr = np.frombuffer(samples, dtype=np.int16)
            if len(int16_arr) == 0:
                return 0.0
            return float(np.max(np.abs(int16_arr)) / 32768.0)
        else:
            if len(samples) == 0:
                return 0.0
            return float(np.max(np.abs(samples)))

    @staticmethod
    def estimate_snr_db(rms: float, noise_floor: float) -> float:
        """
        Calcula el SNR estimado en dB.
        """
        signal_power = max(rms, 1e-6)
        noise_power = max(noise_floor, 1e-6)
        ratio = signal_power / noise_power
        if ratio <= 0:
            return 0.0
        return float(20.0 * math.log10(ratio))
