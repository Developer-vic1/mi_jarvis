#!/usr/bin/env python3
"""
scripts/test_personalized_wake_live.py — Test live del runtime experimental personalizado.

BLOQUE 5.10 — Personalized Wake Runtime.

Uso:
    ./venv/bin/python scripts/test_personalized_wake_live.py --profile owner
    ./venv/bin/python scripts/test_personalized_wake_live.py --profile owner --threshold 0.5 --duration 60 --verbose
    ./venv/bin/python scripts/test_personalized_wake_live.py --profile owner --cpu --duration 15
    ./venv/bin/python scripts/test_personalized_wake_live.py --profile owner --no-vad --verbose

RESTRICCIONES:
- NO inicia sesión de calibración.
- NO graba nuevas muestras.
- NO promueve modelos.
- NO modifica la base de datos productiva.
- NO abre un segundo stream de micrófono.
"""

from __future__ import annotations

import argparse
import os
import signal
import sys
import time
from pathlib import Path

# ─── Ajustar PYTHONPATH para poder importar desde la raíz del proyecto ────────
_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))


def _find_latest_artifact(profile_id: str) -> Path:
    """Busca el artefacto más reciente en experiments/ para el profile dado."""
    try:
        from nucleo.paths import paths as _paths
        experiments_dir = _paths.data_dir / "voice" / "profiles" / profile_id / "models" / "experiments"
    except Exception:
        experiments_dir = (
            Path.home() / ".local" / "share" / "jarvis" / "voice"
            / "profiles" / profile_id / "models" / "experiments"
        )

    if not experiments_dir.exists():
        raise FileNotFoundError(f"Directorio de experimentos no encontrado: {experiments_dir}")

    candidates = sorted(
        [d for d in experiments_dir.iterdir() if d.is_dir() and (d / "classifier.joblib").exists()],
        key=lambda d: d.stat().st_mtime,
        reverse=True,
    )
    if not candidates:
        raise FileNotFoundError(f"No hay artefactos en: {experiments_dir}")

    return candidates[0]


def _print_banner(args, artifact_path: Path, provider: str, active_rate: int, native_rate) -> None:
    """Imprime el banner de inicio."""
    sep = "═" * 60
    print(f"\n{sep}")
    print("  JARVIS Personalized Wake Runtime  [EXPERIMENTAL]")
    print(sep)
    print(f"  Profile:     {args.profile}")
    print(f"  Threshold:   {args.threshold:.2f}")
    print(f"  Artifact:    {artifact_path.name}")
    print(f"  ONNX:        {provider}")
    print(f"  VAD:         {'enabled' if not args.no_vad else 'DISABLED (--no-vad)'}")
    print(f"  Pre-roll:    {args.pre_roll_ms} ms")
    print(f"  Cooldown:    {args.cooldown_s} s")
    if args.duration:
        print(f"  Duration:    {args.duration} s")
    else:
        print("  Duration:    unlimited (CTRL+C para detener)")
    if native_rate:
        print(f"  Native rate: {native_rate} Hz")
    print(f"  Model rate:  16000 Hz (interno OWW)")
    if active_rate:
        print(f"  Active rate: {active_rate} Hz")
    print(sep)
    print()


