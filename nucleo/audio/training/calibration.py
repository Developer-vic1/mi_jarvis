"""
nucleo/audio/training/calibration.py — Calibración real del propietario.

Bloque 5.6: prepara y evalúa una primera calibración local usando el modelo
base hey_jarvis. No entrena modelos custom ni instala thresholds sin
confirmación explícita.
"""

from __future__ import annotations

import json
import platform
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from nucleo.audio.training.dataset import DatasetManager, ValidationStatus, utc_now
from nucleo.audio.training.quality import CalibrationQualityAnalyzer
from nucleo.audio.training.orchestrator import (
    CaptureSpec,
    TrainingFlowResult,
    TrainingStepKind,
    TrainingStepSpec,
    VoiceTrainingManager,
)
from nucleo.audio.training.session import TrainingSessionStatus
from nucleo.audio.wake_word.detector import WakeWordDetector
from nucleo.audio.wake_word.evaluator import ScoredSample, WakeWordEvaluationResult, WakeWordEvaluator
from nucleo.audio.wake_word.registry import ModelRegistry
from nucleo.memoria.memory_engine import MemoryEngine
from nucleo.memoria.models import MemorySource, MemoryType

CALIBRATION_EVAL_CATEGORIES = (
    "positive",
    "validation",
    "negative",
    "hard_negative",
    "environment",
    "system_voice",
)


@dataclass
class OwnerCalibrationConfig:
    positive_normal: int = 20
    positive_distance: int = 10
    positive_soft: int = 10
    positive_orientation: int = 10
    positive_noise: int = 10
    negative_speech: int = 10
    confusing_words: int = 10
    environment: int = 10
    system_voice: int = 5
    positive_duration_ms: int = 1000
    negative_duration_ms: int = 1600
    environment_duration_ms: int = 1200
    system_voice_duration_ms: int = 1600
    max_attempt_factor: int = 3
    processed_sample_rate: int = 16000
    speech_timeout_ms: int = 7000


@dataclass
class ThresholdRecommendation:
    threshold: float
    reason: str
    precision: float = 0.0
    recall: float = 0.0
    false_reject_rate: float = 0.0
    false_accepts: int = 0
    false_accepts_per_hour: float = 0.0
    latency_p95_ms: float = 0.0
    sample_count: int = 0
    recommendation_valid: bool = True
    recommendation_blockers: list[str] = field(default_factory=list)
    dataset_scope: str = ""
    session_id: Optional[int] = None
    positive_count: int = 0
    negative_count: int = 0
    hard_negative_count: int = 0
    system_voice_count: int = 0
    metrics: dict = field(default_factory=dict)


@dataclass
class OwnerCalibrationReport:
    profile_id: str
    model_id: str
    backend: str
    threshold_current: float
    aggregate: dict
    owner_positive_dataset: dict
    negative_dataset: dict
    system_voice_dataset: dict
    system_voice_wake_activations: int
    threshold_sweep: list[dict]
    recommendation: Optional[ThresholdRecommendation]
    candidate_path: Optional[Path] = None
    recommendation_valid: bool = False
    recommendation_blockers: list[str] = field(default_factory=list)
    dataset_scope: str = "latest-ready-session"
    session_id: Optional[int] = None
    session_uuid: str = ""
    sample_counts: dict = field(default_factory=dict)
    inference_elapsed_s: float = 0.0
    total_evaluation_time_s: float = 0.0
    onnx_provider: str = "unknown"
    note: str = "No declarar precisión global con pocas muestras o datasets no representativos."


