"""
nucleo/audio/wake_word/evaluator.py — evaluación offline contra datasets locales.
"""

from __future__ import annotations

import array
import math
import statistics
import time
import wave
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional

from nucleo.audio.training.dataset import AudioSample, DatasetManager, ValidationStatus
from nucleo.audio.wake_word.detector import OPENWAKEWORD_CHUNK_MS, OPENWAKEWORD_CHUNK_SAMPLES, OPENWAKEWORD_SAMPLE_RATE, WakeDetection, WakeWordDetector
from nucleo.audio.wake_word.registry import ModelRegistry

POSITIVE_CATEGORIES = {"positive", "validation"}
NEGATIVE_CATEGORIES = {"negative", "hard_negative", "environment", "system_voice"}
EVAL_CATEGORIES = ("positive", "negative", "hard_negative", "validation")
ProgressCallback = Callable[[str, dict], None]


@dataclass
class ScoredSample:
    sample_id: int | None
    session_id: int | None
    category: str
    expected_positive: bool
    score: float
    detected_at_model_threshold: bool
    threshold: float
    latency_ms: float
    duration_ms: int
    filepath: str
    sample_rate_original: int = 0
    sample_rate_processed: int = OPENWAKEWORD_SAMPLE_RATE
    mean_score: float = 0.0
    max_score_time_ms: float | None = None
    max_score_chunk: int | None = None
    selected_key: str = ""
    prediction_keys: list[str] = field(default_factory=list)
    num_chunks: int = 0
    chunk_samples: int = OPENWAKEWORD_CHUNK_SAMPLES
    chunk_duration_ms: float = OPENWAKEWORD_CHUNK_MS
    metadata: dict = field(default_factory=dict)
    detection: WakeDetection | None = None


@dataclass
class WakeWordEvaluationResult:
    model_id: str
    profile_id: str
    sample_count: int
    threshold: float = 0.0
    true_positives: int = 0
    false_positives: int = 0
    true_negatives: int = 0
    false_negatives: int = 0
    precision: float = 0.0
    recall: float = 0.0
    false_reject_rate: float = 0.0
    false_accept_rate: float = 0.0
    false_accepts: int = 0
    false_accepts_per_hour: float = 0.0
    latency_mean_ms: float = 0.0
    latency_p50_ms: float = 0.0
    latency_p95_ms: float = 0.0
    by_category: dict = field(default_factory=dict)
    detections: list[WakeDetection] = field(default_factory=list)
    scored_samples: list[ScoredSample] = field(default_factory=list)
    inference_elapsed_s: float = 0.0

    def as_metrics(self) -> dict:
        return {
            "threshold": self.threshold,
            "true_positives": self.true_positives,
            "false_positives": self.false_positives,
            "true_negatives": self.true_negatives,
            "false_negatives": self.false_negatives,
            "precision": self.precision,
            "recall": self.recall,
            "false_reject_rate": self.false_reject_rate,
            "false_accept_rate": self.false_accept_rate,
            "false_accepts": self.false_accepts,
            "false_accepts_per_hour": self.false_accepts_per_hour,
            "latency_mean_ms": self.latency_mean_ms,
            "latency_p50_ms": self.latency_p50_ms,
            "latency_p95_ms": self.latency_p95_ms,
        }