def _setup_event_listeners(verbose: bool, threshold: float, vad_debug: bool = False) -> list:
    """Registra listeners para mostrar eventos en consola."""
    from eventos.bus import bus

    events_log = []

    def on_wake_detected(event, data):
        prob = data.get("probability", 0)
        lat = data.get("latency_ms", 0)
        provider = data.get("provider", "?")
        if data.get("source") == "personalized":
            print(f"\n{'─'*50}")
            print(f"  [WAKE] ✓ Jarvis detectado")
            print(f"  probability = {prob:.4f}")
            print(f"  threshold   = {threshold:.2f}")
            print(f"  latency     = {lat:.1f} ms")
            print(f"  provider    = {provider}")
            print(f"{'─'*50}\n")
        events_log.append(("detected", data))

    def on_vad_started(event, data):
        print("  [VAD] speech started")

    def on_score(event, data):
        if verbose:
            prob = data.get("probability", 0)
            vad = "VAD:on" if data.get("vad_active") else "VAD:off"
            bar = "█" * int(prob * 20)
            print(f"  [PERS] score={prob:.3f} {bar:<20} {vad}")

    def on_vad_transition(event, data):
        if not vad_debug:
            return
        transition = data.get("transition")
        duration = data.get("duration_ms")
        reason = data.get("reason")
        if transition == "speech_start":
            print("  [VAD] speech start")
        elif transition == "speech_end":
            print(f"  [VAD] speech end duration={float(duration or 0):.0f}ms reason={reason}")
        elif transition == "classified":
            print(f"  [PERS] classified probability={float(data.get('probability', 0)):.4f}")
        elif transition == "discarded":
            print(
                f"  [VAD] discarded: {reason} "
                f"duration={float(duration or 0):.0f}ms "
                f"features={data.get('feature_frames')}"
            )

    bus.suscribir("wake.detected", on_wake_detected)
    bus.suscribir("voice.started", on_vad_started)
    if verbose:
        bus.suscribir("wake.personalized.score", on_score)
    if vad_debug:
        bus.suscribir("wake.personalized.vad_transition", on_vad_transition)

    return events_log