class OwnerVoiceCalibrationManager:
    """Flujo de calibración owner: captura guiada + evaluación + candidato."""

    def __init__(
        self,
        audio_engine=None,
        dataset_manager: Optional[DatasetManager] = None,
        model_registry: Optional[ModelRegistry] = None,
        memory_engine: Optional[MemoryEngine] = None,
    ) -> None:
        self.audio_engine = audio_engine
        self.dataset = dataset_manager or DatasetManager()
        self.registry = model_registry or ModelRegistry(paths=self.dataset.paths, database=self.dataset.db)
        self.memory_engine = memory_engine or MemoryEngine()

    def build_protocol(self, config: Optional[OwnerCalibrationConfig] = None) -> list[TrainingStepSpec]:
        return owner_voice_calibration_protocol(config or OwnerCalibrationConfig())

    def start_capture(
        self,
        profile: str = "owner",
        config: Optional[OwnerCalibrationConfig] = None,
        run_async: bool = False,
        interactive: bool = False,
    ) -> TrainingFlowResult:
        manager = VoiceTrainingManager(
            audio_engine=self.audio_engine,
            dataset_manager=self.dataset,
            memory_engine=self.memory_engine,
            protocol=self.build_protocol(config),
            auto_start_engine=True,
            interactive=interactive,
        )
        return manager.start_training(profile=profile, run_async=run_async)


    def build_independent_validation_protocol(self, config: Optional[OwnerCalibrationConfig] = None) -> list[TrainingStepSpec]:
        return independent_owner_validation_protocol(config or independent_owner_validation_config())

    def start_independent_validation_capture(
        self,
        profile: str = "owner",
        config: Optional[OwnerCalibrationConfig] = None,
        train_session_id: int = 5,
        model_artifact_path: str = "",
        run_async: bool = False,
        interactive: bool = False,
    ) -> TrainingFlowResult:
        cfg = config or independent_owner_validation_config()
        manager = VoiceTrainingManager(
            audio_engine=self.audio_engine,
            dataset_manager=self.dataset,
            memory_engine=self.memory_engine,
            protocol=self.build_independent_validation_protocol(cfg),
            auto_start_engine=True,
            interactive=interactive,
            session_metadata={
                "purpose": "independent_validation",
                "protocol": "independent_owner_validation_v1",
                "train_source_session_id": train_session_id,
                "model_artifact_path": model_artifact_path,
                "requested_counts": {
                    "positive_normal": cfg.positive_normal,
                    "positive_distance": cfg.positive_distance,
                    "positive_soft": cfg.positive_soft,
                    "positive_orientation": cfg.positive_orientation,
                    "positive_noise": cfg.positive_noise,
                    "negative_speech": cfg.negative_speech,
                    "confusing_words": cfg.confusing_words,
                    "environment": cfg.environment,
                    "system_voice": cfg.system_voice,
                },
            },
        )
        result = manager.start_training(profile=profile, run_async=run_async)
        if not run_async and result.session and result.session.id is not None:
            analyzer = CalibrationQualityAnalyzer(self.dataset)
            try:
                noise = analyzer.compute_environment_noise_floor(result.session.id, persist=True)
                analyzer.analyze_system_voice_session(result.session.id, persist=True)
                result.noise_floor_db = noise.noise_floor_dbfs
                result.session = manager.session_manager.get_session(result.session.id) or result.session
            except Exception:
                pass
        return result

    def evaluate_base_model(
        self,
        profile: str = "owner",
        threshold_start: float = 0.3,
        threshold_stop: float = 0.9,
        threshold_step: float = 0.05,
        save_candidate: bool = True,
        scope: str = "latest-ready-session",
        session: Optional[int | str] = None,
        allow_incomplete_diagnostic: bool = False,
        progress_callback=None,
        min_positive: int = 5,
        min_negative: int = 5,
        min_recall_for_recommendation: float = 0.5,
    ) -> OwnerCalibrationReport:
        started_at = time.perf_counter()
        base = self.registry.ensure_base_model(profile)
        detector = WakeWordDetector(registry=self.registry, model=base, threshold=base.threshold)
        evaluator = WakeWordEvaluator(dataset_manager=self.dataset, detector=detector, registry=self.registry)

        session_row = None
        training_session_id = None
        dataset_scope = scope
        blockers: list[str] = []

        if session is not None:
            session_row = self.dataset.resolve_training_session(session)
            dataset_scope = "session"
            if session_row is None:
                blockers.append(f"session_not_found:{session}")
            else:
                training_session_id = int(session_row["id"])
        elif scope == "latest-ready-session":
            session_row = self.dataset.latest_ready_session(profile)
            if session_row is None:
                blockers.append("no_ready_session")
            else:
                training_session_id = int(session_row["id"])
        elif scope == "profile":
            dataset_scope = "profile"
        elif scope == "session":
            blockers.append("session_required_for_session_scope")
        else:
            blockers.append(f"unsupported_scope:{scope}")

        if session_row is not None and session_row.get("status") != TrainingSessionStatus.READY.value:
            blockers.append(f"session_not_ready:{session_row.get('status')}")
            if not allow_incomplete_diagnostic:
                # Se permite construir el reporte, pero no será productivo ni guardará candidato.
                pass

        session_status = None
        if dataset_scope == "profile" and not allow_incomplete_diagnostic:
            session_status = TrainingSessionStatus.READY.value

        samples = []
        if not blockers or allow_incomplete_diagnostic or dataset_scope == "profile":
            samples = evaluator.collect_samples(
                profile_id=profile,
                categories=CALIBRATION_EVAL_CATEGORIES,
                training_session_id=training_session_id,
                session_status=session_status,
                validation_status=ValidationStatus.ACCEPTED.value,
            )
        scored, inference_elapsed = evaluator.score_samples(samples, profile_id=profile, progress_callback=progress_callback)
        if progress_callback:
            progress_callback("inference_complete", {"total": len(scored), "elapsed_s": round(inference_elapsed, 3)})

        aggregate = evaluator.evaluate(profile_id=profile, scored_samples=scored, threshold=base.threshold)
        owner_positive = evaluator.evaluate(profile_id=profile, scored_samples=self._filter_scored(scored, {"positive", "validation"}), threshold=base.threshold)
        negative = evaluator.evaluate(profile_id=profile, scored_samples=self._filter_scored(scored, {"negative", "hard_negative", "environment"}), threshold=base.threshold)
        system_voice = evaluator.evaluate(profile_id=profile, scored_samples=self._filter_scored(scored, {"system_voice"}), threshold=base.threshold)
        sweep_results = evaluator.sweep_thresholds(
            profile_id=profile,
            start=threshold_start,
            stop=threshold_stop,
            step=threshold_step,
            categories=CALIBRATION_EVAL_CATEGORIES,
            scored_samples=scored,
            progress_callback=progress_callback,
        )
        sweep = [self._result_row(result) for result in sweep_results]
        counts = self._score_counts(scored)

        if dataset_scope == "profile":
            blockers.append("profile_scope_not_installable")
        if counts.get("positive", 0) + counts.get("validation", 0) < min_positive:
            blockers.append("insufficient_positive_samples")
        negative_count = counts.get("negative", 0) + counts.get("hard_negative", 0) + counts.get("environment", 0)
        if negative_count < min_negative:
            blockers.append("insufficient_negative_samples")
        if any(sample.session_id is None for sample in scored):
            blockers.append("unknown_sample_provenance")
        if session_row is not None and session_row.get("status") != TrainingSessionStatus.READY.value:
            blockers.append("incomplete_session_diagnostic_only")
        health_blockers = self._recommendation_health_blockers(scored, sweep_results, min_recall=min_recall_for_recommendation)
        blockers.extend(health_blockers)

        blockers = list(dict.fromkeys(blockers))
        recommendation_valid = len(blockers) == 0
        recommendation = self.recommend_threshold(sweep_results)
        if recommendation is not None:
            recommendation.recommendation_valid = recommendation_valid
            recommendation.recommendation_blockers = blockers
            recommendation.dataset_scope = dataset_scope
            recommendation.session_id = training_session_id
            recommendation.positive_count = counts.get("positive", 0) + counts.get("validation", 0)
            recommendation.negative_count = counts.get("negative", 0) + counts.get("environment", 0)
            recommendation.hard_negative_count = counts.get("hard_negative", 0)
            recommendation.system_voice_count = counts.get("system_voice", 0)
            if not recommendation_valid:
                recommendation.reason = "diagnostic_only:" + ",".join(blockers)
        candidate_path = None
        if save_candidate and recommendation is not None and recommendation_valid:
            candidate_path = self.save_threshold_candidate(profile, base.model_id, recommendation, aggregate, sweep)

        provider = "unknown"
        backend = getattr(detector, "backend", None)
        providers = getattr(backend, "onnx_providers", None)
        if providers:
            provider = ",".join(providers)

        report = OwnerCalibrationReport(
            profile_id=profile,
            model_id=base.model_id,
            backend=detector.backend_name,
            threshold_current=base.threshold,
            aggregate={"metric_type": "aggregate", **aggregate.as_metrics(), "sample_count": aggregate.sample_count, "by_category": aggregate.by_category},
            owner_positive_dataset={"metric_type": "owner_positive_dataset", **owner_positive.as_metrics(), "sample_count": owner_positive.sample_count, "by_category": owner_positive.by_category},
            negative_dataset={"metric_type": "negative_dataset", **negative.as_metrics(), "sample_count": negative.sample_count, "by_category": negative.by_category},
            system_voice_dataset={"metric_type": "system_voice_dataset", **system_voice.as_metrics(), "sample_count": system_voice.sample_count, "by_category": system_voice.by_category},
            system_voice_wake_activations=system_voice.false_positives,
            threshold_sweep=sweep,
            recommendation=recommendation,
            candidate_path=candidate_path,
            recommendation_valid=recommendation_valid,
            recommendation_blockers=blockers,
            dataset_scope=dataset_scope,
            session_id=training_session_id,
            session_uuid=session_row.get("session_id", "") if session_row else "",
            sample_counts=counts,
            inference_elapsed_s=round(inference_elapsed, 3),
            total_evaluation_time_s=round(time.perf_counter() - started_at, 3),
            onnx_provider=provider,
        )
        self._record_memory(report)
        return report

    def save_threshold_candidate(
        self,
        profile: str,
        model_id: str,
        recommendation: ThresholdRecommendation,
        aggregate: WakeWordEvaluationResult,
        sweep: list[dict],
    ) -> Path:
        directory = self.dataset.profile_dir(profile) / "validation"
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / f"threshold_candidate_{utc_now().replace(':', '').replace('+', 'Z')}.json"
        if not recommendation.recommendation_valid:
            raise ValueError("No se guardan candidatos de threshold inválidos o diagnósticos")
        payload = {
            "kind": "wake_threshold_candidate",
            "profile_id": profile,
            "model_id": model_id,
            "created_at": utc_now(),
            "machine": platform.node(),
            "os": platform.system(),
            "threshold": recommendation.threshold,
            "recommendation_valid": recommendation.recommendation_valid,
            "recommendation_blockers": recommendation.recommendation_blockers,
            "recommendation": recommendation.__dict__,
            "aggregate": {"sample_count": aggregate.sample_count, **aggregate.as_metrics(), "by_category": aggregate.by_category},
            "threshold_sweep": sweep,
            "installed": False,
            "note": "Candidato guardado; requiere confirmación explícita antes de modificar el modelo.",
        }
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=2))
        return path

    def confirm_threshold_candidate(self, candidate_path: str | Path) -> dict:
        path = Path(candidate_path).expanduser().resolve()
        payload = json.loads(path.read_text())
        if payload.get("kind") != "wake_threshold_candidate":
            raise ValueError("El archivo no es un candidato de threshold wake-word")
        recommendation = payload.get("recommendation", {})
        metrics = recommendation.get("metrics", {})
        if payload.get("recommendation_valid") is False or recommendation.get("recommendation_valid") is False:
            raise ValueError("No se puede confirmar un candidato inválido o diagnóstico")
        if metrics.get("true_positives", 1) <= 0 or metrics.get("recall", 1.0) <= 0.0:
            raise ValueError("No se puede confirmar un candidato sin true positives/recall")
        if any(blocker in set(payload.get("recommendation_blockers", [])) for blocker in {"zero_true_positives", "zero_recall_all_thresholds", "no_threshold_separation", "evaluator_health_check_failed"}):
            raise ValueError("No se puede confirmar un candidato con blockers críticos")
        model_id = int(payload["model_id"])
        threshold = float(payload["threshold"])
        self.registry.update_threshold(model_id, threshold, metadata={"confirmed_threshold_candidate": str(path)})
        payload["installed"] = True
        payload["installed_at"] = utc_now()
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=2))
        return payload

    @staticmethod
    def _filter_scored(scored: list[ScoredSample], categories: set[str]) -> list[ScoredSample]:
        return [sample for sample in scored if sample.category in categories]

    @staticmethod
    def _recommendation_health_blockers(scored: list[ScoredSample], results: list[WakeWordEvaluationResult], min_recall: float = 0.5) -> list[str]:
        blockers: list[str] = []
        if not scored or not results:
            return ["evaluator_health_check_failed"]
        max_tp = max((result.true_positives for result in results), default=0)
        max_recall = max((result.recall for result in results), default=0.0)
        max_f1 = 0.0
        for result in results:
            precision = result.precision
            recall = result.recall
            if precision + recall:
                max_f1 = max(max_f1, 2 * precision * recall / (precision + recall))
        if max_tp <= 0:
            blockers.append("zero_true_positives")
        if max_recall <= 0.0:
            blockers.append("zero_recall_all_thresholds")
        elif max_recall < min_recall:
            blockers.append("insufficient_recall_for_recommendation")
        if max_f1 <= 0.0:
            blockers.append("all_thresholds_f1_zero")
        positive_scores = [sample.score for sample in scored if sample.expected_positive]
        negative_scores = [sample.score for sample in scored if not sample.expected_positive]
        if positive_scores and negative_scores and max(positive_scores) <= max(negative_scores):
            blockers.append("no_threshold_separation")
        selected_keys = {sample.selected_key for sample in scored if sample.selected_key}
        if selected_keys and not any("jarvis" in key.lower() for key in selected_keys):
            blockers.append("evaluator_health_check_failed")
        return blockers

    @staticmethod
    def _score_counts(scored: list[ScoredSample]) -> dict:
        counts: dict[str, int] = {}
        for sample in scored:
            counts[sample.category] = counts.get(sample.category, 0) + 1
        return counts

    @staticmethod
    def recommend_threshold(results: list[WakeWordEvaluationResult]) -> Optional[ThresholdRecommendation]:
        if not results or sum(result.sample_count for result in results) <= 0:
            return None
        best_result = None
        best_key = None
        for result in results:
            precision = result.precision
            recall = result.recall
            f1 = (2 * precision * recall / (precision + recall)) if (precision + recall) else 0.0
            key = (f1, recall, -result.false_accepts, -result.false_reject_rate, -result.latency_p95_ms)
            if best_key is None or key > best_key:
                best_key = key
                best_result = result
        if best_result is None:
            return None
        reason = "best_f1_with_recall_false_accept_latency_tiebreakers"
        return ThresholdRecommendation(
            threshold=best_result.threshold,
            reason=reason,
            precision=best_result.precision,
            recall=best_result.recall,
            false_reject_rate=best_result.false_reject_rate,
            false_accepts=best_result.false_accepts,
            false_accepts_per_hour=best_result.false_accepts_per_hour,
            latency_p95_ms=best_result.latency_p95_ms,
            sample_count=best_result.sample_count,
            metrics=best_result.as_metrics(),
        )

    @staticmethod
    def _result_row(result: WakeWordEvaluationResult) -> dict:
        metrics = result.as_metrics()
        precision = metrics["precision"]
        recall = metrics["recall"]
        f1 = (2 * precision * recall / (precision + recall)) if (precision + recall) else 0.0
        return {
            "threshold": result.threshold,
            **metrics,
            "sample_count": result.sample_count,
            "f1": round(f1, 5),
            "by_category": result.by_category,
        }

    def _record_memory(self, report: OwnerCalibrationReport) -> None:
        try:
            self.memory_engine.recordar(
                content=(
                    f"Owner wake-word calibration evaluated model {report.model_id}. "
                    f"Recommended threshold={report.recommendation.threshold if report.recommendation else None}, "
                    f"system_voice_wake_activations={report.system_voice_wake_activations}."
                ),
                type=MemoryType.SYSTEM,
                subject=f"wake_calibration:{report.profile_id}:{report.model_id}",
                importance=0.55,
                confidence=1.0,
                source=MemorySource.TRAINING,
                metadata={
                    "profile_id": report.profile_id,
                    "model_id": report.model_id,
                    "backend": report.backend,
                    "threshold_current": report.threshold_current,
                    "system_voice_wake_activations": report.system_voice_wake_activations,
                    "candidate_path": str(report.candidate_path) if report.candidate_path else "",
                    "aggregate": report.aggregate,
                },
            )
        except Exception:
            pass


