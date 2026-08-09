"""
nucleo/audio/training/service.py — Servicio estable de calibración de voz.

Bloque 5.9: concentra la lógica reusable para CLI, UI futura y comandos de voz.
No entrena modelos automáticamente, no promueve modelos y no cambia thresholds
productivos sin una acción explícita externa.
"""

from __future__ import annotations

import hashlib
import json
import os
import pickle
import platform
import statistics
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from pathlib import Path
from typing import Optional

import joblib
import numpy as np

from eventos.bus import bus
from nucleo.audio.training.calibration import (
    OwnerCalibrationConfig,
    OwnerVoiceCalibrationManager,
    independent_owner_validation_config,
    independent_owner_validation_protocol,
    owner_voice_calibration_protocol,
)
from nucleo.audio.training.dataset import AudioSample, DatasetManager, ValidationStatus, utc_now
from nucleo.audio.training.orchestrator import CaptureSpec, TrainingFlowResult, TrainingStepKind, TrainingStepSpec, VoiceTrainingManager
from nucleo.audio.training.quality import CalibrationQualityAnalyzer
from nucleo.audio.training.session import TrainingSessionStatus
from nucleo.audio.wake_word.features import OpenWakeWordFeatureExtractor, WakeFeature
from nucleo.audio.wake_word.personalization import DataLeakageError, FrozenPersonalizedWakeEvaluator
from nucleo.audio.wake_word.registry import ModelRegistry
from nucleo.memoria.memory_engine import MemoryEngine


class VoiceSessionType(str, Enum):
    TRAINING = "TRAINING"
    CALIBRATION = "CALIBRATION"
    VALIDATION = "VALIDATION"
    QUICK_CHECK = "QUICK_CHECK"


@dataclass
class VariantRecommendation:
    target: str
    status: str
    priority: str
    reason: str
    metrics: dict = field(default_factory=dict)

    def as_dict(self) -> dict:
        return {
            "target": self.target,
            "status": self.status,
            "priority": self.priority,
            "reason": self.reason,
            "metrics": self.metrics,
        }


@dataclass
class VoiceCalibrationRecommendation:
    profile_id: str
    source_session_id: Optional[int]
    recommendations: list[VariantRecommendation]
    summary: str
    generated_at: str = field(default_factory=utc_now)

    def as_dict(self) -> dict:
        return {
            "profile_id": self.profile_id,
            "source_session_id": self.source_session_id,
            "summary": self.summary,
            "generated_at": self.generated_at,
            "recommendations": [item.as_dict() for item in self.recommendations],
        }


@dataclass
class ThresholdAnalysisResult:
    profile_id: str
    artifact_dir: Path
    train_session_id: int
    validation_session_id: int
    threshold_current: float
    sweep: list[dict]
    false_positives_at_current: list[dict]
    false_negatives_at_current: list[dict]
    recommendation: VoiceCalibrationRecommendation
    artifact_hash_before: dict
    artifact_hash_after: dict
    artifact_immutable: bool
    classifier_state_unchanged: bool
    fit_called: bool = False
    active_model_changed: bool = False
    threshold_changed: bool = False
    data_leakage: bool = False
    metadata: dict = field(default_factory=dict)

    def as_dict(self) -> dict:
        return {
            "profile_id": self.profile_id,
            "artifact_dir": str(self.artifact_dir),
            "train_session_id": self.train_session_id,
            "validation_session_id": self.validation_session_id,
            "threshold_current": self.threshold_current,
            "sweep": self.sweep,
            "false_positives_at_current": self.false_positives_at_current,
            "false_negatives_at_current": self.false_negatives_at_current,
            "recommendation": self.recommendation.as_dict(),
            "artifact_hash_before": self.artifact_hash_before,
            "artifact_hash_after": self.artifact_hash_after,
            "artifact_immutable": self.artifact_immutable,
            "classifier_state_unchanged": self.classifier_state_unchanged,
            "fit_called": self.fit_called,
            "active_model_changed": self.active_model_changed,
            "threshold_changed": self.threshold_changed,
            "data_leakage": self.data_leakage,
            "metadata": self.metadata,
        }