class WakeWordEvaluator:
    """Evalúa un detector contra muestras ya capturadas; no entrena modelos."""

    def __init__(
        self,
        dataset_manager: Optional[DatasetManager] = None,
        detector: Optional[WakeWordDetector] = None,
        registry: Optional[ModelRegistry] = None,
    ) -> None:
        self.dataset = dataset_manager or DatasetManager()
        self.detector = detector or WakeWordDetector()
        self.registry = registry

    def collect_samples(
        self,
        profile_id: str = "owner",
        categories: tuple[str, ...] = EVAL_CATEGORIES,
        training_session_id: Optional[int] = None,
        session_status: Optional[str | tuple[str, ...]] = None,
        validation_status: Optional[str | tuple[str, ...]] = ValidationStatus.ACCEPTED.value,
    ) -> list[AudioSample]:
        samples: list[AudioSample] = []
        for category in categories:
            samples.extend(
                self.dataset.list_samples(
                    profile_id=profile_id,
                    category=category,
                    training_session_id=training_session_id,
                    accepted=True,
                    validation_status=validation_status,
                    session_status=session_status,
                )
            )
        return samples

    def score_samples(
        self,
        samples: list[AudioSample],
        profile_id: str = "owner",
        progress_callback: Optional[ProgressCallback] = None,
        include_timeline: bool = False,
    ) -> tuple[list[ScoredSample], float]:
        scored: list[ScoredSample] = []
        start = time.perf_counter()
        total = len(samples)
        for index, sample in enumerate(samples, start=1):
            path = self.dataset.absolute_sample_path(sample.filepath)
            if not path.exists():
                if progress_callback:
                    progress_callback("inference", {"current": index, "total": total, "missing": sample.filepath})
                continue
            pcm, sample_rate, duration_ms = self._read_wav(path)
            detection = self.detector.process_pcm_streaming(
                pcm,
                sample_rate=sample_rate,
                profile_id=profile_id,
                reset_before=True,
                reset_after=True,
                include_timeline=include_timeline,
            )
            expected_positive = sample.category in POSITIVE_CATEGORIES
            metadata = detection.metadata or {}
            scored.append(
                ScoredSample(
                    sample_id=sample.id,
                    session_id=sample.training_session_id,
                    category=sample.category,
                    expected_positive=expected_positive,
                    score=detection.score,
                    detected_at_model_threshold=detection.detected,
                    threshold=detection.threshold,
                    latency_ms=detection.latency_ms,
                    duration_ms=duration_ms or sample.duration_ms,
                    filepath=sample.filepath,
                    sample_rate_original=sample_rate,
                    sample_rate_processed=int(metadata.get("processed_sample_rate", metadata.get("model_sample_rate", OPENWAKEWORD_SAMPLE_RATE)) or OPENWAKEWORD_SAMPLE_RATE),
                    mean_score=float(metadata.get("mean_score", detection.score) or 0.0),
                    max_score_time_ms=metadata.get("max_score_time_ms"),
                    max_score_chunk=metadata.get("max_score_chunk"),
                    selected_key=str(metadata.get("selected_key", "")),
                    prediction_keys=list(metadata.get("prediction_keys", [])),
                    num_chunks=int(metadata.get("num_chunks", 0) or 0),
                    chunk_samples=int(metadata.get("chunk_samples", OPENWAKEWORD_CHUNK_SAMPLES) or OPENWAKEWORD_CHUNK_SAMPLES),
                    chunk_duration_ms=float(metadata.get("chunk_duration_ms", OPENWAKEWORD_CHUNK_MS) or OPENWAKEWORD_CHUNK_MS),
                    metadata={"sample_metadata": sample.metadata, "wake_metadata": metadata},
                    detection=detection,
                )
            )
            if progress_callback:
                progress_callback("inference", {"current": index, "total": total})
        return scored, time.perf_counter() - start

    def evaluate(
        self,
        profile_id: str = "owner",
        categories: tuple[str, ...] = EVAL_CATEGORIES,
        update_registry: bool = False,
        training_session_id: Optional[int] = None,
        session_status: Optional[str | tuple[str, ...]] = None,
        scored_samples: Optional[list[ScoredSample]] = None,
        threshold: Optional[float] = None,
        progress_callback: Optional[ProgressCallback] = None,
        include_timeline: bool = False,
    ) -> WakeWordEvaluationResult:
        inference_elapsed = 0.0
        if scored_samples is None:
            samples = self.collect_samples(
                profile_id=profile_id,
                categories=categories,
                training_session_id=training_session_id,
                session_status=session_status,
            )
            scored_samples, inference_elapsed = self.score_samples(samples, profile_id=profile_id, progress_callback=progress_callback, include_timeline=include_timeline)
        result = self.evaluate_scored(profile_id, scored_samples, threshold=threshold)
        result.inference_elapsed_s = round(inference_elapsed, 5)
        if update_registry and self.registry is not None:
            try:
                self.registry.update_metrics(int(self.detector.model_id), result.as_metrics())
            except Exception:
                pass
        return result

    def evaluate_scored(
        self,
        profile_id: str,
        scored_samples: list[ScoredSample],
        threshold: Optional[float] = None,
    ) -> WakeWordEvaluationResult:
        threshold_value = self.detector.threshold if threshold is None else float(threshold)
        tp = fp = tn = fn = 0
        latencies: list[float] = []
        by_category: dict[str, dict] = {}
        negative_duration_ms = 0
        detections: list[WakeDetection] = []

        for scored in scored_samples:
            detected = scored.score >= threshold_value
            latencies.append(scored.latency_ms)
            if scored.detection is not None:
                detections.append(scored.detection)
            bucket = by_category.setdefault(scored.category, {"total": 0, "detected": 0, "missed": 0})
            bucket["total"] += 1
            if detected:
                bucket["detected"] += 1
            else:
                bucket["missed"] += 1

            if scored.expected_positive and detected:
                tp += 1
            elif scored.expected_positive and not detected:
                fn += 1
            elif not scored.expected_positive and detected:
                fp += 1
            else:
                tn += 1
            if not scored.expected_positive:
                negative_duration_ms += scored.duration_ms

        precision = tp / (tp + fp) if (tp + fp) else 0.0
        recall = tp / (tp + fn) if (tp + fn) else 0.0
        frr = fn / (tp + fn) if (tp + fn) else 0.0
        far = fp / (fp + tn) if (fp + tn) else 0.0
        false_accepts_per_hour = fp / (negative_duration_ms / 3_600_000.0) if negative_duration_ms > 0 else 0.0

        return WakeWordEvaluationResult(
            model_id=self.detector.model_id,
            profile_id=profile_id,
            sample_count=len(scored_samples),
            threshold=round(threshold_value, 5),
            true_positives=tp,
            false_positives=fp,
            true_negatives=tn,
            false_negatives=fn,
            precision=round(precision, 5),
            recall=round(recall, 5),
            false_reject_rate=round(frr, 5),
            false_accept_rate=round(far, 5),
            false_accepts=fp,
            false_accepts_per_hour=round(false_accepts_per_hour, 5),
            latency_mean_ms=round(statistics.mean(latencies), 5) if latencies else 0.0,
            latency_p50_ms=round(statistics.median(latencies), 5) if latencies else 0.0,
            latency_p95_ms=round(self._percentile(latencies, 95), 5) if latencies else 0.0,
            by_category=by_category,
            detections=detections,
            scored_samples=list(scored_samples),
        )

    def sweep_thresholds(
        self,
        profile_id: str = "owner",
        start: float = 0.3,
        stop: float = 0.9,
        step: float = 0.05,
        categories: tuple[str, ...] = EVAL_CATEGORIES,
        training_session_id: Optional[int] = None,
        session_status: Optional[str | tuple[str, ...]] = None,
        scored_samples: Optional[list[ScoredSample]] = None,
        progress_callback: Optional[ProgressCallback] = None,
    ) -> list[WakeWordEvaluationResult]:
        """Evalúa thresholds sobre scores cacheados; no reejecuta ONNX por threshold."""
        inference_elapsed = 0.0
        if scored_samples is None:
            samples = self.collect_samples(
                profile_id=profile_id,
                categories=categories,
                training_session_id=training_session_id,
                session_status=session_status,
            )
            scored_samples, inference_elapsed = self.score_samples(samples, profile_id=profile_id, progress_callback=progress_callback)
            if progress_callback:
                progress_callback("inference_complete", {"total": len(scored_samples), "elapsed_s": round(inference_elapsed, 3)})

        results: list[WakeWordEvaluationResult] = []
        thresholds = []
        value = start
        while value <= stop + 1e-9:
            thresholds.append(round(value, 5))
            value += step
        total = len(thresholds)
        for index, value in enumerate(thresholds, start=1):
            result = self.evaluate_scored(profile_id, scored_samples, threshold=value)
            result.inference_elapsed_s = round(inference_elapsed, 5)
            results.append(result)
            if progress_callback:
                progress_callback("sweep", {"current": index, "total": total, "threshold": value})
        return results

    def score_distribution(self, scored_samples: list[ScoredSample]) -> dict:
        by_category: dict[str, list[float]] = {}
        for scored in scored_samples:
            by_category.setdefault(scored.category, []).append(scored.score)
        return {category: self._score_summary(scores) for category, scores in sorted(by_category.items())}

    def scored_sample_rows(self, scored_samples: list[ScoredSample], top: int = 0) -> list[dict]:
        rows = [self._scored_row(sample) for sample in scored_samples]
        rows.sort(key=lambda row: row["max_wake_score"], reverse=True)
        return rows[:top] if top and top > 0 else rows

    def inspect_sample(self, sample: AudioSample, include_timeline: bool = False, profile_id: str = "owner") -> dict:
        path = self.dataset.absolute_sample_path(sample.filepath)
        info = self.inspect_wav(path)
        scored, _ = self.score_samples([sample], profile_id=profile_id, include_timeline=include_timeline)
        row = self._scored_row(scored[0]) if scored else {}
        return {
            "sample_id": sample.id,
            "training_session_id": sample.training_session_id,
            "category": sample.category,
            "label": sample.label,
            "filepath": sample.filepath,
            "metadata": sample.metadata,
            "wav": info,
            "score": row,
            "timeline": (scored[0].metadata.get("wake_metadata", {}).get("timeline", []) if scored else []),
            "system_voice_content_present": self.system_voice_content_present(sample, info),
        }

    def inspect_wav(self, path: Path) -> dict:
        with wave.open(str(path), "rb") as wf:
            channels = wf.getnchannels()
            sample_rate = wf.getframerate()
            sample_width = wf.getsampwidth()
            frame_count = wf.getnframes()
            pcm = wf.readframes(frame_count)
        samples = self._pcm_to_float_samples(pcm)
        rms = self._rms(samples)
        peak = max((abs(s) for s in samples), default=0.0)
        duration_ms = int(round(frame_count / sample_rate * 1000)) if sample_rate else 0
        return {
            "exists": path.exists(),
            "valid_wav": True,
            "channels": channels,
            "sample_width": sample_width,
            "sample_rate": sample_rate,
            "frames": frame_count,
            "duration_ms": duration_ms,
            "size_bytes": path.stat().st_size if path.exists() else 0,
            "rms": round(rms, 6),
            "peak": round(peak, 6),
            "non_empty_pcm": bool(pcm and frame_count > 0),
            "voice_like_energy": bool(rms >= 0.002 and peak >= 0.01),
        }

    def system_voice_content_present(self, sample: AudioSample, wav_info: Optional[dict] = None) -> bool:
        if sample.category != "system_voice":
            return False
        info = wav_info or self.inspect_wav(self.dataset.absolute_sample_path(sample.filepath))
        return bool(info.get("rms", 0.0) >= 0.01 or info.get("peak", 0.0) >= 0.05)

    @classmethod
    def _score_summary(cls, scores: list[float]) -> dict:
        if not scores:
            return {"count": 0, "min": 0.0, "max": 0.0, "mean": 0.0, "median": 0.0, "p50": 0.0, "p90": 0.0, "p95": 0.0}
        ordered = sorted(scores)
        return {
            "count": len(scores),
            "min": round(min(scores), 5),
            "max": round(max(scores), 5),
            "mean": round(statistics.mean(scores), 5),
            "median": round(statistics.median(scores), 5),
            "p50": round(cls._percentile(ordered, 50), 5),
            "p90": round(cls._percentile(ordered, 90), 5),
            "p95": round(cls._percentile(ordered, 95), 5),
        }

    @staticmethod
    def _scored_row(sample: ScoredSample) -> dict:
        variant = sample.metadata.get("sample_metadata", {}).get("variant", "")
        return {
            "sample_id": sample.sample_id,
            "session_id": sample.session_id,
            "category": sample.category,
            "variant": variant,
            "duration_ms": sample.duration_ms,
            "sample_rate_original": sample.sample_rate_original,
            "sample_rate_processed": sample.sample_rate_processed,
            "max_wake_score": sample.score,
            "mean_wake_score": round(sample.mean_score, 5),
            "max_score_time_ms": sample.max_score_time_ms,
            "max_score_chunk": sample.max_score_chunk,
            "model_output_key": sample.selected_key,
            "prediction_keys": sample.prediction_keys,
            "num_inference_windows": sample.num_chunks,
            "chunk_samples": sample.chunk_samples,
            "chunk_duration_ms": sample.chunk_duration_ms,
            "latency_ms": sample.latency_ms,
            "filepath": sample.filepath,
        }

    @staticmethod
    def _pcm_to_float_samples(raw: bytes) -> list[float]:
        if not raw:
            return []
        data = array.array("h")
        data.frombytes(raw)
        return [value / 32768.0 for value in data]

    @staticmethod
    def _rms(samples: list[float]) -> float:
        if not samples:
            return 0.0
        return math.sqrt(sum(sample * sample for sample in samples) / len(samples))

    def _read_wav(self, path: Path) -> tuple[bytes, int, int]:
        with wave.open(str(path), "rb") as wf:
            sample_rate = wf.getframerate()
            frames = wf.getnframes()
            pcm = wf.readframes(frames)
        duration_ms = int(round(frames / sample_rate * 1000)) if sample_rate else 0
        return pcm, sample_rate, duration_ms

    @staticmethod
    def _percentile(values: list[float], percentile: int) -> float:
        if not values:
            return 0.0
        values = sorted(values)
        if len(values) == 1:
            return values[0]
        rank = (len(values) - 1) * (percentile / 100.0)
        low = int(rank)
        high = min(low + 1, len(values) - 1)
        weight = rank - low
        return values[low] * (1 - weight) + values[high] * weight
