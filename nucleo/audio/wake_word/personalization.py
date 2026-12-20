"""
Experimentos de adaptación personalizada para wake word.

No activa modelos, no cambia thresholds productivos y guarda artefactos sólo en
voice/profiles/<profile>/models/experiments/.
"""

from __future__ import annotations

import hashlib
import json
import pickle
import re
import statistics
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

import joblib
import numpy as np

from nucleo.audio.training.dataset import AudioSample, DatasetManager, ValidationStatus, utc_now
from nucleo.audio.training.quality import CalibrationQualityAnalyzer
from nucleo.audio.wake_word.evaluator import WakeWordEvaluator
from nucleo.audio.wake_word.features import OpenWakeWordFeatureExtractor, WakeFeature
from nucleo.audio.wake_word.registry import ModelRegistry


@dataclass
class PersonalizedExperimentResult:
    profile_id: str
    training_session_id: int
    artifact_dir: Path
    feature_backend: str
    embedding_dim: int
    train_size: int
    validation_size: int
    metrics: dict
    base_metrics: dict
    combined_metrics: dict
    system_voice_valid_count: int
    noise_floor: dict
    promoted: bool = False
    active_model_changed: bool = False
    threshold_changed: bool = False
    metadata: dict = field(default_factory=dict)

    def as_dict(self) -> dict:
        return {
            "profile_id": self.profile_id,
            "training_session_id": self.training_session_id,
            "artifact_dir": str(self.artifact_dir),
            "feature_backend": self.feature_backend,
            "embedding_dim": self.embedding_dim,
            "train_size": self.train_size,
            "validation_size": self.validation_size,
            "metrics": self.metrics,
            "base_metrics": self.base_metrics,
            "combined_metrics": self.combined_metrics,
            "system_voice_valid_count": self.system_voice_valid_count,
            "noise_floor": self.noise_floor,
            "promoted": self.promoted,
            "active_model_changed": self.active_model_changed,
            "threshold_changed": self.threshold_changed,
            "metadata": self.metadata,
        }


class DataLeakageError(RuntimeError):
    """Señala que una evaluación usaría datos vistos durante entrenamiento."""


@dataclass
class FrozenPersonalizedEvaluationResult:
    profile_id: str
    artifact_dir: Path
    train_session_id: int
    validation_session_id: int
    validation_session_uuid: str
    validation_session_status: str
    session_purpose: str
    sample_count: int
    metrics: dict
    baseline_metrics: dict
    by_variant: dict
    system_voice_quality: dict
    noise_floor: dict
    artifact_hash_before: dict
    artifact_hash_after: dict
    artifact_immutable: bool
    classifier_state_unchanged: bool
    fit_called: bool = False
    active_model_changed: bool = False
    threshold_changed: bool = False
    data_leakage: bool = False
    evaluation_type: str = "out_of_sample_validation"
    recommendation: str = "diagnostic_only_no_promotion"
    metadata: dict = field(default_factory=dict)

    def as_dict(self) -> dict:
        return {
            "profile_id": self.profile_id,
            "artifact_dir": str(self.artifact_dir),
            "train_session_id": self.train_session_id,
            "validation_session_id": self.validation_session_id,
            "validation_session_uuid": self.validation_session_uuid,
            "validation_session_status": self.validation_session_status,
            "session_purpose": self.session_purpose,
            "sample_count": self.sample_count,
            "metrics": self.metrics,
            "baseline_metrics": self.baseline_metrics,
            "by_variant": self.by_variant,
            "system_voice_quality": self.system_voice_quality,
            "noise_floor": self.noise_floor,
            "artifact_hash_before": self.artifact_hash_before,
            "artifact_hash_after": self.artifact_hash_after,
            "artifact_immutable": self.artifact_immutable,
            "classifier_state_unchanged": self.classifier_state_unchanged,
            "fit_called": self.fit_called,
            "active_model_changed": self.active_model_changed,
            "threshold_changed": self.threshold_changed,
            "data_leakage": self.data_leakage,
            "evaluation_type": self.evaluation_type,
            "recommendation": self.recommendation,
            "metadata": self.metadata,
        }


