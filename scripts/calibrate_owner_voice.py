#!/usr/bin/env python3
"""Calibración real de wake-word para el perfil owner.

Usa VoiceTrainingManager y AudioEngine -> RingBuffer. No entrena modelos custom,
no modifica NLP/UI y no instala thresholds sin confirmación explícita.
"""

from __future__ import annotations

import argparse
import array
import json
import math
import sys
import threading
import time
from dataclasses import asdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from nucleo.audio.preflight import run_audio_capture_preflight  # noqa: E402
from nucleo.audio.processing.frame_adapter import FrameAdapter  # noqa: E402
from nucleo.audio.processing.vad import VADProcessor  # noqa: E402
from nucleo.audio.processing.vad_state import VADState  # noqa: E402
from nucleo.audio.training.calibration import (  # noqa: E402
    OwnerCalibrationConfig,
    OwnerVoiceCalibrationManager,
    independent_owner_validation_config,
)


def _config_from_args(args) -> OwnerCalibrationConfig:
    return OwnerCalibrationConfig(
        positive_normal=args.positive_normal,
        positive_distance=args.positive_distance,
        positive_soft=args.positive_soft,
        positive_orientation=args.positive_orientation,
        positive_noise=args.positive_noise,
        negative_speech=args.negative_speech,
        confusing_words=args.confusing_words,
        environment=args.environment,
        system_voice=args.system_voice,
        positive_duration_ms=args.positive_duration_ms,
        negative_duration_ms=args.negative_duration_ms,
        environment_duration_ms=args.environment_duration_ms,
        system_voice_duration_ms=args.system_voice_duration_ms,
        max_attempt_factor=args.max_attempt_factor,
        speech_timeout_ms=args.speech_timeout_ms,
    )


def _validation_config_from_args(args) -> OwnerCalibrationConfig:
    cfg = independent_owner_validation_config()
    cfg.positive_normal = args.positive_normal
    cfg.positive_distance = args.positive_distance
    cfg.positive_soft = args.positive_soft
    cfg.positive_orientation = args.positive_orientation
    cfg.positive_noise = args.positive_noise
    cfg.negative_speech = args.negative_speech
    cfg.confusing_words = args.confusing_words
    cfg.environment = args.environment
    cfg.system_voice = args.system_voice
    cfg.positive_duration_ms = args.positive_duration_ms
    cfg.negative_duration_ms = args.negative_duration_ms
    cfg.environment_duration_ms = args.environment_duration_ms
    cfg.system_voice_duration_ms = args.system_voice_duration_ms
    cfg.max_attempt_factor = args.max_attempt_factor
    cfg.speech_timeout_ms = args.speech_timeout_ms
    return cfg


def _add_validation_count_args(parser: argparse.ArgumentParser) -> None:
    defaults = independent_owner_validation_config()
    parser.add_argument("--positive-normal", type=int, default=defaults.positive_normal)
    parser.add_argument("--positive-distance", type=int, default=defaults.positive_distance)
    parser.add_argument("--positive-soft", type=int, default=defaults.positive_soft)
    parser.add_argument("--positive-orientation", type=int, default=defaults.positive_orientation)
    parser.add_argument("--positive-noise", type=int, default=defaults.positive_noise)
    parser.add_argument("--negative-speech", type=int, default=defaults.negative_speech)
    parser.add_argument("--confusing-words", type=int, default=defaults.confusing_words)
    parser.add_argument("--environment", type=int, default=defaults.environment)
    parser.add_argument("--system-voice", type=int, default=defaults.system_voice)
    parser.add_argument("--positive-duration-ms", type=int, default=defaults.positive_duration_ms)
    parser.add_argument("--negative-duration-ms", type=int, default=defaults.negative_duration_ms)
    parser.add_argument("--environment-duration-ms", type=int, default=defaults.environment_duration_ms)
    parser.add_argument("--system-voice-duration-ms", type=int, default=defaults.system_voice_duration_ms)
    parser.add_argument("--max-attempt-factor", type=int, default=defaults.max_attempt_factor)
    parser.add_argument("--speech-timeout-ms", type=int, default=defaults.speech_timeout_ms)


def _tags_from_args(args) -> list[str]:
    raw = getattr(args, "tag", None) or []
    return [item for value in raw for item in str(value).split(",") if item.strip()]


def _add_tag_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--tag", action="append", default=[], help="tag declarado por el usuario; puede repetirse o separarse por coma")


def _add_count_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--positive-normal", type=int, default=20)
    parser.add_argument("--positive-distance", type=int, default=10)
    parser.add_argument("--positive-soft", type=int, default=10)
    parser.add_argument("--positive-orientation", type=int, default=10)
    parser.add_argument("--positive-noise", type=int, default=10)
    parser.add_argument("--negative-speech", type=int, default=10)
    parser.add_argument("--confusing-words", type=int, default=10)
    parser.add_argument("--environment", type=int, default=10)
    parser.add_argument("--system-voice", type=int, default=5)
    parser.add_argument("--positive-duration-ms", type=int, default=1000)
    parser.add_argument("--negative-duration-ms", type=int, default=1600)
    parser.add_argument("--environment-duration-ms", type=int, default=1200)
    parser.add_argument("--system-voice-duration-ms", type=int, default=1600)
    parser.add_argument("--max-attempt-factor", type=int, default=3)
    parser.add_argument("--speech-timeout-ms", type=int, default=7000)


