"""
Calidad de datos de calibración: noise floor y system_voice.

Bloque 5.7 mantiene esto local y auditable. No borra audio ni entrena modelos
wake-word completos.
"""

from __future__ import annotations

import array
import json
import math
import wave
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from nucleo.audio.training.dataset import AudioSample, DatasetManager, ValidationStatus, utc_now


@dataclass
class NoiseFloorReport:
    training_session_id: int
    noise_rms_linear: float
    noise_floor_dbfs: float
    method: str
    sample_count: int
    source_category: str = "environment"
    sample_ids: list[int] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {
            "training_session_id": self.training_session_id,
            "noise_rms_linear": round(self.noise_rms_linear, 8),
            "noise_floor_dbfs": round(self.noise_floor_dbfs, 5),
            "method": self.method,
            "sample_count": self.sample_count,
            "source_category": self.source_category,
            "sample_ids": self.sample_ids,
        }


@dataclass
class SystemVoiceQuality:
    sample_id: int | None
    content_present: bool
    rms_above_environment: bool
    likely_environment_only: bool
    source_confirmed: bool
    rms: float
    peak: float
    environment_rms: Optional[float] = None
    reason: str = ""

    def as_dict(self) -> dict:
        return {
            "sample_id": self.sample_id,
            "content_present": self.content_present,
            "rms_above_environment": self.rms_above_environment,
            "likely_environment_only": self.likely_environment_only,
            "source_confirmed": self.source_confirmed,
            "rms": round(self.rms, 6),
            "peak": round(self.peak, 6),
            "environment_rms": round(self.environment_rms, 6) if self.environment_rms is not None else None,
            "reason": self.reason,
        }


class CalibrationQualityAnalyzer:
    """Audita calidad de datasets sin depender de hardware ni servicios externos."""

    def __init__(self, dataset_manager: Optional[DatasetManager] = None) -> None:
        self.dataset = dataset_manager or DatasetManager()

    def compute_environment_noise_floor(self, training_session_id: int, persist: bool = False) -> NoiseFloorReport:
        samples = self.dataset.list_samples(
            training_session_id=training_session_id,
            category="environment",
            accepted=True,
            validation_status=ValidationStatus.ACCEPTED.value,
        )
        rms_values: list[float] = []
        ids: list[int] = []
        for sample in samples:
            path = self.dataset.absolute_sample_path(sample.filepath)
            if not path.exists():
                continue
            rms, _peak = self.wav_rms_peak(path)
            if rms > 0:
                rms_values.append(rms)
                if sample.id is not None:
                    ids.append(sample.id)
        if not rms_values:
            report = NoiseFloorReport(
                training_session_id=training_session_id,
                noise_rms_linear=0.001,
                noise_floor_dbfs=self.rms_to_dbfs(0.001),
                method="environment_samples_rms_median:no_valid_environment_samples_default",
                sample_count=0,
                sample_ids=[],
            )
        else:
            # Median is stable against a single bumped environment recording.
            ordered = sorted(rms_values)
            mid = len(ordered) // 2
            if len(ordered) % 2:
                noise_rms = ordered[mid]
            else:
                noise_rms = (ordered[mid - 1] + ordered[mid]) / 2.0
            report = NoiseFloorReport(
                training_session_id=training_session_id,
                noise_rms_linear=noise_rms,
                noise_floor_dbfs=self.rms_to_dbfs(noise_rms),
                method="environment_samples_rms_median",
                sample_count=len(rms_values),
                sample_ids=ids,
            )
        if persist:
            self.persist_noise_floor(report)
        return report

    def persist_noise_floor(self, report: NoiseFloorReport) -> None:
        with self.dataset.db.connection() as conn:
            row = conn.execute("SELECT metadata_json FROM training_sessions WHERE id=?", (report.training_session_id,)).fetchone()
            metadata = json.loads(row["metadata_json"] or "{}") if row else {}
            metadata["noise_floor"] = report.as_dict()
            metadata["noise_floor_updated_at"] = utc_now()
            # Keep legacy column in dBFS while richer units live in metadata.
            conn.execute(
                "UPDATE training_sessions SET noise_floor_db=?, metadata_json=? WHERE id=?",
                (report.noise_floor_dbfs, json.dumps(metadata, ensure_ascii=False), report.training_session_id),
            )

    def analyze_system_voice_sample(self, sample: AudioSample, environment_rms: Optional[float] = None) -> SystemVoiceQuality:
        path = self.dataset.absolute_sample_path(sample.filepath)
        rms, peak = self.wav_rms_peak(path)
        threshold = max((environment_rms or 0.0) * 1.8, 0.01)
        peak_threshold = max((environment_rms or 0.0) * 6.0, 0.05)
        rms_above = rms >= threshold
        content_present = bool(rms_above or peak >= peak_threshold)
        source_confirmed = sample.metadata.get("source") == "piper_jarvis" or sample.label in {"piper_jarvis", "system_voice"}
        likely_environment_only = not content_present
        reason = "content_present" if content_present else "rms_peak_close_to_environment"
        return SystemVoiceQuality(
            sample_id=sample.id,
            content_present=content_present,
            rms_above_environment=rms_above,
            likely_environment_only=likely_environment_only,
            source_confirmed=source_confirmed,
            rms=rms,
            peak=peak,
            environment_rms=environment_rms,
            reason=reason,
        )

    def analyze_system_voice_session(self, training_session_id: int, persist: bool = False) -> list[SystemVoiceQuality]:
        noise = self.compute_environment_noise_floor(training_session_id, persist=False)
        samples = self.dataset.list_samples(
            training_session_id=training_session_id,
            category="system_voice",
            accepted=True,
            validation_status=ValidationStatus.ACCEPTED.value,
        )
        results = [self.analyze_system_voice_sample(sample, environment_rms=noise.noise_rms_linear) for sample in samples]
        if persist:
            for sample, quality in zip(samples, results):
                self.dataset.update_sample_metadata(sample.id, {"system_voice_quality": quality.as_dict()})
        return results

    @staticmethod
    def wav_rms_peak(path: Path) -> tuple[float, float]:
        with wave.open(str(path), "rb") as wf:
            raw = wf.readframes(wf.getnframes())
        if not raw:
            return 0.0, 0.0
        data = array.array("h")
        data.frombytes(raw)
        values = [sample / 32768.0 for sample in data]
        rms = math.sqrt(sum(v * v for v in values) / len(values)) if values else 0.0
        peak = max((abs(v) for v in values), default=0.0)
        return rms, peak

    @staticmethod
    def rms_to_dbfs(value: float) -> float:
        return 20.0 * math.log10(max(value, 1e-6))