class FrozenPersonalizedWakeEvaluator:
    """Evalúa un clasificador personalizado congelado contra una sesión nueva."""

    def __init__(
        self,
        dataset_manager: Optional[DatasetManager] = None,
        registry: Optional[ModelRegistry] = None,
        profile_id: str = "owner",
    ) -> None:
        self.dataset = dataset_manager or DatasetManager()
        self.registry = registry or ModelRegistry(paths=self.dataset.paths, database=self.dataset.db)
        self.profile_id = profile_id
        self.quality = CalibrationQualityAnalyzer(self.dataset)

    def evaluate(
        self,
        artifact_path: str | Path,
        validation_session_id: int | str,
        threshold: float = 0.5,
        baseline_threshold: float = 0.3,
        persist_quality: bool = True,
    ) -> FrozenPersonalizedEvaluationResult:
        artifact_dir = Path(artifact_path).expanduser().resolve()
        manifest = self._load_manifest(artifact_dir)
        train_session_id = self._train_session_id(manifest, artifact_dir)
        session_row = self.dataset.resolve_training_session(validation_session_id)
        if session_row is None:
            raise ValueError(f"validation_session_not_found:{validation_session_id}")
        validation_id = int(session_row["id"])
        if train_session_id == validation_id:
            raise DataLeakageError("in_sample_evaluation: train_session_id == validation_session_id")

        session_metadata = json.loads(session_row.get("metadata_json") or "{}")
        active_before = self._registry_state()
        hashes_before = self._artifact_hashes(artifact_dir)
        classifier = joblib.load(artifact_dir / "classifier.joblib")
        classifier_state_before = hashlib.sha256(pickle.dumps(classifier)).hexdigest()

        noise = self.quality.compute_environment_noise_floor(validation_id, persist=persist_quality)
        system_quality = self.quality.analyze_system_voice_session(validation_id, persist=persist_quality)
        valid_system_ids = {q.sample_id for q in system_quality if q.content_present}
        samples = self._select_validation_samples(validation_id, valid_system_ids)
        extractor = OpenWakeWordFeatureExtractor(dataset_manager=self.dataset, registry=self.registry, profile_id=self.profile_id)
        features = extractor.extract_many(samples)
        X = np.vstack([feature.vector for feature in features]) if features else np.empty((0, int(manifest.get("embedding_dim", 0) or 0)))
        if len(samples) and int(manifest.get("embedding_dim", X.shape[1] if X.ndim == 2 else 0) or 0) != int(X.shape[1]):
            raise ValueError(f"embedding_dim_mismatch:{manifest.get('embedding_dim')}!={X.shape[1]}")
        probabilities = classifier.predict_proba(X)[:, 1] if len(samples) else np.array([], dtype=np.float32)
        predictions = (probabilities >= threshold).astype(int)
        metrics = self._metrics(samples, features, probabilities, predictions, threshold)
        by_variant = self._metrics_by_variant(samples, features, probabilities, predictions, threshold)
        baseline_metrics = self._baseline_metrics(samples, baseline_threshold)

        classifier_state_after = hashlib.sha256(pickle.dumps(classifier)).hexdigest()
        hashes_after = self._artifact_hashes(artifact_dir)
        active_after = self._registry_state()
        session_purpose = str(session_metadata.get("purpose", ""))
        result = FrozenPersonalizedEvaluationResult(
            profile_id=self.profile_id,
            artifact_dir=artifact_dir,
            train_session_id=train_session_id,
            validation_session_id=validation_id,
            validation_session_uuid=str(session_row.get("session_id", "")),
            validation_session_status=str(session_row.get("status", "")),
            session_purpose=session_purpose,
            sample_count=len(samples),
            metrics=metrics,
            baseline_metrics=baseline_metrics,
            by_variant=by_variant,
            system_voice_quality=self._system_voice_report(validation_id, system_quality, session_metadata),
            noise_floor=noise.as_dict(),
            artifact_hash_before=hashes_before,
            artifact_hash_after=hashes_after,
            artifact_immutable=hashes_before == hashes_after,
            classifier_state_unchanged=classifier_state_before == classifier_state_after,
            fit_called=False,
            active_model_changed=active_before.get("active_model_id") != active_after.get("active_model_id"),
            threshold_changed=active_before.get("model_thresholds") != active_after.get("model_thresholds"),
            data_leakage=False,
            evaluation_type="out_of_sample_validation",
            recommendation=self._diagnostic_label(metrics),
            metadata={
                "artifact_manifest_kind": manifest.get("kind"),
                "artifact_feature_backend": manifest.get("feature_backend"),
                "artifact_embedding_dim": manifest.get("embedding_dim"),
                "validation_session_metadata": session_metadata,
                "same_validation_set_for_baseline": baseline_metrics.get("sample_ids") == [s.id for s in samples],
                "session_purpose_expected": "independent_validation",
                "session_purpose_ok": session_purpose == "independent_validation",
                "threshold": threshold,
                "baseline_threshold": baseline_threshold,
                "promotion_allowed": False,
                "productive_changes": False,
            },
        )
        return result

    def _select_validation_samples(self, session_id: int, valid_system_ids: set[int | None]) -> list[AudioSample]:
        selected: list[AudioSample] = []
        for category in ("positive", "negative", "hard_negative", "environment", "system_voice"):
            for sample in self.dataset.list_samples(
                profile_id=self.profile_id,
                category=category,
                training_session_id=session_id,
                accepted=True,
                validation_status=ValidationStatus.ACCEPTED.value,
            ):
                if category == "system_voice" and sample.id not in valid_system_ids:
                    continue
                selected.append(sample)
        return selected

    def _baseline_metrics(self, samples: list[AudioSample], threshold: float) -> dict:
        evaluator = WakeWordEvaluator(dataset_manager=self.dataset)
        scored, elapsed = evaluator.score_samples(samples, profile_id=self.profile_id)
        result = evaluator.evaluate(profile_id=self.profile_id, scored_samples=scored, threshold=threshold)
        metrics = {**result.as_metrics(), "sample_count": result.sample_count, "by_category": result.by_category}
        metrics["inference_elapsed_s"] = round(elapsed, 5)
        metrics["sample_ids"] = [sample.sample_id for sample in scored]
        return metrics

    def _metrics(self, samples: list[AudioSample], features: list[WakeFeature], probabilities: np.ndarray, predictions: np.ndarray, threshold: float) -> dict:
        y_true = np.array([1 if sample.category == "positive" else 0 for sample in samples], dtype=np.int64)
        tp = int(((predictions == 1) & (y_true == 1)).sum()) if len(samples) else 0
        fp = int(((predictions == 1) & (y_true == 0)).sum()) if len(samples) else 0
        tn = int(((predictions == 0) & (y_true == 0)).sum()) if len(samples) else 0
        fn = int(((predictions == 0) & (y_true == 1)).sum()) if len(samples) else 0
        precision = tp / (tp + fp) if (tp + fp) else 0.0
        recall = tp / (tp + fn) if (tp + fn) else 0.0
        f1 = (2 * precision * recall / (precision + recall)) if (precision + recall) else 0.0
        frr = fn / (tp + fn) if (tp + fn) else 0.0
        far = fp / (fp + tn) if (fp + tn) else 0.0
        latencies = [feature.latency_ms for feature in features]
        category_fp: dict[str, int] = {}
        by_category: dict[str, dict] = {}
        for sample, pred in zip(samples, predictions):
            bucket = by_category.setdefault(sample.category, {"total": 0, "detected": 0, "missed": 0})
            bucket["total"] += 1
            if int(pred) == 1:
                bucket["detected"] += 1
                if sample.category != "positive":
                    category_fp[sample.category] = category_fp.get(sample.category, 0) + 1
            else:
                bucket["missed"] += 1
        return {
            "threshold": threshold,
            "true_positives": tp,
            "false_positives": fp,
            "true_negatives": tn,
            "false_negatives": fn,
            "precision": round(float(precision), 5),
            "recall": round(float(recall), 5),
            "false_reject_rate": round(float(frr), 5),
            "f1": round(float(f1), 5),
            "false_accept_rate": round(float(far), 5),
            "false_accepts": fp,
            "hard_negative_false_accepts": category_fp.get("hard_negative", 0),
            "system_voice_false_accepts": category_fp.get("system_voice", 0),
            "environment_false_accepts": category_fp.get("environment", 0),
            "latency_mean_ms": round(float(statistics.mean(latencies)), 5) if latencies else 0.0,
            "latency_p50_ms": round(float(statistics.median(latencies)), 5) if latencies else 0.0,
            "latency_p95_ms": round(float(self._percentile(latencies, 95)), 5) if latencies else 0.0,
            "probability_min": round(float(np.min(probabilities)), 5) if len(probabilities) else 0.0,
            "probability_max": round(float(np.max(probabilities)), 5) if len(probabilities) else 0.0,
            "sample_count": len(samples),
            "sample_ids": [sample.id for sample in samples],
            "by_category": by_category,
        }

    def _metrics_by_variant(self, samples: list[AudioSample], features: list[WakeFeature], probabilities: np.ndarray, predictions: np.ndarray, threshold: float) -> dict:
        out: dict[str, dict] = {}
        for wanted in ("normal", "distance", "soft", "orientation", "noise"):
            indexes = [i for i, sample in enumerate(samples) if sample.category == "positive" and self._variant(sample) == wanted]
            out[wanted] = self._metrics(
                [samples[i] for i in indexes],
                [features[i] for i in indexes],
                probabilities[indexes] if indexes else np.array([], dtype=np.float32),
                predictions[indexes] if indexes else np.array([], dtype=np.int64),
                threshold,
            )
        return out

    def _system_voice_report(self, session_id: int, qualities, session_metadata: dict) -> dict:
        captured = self.dataset.list_samples(
            profile_id=self.profile_id,
            category="system_voice",
            training_session_id=session_id,
            accepted=True,
            validation_status=ValidationStatus.ACCEPTED.value,
        )
        requested = session_metadata.get("requested_counts", {}).get("system_voice", len(captured))
        valid = [q for q in qualities if q.content_present]
        environment_like = [q for q in qualities if q.likely_environment_only]
        return {
            "requested": int(requested or 0),
            "captured": len(captured),
            "quality_valid": len(valid),
            "environment_like": len(environment_like),
            "valid_sample_ids": [q.sample_id for q in valid],
            "environment_like_sample_ids": [q.sample_id for q in environment_like],
            "samples": [q.as_dict() for q in qualities],
        }

    def _registry_state(self) -> dict:
        models = self.registry.list_models(profile_id=self.profile_id)
        active = self.registry.get_active_model(profile_id=self.profile_id)
        return {
            "active_model_id": active.id if active else None,
            "model_thresholds": {record.id: record.threshold for record in models},
            "model_enabled": {record.id: record.enabled for record in models},
        }

    @staticmethod
    def _load_manifest(artifact_dir: Path) -> dict:
        manifest_path = artifact_dir / "manifest.json"
        classifier_path = artifact_dir / "classifier.joblib"
        if not manifest_path.exists():
            raise ValueError(f"artifact_manifest_missing:{manifest_path}")
        if not classifier_path.exists():
            raise ValueError(f"artifact_classifier_missing:{classifier_path}")
        return json.loads(manifest_path.read_text())

    @staticmethod
    def _train_session_id(manifest: dict, artifact_dir: Path) -> int:
        value = manifest.get("training_session_id") or manifest.get("train_session_id")
        if value is None:
            value = (manifest.get("noise_floor") or {}).get("training_session_id")
        if value is None:
            match = re.search(r"session_(\d+)", artifact_dir.name)
            value = int(match.group(1)) if match else None
        if value is None:
            raise ValueError("artifact_train_session_unknown")
        return int(value)

    @staticmethod
    def _artifact_hashes(artifact_dir: Path) -> dict:
        hashes: dict[str, str] = {}
        for path in sorted(p for p in artifact_dir.rglob("*") if p.is_file()):
            h = hashlib.sha256()
            with path.open("rb") as fh:
                for chunk in iter(lambda: fh.read(1024 * 1024), b""):
                    h.update(chunk)
            hashes[str(path.relative_to(artifact_dir))] = h.hexdigest()
        return hashes

    @staticmethod
    def _variant(sample: AudioSample) -> str:
        variant = str(sample.metadata.get("variant", "")).lower()
        mapping = {
            "reasonable_noise": "noise",
            "positive_noise": "noise",
            "medium_far": "distance",
            "off_axis": "orientation",
        }
        variant = mapping.get(variant, variant)
        if variant in {"normal", "distance", "soft", "orientation", "noise"}:
            return variant
        step_id = str(sample.metadata.get("step_id", "")).lower()
        for key in ("normal", "distance", "soft", "orientation", "noise"):
            if key in step_id:
                return key
        return "unknown"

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

    @staticmethod
    def _diagnostic_label(metrics: dict) -> str:
        recall = metrics.get("recall", 0.0)
        precision = metrics.get("precision", 0.0)
        hard_fp = metrics.get("hard_negative_false_accepts", 0)
        sys_fp = metrics.get("system_voice_false_accepts", 0)
        if recall >= 0.90 and precision >= 0.95 and hard_fp <= 0 and sys_fp <= 0:
            return "strong_diagnostic_no_promotion"
        if 0.70 <= recall < 0.90 and precision >= 0.90:
            return "intermediate_diagnostic_no_promotion"
        return "poor_diagnostic_no_promotion"