def _protocol_payload(manager: OwnerVoiceCalibrationManager, config: OwnerCalibrationConfig, profile: str, protocol=None) -> dict:
    steps = []
    for step in (protocol or manager.build_protocol(config)):
        capture = step.capture
        steps.append({
            "step_id": step.step_id,
            "title": step.title,
            "instruction": step.instruction,
            "kind": step.kind,
            "target": capture.target if capture else step.target,
            "category": capture.category if capture else None,
            "label": capture.label if capture else None,
            "duration_ms": capture.duration_ms if capture else None,
            "use_vad": capture.use_vad if capture else None,
            "metadata": capture.metadata if capture else {},
        })
    return {
        "profile": profile,
        "automatic_recording_started": False,
        "ring_buffer_only": True,
        "custom_model_training": False,
        "config": asdict(config),
        "protocol": steps,
    }


def _report_payload(report) -> dict:
    recommendation = asdict(report.recommendation) if report.recommendation else None
    return {
        "profile_id": report.profile_id,
        "model_id": report.model_id,
        "backend": report.backend,
        "onnx_provider": report.onnx_provider,
        "threshold_current": report.threshold_current,
        "metric_warning": report.note,
        "dataset_scope": report.dataset_scope,
        "session_id": report.session_id,
        "session_uuid": report.session_uuid,
        "sample_counts": report.sample_counts,
        "inference_elapsed_s": report.inference_elapsed_s,
        "total_evaluation_time_s": report.total_evaluation_time_s,
        "owner_positive_dataset": report.owner_positive_dataset,
        "negative_dataset": report.negative_dataset,
        "system_voice_dataset": report.system_voice_dataset,
        "system_voice_wake_activations": report.system_voice_wake_activations,
        "aggregate": report.aggregate,
        "threshold_sweep": report.threshold_sweep,
        "recommendation_valid": report.recommendation_valid,
        "recommendation_blockers": report.recommendation_blockers,
        "recommended_threshold_candidate": recommendation,
        "candidate_path": str(report.candidate_path) if report.candidate_path else None,
        "candidate_installed": False,
    }


def _evaluation_progress(kind: str, payload: dict) -> None:
    if kind == "inference":
        current = payload.get("current", 0)
        total = payload.get("total", 0)
        if current == total or current == 1 or current % 5 == 0:
            print(f"Evaluando muestras: {current}/{total}", flush=True)
    elif kind == "inference_complete":
        print(f"Inferencia completada: {payload.get('total', 0)}/{payload.get('total', 0)} | elapsed={payload.get('elapsed_s', 0)}s", flush=True)
    elif kind == "sweep":
        current = payload.get("current", 0)
        total = payload.get("total", 0)
        print(f"Sweep thresholds: {current}/{total} threshold={payload.get('threshold')}", flush=True)


def _synthetic_vad_frames(engine, sample_rate: int = 44100, stop_event=None):
    stop_event = stop_event or threading.Event()
    rb = engine.ring_buffer
    silence = array.array("h", [0] * 1024).tobytes()
    speech = array.array("h", [int(9000 * math.sin(2 * math.pi * 440 * i / sample_rate)) for i in range(1024)]).tobytes()
    for _ in range(8):
        if stop_event.is_set():
            return
        rb.push(silence, time.monotonic(), sample_rate, 1)
        time.sleep(0.01)
    for _ in range(18):
        if stop_event.is_set():
            return
        rb.push(speech, time.monotonic(), sample_rate, 1)
        time.sleep(0.01)
    for _ in range(18):
        if stop_event.is_set():
            return
        rb.push(silence, time.monotonic(), sample_rate, 1)
        time.sleep(0.01)