def independent_owner_validation_config() -> OwnerCalibrationConfig:
    return OwnerCalibrationConfig(
        positive_normal=10,
        positive_distance=5,
        positive_soft=5,
        positive_orientation=5,
        positive_noise=5,
        negative_speech=10,
        confusing_words=10,
        environment=5,
        system_voice=5,
        positive_duration_ms=1000,
        negative_duration_ms=1600,
        environment_duration_ms=1200,
        system_voice_duration_ms=1600,
        max_attempt_factor=3,
        processed_sample_rate=16000,
        speech_timeout_ms=7000,
    )


def independent_owner_validation_protocol(config: Optional[OwnerCalibrationConfig] = None) -> list[TrainingStepSpec]:
    cfg = config or independent_owner_validation_config()
    max_attempts = lambda target: max(target, target * max(1, cfg.max_attempt_factor))
    common = {
        "processed_sample_rate": cfg.processed_sample_rate,
        "protocol": "independent_owner_validation_v1",
        "purpose": "independent_validation",
    }
    return [
        TrainingStepSpec("check_audio_engine", "Comprobar AudioEngine", "Verificando stream compartido y sample rate negociado.", TrainingStepKind.CHECK_AUDIO_ENGINE.value),
        TrainingStepSpec("check_microphone", "Comprobar micrófono", "Confirmando RingBuffer, micrófono y UID.", TrainingStepKind.CHECK_MICROPHONE.value),
        TrainingStepSpec("voice_profile", "Perfil owner", "Preparando el perfil local owner.", TrainingStepKind.PROFILE.value),
        TrainingStepSpec("training_session", "Validación independiente", "Creando sesión OUT-OF-SAMPLE independiente.", TrainingStepKind.SESSION.value),
        TrainingStepSpec("noise_floor", "Ruido ambiental", "Mide ruido ambiental inicial; el noise floor final se derivará sólo de muestras environment.", TrainingStepKind.NOISE.value, target=5),
        TrainingStepSpec("validation_positive_normal", "Jarvis normal", "Di Jarvis con tu voz normal.", TrainingStepKind.CAPTURE.value, capture=CaptureSpec("positive", "jarvis", cfg.positive_normal, cfg.positive_duration_ms, max_attempts(cfg.positive_normal), True, vad_timeout_ms=cfg.speech_timeout_ms, metadata={**common, "variant": "normal", "validation_split": "independent"})),
        TrainingStepSpec("validation_positive_distance", "Jarvis distancia", "Di Jarvis desde distancia media o lejana.", TrainingStepKind.CAPTURE.value, capture=CaptureSpec("positive", "jarvis", cfg.positive_distance, cfg.positive_duration_ms, max_attempts(cfg.positive_distance), True, vad_timeout_ms=cfg.speech_timeout_ms, distance="medium_far", metadata={**common, "variant": "distance", "validation_split": "independent"})),
        TrainingStepSpec("validation_positive_soft", "Jarvis suave", "Di Jarvis con voz más suave.", TrainingStepKind.CAPTURE.value, capture=CaptureSpec("positive", "jarvis", cfg.positive_soft, cfg.positive_duration_ms, max_attempts(cfg.positive_soft), True, vad_timeout_ms=cfg.speech_timeout_ms, volume="soft", metadata={**common, "variant": "soft", "validation_split": "independent"})),
        TrainingStepSpec("validation_positive_orientation", "Jarvis orientación", "Di Jarvis con una orientación distinta al micrófono.", TrainingStepKind.CAPTURE.value, capture=CaptureSpec("positive", "jarvis", cfg.positive_orientation, cfg.positive_duration_ms, max_attempts(cfg.positive_orientation), True, vad_timeout_ms=cfg.speech_timeout_ms, distance="off_axis", metadata={**common, "variant": "orientation", "validation_split": "independent"})),
        TrainingStepSpec("validation_positive_noise", "Jarvis con ruido", "Di Jarvis con ruido razonable de fondo.", TrainingStepKind.CAPTURE.value, capture=CaptureSpec("positive", "jarvis", cfg.positive_noise, cfg.positive_duration_ms, max_attempts(cfg.positive_noise), True, vad_timeout_ms=cfg.speech_timeout_ms, metadata={**common, "variant": "noise", "validation_split": "independent"})),
        TrainingStepSpec("validation_negative_speech", "Habla negativa", "Habla naturalmente sin decir Jarvis.", TrainingStepKind.CAPTURE.value, capture=CaptureSpec("negative", "not_jarvis", cfg.negative_speech, cfg.negative_duration_ms, max_attempts(cfg.negative_speech), True, vad_timeout_ms=cfg.speech_timeout_ms, metadata={**common, "variant": "negative_speech", "validation_split": "independent"})),
        TrainingStepSpec("validation_confusing_words", "Confusoras", "Di palabras parecidas o potencialmente confusoras, sin decir Jarvis.", TrainingStepKind.CAPTURE.value, capture=CaptureSpec("hard_negative", "confuser", cfg.confusing_words, cfg.negative_duration_ms, max_attempts(cfg.confusing_words), True, vad_timeout_ms=cfg.speech_timeout_ms, metadata={**common, "variant": "confusing_words", "validation_split": "independent"})),
        TrainingStepSpec("validation_environment", "Ambiente", "Permanece en silencio para registrar ambiente.", TrainingStepKind.CAPTURE.value, capture=CaptureSpec("environment", "ambient", cfg.environment, cfg.environment_duration_ms, max_attempts(cfg.environment), False, metadata={**common, "variant": "ambient_silence", "validation_split": "independent"})),
        TrainingStepSpec("validation_system_voice", "Voz JARVIS", "Reproduce voz Piper/JARVIS y captura posible autoactivación.", TrainingStepKind.CAPTURE.value, capture=CaptureSpec("system_voice", "piper_jarvis", cfg.system_voice, cfg.system_voice_duration_ms, max_attempts(cfg.system_voice), False, metadata={**common, "variant": "piper_jarvis", "source": "piper_jarvis", "validation_split": "independent"})),
        TrainingStepSpec("validate_dataset", "Validar dataset", "Revisando muestras aceptadas y rechazadas.", TrainingStepKind.VALIDATE_DATASET.value),
        TrainingStepSpec("mark_ready", "READY", "La sesión independiente queda lista para evaluar el modelo congelado.", TrainingStepKind.READY.value),
    ]


