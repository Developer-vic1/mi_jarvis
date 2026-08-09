#!/usr/bin/env python3
"""Diagnóstico runtime del Wake Word Engine de JARVIS.

No abre micrófono propio. Para escuchar audio real usa AudioEngine -> RingBuffer.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from nucleo.audio.processing.vad import VADProcessor
from nucleo.audio.processing.vad_state import VADState
from nucleo.audio.wake_word import (
    DEFAULT_WAKE_THRESHOLD,
    ModelRegistry,
    WakeWordDetector,
    WakeWordEvaluator,
    discover_openwakeword_base_model,
)
from nucleo.audio.wake_word.runtime import WakeWordRuntime



def build_detector(profile: str, threshold: float | None = None, use_active: bool = False) -> WakeWordDetector:
    registry = ModelRegistry()
    base = registry.ensure_base_model(profile)
    active = registry.get_active_model(profile) if use_active else None
    model = active or base
    return WakeWordDetector(registry=registry, model=model, threshold=threshold)


def cmd_listen(args) -> int:
    from nucleo.audio.engine import audio_engine

    detector = build_detector(args.profile, args.threshold, args.use_active)
    runtime = WakeWordRuntime(audio_engine=audio_engine, detector=detector)
    if not getattr(audio_engine, "is_running", False):
        if not args.start_engine:
            print("AudioEngine no está corriendo. Use --start-engine para iniciarlo explícitamente.", file=sys.stderr)
            return 2
        if not audio_engine.start():
            print(f"No se pudo iniciar AudioEngine. Negociación: {getattr(audio_engine, 'sample_rate_negotiation', {})}", file=sys.stderr)
            return 3

    rb = audio_engine.ring_buffer
    consumer = "wake_word_cli_diag"
    rb.register_consumer(consumer)
    vad = VADProcessor(emit_events=False)
    start = time.monotonic()
    last_print = 0.0
    last_score = 0.0
    last_latency = 0.0
    last_detected = False
    last_phrase = detector.model_record.phrase
    print(json.dumps({
        "event": "wake.runtime.ready",
        "backend": detector.backend_name,
        "available": detector.is_available,
        "model_id": detector.model_id,
        "model_name": detector.model_record.name,
        "threshold": detector.threshold,
        "discovered_base_model": discover_openwakeword_base_model(),
        "ring_buffer_only": True,
        "active_sample_rate": getattr(audio_engine, "active_sample_rate", None),
        "native_sample_rate": getattr(audio_engine, "native_sample_rate", None),
        "sample_rate_negotiation": getattr(audio_engine, "sample_rate_negotiation", {}),
    }, ensure_ascii=False))
    try:
        while True:
            if args.duration and time.monotonic() - start >= args.duration:
                break
            frame = rb.get(consumer, timeout=0.05)
            if frame is None:
                continue
            metrics = vad.process_pcm(frame.data)
            latest = metrics[-1] if metrics else vad.get_latest_metrics()
            vad_probability = latest.probability
            vad_state = latest.state.value if hasattr(latest.state, "value") else str(latest.state)
            should_score = args.no_vad_gate or latest.state == VADState.SPEECH or vad_probability >= args.vad_threshold
            if should_score:
                detection = detector.process_pcm(frame.data, sample_rate=frame.sample_rate, profile_id=args.profile)
                last_score = detection.score
                last_latency = detection.latency_ms
                last_detected = detection.detected
                last_phrase = detection.phrase
            now = time.monotonic()
            if now - last_print >= args.interval:
                last_print = now
                print(json.dumps({
                    "event": "wake.runtime.tick",
                    "vad_probability": vad_probability,
                    "vad_state": vad_state,
                    "wake_score": last_score,
                    "threshold": detector.threshold,
                    "detected": last_detected,
                    "phrase": last_phrase,
                    "latency_ms": last_latency,
                    "backend": detector.backend_name,
                    "model_id": detector.model_id,
                }, ensure_ascii=False), flush=True)
    except KeyboardInterrupt:
        print(json.dumps({"event": "wake.runtime.interrupted"}))
    finally:
        rb.unregister_consumer(consumer)
        runtime.stop()
    return 0


def cmd_evaluate(args) -> int:
    detector = build_detector(args.profile, args.threshold, args.use_active)
    evaluator = WakeWordEvaluator(detector=detector, registry=ModelRegistry())
    result = evaluator.evaluate(profile_id=args.profile, update_registry=args.update_registry)
    payload = {
        "metric_type": "real_dataset_metrics",
        "note": "No declarar precisión real si sample_count es 0 o el dataset no representa audio real del propietario.",
        **result.as_metrics(),
        "model_id": result.model_id,
        "profile_id": result.profile_id,
        "sample_count": result.sample_count,
        "by_category": result.by_category,
    }
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0


def cmd_sweep(args) -> int:
    detector = build_detector(args.profile, None, args.use_active)
    evaluator = WakeWordEvaluator(detector=detector, registry=ModelRegistry())
    results = evaluator.sweep_thresholds(
        profile_id=args.profile,
        start=args.start,
        stop=args.stop,
        step=args.step,
    )
    rows = []
    best = None
    best_f1 = -1.0
    for result in results:
        metrics = result.as_metrics()
        precision = metrics["precision"]
        recall = metrics["recall"]
        f1 = (2 * precision * recall / (precision + recall)) if (precision + recall) else 0.0
        row = {
            "threshold": result.threshold,
            **metrics,
            "sample_count": result.sample_count,
            "f1": round(f1, 5),
        }
        rows.append(row)
        if f1 > best_f1:
            best_f1 = f1
            best = row
    print(json.dumps({
        "metric_type": "real_dataset_threshold_sweep",
        "note": "Unit test metrics y real dataset metrics son conceptos separados; esto sólo refleja muestras existentes en DatasetManager.",
        "backend": detector.backend_name,
        "model_id": detector.model_id,
        "profile_id": args.profile,
        "best_by_f1": best,
        "thresholds": rows,
    }, ensure_ascii=False, indent=2))
    return 0


def cmd_owner_protocol(args) -> int:
    from nucleo.audio.training import default_voice_training_protocol

    steps = []
    for step in default_voice_training_protocol():
        steps.append({
            "step_id": step.step_id,
            "title": step.title,
            "instruction": step.instruction,
            "target": step.capture.target if step.capture else step.target,
            "category": step.capture.category if step.capture else None,
            "uses_vad": step.capture.use_vad if step.capture else None,
        })
    print(json.dumps({
        "profile": args.profile,
        "automatic_recording_started": False,
        "protocol": steps,
        "next_explicit_code_call": "VoiceTrainingManager().start_training(profile='owner')",
    }, ensure_ascii=False, indent=2))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Diagnóstico Wake Word local de JARVIS")
    sub = parser.add_subparsers(dest="command", required=True)

    listen = sub.add_parser("listen", help="muestra VAD y wake score en tiempo real")
    listen.add_argument("--profile", default="owner")
    listen.add_argument("--threshold", type=float, default=DEFAULT_WAKE_THRESHOLD)
    listen.add_argument("--vad-threshold", type=float, default=0.5)
    listen.add_argument("--interval", type=float, default=0.25)
    listen.add_argument("--duration", type=float, default=0.0, help="segundos; 0 = hasta Ctrl+C")
    listen.add_argument("--start-engine", action="store_true", help="inicia AudioEngine explícitamente si no está corriendo")
    listen.add_argument("--no-vad-gate", action="store_true", help="calcula wake score incluso sin voz")
    listen.add_argument("--use-active", action="store_true", help="usa el modelo activo del registry si existe")
    listen.set_defaults(func=cmd_listen)

    evaluate = sub.add_parser("evaluate", help="evalúa contra DatasetManager")
    evaluate.add_argument("--profile", default="owner")
    evaluate.add_argument("--threshold", type=float, default=DEFAULT_WAKE_THRESHOLD)
    evaluate.add_argument("--use-active", action="store_true")
    evaluate.add_argument("--update-registry", action="store_true")
    evaluate.set_defaults(func=cmd_evaluate)

    sweep = sub.add_parser("sweep-thresholds", help="busca thresholds contra DatasetManager")
    sweep.add_argument("--profile", default="owner")
    sweep.add_argument("--start", type=float, default=0.3)
    sweep.add_argument("--stop", type=float, default=0.9)
    sweep.add_argument("--step", type=float, default=0.05)
    sweep.add_argument("--use-active", action="store_true")
    sweep.set_defaults(func=cmd_sweep)

    protocol = sub.add_parser("owner-protocol", help="muestra protocolo de primera sesión real")
    protocol.add_argument("--profile", default="owner")
    protocol.set_defaults(func=cmd_owner_protocol)
    return parser


def main(argv=None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