def run_vad_check(audio_engine, timeout: float = 10.0, synthetic_speech: bool = False, prompt: bool = True) -> dict:
    preflight = run_audio_capture_preflight(
        audio_engine=audio_engine,
        timeout_s=min(3.0, timeout),
        start_engine=True,
        require_frames=True,
        stop_after=False,
        raise_on_failure=False,
        consumer_name="owner_calibration_vad_preflight",
    )
    payload = {
        "event": "owner_calibration.vad_check",
        "preflight": preflight.to_dict(),
        "ok": False,
        "voice_started": False,
        "voice_ended": False,
        "capture_sample_rate": preflight.active_sample_rate,
        "vad_input_sample_rate": 16000,
        "wake_input_sample_rate": 16000,
        "frames": 0,
        "latest_probability": 0.0,
        "latest_rms": 0.0,
        "resampled_for_vad": False,
    }
    if not preflight.ok:
        payload["error"] = preflight.error
        return payload

    rb = audio_engine.ring_buffer
    consumer = "owner_calibration_vad_check"
    processor = VADProcessor(emit_events=False)
    rb.register_consumer(consumer)
    stop_event = threading.Event()
    synthetic_thread = None
    if synthetic_speech:
        synthetic_thread = threading.Thread(target=_synthetic_vad_frames, args=(audio_engine, preflight.active_sample_rate or 44100, stop_event), daemon=True)
        synthetic_thread.start()
    if prompt:
        print("LISTO - habla ahora para probar VAD", flush=True)
    start = time.monotonic()
    last_print = 0.0
    last_state = VADState.SILENCE
    try:
        while time.monotonic() - start < timeout:
            frame = rb.get(consumer, timeout=0.05)
            if frame is None:
                continue
            payload["frames"] += 1
            metrics = processor.process_pcm(frame.data, sample_rate=frame.sample_rate)
            if not metrics:
                continue
            latest = metrics[-1]
            payload["capture_sample_rate"] = frame.sample_rate
            payload["vad_input_sample_rate"] = processor.vad_input_sample_rate
            payload["latest_probability"] = latest.probability
            payload["latest_rms"] = latest.rms
            payload["resampled_for_vad"] = processor.last_resampled
            if last_state != VADState.SPEECH and latest.state == VADState.SPEECH:
                payload["voice_started"] = True
                if prompt:
                    print("voice.started", flush=True)
            if last_state == VADState.SPEECH and latest.state == VADState.SILENCE:
                payload["voice_ended"] = True
                if prompt:
                    print("voice.ended", flush=True)
                break
            last_state = latest.state
            now = time.monotonic()
            if prompt and now - last_print >= 1.0:
                last_print = now
                print(
                    f"VAD {now - start:.1f}/{timeout:.1f}s | capture_rate={frame.sample_rate} | "
                    f"vad_input_rate={processor.vad_input_sample_rate} | RMS={latest.rms:.4f} | VAD={latest.probability:.2f}",
                    flush=True,
                )
        payload["ok"] = payload["voice_started"]
        if not payload["ok"]:
            payload["error"] = "speech_detection_timeout"
        return payload
    finally:
        stop_event.set()
        if synthetic_thread and synthetic_thread.is_alive():
            synthetic_thread.join(timeout=1.0)
        rb.unregister_consumer(consumer)
        processor.reset()


def cmd_audio_check(args) -> int:
    from nucleo.audio.engine import audio_engine

    result = run_audio_capture_preflight(
        audio_engine=audio_engine,
        timeout_s=args.timeout,
        start_engine=not args.no_start_engine,
        require_frames=True,
        stop_after=not args.keep_running,
        raise_on_failure=False,
        consumer_name="owner_calibration_audio_check",
    )
    print(json.dumps({
        "event": "owner_calibration.audio_check",
        **result.to_dict(),
    }, ensure_ascii=False, indent=2))
    return 0 if result.ok else 3


def cmd_vad_check(args) -> int:
    from nucleo.audio.engine import audio_engine

    started_here = not bool(getattr(audio_engine, "is_running", False))
    try:
        payload = run_vad_check(
            audio_engine,
            timeout=args.timeout,
            synthetic_speech=args.synthetic_speech,
            prompt=not args.json_only,
        )
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0 if payload.get("ok") else 4
    except KeyboardInterrupt:
        print(json.dumps({"event": "owner_calibration.vad_check.cancelled"}, ensure_ascii=False))
        return 130
    finally:
        if started_here:
            try:
                audio_engine.stop()
            except Exception:
                pass

def cmd_protocol(args) -> int:
    manager = OwnerVoiceCalibrationManager()
    config = _config_from_args(args)
    print(json.dumps(_protocol_payload(manager, config, args.profile), ensure_ascii=False, indent=2))
    return 0