def owner_voice_calibration_protocol(config: Optional[OwnerCalibrationConfig] = None) -> list[TrainingStepSpec]:
    cfg = config or OwnerCalibrationConfig()
    max_attempts = lambda target: max(target, target * max(1, cfg.max_attempt_factor))
    common = {"processed_sample_rate": cfg.processed_sample_rate, "protocol": "owner_voice_calibration_v1"}
    return [
        TrainingStepSpec("check_audio_engine", "Comprobar AudioEngine", "Verificando stream compartido y sample rate negociado.", TrainingStepKind.CHECK_AUDIO_ENGINE.value),
        TrainingStepSpec("check_microphone", "Comprobar micrófono", "Confirmando RingBuffer, micrófono y UID.", TrainingStepKind.CHECK_MICROPHONE.value),
        TrainingStepSpec("voice_profile", "Perfil owner", "Preparando el perfil local owner.", TrainingStepKind.PROFILE.value),
        TrainingStepSpec("training_session", "Sesión", "Creando sesión persistente de calibración owner.", TrainingStepKind.SESSION.value),
        TrainingStepSpec("noise_floor", "Ruido ambiental", "Mide ruido ambiental antes de capturar voz.", TrainingStepKind.NOISE.value, target=8),
        TrainingStepSpec("positive_normal", "Jarvis normal", "Di Jarvis con tu voz normal.", TrainingStepKind.CAPTURE.value, capture=CaptureSpec("positive", "jarvis", cfg.positive_normal, cfg.positive_duration_ms, max_attempts(cfg.positive_normal), True, vad_timeout_ms=cfg.speech_timeout_ms, metadata={**common, "variant": "normal"})),
        TrainingStepSpec("positive_distance", "Jarvis distancia", "Di Jarvis desde distancia media o lejana.", TrainingStepKind.CAPTURE.value, capture=CaptureSpec("positive", "jarvis", cfg.positive_distance, cfg.positive_duration_ms, max_attempts(cfg.positive_distance), True, vad_timeout_ms=cfg.speech_timeout_ms, distance="medium_far", metadata={**common, "variant": "distance"})),
        TrainingStepSpec("positive_soft", "Jarvis suave", "Di Jarvis con voz más suave.", TrainingStepKind.CAPTURE.value, capture=CaptureSpec("positive", "jarvis", cfg.positive_soft, cfg.positive_duration_ms, max_attempts(cfg.positive_soft), True, vad_timeout_ms=cfg.speech_timeout_ms, volume="soft", metadata={**common, "variant": "soft"})),
        TrainingStepSpec("positive_orientation", "Jarvis orientación", "Di Jarvis con una orientación distinta al micrófono.", TrainingStepKind.CAPTURE.value, capture=CaptureSpec("positive", "jarvis", cfg.positive_orientation, cfg.positive_duration_ms, max_attempts(cfg.positive_orientation), True, vad_timeout_ms=cfg.speech_timeout_ms, distance="off_axis", metadata={**common, "variant": "orientation"})),
        TrainingStepSpec("positive_noise", "Jarvis con ruido", "Di Jarvis con ruido razonable de fondo.", TrainingStepKind.CAPTURE.value, capture=CaptureSpec("positive", "jarvis", cfg.positive_noise, cfg.positive_duration_ms, max_attempts(cfg.positive_noise), True, vad_timeout_ms=cfg.speech_timeout_ms, metadata={**common, "variant": "reasonable_noise"})),
        TrainingStepSpec("negative_speech", "Habla negativa", "Habla naturalmente sin decir Jarvis.", TrainingStepKind.CAPTURE.value, capture=CaptureSpec("negative", "not_jarvis", cfg.negative_speech, cfg.negative_duration_ms, max_attempts(cfg.negative_speech), True, vad_timeout_ms=cfg.speech_timeout_ms, metadata={**common, "variant": "free_speech"})),
        TrainingStepSpec("confusing_words", "Confusoras", "Di palabras parecidas o potencialmente confusoras, sin decir Jarvis.", TrainingStepKind.CAPTURE.value, capture=CaptureSpec("hard_negative", "confuser", cfg.confusing_words, cfg.negative_duration_ms, max_attempts(cfg.confusing_words), True, vad_timeout_ms=cfg.speech_timeout_ms, metadata={**common, "variant": "confusing_words"})),
        TrainingStepSpec("environment", "Ambiente", "Permanece en silencio para registrar ambiente.", TrainingStepKind.CAPTURE.value, capture=CaptureSpec("environment", "ambient", cfg.environment, cfg.environment_duration_ms, max_attempts(cfg.environment), False, metadata={**common, "variant": "ambient_silence"})),
        TrainingStepSpec("system_voice", "Voz JARVIS", "Reproduce voz Piper/JARVIS y captura posible autoactivación.", TrainingStepKind.CAPTURE.value, capture=CaptureSpec("system_voice", "piper_jarvis", cfg.system_voice, cfg.system_voice_duration_ms, max_attempts(cfg.system_voice), False, metadata={**common, "variant": "piper_jarvis", "source": "piper_jarvis"})),
        TrainingStepSpec("validate_dataset", "Validar dataset", "Revisando muestras aceptadas y rechazadas.", TrainingStepKind.VALIDATE_DATASET.value),
        TrainingStepSpec("mark_ready", "READY", "La sesión queda lista para evaluar el modelo base.", TrainingStepKind.READY.value),
    ]
