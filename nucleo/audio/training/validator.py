"""
nucleo/audio/training/validator.py — Validación local de muestras WAV.
"""

from __future__ import annotations

import array
import hashlib
import math
import wave
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from nucleo.audio.training.dataset import ValidationStatus


@dataclass
class ValidationThresholds:
    min_duration_ms: int = 250
    max_duration_ms: int = 10000
    expected_sample_rate: int = 16000
    expected_channels: int = 1
    min_rms: float = 0.002
    clipping_peak: float = 0.999
    clipping_ratio_warning: float = 0.001
    clipping_ratio_reject: float = 0.05
    min_size_bytes: int = 44
    max_size_bytes: int = 20 * 1024 * 1024


@dataclass
class SampleValidationResult:
    status: str
    accepted: bool
    reasons: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    sample_rate: int = 0
    channels: int = 0
    duration_ms: int = 0
    rms: float = 0.0
    peak: float = 0.0
    snr_db: float = 0.0
    rms_dbfs: float = -120.0
    noise_rms_linear: Optional[float] = None
    noise_floor_dbfs: Optional[float] = None
    noise_floor_db: Optional[float] = None
    sha256: str = ""
    size_bytes: int = 0
    metadata: dict = field(default_factory=dict)


class SampleValidator:
    """Valida integridad y calidad básica sin usar servicios externos."""

    def __init__(self, thresholds: Optional[ValidationThresholds] = None) -> None:
        self.thresholds = thresholds or ValidationThresholds()

    def validate(
        self,
        filepath: str | Path,
        expected_sample_rate: Optional[int] = None,
        expected_channels: Optional[int] = None,
        noise_floor_db: Optional[float] = None,
    ) -> SampleValidationResult:
        path = Path(filepath)
        reasons: list[str] = []
        warnings: list[str] = []
        if not path.exists():
            return SampleValidationResult(
                status=ValidationStatus.REJECTED.value,
                accepted=False,
                reasons=["file_missing"],
            )

        size_bytes = path.stat().st_size
        sha256 = self.sha256(path)
        if size_bytes < self.thresholds.min_size_bytes:
            reasons.append("file_too_small")
        if size_bytes > self.thresholds.max_size_bytes:
            reasons.append("file_too_large")

        try:
            with wave.open(str(path), "rb") as wf:
                channels = wf.getnchannels()
                sample_rate = wf.getframerate()
                sample_width = wf.getsampwidth()
                frame_count = wf.getnframes()
                raw = wf.readframes(frame_count)
        except Exception as exc:
            return SampleValidationResult(
                status=ValidationStatus.REJECTED.value,
                accepted=False,
                reasons=["wav_integrity_failed"],
                sha256=sha256,
                size_bytes=size_bytes,
                metadata={"error": str(exc)},
            )

        if sample_width != 2:
            reasons.append("unsupported_sample_width")

        expected_sr = expected_sample_rate or self.thresholds.expected_sample_rate
        expected_ch = expected_channels or self.thresholds.expected_channels
        if sample_rate != expected_sr:
            reasons.append("sample_rate_mismatch")
        if channels != expected_ch:
            reasons.append("channels_mismatch")

        duration_ms = int(round((frame_count / sample_rate) * 1000)) if sample_rate else 0
        if duration_ms < self.thresholds.min_duration_ms:
            reasons.append("duration_too_short")
        if duration_ms > self.thresholds.max_duration_ms:
            reasons.append("duration_too_long")

        samples = self._pcm_to_samples(raw)
        rms = self.calculate_rms(samples)
        peak = self.calculate_peak(samples)
        clipping_ratio = self.clipping_ratio(samples)
        rms_dbfs = self.rms_to_dbfs(rms)
        estimated_noise_floor = noise_floor_db
        if estimated_noise_floor is None:
            estimated_noise_floor = self.estimate_noise_floor_db(samples, sample_rate, channels)
        noise_rms_linear = self.dbfs_to_rms(estimated_noise_floor) if estimated_noise_floor is not None else None
        snr_db = self.estimate_snr_db(rms_linear=rms, noise_floor_dbfs=estimated_noise_floor)

        if rms < self.thresholds.min_rms:
            reasons.append("silence_or_too_quiet")
        if peak >= self.thresholds.clipping_peak:
            warnings.append("peak_near_clipping")
        if clipping_ratio >= self.thresholds.clipping_ratio_warning:
            warnings.append("clipping_detected")
        if clipping_ratio >= self.thresholds.clipping_ratio_reject:
            reasons.append("excessive_clipping")

        status = ValidationStatus.ACCEPTED.value
        accepted = True
        if reasons:
            status = ValidationStatus.REJECTED.value
            accepted = False
        elif warnings:
            status = ValidationStatus.WARNING.value

        return SampleValidationResult(
            status=status,
            accepted=accepted,
            reasons=reasons,
            warnings=warnings,
            sample_rate=sample_rate,
            channels=channels,
            duration_ms=duration_ms,
            rms=round(rms, 6),
            peak=round(peak, 6),
            snr_db=round(snr_db, 2),
            rms_dbfs=round(rms_dbfs, 2),
            noise_rms_linear=round(noise_rms_linear, 8) if noise_rms_linear is not None else None,
            noise_floor_dbfs=round(estimated_noise_floor, 2) if estimated_noise_floor is not None else None,
            noise_floor_db=round(estimated_noise_floor, 2) if estimated_noise_floor is not None else None,
            sha256=sha256,
            size_bytes=size_bytes,
            metadata={
                "clipping_ratio": round(clipping_ratio, 6),
                "rms_linear": round(rms, 8),
                "rms_dbfs": round(rms_dbfs, 2),
                "noise_rms_linear": round(noise_rms_linear, 8) if noise_rms_linear is not None else None,
                "noise_floor_dbfs": round(estimated_noise_floor, 2) if estimated_noise_floor is not None else None,
                "snr_formula": "snr_db = rms_dbfs - noise_floor_dbfs",
            },
        )

    @staticmethod
    def sha256(filepath: str | Path) -> str:
        h = hashlib.sha256()
        with Path(filepath).open("rb") as f:
            for chunk in iter(lambda: f.read(1024 * 1024), b""):
                h.update(chunk)
        return h.hexdigest()

    @staticmethod
    def _pcm_to_samples(raw: bytes) -> list[float]:
        if not raw:
            return []
        data = array.array("h")
        data.frombytes(raw)
        return [sample / 32768.0 for sample in data]

    @staticmethod
    def calculate_rms(samples: list[float]) -> float:
        if not samples:
            return 0.0
        return math.sqrt(sum(s * s for s in samples) / len(samples))

    @staticmethod
    def calculate_peak(samples: list[float]) -> float:
        if not samples:
            return 0.0
        return max(abs(s) for s in samples)

    @staticmethod
    def clipping_ratio(samples: list[float]) -> float:
        if not samples:
            return 0.0
        clipped = sum(1 for s in samples if abs(s) >= 0.999)
        return clipped / len(samples)

    def estimate_noise_floor_db(self, samples: list[float], sample_rate: int, channels: int) -> float:
        if not samples or sample_rate <= 0 or channels <= 0:
            return -90.0
        window = max(1, int(sample_rate * channels * 0.02))
        rms_windows: list[float] = []
        for start in range(0, len(samples), window):
            part = samples[start:start + window]
            if part:
                rms_windows.append(self.calculate_rms(part))
        if not rms_windows:
            return -90.0
        rms_windows.sort()
        quiet_count = max(1, len(rms_windows) // 5)
        quiet_rms = sum(rms_windows[:quiet_count]) / quiet_count
        return self._amp_to_db(max(quiet_rms, 1e-6))

    @staticmethod
    def estimate_snr_db(
        rms: Optional[float] = None,
        noise_floor_db: Optional[float] = None,
        *,
        rms_linear: Optional[float] = None,
        noise_floor_dbfs: Optional[float] = None,
    ) -> float:
        signal_rms = rms_linear if rms_linear is not None else (rms if rms is not None else 0.0)
        noise_db = noise_floor_dbfs if noise_floor_dbfs is not None else noise_floor_db
        if noise_db is None:
            return 0.0
        signal_dbfs = SampleValidator.rms_to_dbfs(signal_rms)
        return signal_dbfs - noise_db

    @staticmethod
    def rms_to_dbfs(value: float) -> float:
        return 20.0 * math.log10(max(value, 1e-6))

    @staticmethod
    def dbfs_to_rms(dbfs: float) -> float:
        return 10.0 ** (dbfs / 20.0)

    @staticmethod
    def _amp_to_db(value: float) -> float:
        return SampleValidator.rms_to_dbfs(value)