def cmd_capture(args) -> int:
    manager = OwnerVoiceCalibrationManager()
    config = _config_from_args(args)
    print(json.dumps(_protocol_payload(manager, config, args.profile), ensure_ascii=False, indent=2))
    if not args.yes:
        answer = input("Iniciar captura real ahora usando AudioEngine/RingBuffer? Escriba 'SI': ").strip()
        if answer != "SI":
            print(json.dumps({"event": "owner_calibration.cancelled", "reason": "confirmation_required"}, ensure_ascii=False))
            return 2
    try:
        result = manager.start_capture(profile=args.profile, config=config, run_async=False, interactive=True)
    except KeyboardInterrupt:
        print(json.dumps({"event": "owner_calibration.capture.cancelled", "reason": "keyboard_interrupt"}, ensure_ascii=False))
        return 130
    session_status = result.session.status if result.session else result.status
    payload = {
        "event": "owner_calibration.capture.completed",
        "status": result.status,
        "session_status": session_status,
        "profile_id": result.profile_id,
        "session_id": result.session.id if result.session else None,
        "session_uuid": result.session.session_id if result.session else "",
        "accepted_count": len([s for s in result.samples if s.accepted]),
        "rejected_count": len([s for s in result.samples if not s.accepted]),
        "session_stats": result.session_stats,
        "profile_stats": result.profile_stats,
        "noise_floor_dbfs": result.noise_floor_db,
    }
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    if args.evaluate_after:
        if session_status != "READY" and not args.allow_incomplete_diagnostic:
            print("La sesión no quedó READY. No se evaluará ni se recomendará threshold.", flush=True)
            return 0
        if not args.yes_evaluate:
            answer = input("Evaluar modelo base y sweep de thresholds ahora? Escriba 'SI': ").strip()
            if answer != "SI":
                return 0
        report = manager.evaluate_base_model(
            profile=args.profile,
            threshold_start=args.threshold_start,
            threshold_stop=args.threshold_stop,
            threshold_step=args.threshold_step,
            save_candidate=session_status == "READY",
            scope="session",
            session=result.session.id if result.session else None,
            allow_incomplete_diagnostic=args.allow_incomplete_diagnostic,
            progress_callback=_evaluation_progress,
        )
        print(json.dumps(_report_payload(report), ensure_ascii=False, indent=2))
    return 0


def cmd_evaluate(args) -> int:
    manager = OwnerVoiceCalibrationManager()
    try:
        report = manager.evaluate_base_model(
            profile=args.profile,
            threshold_start=args.threshold_start,
            threshold_stop=args.threshold_stop,
            threshold_step=args.threshold_step,
            save_candidate=not args.no_save_candidate,
            scope=args.scope,
            session=args.session,
            allow_incomplete_diagnostic=args.allow_incomplete_diagnostic,
            progress_callback=None if args.json_only else _evaluation_progress,
        )
    except KeyboardInterrupt:
        print(json.dumps({"event": "owner_calibration.evaluate.cancelled"}, ensure_ascii=False))
        return 130
    print(json.dumps(_report_payload(report), ensure_ascii=False, indent=2))
    return 0


def cmd_dataset_info(args) -> int:
    from nucleo.audio.training import DatasetManager

    dataset = DatasetManager()
    summaries = dataset.list_session_summaries(profile_id=args.profile, session=args.session, category=args.category)
    profile_stats = dataset.stats(profile_id=args.profile, category=args.category)
    payload = {
        "event": "owner_calibration.dataset_info",
        "profile_id": args.profile,
        "session_filter": args.session,
        "category_filter": args.category,
        "profile_stats": profile_stats,
        "sessions": summaries,
    }
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0




def _score_info_payload(profile: str, session: str, top: int = 0, timeline_sample=None) -> dict:
    from nucleo.audio.training import DatasetManager
    from nucleo.audio.training.calibration import CALIBRATION_EVAL_CATEGORIES
    from nucleo.audio.wake_word import ModelRegistry, WakeWordDetector, WakeWordEvaluator

    dataset = DatasetManager()
    session_row = dataset.resolve_training_session(session)
    if session_row is None:
        raise ValueError(f"session_not_found:{session}")
    registry = ModelRegistry(paths=dataset.paths, database=dataset.db)
    model = registry.ensure_base_model(profile)
    detector = WakeWordDetector(registry=registry, model=model, threshold=model.threshold)
    evaluator = WakeWordEvaluator(dataset_manager=dataset, detector=detector, registry=registry)
    samples = evaluator.collect_samples(
        profile_id=profile,
        categories=CALIBRATION_EVAL_CATEGORIES,
        training_session_id=int(session_row["id"]),
    )
    scored, elapsed = evaluator.score_samples(samples, profile_id=profile, include_timeline=False)
    distribution = evaluator.score_distribution(scored)
    rows = evaluator.scored_sample_rows(scored, top=top)
    timeline = []
    if timeline_sample is not None:
        sample = dataset.get_sample(int(timeline_sample))
        if sample is None:
            raise ValueError(f"sample_not_found:{timeline_sample}")
        timeline = evaluator.inspect_sample(sample, include_timeline=True, profile_id=profile).get("timeline", [])
    system_voice_quality = []
    for sample in samples:
        if sample.category == "system_voice":
            info = evaluator.inspect_wav(dataset.absolute_sample_path(sample.filepath))
            system_voice_quality.append({
                "sample_id": sample.id,
                "filepath": sample.filepath,
                "rms": info["rms"],
                "peak": info["peak"],
                "duration_ms": info["duration_ms"],
                "system_voice_content_present": evaluator.system_voice_content_present(sample, info),
            })
    backend = getattr(detector, "backend", None)
    return {
        "event": "owner_calibration.score_info",
        "profile_id": profile,
        "session_id": session_row["id"],
        "session_uuid": session_row["session_id"],
        "session_status": session_row["status"],
        "model_id": model.model_id,
        "model_name": model.name,
        "model_path": model.filepath,
        "backend": detector.backend_name,
        "onnx_provider": ",".join(getattr(backend, "onnx_providers", []) or []),
        "prediction_keys": getattr(backend, "prediction_keys", []),
        "selected_key": getattr(backend, "selected_key", ""),
        "chunk_samples": 1280,
        "chunk_duration_ms": 80,
        "sample_rate_processed": 16000,
        "sample_count": len(scored),
        "inference_elapsed_s": round(elapsed, 3),
        "score_distribution": distribution,
        "top_samples": rows,
        "timeline_sample_id": timeline_sample,
        "timeline": timeline,
        "system_voice_quality": system_voice_quality,
    }