class PersonalizedWakeExperiment:
    """Entrena y evalúa un clasificador ligero experimental sobre features."""

    def __init__(
        self,
        dataset_manager: Optional[DatasetManager] = None,
        registry: Optional[ModelRegistry] = None,
        profile_id: str = "owner",
        random_state: int = 57,
    ) -> None:
        self.dataset = dataset_manager or DatasetManager()
        self.registry = registry or ModelRegistry(paths=self.dataset.paths, database=self.dataset.db)
        self.profile_id = profile_id
        self.random_state = random_state
        self.quality = CalibrationQualityAnalyzer(self.dataset)

    def run(self, training_session_id: int, validation_ratio: float = 0.25, persist_quality: bool = True) -> PersonalizedExperimentResult:
        noise = self.quality.compute_environment_noise_floor(training_session_id, persist=persist_quality)
        system_quality = self.quality.analyze_system_voice_session(training_session_id, persist=persist_quality)
        valid_system_ids = {q.sample_id for q in system_quality if q.content_present}
        samples = self._select_samples(training_session_id, valid_system_ids)
        y = np.array([1 if sample.category == "positive" else 0 for sample in samples], dtype=np.int64)
        train_idx, val_idx = self._split_indices(samples, y, validation_ratio)

        extractor = OpenWakeWordFeatureExtractor(dataset_manager=self.dataset, registry=self.registry, profile_id=self.profile_id)
        features = extractor.extract_many(samples)
        X = np.vstack([feature.vector for feature in features])
        embedding_dim = int(X.shape[1]) if X.size else 0
        from sklearn.linear_model import LogisticRegression
        from sklearn.pipeline import make_pipeline
        from sklearn.preprocessing import StandardScaler

        clf = make_pipeline(
            StandardScaler(),
            LogisticRegression(max_iter=1000, class_weight="balanced", random_state=self.random_state),
        )
        clf.fit(X[train_idx], y[train_idx])
        probabilities = clf.predict_proba(X[val_idx])[:, 1]
        predictions = (probabilities >= 0.5).astype(int)
        metrics = self._binary_metrics(y[val_idx], predictions, probabilities, samples, val_idx, features)

        base_metrics, combined_metrics = self._compare_base(training_session_id, samples, val_idx, probabilities)
        artifact_dir = self._artifact_dir(training_session_id)
        self._save_artifacts(artifact_dir, clf, samples, train_idx, val_idx, features, metrics, base_metrics, combined_metrics, noise, system_quality)
        return PersonalizedExperimentResult(
            profile_id=self.profile_id,
            training_session_id=training_session_id,
            artifact_dir=artifact_dir,
            feature_backend=extractor.backend_name,
            embedding_dim=embedding_dim,
            train_size=int(len(train_idx)),
            validation_size=int(len(val_idx)),
            metrics=metrics,
            base_metrics=base_metrics,
            combined_metrics=combined_metrics,
            system_voice_valid_count=len(valid_system_ids),
            noise_floor=noise.as_dict(),
            promoted=False,
            active_model_changed=False,
            threshold_changed=False,
            metadata={
                "validation_ratio": validation_ratio,
                "random_state": self.random_state,
                "classifier": "StandardScaler+LogisticRegression(class_weight=balanced)",
                "system_voice_quality": [q.as_dict() for q in system_quality],
            },
        )

    def _select_samples(self, training_session_id: int, valid_system_ids: set[int | None]) -> list[AudioSample]:
        selected: list[AudioSample] = []
        for category in ("positive", "negative", "hard_negative", "environment", "system_voice"):
            for sample in self.dataset.list_samples(
                training_session_id=training_session_id,
                category=category,
                accepted=True,
                validation_status=ValidationStatus.ACCEPTED.value,
            ):
                if category == "system_voice" and sample.id not in valid_system_ids:
                    continue
                selected.append(sample)
        positives = [s for s in selected if s.category == "positive"]
        negatives = [s for s in selected if s.category != "positive"]
        if len(positives) < 2 or len(negatives) < 2:
            raise ValueError("Dataset insuficiente para experimento personalizado")
        return selected

    def _split_indices(self, samples: list[AudioSample], y: np.ndarray, validation_ratio: float) -> tuple[np.ndarray, np.ndarray]:
        indices = np.arange(len(samples))
        from sklearn.model_selection import train_test_split

        train_idx, val_idx = train_test_split(
            indices,
            test_size=validation_ratio,
            random_state=self.random_state,
            stratify=y,
        )
        if set(train_idx) & set(val_idx):
            raise RuntimeError("train_validation_overlap")
        return np.asarray(train_idx), np.asarray(val_idx)

    def _compare_base(self, training_session_id: int, samples: list[AudioSample], val_idx: np.ndarray, probabilities: np.ndarray) -> tuple[dict, dict]:
        evaluator = WakeWordEvaluator(dataset_manager=self.dataset)
        val_samples = [samples[int(i)] for i in val_idx]
        scored, elapsed = evaluator.score_samples(val_samples, profile_id=self.profile_id)
        base = evaluator.evaluate(profile_id=self.profile_id, scored_samples=scored, threshold=0.3)
        personalized_detected = probabilities >= 0.5
        combined_scored = []
        for scored_sample, personal_ok in zip(scored, personalized_detected):
            clone = scored_sample
            # Conservative combination: base score must pass low diagnostic gate and personalized verifier must pass.
            clone.score = 1.0 if (scored_sample.score >= 0.3 and bool(personal_ok)) else 0.0
            combined_scored.append(clone)
        combined = evaluator.evaluate(profile_id=self.profile_id, scored_samples=combined_scored, threshold=0.5)
        base_metrics = {"threshold": 0.3, "inference_elapsed_s": round(elapsed, 3), **base.as_metrics(), "sample_count": base.sample_count, "by_category": base.by_category}
        combined_metrics = {"threshold": "base>=0.3 AND personalized>=0.5", **combined.as_metrics(), "sample_count": combined.sample_count, "by_category": combined.by_category}
        return base_metrics, combined_metrics

    def _binary_metrics(self, y_true, predictions, probabilities, samples, val_idx, features: list[WakeFeature]) -> dict:
        from sklearn.metrics import precision_recall_fscore_support

        precision, recall, _f1, _support = precision_recall_fscore_support(y_true, predictions, average="binary", zero_division=0)
        tp = int(((predictions == 1) & (y_true == 1)).sum())
        fp = int(((predictions == 1) & (y_true == 0)).sum())
        tn = int(((predictions == 0) & (y_true == 0)).sum())
        fn = int(((predictions == 0) & (y_true == 1)).sum())
        category_fp: dict[str, int] = {}
        latencies = []
        for pred, idx in zip(predictions, val_idx):
            sample = samples[int(idx)]
            latencies.append(features[int(idx)].latency_ms)
            if pred == 1 and sample.category != "positive":
                category_fp[sample.category] = category_fp.get(sample.category, 0) + 1
        frr = fn / (tp + fn) if (tp + fn) else 0.0
        return {
            "true_positives": tp,
            "false_positives": fp,
            "true_negatives": tn,
            "false_negatives": fn,
            "precision": round(float(precision), 5),
            "recall": round(float(recall), 5),
            "false_reject_rate": round(float(frr), 5),
            "false_accepts": fp,
            "hard_negative_false_accepts": category_fp.get("hard_negative", 0),
            "system_voice_false_accepts": category_fp.get("system_voice", 0),
            "environment_false_accepts": category_fp.get("environment", 0),
            "latency_mean_ms": round(float(np.mean(latencies)), 5) if latencies else 0.0,
            "latency_p95_ms": round(float(np.percentile(latencies, 95)), 5) if latencies else 0.0,
            "probability_min": round(float(np.min(probabilities)), 5) if len(probabilities) else 0.0,
            "probability_max": round(float(np.max(probabilities)), 5) if len(probabilities) else 0.0,
        }

    def _artifact_dir(self, training_session_id: int) -> Path:
        stamp = utc_now().replace(":", "").replace("+", "Z")
        path = self.dataset.profile_dir(self.profile_id) / "models" / "experiments" / f"owner_logreg_session_{training_session_id}_{stamp}"
        path.mkdir(parents=True, exist_ok=True)
        return path

    def _save_artifacts(self, artifact_dir: Path, clf, samples, train_idx, val_idx, features, metrics, base_metrics, combined_metrics, noise, system_quality) -> None:
        joblib.dump(clf, artifact_dir / "classifier.joblib")
        manifest = {
            "kind": "personalized_wake_experiment",
            "created_at": utc_now(),
            "active": False,
            "promoted": False,
            "changes_productive_threshold": False,
            "feature_backend": features[0].backend if features else "",
            "embedding_dim": features[0].embedding_dim if features else 0,
            "train_size": int(len(train_idx)),
            "validation_size": int(len(val_idx)),
            "train_sample_ids": [samples[int(i)].id for i in train_idx],
            "validation_sample_ids": [samples[int(i)].id for i in val_idx],
            "classifier": "StandardScaler+LogisticRegression(class_weight=balanced)",
            "validation_ratio": round(len(val_idx) / len(samples), 5) if samples else 0.0,
            "system_voice_valid_count": sum(1 for q in system_quality if q.content_present),
            "metrics": metrics,
            "base_metrics": base_metrics,
            "combined_metrics": combined_metrics,
            "noise_floor": noise.as_dict(),
            "system_voice_quality": [q.as_dict() for q in system_quality],
        }
        (artifact_dir / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2))