def _print_session_metrics(metrics) -> None:
    """Imprime el resumen de métricas al finalizar."""
    m = metrics.as_dict()
    sep = "═" * 60
    print(f"\n{sep}")
    print("  Métricas de sesión")
    print(sep)
    print(f"  Runtime duration:  {m['runtime_duration_s']:.1f} s")
    speech_segments = m.get("speech_segments")
    speech_text = "N/A (--no-vad)" if speech_segments is None else str(speech_segments)
    print(f"  Speech segments:   {speech_text}")
    print(f"  Wake detections:   {m['wake_detections']}")
    print(f"  Audio frames:      {m.get('audio_frames_processed', 0)}")
    print(f"  Utterances start:  {m.get('utterances_started', 0)}")
    print(f"  Utterances done:   {m.get('utterances_completed', 0)}")
    print(f"  Utterances class.: {m.get('utterances_classified', 0)}")
    print(f"  Discard too short: {m.get('utterances_discarded_too_short', 0)}")
    print(f"  Discard too long:  {m.get('utterances_discarded_too_long', 0)}")
    print(f"  Discard no feats:  {m.get('utterances_discarded_insufficient_features', 0)}")
    print(f"  VAD frames:        speech={m.get('vad_speech_frames', 0)} silence={m.get('vad_silence_frames', 0)}")
    print(f"  Inference count:   {m['inference_count']}")
    print(f"  Max probability:   {m['max_probability']:.4f}")
    print(f"  Max prob (no det): {m['max_probability_no_detection']:.4f}")
    top = m.get('top_scores', [])
    if top:
        print(f"  Top scores:        {[f'{s:.3f}' for s in sorted(top, reverse=True)]}")
    print(f"  Latency mean:      {m['mean_inference_latency_ms']:.2f} ms")
    print(f"  Latency p50:       {m['p50_inference_latency_ms']:.2f} ms")
    print(f"  Latency p95:       {m['p95_inference_latency_ms']:.2f} ms")
    print(f"  Provider:          {m['provider']}")
    print(f"  VAD enabled:       {m['vad_enabled']}")
    print(sep)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="JARVIS Personalized Wake Runtime — test live [EXPERIMENTAL]",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--profile", default="owner", help="Profile ID (default: owner)")
    parser.add_argument(
        "--model", default=None,
        help="Ruta al artefacto (directorio con manifest.json + classifier.joblib). "
             "Si se omite, usa el más reciente de experiments/.",
    )
    parser.add_argument(
        "--threshold", type=float, default=0.5,
        help="Threshold de detección (default: 0.5)",
    )
    parser.add_argument(
        "--duration", type=float, default=None,
        help="Duración máxima en segundos (default: sin límite)",
    )
    parser.add_argument(
        "--no-vad", action="store_true", dest="no_vad",
        help="Deshabilitar VAD gate (modo diagnóstico)",
    )
    parser.add_argument(
        "--cpu", action="store_true",
        help="Forzar CPUExecutionProvider (benchmark/diagnóstico)",
    )
    parser.add_argument(
        "--verbose", action="store_true",
        help="Mostrar scores y transiciones relevantes",
    )
    parser.add_argument(
        "--vad-debug", action="store_true", dest="vad_debug",
        help="Mostrar transiciones VAD/utterance y razones de descarte",
    )
    parser.add_argument(
        "--pre-roll-ms", type=int, default=300, dest="pre_roll_ms",
        help="Pre-roll VAD en ms (default: 300)",
    )
    parser.add_argument(
        "--cooldown", type=float, default=1.5, dest="cooldown_s",
        help="Cooldown entre detecciones en segundos (default: 1.5)",
    )
    args = parser.parse_args()

    # ─── Resolver artefacto ───────────────────────────────────────────────────
    if args.model:
        artifact_path = Path(args.model).expanduser().resolve()
    else:
        try:
            artifact_path = _find_latest_artifact(args.profile)
            print(f"Artefacto más reciente: {artifact_path}")
        except FileNotFoundError as exc:
            print(f"ERROR: {exc}")
            print(f"Usa --model /ruta/al/artefacto para especificar uno manualmente.")
            return 1

    # ─── Importaciones ────────────────────────────────────────────────────────
    from eventos.bus import bus
    from nucleo.audio.engine import audio_engine
    from nucleo.audio.preflight import run_audio_capture_preflight
    from nucleo.audio.wake_word.personalized_runtime import PersonalizedWakeRuntime

    # ─── Cargar runtime (validación rápida del artefacto) ─────────────────────
    try:
        runtime = PersonalizedWakeRuntime(
            artifact_path=artifact_path,
            profile_id=args.profile,
            threshold=args.threshold,
            cooldown_s=args.cooldown_s,
            vad_enabled=not args.no_vad,
            force_cpu=args.cpu,
            pre_roll_ms=args.pre_roll_ms,
            vad_debug=args.vad_debug or args.verbose,
        )
    except Exception as exc:
        print(f"\nERROR cargando artefacto: {exc}")
        return 1

    # ─── Preflight de audio ───────────────────────────────────────────────────
    print("\nVerificando captura de audio...")
    try:
        preflight = run_audio_capture_preflight(
            audio_engine=audio_engine,
            timeout_s=4.0,
            start_engine=True,
            require_frames=True,
        )
    except Exception as exc:
        print(f"ERROR en preflight de audio: {exc}")
        return 1

    if not preflight.ok:
        print(f"ERROR de audio: {preflight.error}")
        return 1

    # ─── Banner ───────────────────────────────────────────────────────────────
    _print_banner(
        args=args,
        artifact_path=artifact_path,
        provider=runtime.onnx_provider,
        active_rate=preflight.active_sample_rate or 0,
        native_rate=preflight.native_sample_rate,
    )

    # ─── Listeners de consola ─────────────────────────────────────────────────
    events_log = _setup_event_listeners(verbose=args.verbose, threshold=args.threshold, vad_debug=args.vad_debug or args.verbose)

    # ─── Manejo de CTRL+C ─────────────────────────────────────────────────────
    _shutdown_requested = [False]

    def _signal_handler(sig, frame):
        if not _shutdown_requested[0]:
            _shutdown_requested[0] = True
            print("\n\n  Deteniendo... (CTRL+C)")

    signal.signal(signal.SIGINT, _signal_handler)
    signal.signal(signal.SIGTERM, _signal_handler)

    # ─── Arrancar runtime ─────────────────────────────────────────────────────
    ok = runtime.start(ring_buffer=audio_engine.ring_buffer)
    if not ok:
        print("ERROR: No se pudo iniciar el runtime personalizado.")
        audio_engine.stop()
        return 1

    print("Listening... (di 'Jarvis')\n")

    # ─── Bucle principal ─────────────────────────────────────────────────────
    deadline = (time.monotonic() + args.duration) if args.duration else None
    try:
        while not _shutdown_requested[0]:
            if deadline and time.monotonic() >= deadline:
                print(f"\n  Tiempo completado ({args.duration:.0f}s).")
                break
            time.sleep(0.1)
    finally:
        # ─── Shutdown limpio ──────────────────────────────────────────────────
        runtime.stop()
        audio_engine.stop()
        bus.limpiar()

    # ─── Métricas finales ─────────────────────────────────────────────────────
    _print_session_metrics(runtime.metrics)
    return 0


if __name__ == "__main__":
    sys.exit(main())