def cmd_score_info(args) -> int:
    try:
        payload = _score_info_payload(args.profile, args.session, top=args.top, timeline_sample=args.timeline_sample)
    except KeyboardInterrupt:
        print(json.dumps({"event": "owner_calibration.score_info.cancelled"}, ensure_ascii=False))
        return 130
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0


def cmd_inspect_sample(args) -> int:
    from nucleo.audio.training import DatasetManager
    from nucleo.audio.wake_word import ModelRegistry, WakeWordDetector, WakeWordEvaluator

    dataset = DatasetManager()
    sample = dataset.get_sample(int(args.sample))
    if sample is None:
        print(json.dumps({"event": "owner_calibration.inspect_sample", "error": "sample_not_found", "sample_id": args.sample}, ensure_ascii=False, indent=2))
        return 4
    registry = ModelRegistry(paths=dataset.paths, database=dataset.db)
    model = registry.ensure_base_model(args.profile)
    detector = WakeWordDetector(registry=registry, model=model, threshold=model.threshold)
    evaluator = WakeWordEvaluator(dataset_manager=dataset, detector=detector, registry=registry)
    payload = {
        "event": "owner_calibration.inspect_sample",
        **evaluator.inspect_sample(sample, include_timeline=args.timeline, profile_id=args.profile),
    }
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0




def cmd_personalized_experiment(args) -> int:
    from nucleo.audio.wake_word.personalization import PersonalizedWakeExperiment

    experiment = PersonalizedWakeExperiment(profile_id=args.profile, random_state=args.random_state)
    try:
        result = experiment.run(
            training_session_id=int(args.session),
            validation_ratio=args.validation_ratio,
            persist_quality=not args.no_persist_quality,
        )
    except KeyboardInterrupt:
        print(json.dumps({"event": "owner_calibration.personalized_experiment.cancelled"}, ensure_ascii=False))
        return 130
    payload = {
        "event": "owner_calibration.personalized_experiment.completed",
        **result.as_dict(),
    }
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0


def cmd_validation_capture(args) -> int:
    from nucleo.audio.training.service import VoiceCalibrationService

    service = VoiceCalibrationService()
    manager = OwnerVoiceCalibrationManager()
    config = _validation_config_from_args(args)
    tags = _tags_from_args(args)
    protocol_payload = _protocol_payload(manager, config, args.profile, protocol=manager.build_independent_validation_protocol(config))
    protocol_payload["purpose"] = "independent_validation"
    protocol_payload["train_source_session_id"] = args.train_session
    protocol_payload["model_artifact_path"] = args.model_artifact
    print(json.dumps(protocol_payload, ensure_ascii=False, indent=2))
    if not args.yes:
        answer = input("Iniciar captura real de VALIDACIÓN independiente ahora usando AudioEngine/RingBuffer? Escriba 'SI': ").strip()
        if answer != "SI":
            print(json.dumps({"event": "owner_validation.cancelled", "reason": "confirmation_required"}, ensure_ascii=False))
            return 2
    try:
        result = service.start_validation(
            profile=args.profile,
            config=config,
            train_session_id=args.train_session,
            model_artifact_path=args.model_artifact,
            tags=tags,
            run_async=False,
            interactive=True,
        )
    except KeyboardInterrupt:
        print(json.dumps({"event": "owner_validation.capture.cancelled", "reason": "keyboard_interrupt"}, ensure_ascii=False))
        return 130
    session_status = result.session.status if result.session else result.status
    payload = {
        "event": "owner_validation.capture.completed",
        "purpose": "independent_validation",
        "status": result.status,
        "session_status": session_status,
        "profile_id": result.profile_id,
        "validation_session_id": result.session.id if result.session else None,
        "validation_session_uuid": result.session.session_id if result.session else "",
        "train_source_session_id": args.train_session,
        "accepted_count": len([s for s in result.samples if s.accepted]),
        "rejected_count": len([s for s in result.samples if not s.accepted]),
        "session_stats": result.session_stats,
        "profile_stats": result.profile_stats,
        "noise_floor_dbfs": result.noise_floor_db,
    }
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0 if session_status == "READY" else 3