class VoiceCalibrationService:
    """Fachada estable para calibración, validación e historial de voz."""

    def __init__(
        self,
        audio_engine=None,
        dataset_manager: Optional[DatasetManager] = None,
        registry: Optional[ModelRegistry] = None,
        memory_engine: Optional[MemoryEngine] = None,
    ) -> None:
        self.audio_engine = audio_engine
        self.dataset = dataset_manager or DatasetManager()
        self.registry = registry or ModelRegistry(paths=self.dataset.paths, database=self.dataset.db)
        self.memory_engine = memory_engine or MemoryEngine()
        self.quality = CalibrationQualityAnalyzer(self.dataset)

    def run_quick_check(
        self,
        profile: str = "owner",
        tags: Optional[list[str]] = None,
        config: Optional[OwnerCalibrationConfig] = None,
        run_async: bool = False,
        interactive: bool = False,
    ) -> TrainingFlowResult:
        cfg = config or quick_check_config()
        manager = VoiceTrainingManager(
            audio_engine=self.audio_engine,
            dataset_manager=self.dataset,
            memory_engine=self.memory_engine,
            protocol=quick_check_protocol(cfg),
            auto_start_engine=True,
            interactive=interactive,
            session_metadata=self._session_context(VoiceSessionType.QUICK_CHECK, "quick_check", tags),
        )
        result = manager.start_training(profile=profile, run_async=run_async)
        bus.emitir("voice_calibration.quick_check.completed", self._flow_payload(result))
        return result

    def start_calibration(
        self,
        profile: str = "owner",
        tags: Optional[list[str]] = None,
        config: Optional[OwnerCalibrationConfig] = None,
        run_async: bool = False,
        interactive: bool = False,
    ) -> TrainingFlowResult:
        cfg = config or OwnerCalibrationConfig()
        manager = VoiceTrainingManager(
            audio_engine=self.audio_engine,
            dataset_manager=self.dataset,
            memory_engine=self.memory_engine,
            protocol=owner_voice_calibration_protocol(cfg),
            auto_start_engine=True,
            interactive=interactive,
            session_metadata=self._session_context(VoiceSessionType.CALIBRATION, "owner_calibration", tags),
        )
        result = manager.start_training(profile=profile, run_async=run_async)
        self._persist_session_quality(result)
        bus.emitir("voice_calibration.calibration.completed", self._flow_payload(result))
        return result

    def start_validation(
        self,
        profile: str = "owner",
        model_artifact_path: str = "",
        train_session_id: int = 5,
        tags: Optional[list[str]] = None,
        config: Optional[OwnerCalibrationConfig] = None,
        run_async: bool = False,
        interactive: bool = False,
    ) -> TrainingFlowResult:
        cfg = config or independent_owner_validation_config()
        context = self._session_context(VoiceSessionType.VALIDATION, "independent_validation", tags)
        context.update({
            "protocol": "independent_owner_validation_v1",
            "train_source_session_id": train_session_id,
            "model_artifact_path": model_artifact_path,
            "requested_counts": self._requested_counts(cfg),
        })
        manager = VoiceTrainingManager(
            audio_engine=self.audio_engine,
            dataset_manager=self.dataset,
            memory_engine=self.memory_engine,
            protocol=independent_owner_validation_protocol(cfg),
            auto_start_engine=True,
            interactive=interactive,
            session_metadata=context,
        )
        result = manager.start_training(profile=profile, run_async=run_async)
        self._persist_session_quality(result)
        bus.emitir("voice_calibration.validation.completed", self._flow_payload(result))
        return result

    def evaluate_personalized(
        self,
        artifact_path: str | Path,
        validation_session_id: int | str,
        profile: str = "owner",
        threshold: float = 0.5,
        baseline_threshold: float = 0.3,
        persist_quality: bool = True,
    ):
        evaluator = FrozenPersonalizedWakeEvaluator(dataset_manager=self.dataset, registry=self.registry, profile_id=profile)
        return evaluator.evaluate(
            artifact_path=artifact_path,
            validation_session_id=validation_session_id,
            threshold=threshold,
            baseline_threshold=baseline_threshold,
            persist_quality=persist_quality,
        )

    def threshold_analysis(
        self,
        artifact_path: str | Path,
        validation_session_id: int | str,
        profile: str = "owner",
        threshold_current: float = 0.5,
        threshold_start: float = 0.10,
        threshold_stop: float = 0.95,
        threshold_step: float = 0.05,
        persist_quality: bool = True,
    ) -> ThresholdAnalysisResult:
        artifact_dir = Path(artifact_path).expanduser().resolve()
        manifest = FrozenPersonalizedWakeEvaluator._load_manifest(artifact_dir)
        train_session_id = FrozenPersonalizedWakeEvaluator._train_session_id(manifest, artifact_dir)
        session_row = self.dataset.resolve_training_session(validation_session_id)
        if session_row is None:
            raise ValueError(f"validation_session_not_found:{validation_session_id}")
        validation_id = int(session_row["id"])
        if train_session_id == validation_id:
            raise DataLeakageError("in_sample_evaluation: train_session_id == validation_session_id")

        active_before = self._registry_state(profile)
        hashes_before = FrozenPersonalizedWakeEvaluator._artifact_hashes(artifact_dir)
        classifier = joblib.load(artifact_dir / "classifier.joblib")
        classifier_state_before = hashlib.sha256(pickle.dumps(classifier)).hexdigest()

        noise = self.quality.compute_environment_noise_floor(validation_id, persist=persist_quality)
        system_quality = self.quality.analyze_system_voice_session(validation_id, persist=persist_quality)
        valid_system_ids = {q.sample_id for q in system_quality if q.content_present}
        samples = self._validation_samples(profile, validation_id, valid_system_ids)
        extractor = OpenWakeWordFeatureExtractor(dataset_manager=self.dataset, registry=self.registry, profile_id=profile)
        features = extractor.extract_many(samples)
        X = np.vstack([feature.vector for feature in features]) if features else np.empty((0, int(manifest.get("embedding_dim", 0) or 0)))
        if len(samples) and int(manifest.get("embedding_dim", X.shape[1] if X.ndim == 2 else 0) or 0) != int(X.shape[1]):
            raise ValueError(f"embedding_dim_mismatch:{manifest.get('embedding_dim')}!={X.shape[1]}")
        probabilities = classifier.predict_proba(X)[:, 1] if len(samples) else np.array([], dtype=np.float32)

        sweep = []
        threshold = threshold_start
        while threshold <= threshold_stop + 1e-9:
            sweep.append(self._threshold_metrics(samples, features, probabilities, threshold))
            threshold += threshold_step
        current_predictions = (probabilities >= threshold_current).astype(int)
        fps = self._inspection(samples, probabilities, current_predictions, want_fp=True, limit=None)
        fns = self._inspection(samples, probabilities, current_predictions, want_fp=False, limit=3)
        current_metrics = self._threshold_metrics(samples, features, probabilities, threshold_current)
        recommendation = self.recommend_from_metrics(
            profile_id=profile,
            source_session_id=validation_id,
            by_variant=current_metrics["by_variant"],
            metrics=current_metrics,
        )

        classifier_state_after = hashlib.sha256(pickle.dumps(classifier)).hexdigest()
        hashes_after = FrozenPersonalizedWakeEvaluator._artifact_hashes(artifact_dir)
        active_after = self._registry_state(profile)
        return ThresholdAnalysisResult(
            profile_id=profile,
            artifact_dir=artifact_dir,
            train_session_id=train_session_id,
            validation_session_id=validation_id,
            threshold_current=threshold_current,
            sweep=sweep,
            false_positives_at_current=fps,
            false_negatives_at_current=fns,
            recommendation=recommendation,
            artifact_hash_before=hashes_before,
            artifact_hash_after=hashes_after,
            artifact_immutable=hashes_before == hashes_after,
            classifier_state_unchanged=classifier_state_before == classifier_state_after,
            fit_called=False,
            active_model_changed=active_before.get("active_model_id") != active_after.get("active_model_id"),
            threshold_changed=active_before.get("model_thresholds") != active_after.get("model_thresholds"),
            data_leakage=False,
            metadata={
                "threshold_range": {"start": threshold_start, "stop": threshold_stop, "step": threshold_step},
                "sample_count": len(samples),
                "sample_ids": [sample.id for sample in samples],
                "noise_floor": noise.as_dict(),
                "system_voice_quality": [q.as_dict() for q in system_quality],
                "fit_or_retrain": False,
                "promotion_allowed": False,
                "productive_changes": False,
            },
        )

    def get_voice_profile_status(self, profile: str = "owner") -> dict:
        sessions = self.list_sessions(profile)
        active = self.registry.get_active_model(profile)
        models = self.registry.list_models(profile)
        experiments_dir = self.dataset.profile_dir(profile) / "models" / "experiments"
        experiments = sorted(str(p) for p in experiments_dir.glob("*/manifest.json")) if experiments_dir.exists() else []
        return {
            "profile_id": profile,
            "generated_at": utc_now(),
            "session_counts": self._session_counts_by_type(sessions),
            "latest_validation": next((s for s in sessions if s.get("session_type") == VoiceSessionType.VALIDATION.value and s.get("status") == TrainingSessionStatus.READY.value), None),
            "active_model": active.__dict__ if active else None,
            "models": [record.__dict__ for record in models],
            "experiments": experiments,
            "training_candidate_sample_count": len(self.training_candidate_samples(profile)),
        }

    def get_recommended_calibration(
        self,
        profile: str = "owner",
        metrics: Optional[dict] = None,
        by_variant: Optional[dict] = None,
        source_session_id: Optional[int] = None,
    ) -> VoiceCalibrationRecommendation:
        return self.recommend_from_metrics(profile, source_session_id, by_variant or {}, metrics or {})

    def list_sessions(self, profile: str = "owner", session_type: Optional[str | VoiceSessionType] = None) -> list[dict]:
        summaries = self.dataset.list_session_summaries(profile_id=profile)
        wanted = session_type.value if isinstance(session_type, VoiceSessionType) else session_type
        enriched = [self._enrich_session_summary(summary) for summary in summaries]
        if wanted:
            enriched = [summary for summary in enriched if summary.get("session_type") == str(wanted)]
        return enriched

    def compare_models(self, artifact_paths: list[str | Path], validation_session_id: int | str, profile: str = "owner") -> dict:
        comparisons = []
        for artifact in artifact_paths:
            analysis = self.threshold_analysis(artifact, validation_session_id, profile=profile, persist_quality=False)
            best = max(analysis.sweep, key=lambda row: (row["f1"], row["recall"], -row["false_positives"])) if analysis.sweep else None
            comparisons.append({
                "artifact_dir": str(analysis.artifact_dir),
                "train_session_id": analysis.train_session_id,
                "validation_session_id": analysis.validation_session_id,
                "best_threshold": best,
                "current_threshold": next((row for row in analysis.sweep if abs(row["threshold"] - analysis.threshold_current) < 1e-9), None),
                "promotion_allowed": False,
            })
        return {"profile_id": profile, "validation_session_id": validation_session_id, "comparisons": comparisons, "promotion_allowed": False}

    def model_data_history(self, profile: str = "owner") -> dict:
        sessions = self.list_sessions(profile)
        models = self.registry.list_models(profile)
        active = self.registry.get_active_model(profile)
        return {
            "profile_id": profile,
            "training_sessions": [s for s in sessions if s.get("session_type") == VoiceSessionType.TRAINING.value],
            "calibration_sessions": [s for s in sessions if s.get("session_type") == VoiceSessionType.CALIBRATION.value],
            "validation_sessions": [s for s in sessions if s.get("session_type") == VoiceSessionType.VALIDATION.value],
            "quick_check_sessions": [s for s in sessions if s.get("session_type") == VoiceSessionType.QUICK_CHECK.value],
            "latest_validation": next((s for s in sessions if s.get("session_type") == VoiceSessionType.VALIDATION.value), None),
            "active_model": active.__dict__ if active else None,
            "models": [record.__dict__ for record in models],
            "candidate_models": [record.__dict__ for record in models if not record.enabled],
            "experiments": self.get_voice_profile_status(profile)["experiments"],
        }

    def training_candidate_samples(self, profile: str = "owner") -> list[AudioSample]:
        allowed_session_ids = {summary["id"] for summary in self.list_sessions(profile) if summary.get("usable_for_training")}
        selected: list[AudioSample] = []
        for session_id in sorted(allowed_session_ids):
            selected.extend(self.dataset.list_samples(
                profile_id=profile,
                training_session_id=session_id,
                accepted=True,
                validation_status=ValidationStatus.ACCEPTED.value,
            ))
        return selected

    def recommend_from_metrics(self, profile_id: str, source_session_id: Optional[int], by_variant: dict, metrics: dict) -> VoiceCalibrationRecommendation:
        items: list[VariantRecommendation] = []
        for variant in ("normal", "distance", "soft", "orientation", "noise"):
            row = by_variant.get(variant, {}) or {}
            recall = float(row.get("recall", 0.0) or 0.0)
            total = int(row.get("sample_count", row.get("total", 0)) or 0)
            if total <= 0:
                status, priority, reason = "needs_data", "medium", "sin muestras suficientes"
            elif recall >= 0.90:
                status, priority, reason = "sufficient_for_now", "low", f"recall={recall:.2f}"
            elif recall >= 0.70:
                status, priority, reason = "needs_more_data", "medium", f"recall={recall:.2f}"
            else:
                status, priority, reason = "needs_more_data", "high", f"recall={recall:.2f}"
            items.append(VariantRecommendation(variant, status, priority, reason, row))

        negative_fp = int(metrics.get("negative_false_accepts", 0) or 0)
        hard_fp = int(metrics.get("hard_negative_false_accepts", 0) or 0)
        if negative_fp > 0:
            items.append(VariantRecommendation("negative_speech", "needs_hardening", "high", f"false_accepts={negative_fp}", metrics))
        else:
            items.append(VariantRecommendation("negative_speech", "monitor", "low", "sin falsos positivos en esta evaluación", metrics))
        if hard_fp > 0:
            items.append(VariantRecommendation("confusing_words", "needs_hardening", "high", f"false_accepts={hard_fp}", metrics))
        else:
            items.append(VariantRecommendation("confusing_words", "monitor", "low", "sin falsos positivos hard_negative", metrics))

        high = [item.target for item in items if item.priority == "high"]
        summary = "priorizar " + ", ".join(high) if high else "sin prioridades altas; mantener monitoreo"
        return VoiceCalibrationRecommendation(profile_id, source_session_id, items, summary)

    def _threshold_metrics(self, samples: list[AudioSample], features: list[WakeFeature], probabilities: np.ndarray, threshold: float) -> dict:
        predictions = (probabilities >= threshold).astype(int)
        y_true = np.array([1 if sample.category == "positive" else 0 for sample in samples], dtype=np.int64)
        tp = int(((predictions == 1) & (y_true == 1)).sum()) if len(samples) else 0
        fp = int(((predictions == 1) & (y_true == 0)).sum()) if len(samples) else 0
        tn = int(((predictions == 0) & (y_true == 0)).sum()) if len(samples) else 0
        fn = int(((predictions == 0) & (y_true == 1)).sum()) if len(samples) else 0
        precision = tp / (tp + fp) if (tp + fp) else 0.0
        recall = tp / (tp + fn) if (tp + fn) else 0.0
        f1 = 2 * precision * recall / (precision + recall) if (precision + recall) else 0.0
        frr = fn / (tp + fn) if (tp + fn) else 0.0
        category_fp: dict[str, int] = {}
        by_variant: dict[str, dict] = {}
        latencies = [feature.latency_ms for feature in features]
        for index, sample in enumerate(samples):
            pred = int(predictions[index])
            if sample.category != "positive" and pred == 1:
                category_fp[sample.category] = category_fp.get(sample.category, 0) + 1
            if sample.category == "positive":
                variant = self._variant(sample)
                bucket = by_variant.setdefault(variant, {"sample_count": 0, "true_positives": 0, "false_negatives": 0})
                bucket["sample_count"] += 1
                if pred == 1:
                    bucket["true_positives"] += 1
                else:
                    bucket["false_negatives"] += 1
        for bucket in by_variant.values():
            total = bucket["sample_count"]
            bucket["recall"] = round(bucket["true_positives"] / total, 5) if total else 0.0
        return {
            "threshold": round(float(threshold), 5),
            "true_positives": tp,
            "false_positives": fp,
            "true_negatives": tn,
            "false_negatives": fn,
            "precision": round(float(precision), 5),
            "recall": round(float(recall), 5),
            "false_reject_rate": round(float(frr), 5),
            "f1": round(float(f1), 5),
            "hard_negative_false_accepts": category_fp.get("hard_negative", 0),
            "negative_false_accepts": category_fp.get("negative", 0),
            "system_voice_false_accepts": category_fp.get("system_voice", 0),
            "environment_false_accepts": category_fp.get("environment", 0),
            "latency_mean_ms": round(float(statistics.mean(latencies)), 5) if latencies else 0.0,
            "latency_p50_ms": round(float(statistics.median(latencies)), 5) if latencies else 0.0,
            "latency_p95_ms": round(float(self._percentile(latencies, 95)), 5) if latencies else 0.0,
            "by_variant": by_variant,
        }

    def _inspection(self, samples: list[AudioSample], probabilities: np.ndarray, predictions: np.ndarray, want_fp: bool, limit: Optional[int]) -> list[dict]:
        rows: list[dict] = []
        for index, sample in enumerate(samples):
            expected_positive = sample.category == "positive"
            predicted_positive = int(predictions[index]) == 1
            if want_fp and (not expected_positive and predicted_positive):
                rows.append(self._inspection_row(sample, probabilities[index]))
            if not want_fp and (expected_positive and not predicted_positive):
                rows.append(self._inspection_row(sample, probabilities[index]))
        rows.sort(key=lambda row: row["personalized_probability"], reverse=True)
        return rows[:limit] if limit else rows

    def _inspection_row(self, sample: AudioSample, probability: float) -> dict:
        return {
            "sample_id": sample.id,
            "category": sample.category,
            "variant": self._variant(sample),
            "personalized_probability": round(float(probability), 5),
            "filepath": sample.filepath,
        }

    def _validation_samples(self, profile: str, session_id: int, valid_system_ids: set[int | None]) -> list[AudioSample]:
        selected: list[AudioSample] = []
        for category in ("positive", "negative", "hard_negative", "environment", "system_voice"):
            for sample in self.dataset.list_samples(profile_id=profile, category=category, training_session_id=session_id, accepted=True, validation_status=ValidationStatus.ACCEPTED.value):
                if category == "system_voice" and sample.id not in valid_system_ids:
                    continue
                selected.append(sample)
        return selected

    def _session_context(self, session_type: VoiceSessionType, purpose: str, tags: Optional[list[str]]) -> dict:
        now = datetime.now().astimezone()
        return {
            "session_type": session_type.value,
            "purpose": purpose,
            "timestamp": utc_now(),
            "local_hour": now.hour,
            "os": platform.system(),
            "machine": platform.node(),
            "declared_user_tags": self._clean_tags(tags or []),
            "inferred_emotion": None,
            "emotion_inference_enabled": False,
        }

    @staticmethod
    def _clean_tags(tags: list[str]) -> list[str]:
        cleaned = []
        for tag in tags:
            value = str(tag).strip().lower().replace(" ", "_")
            if value and value not in cleaned:
                cleaned.append(value)
        return cleaned

    @staticmethod
    def _requested_counts(cfg: OwnerCalibrationConfig) -> dict:
        return {
            "positive_normal": cfg.positive_normal,
            "positive_distance": cfg.positive_distance,
            "positive_soft": cfg.positive_soft,
            "positive_orientation": cfg.positive_orientation,
            "positive_noise": cfg.positive_noise,
            "negative_speech": cfg.negative_speech,
            "confusing_words": cfg.confusing_words,
            "environment": cfg.environment,
            "system_voice": cfg.system_voice,
        }

    def _persist_session_quality(self, result: TrainingFlowResult) -> None:
        if result.session is None or result.session.id is None or result.status != "COMPLETED":
            return
        try:
            noise = self.quality.compute_environment_noise_floor(result.session.id, persist=True)
            self.quality.analyze_system_voice_session(result.session.id, persist=True)
            result.noise_floor_db = noise.noise_floor_dbfs
        except Exception:
            pass

    def _enrich_session_summary(self, summary: dict) -> dict:
        metadata = dict(summary.get("metadata") or {})
        session_type = metadata.get("session_type") or self._infer_session_type(metadata)
        out = dict(summary)
        out["session_type"] = session_type
        out["purpose"] = metadata.get("purpose", "")
        out["declared_user_tags"] = metadata.get("declared_user_tags", [])
        out["usable_for_training"] = self._usable_for_training(summary.get("status"), session_type, metadata)
        return out

    @staticmethod
    def _infer_session_type(metadata: dict) -> str:
        purpose = str(metadata.get("purpose", "")).lower()
        protocol = str(metadata.get("protocol", "")).lower()
        if purpose in {"independent_validation", "validation"} or "validation" in protocol:
            return VoiceSessionType.VALIDATION.value
        if purpose == "quick_check" or "quick_check" in protocol:
            return VoiceSessionType.QUICK_CHECK.value
        if purpose == "training":
            return VoiceSessionType.TRAINING.value
        return VoiceSessionType.CALIBRATION.value

    @staticmethod
    def _usable_for_training(status: str, session_type: str, metadata: dict) -> bool:
        if status != TrainingSessionStatus.READY.value:
            return False
        if session_type in {VoiceSessionType.VALIDATION.value, VoiceSessionType.QUICK_CHECK.value}:
            return False
        purpose = str(metadata.get("purpose", "")).lower()
        if purpose in {"independent_validation", "quick_check"}:
            return False
        return True

    @staticmethod
    def _variant(sample: AudioSample) -> str:
        variant = str(sample.metadata.get("variant", "")).lower()
        mapping = {"reasonable_noise": "noise", "medium_far": "distance", "off_axis": "orientation", "free_speech": "negative_speech"}
        variant = mapping.get(variant, variant)
        if variant:
            return variant
        step_id = str(sample.metadata.get("step_id", "")).lower()
        for key in ("normal", "distance", "soft", "orientation", "noise", "confusing_words", "negative_speech"):
            if key in step_id:
                return key
        return "unknown"

    def _registry_state(self, profile: str) -> dict:
        models = self.registry.list_models(profile_id=profile)
        active = self.registry.get_active_model(profile_id=profile)
        return {
            "active_model_id": active.id if active else None,
            "model_thresholds": {record.id: record.threshold for record in models},
            "model_enabled": {record.id: record.enabled for record in models},
        }

    @staticmethod
    def _session_counts_by_type(sessions: list[dict]) -> dict:
        counts: dict[str, int] = {}
        for session in sessions:
            key = session.get("session_type") or "UNKNOWN"
            counts[key] = counts.get(key, 0) + 1
        return counts

    @staticmethod
    def _flow_payload(result: TrainingFlowResult) -> dict:
        return {
            "profile_id": result.profile_id,
            "status": result.status,
            "session_id": result.session.id if result.session else None,
            "session_uuid": result.session.session_id if result.session else "",
            "accepted_count": len([sample for sample in result.samples if sample.accepted]),
            "rejected_count": len([sample for sample in result.samples if not sample.accepted]),
        }

    @staticmethod
    def _percentile(values: list[float], percentile: int) -> float:
        if not values:
            return 0.0
        ordered = sorted(values)
        if len(ordered) == 1:
            return ordered[0]
        rank = (len(ordered) - 1) * percentile / 100.0
        low = int(rank)
        high = min(low + 1, len(ordered) - 1)
        weight = rank - low
        return ordered[low] * (1 - weight) + ordered[high] * weight