def cmd_personalized_evaluate(args) -> int:
    from nucleo.audio.training.service import VoiceCalibrationService
    from nucleo.audio.wake_word.personalization import DataLeakageError

    service = VoiceCalibrationService()
    try:
        result = service.evaluate_personalized(
            artifact_path=args.model,
            validation_session_id=args.session,
            profile=args.profile,
            threshold=args.threshold,
            baseline_threshold=args.baseline_threshold,
            persist_quality=not args.no_persist_quality,
        )
    except DataLeakageError as exc:
        print(json.dumps({
            "event": "owner_validation.personalized_evaluate.blocked",
            "error": "in_sample_evaluation",
            "reason": str(exc),
            "model": args.model,
            "session": args.session,
        }, ensure_ascii=False, indent=2))
        return 5
    except KeyboardInterrupt:
        print(json.dumps({"event": "owner_validation.personalized_evaluate.cancelled"}, ensure_ascii=False))
        return 130
    print(json.dumps({
        "event": "owner_validation.personalized_evaluate.completed",
        **result.as_dict(),
    }, ensure_ascii=False, indent=2))
    return 0


def cmd_quick_check(args) -> int:
    from nucleo.audio.training.service import VoiceCalibrationService, quick_check_config, quick_check_protocol

    service = VoiceCalibrationService()
    cfg = quick_check_config()
    manager = OwnerVoiceCalibrationManager()
    payload = _protocol_payload(manager, cfg, args.profile, protocol=quick_check_protocol(cfg))
    payload["purpose"] = "quick_check"
    payload["session_type"] = "QUICK_CHECK"
    payload["tags"] = _tags_from_args(args)
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    if not args.yes:
        answer = input("Iniciar prueba rápida real usando AudioEngine/RingBuffer? Escriba 'SI': ").strip()
        if answer != "SI":
            print(json.dumps({"event": "voice_calibration.quick_check.cancelled", "reason": "confirmation_required"}, ensure_ascii=False))
            return 2
    try:
        result = service.run_quick_check(profile=args.profile, tags=_tags_from_args(args), config=cfg, interactive=True)
    except KeyboardInterrupt:
        print(json.dumps({"event": "voice_calibration.quick_check.cancelled", "reason": "keyboard_interrupt"}, ensure_ascii=False))
        return 130
    print(json.dumps({
        "event": "voice_calibration.quick_check.completed",
        "profile_id": result.profile_id,
        "status": result.status,
        "session_id": result.session.id if result.session else None,
        "session_uuid": result.session.session_id if result.session else "",
        "session_type": "QUICK_CHECK",
        "training_dataset_modified": False,
        "session_stats": result.session_stats,
    }, ensure_ascii=False, indent=2))
    return 0 if result.status == "COMPLETED" else 3


def cmd_voice_status(args) -> int:
    from nucleo.audio.training.service import VoiceCalibrationService

    payload = VoiceCalibrationService().get_voice_profile_status(args.profile)
    print(json.dumps({"event": "voice_calibration.status", **payload}, ensure_ascii=False, indent=2, default=str))
    return 0


def cmd_model_history(args) -> int:
    from nucleo.audio.training.service import VoiceCalibrationService

    payload = VoiceCalibrationService().model_data_history(args.profile)
    print(json.dumps({"event": "voice_calibration.model_data_history", **payload}, ensure_ascii=False, indent=2, default=str))
    return 0


def cmd_threshold_analysis(args) -> int:
    from nucleo.audio.training.service import VoiceCalibrationService
    from nucleo.audio.wake_word.personalization import DataLeakageError

    try:
        result = VoiceCalibrationService().threshold_analysis(
            artifact_path=args.model,
            validation_session_id=args.session,
            profile=args.profile,
            threshold_current=args.threshold,
            threshold_start=args.threshold_start,
            threshold_stop=args.threshold_stop,
            threshold_step=args.threshold_step,
            persist_quality=not args.no_persist_quality,
        )
    except DataLeakageError as exc:
        print(json.dumps({"event": "voice_calibration.threshold_analysis.blocked", "error": "in_sample_evaluation", "reason": str(exc)}, ensure_ascii=False, indent=2))
        return 5
    except KeyboardInterrupt:
        print(json.dumps({"event": "voice_calibration.threshold_analysis.cancelled"}, ensure_ascii=False))
        return 130
    print(json.dumps({"event": "voice_calibration.threshold_analysis.completed", **result.as_dict()}, ensure_ascii=False, indent=2, default=str))
    return 0


def cmd_recommend_calibration(args) -> int:
    from nucleo.audio.training.service import VoiceCalibrationService

    service = VoiceCalibrationService()
    if args.model and args.session:
        analysis = service.threshold_analysis(
            artifact_path=args.model,
            validation_session_id=args.session,
            profile=args.profile,
            threshold_current=args.threshold,
            threshold_start=args.threshold_start,
            threshold_stop=args.threshold_stop,
            threshold_step=args.threshold_step,
            persist_quality=not args.no_persist_quality,
        )
        payload = analysis.recommendation.as_dict()
    else:
        payload = service.get_recommended_calibration(args.profile).as_dict()
    print(json.dumps({"event": "voice_calibration.recommendation", **payload}, ensure_ascii=False, indent=2, default=str))
    return 0


def cmd_confirm(args) -> int:
    manager = OwnerVoiceCalibrationManager()
    if not args.yes:
        answer = input(f"Confirmar instalación del threshold desde {args.candidate}? Escriba 'SI': ").strip()
        if answer != "SI":
            print(json.dumps({"event": "owner_calibration.threshold_not_installed"}, ensure_ascii=False))
            return 2
    payload = manager.confirm_threshold_candidate(args.candidate)
    print(json.dumps({"event": "owner_calibration.threshold_installed", **payload}, ensure_ascii=False, indent=2))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Calibración owner del wake-word Jarvis")
    sub = parser.add_subparsers(dest="command", required=True)


    audio_check = sub.add_parser("audio-check", help="comprueba AudioEngine/RingBuffer sin entrenar ni grabar")
    audio_check.add_argument("--timeout", type=float, default=3.0)
    audio_check.add_argument("--no-start-engine", action="store_true", help="no inicia AudioEngine si está detenido")
    audio_check.add_argument("--keep-running", action="store_true", help="deja AudioEngine corriendo al terminar")
    audio_check.set_defaults(func=cmd_audio_check)


    vad_check = sub.add_parser("vad-check", help="comprueba VAD sobre el mismo AudioEngine/RingBuffer sin grabar")
    vad_check.add_argument("--timeout", type=float, default=10.0)
    vad_check.add_argument("--json-only", action="store_true")
    vad_check.add_argument("--synthetic-speech", action="store_true", help=argparse.SUPPRESS)
    vad_check.set_defaults(func=cmd_vad_check)

    protocol = sub.add_parser("protocol", help="muestra el protocolo sin grabar")
    protocol.add_argument("--profile", default="owner")
    _add_count_args(protocol)
    protocol.set_defaults(func=cmd_protocol)

    capture = sub.add_parser("capture", help="captura dataset real owner con confirmación explícita")
    capture.add_argument("--profile", default="owner")
    capture.add_argument("--yes", action="store_true", help="confirma iniciar la captura real")
    capture.add_argument("--evaluate-after", action="store_true", help="ofrece/ejectua evaluación después de capturar")
    capture.add_argument("--yes-evaluate", action="store_true", help="confirma evaluar después de capturar")
    capture.add_argument("--allow-incomplete-diagnostic", action="store_true", help="permite evaluación diagnóstica de sesión no READY, sin candidato instalable")
    capture.add_argument("--threshold-start", type=float, default=0.3)
    capture.add_argument("--threshold-stop", type=float, default=0.9)
    capture.add_argument("--threshold-step", type=float, default=0.05)
    _add_count_args(capture)
    capture.set_defaults(func=cmd_capture)

    dataset_info = sub.add_parser("dataset-info", help="audita sesiones y muestras del dataset owner")
    dataset_info.add_argument("--profile", default="owner")
    dataset_info.add_argument("--session", default=None, help="id DB o session_uuid")
    dataset_info.add_argument("--category", default=None, choices=["positive", "negative", "hard_negative", "environment", "system_voice", "validation"])
    dataset_info.set_defaults(func=cmd_dataset_info)

    evaluate = sub.add_parser("evaluate", help="evalúa modelo base contra dataset real y guarda candidato sólo si es válido")
    evaluate.add_argument("--profile", default="owner")
    evaluate.add_argument("--scope", choices=["latest-ready-session", "session", "profile"], default="latest-ready-session")
    evaluate.add_argument("--session", default=None, help="id DB o session_uuid; requerido para --scope session")
    evaluate.add_argument("--allow-incomplete-diagnostic", action="store_true", help="permite evaluar sesiones no READY sin candidato instalable")
    evaluate.add_argument("--json-only", action="store_true")
    evaluate.add_argument("--threshold-start", type=float, default=0.3)
    evaluate.add_argument("--threshold-stop", type=float, default=0.9)
    evaluate.add_argument("--threshold-step", type=float, default=0.05)
    evaluate.add_argument("--no-save-candidate", action="store_true")
    evaluate.set_defaults(func=cmd_evaluate)

    score_info = sub.add_parser("score-info", help="muestra scores crudos por muestra y distribución sin aplicar threshold")
    score_info.add_argument("--profile", default="owner")
    score_info.add_argument("--session", required=True, help="id DB o session_uuid")
    score_info.add_argument("--top", type=int, default=0, help="muestra top-N muestras por max score")
    score_info.add_argument("--timeline-sample", default=None, help="sample_id para imprimir score temporal por chunk")
    score_info.set_defaults(func=cmd_score_info)

    inspect_sample = sub.add_parser("inspect-sample", help="valida WAV y muestra metadata/score temporal de una muestra")
    inspect_sample.add_argument("--profile", default="owner")
    inspect_sample.add_argument("--sample", required=True, help="audio_samples.id")
    inspect_sample.add_argument("--timeline", action="store_true")
    inspect_sample.set_defaults(func=cmd_inspect_sample)

    personalized = sub.add_parser("personalized-experiment", help="entrena clasificador ligero experimental sin activarlo")
    personalized.add_argument("--profile", default="owner")
    personalized.add_argument("--session", required=True, help="id DB READY, por ejemplo 5")
    personalized.add_argument("--validation-ratio", type=float, default=0.25)
    personalized.add_argument("--random-state", type=int, default=57)
    personalized.add_argument("--no-persist-quality", action="store_true", help="no persiste noise/system_voice quality en DB")
    personalized.set_defaults(func=cmd_personalized_experiment)


    validation_capture = sub.add_parser("validation-capture", help="captura una sesión OUT-OF-SAMPLE para validar el clasificador congelado")
    validation_capture.add_argument("--profile", default="owner")
    validation_capture.add_argument("--yes", action="store_true", help="confirma iniciar la captura real")
    validation_capture.add_argument("--train-session", type=int, default=5, help="sesión usada para entrenar el modelo congelado")
    validation_capture.add_argument("--model-artifact", default="/home/victor/.local/share/jarvis/voice/profiles/owner/models/experiments/owner_logreg_session_5_2026-08-09T084747.872506Z0000")
    _add_tag_args(validation_capture)
    _add_validation_count_args(validation_capture)
    validation_capture.set_defaults(func=cmd_validation_capture)

    personalized_eval = sub.add_parser("personalized-evaluate", help="evalúa un clasificador personalizado congelado contra una sesión independiente")
    personalized_eval.add_argument("--profile", default="owner")
    personalized_eval.add_argument("--model", required=True, help="directorio del artefacto experimental congelado")
    personalized_eval.add_argument("--session", required=True, help="id DB o UUID de sesión de validación independiente")
    personalized_eval.add_argument("--threshold", type=float, default=0.5)
    personalized_eval.add_argument("--baseline-threshold", type=float, default=0.3)
    personalized_eval.add_argument("--no-persist-quality", action="store_true", help="no persiste noise/system_voice quality derivada de la sesión evaluada")
    personalized_eval.set_defaults(func=cmd_personalized_evaluate)


    quick_check = sub.add_parser("quick-check", help="prueba rápida diagnóstica; no entrena ni promueve modelos")
    quick_check.add_argument("--profile", default="owner")
    quick_check.add_argument("--yes", action="store_true", help="confirma iniciar la prueba rápida real")
    _add_tag_args(quick_check)
    quick_check.set_defaults(func=cmd_quick_check)

    voice_status = sub.add_parser("voice-status", help="muestra estado de perfil, sesiones, modelos y experimentos")
    voice_status.add_argument("--profile", default="owner")
    voice_status.set_defaults(func=cmd_voice_status)

    model_history = sub.add_parser("model-history", help="muestra trazabilidad de sesiones, modelos y experimentos")
    model_history.add_argument("--profile", default="owner")
    model_history.set_defaults(func=cmd_model_history)

    threshold_analysis = sub.add_parser("threshold-analysis", help="sweep offline del clasificador personalizado congelado")
    threshold_analysis.add_argument("--profile", default="owner")
    threshold_analysis.add_argument("--model", required=True)
    threshold_analysis.add_argument("--session", required=True)
    threshold_analysis.add_argument("--threshold", type=float, default=0.5)
    threshold_analysis.add_argument("--threshold-start", type=float, default=0.10)
    threshold_analysis.add_argument("--threshold-stop", type=float, default=0.95)
    threshold_analysis.add_argument("--threshold-step", type=float, default=0.05)
    threshold_analysis.add_argument("--no-persist-quality", action="store_true")
    threshold_analysis.set_defaults(func=cmd_threshold_analysis)

    recommend = sub.add_parser("recommend-calibration", help="recomienda qué capturar después según métricas disponibles")
    recommend.add_argument("--profile", default="owner")
    recommend.add_argument("--model", default=None)
    recommend.add_argument("--session", default=None)
    recommend.add_argument("--threshold", type=float, default=0.5)
    recommend.add_argument("--threshold-start", type=float, default=0.10)
    recommend.add_argument("--threshold-stop", type=float, default=0.95)
    recommend.add_argument("--threshold-step", type=float, default=0.05)
    recommend.add_argument("--no-persist-quality", action="store_true")
    recommend.set_defaults(func=cmd_recommend_calibration)

    confirm = sub.add_parser("confirm-threshold", help="instala explícitamente un threshold candidato")
    confirm.add_argument("candidate")
    confirm.add_argument("--yes", action="store_true", help="confirma la instalación del threshold candidato")
    confirm.set_defaults(func=cmd_confirm)
    return parser


def main(argv=None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