def quick_check_config() -> OwnerCalibrationConfig:
    return OwnerCalibrationConfig(
        positive_normal=5,
        positive_distance=0,
        positive_soft=0,
        positive_orientation=0,
        positive_noise=0,
        negative_speech=3,
        confusing_words=2,
        environment=1,
        system_voice=0,
        positive_duration_ms=900,
        negative_duration_ms=1400,
        environment_duration_ms=900,
        system_voice_duration_ms=0,
        max_attempt_factor=2,
        processed_sample_rate=16000,
        speech_timeout_ms=5000,
    )


def quick_check_protocol(config: Optional[OwnerCalibrationConfig] = None) -> list[TrainingStepSpec]:
    cfg = config or quick_check_config()
    max_attempts = lambda target: max(target, target * max(1, cfg.max_attempt_factor))
    common = {"processed_sample_rate": cfg.processed_sample_rate, "protocol": "voice_quick_check_v1", "purpose": "quick_check"}
    return [
        TrainingStepSpec("check_audio_engine", "Comprobar AudioEngine", "Verificando stream compartido y RingBuffer.", TrainingStepKind.CHECK_AUDIO_ENGINE.value),
        TrainingStepSpec("check_microphone", "Comprobar micrófono", "Confirmando micrófono seleccionado.", TrainingStepKind.CHECK_MICROPHONE.value),
        TrainingStepSpec("voice_profile", "Perfil owner", "Preparando perfil local.", TrainingStepKind.PROFILE.value),
        TrainingStepSpec("training_session", "Prueba rápida", "Creando sesión diagnóstica QUICK_CHECK.", TrainingStepKind.SESSION.value),
        TrainingStepSpec("noise_floor", "Ruido ambiental", "Midiendo ambiente breve.", TrainingStepKind.NOISE.value, target=2),
        TrainingStepSpec("quick_positive_normal", "Jarvis normal", "Di Jarvis con voz normal.", TrainingStepKind.CAPTURE.value, capture=CaptureSpec("positive", "jarvis", cfg.positive_normal, cfg.positive_duration_ms, max_attempts(cfg.positive_normal), True, vad_timeout_ms=cfg.speech_timeout_ms, metadata={**common, "variant": "normal"})),
        TrainingStepSpec("quick_negative_speech", "Habla negativa", "Habla sin decir Jarvis.", TrainingStepKind.CAPTURE.value, capture=CaptureSpec("negative", "not_jarvis", cfg.negative_speech, cfg.negative_duration_ms, max_attempts(cfg.negative_speech), True, vad_timeout_ms=cfg.speech_timeout_ms, metadata={**common, "variant": "negative_speech"})),
        TrainingStepSpec("quick_confusing_words", "Confusoras", "Di palabras parecidas sin decir Jarvis.", TrainingStepKind.CAPTURE.value, capture=CaptureSpec("hard_negative", "confuser", cfg.confusing_words, cfg.negative_duration_ms, max_attempts(cfg.confusing_words), True, vad_timeout_ms=cfg.speech_timeout_ms, metadata={**common, "variant": "confusing_words"})),
        TrainingStepSpec("quick_environment", "Ambiente", "Permanece en silencio.", TrainingStepKind.CAPTURE.value, capture=CaptureSpec("environment", "ambient", cfg.environment, cfg.environment_duration_ms, max_attempts(cfg.environment), False, metadata={**common, "variant": "ambient_silence"})),
        TrainingStepSpec("validate_dataset", "Validar diagnóstico", "Revisando muestras diagnósticas.", TrainingStepKind.VALIDATE_DATASET.value),
        TrainingStepSpec("mark_ready", "READY", "La prueba rápida queda disponible sólo para diagnóstico.", TrainingStepKind.READY.value),
    ]
