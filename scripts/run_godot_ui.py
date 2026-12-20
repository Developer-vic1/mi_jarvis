#!/usr/bin/env python3
"""Start JARVIS with the Godot primary renderer and local IPC."""

from __future__ import annotations

import argparse
import os
import csv
import json
import math
import shutil
import secrets
import socket
import subprocess
import sys
import time
from datetime import datetime, timezone
from contextlib import ExitStack
from dataclasses import dataclass
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from eventos.bus import Eventos
from nucleo.ui.godot_ipc import DEFAULT_HOST, DEFAULT_PORT, GodotIpcServer, GodotRendererLauncher


@dataclass
class RuntimeHandle:
    started: bool = False
    listener: Any = None
    monitor: Any = None
    detener_tts: Any = None
    audio_engine: Any = None
    audio_engine_started_here: bool = False
    wake_runtime: Any = None
    wake_callback: Any = None


    def stop(self) -> None:
        from eventos.bus import bus

        with ExitStack() as cleanup:
            if self.detener_tts:
                cleanup.callback(self.detener_tts)
            if self.audio_engine and self.audio_engine_started_here:
                cleanup.callback(self.audio_engine.stop)
            if self.monitor:
                cleanup.callback(self.monitor.detener)
            if self.listener:
                cleanup.callback(self.listener.detener)
            if self.wake_runtime:
                cleanup.callback(self.wake_runtime.stop)
            if self.wake_callback:
                cleanup.callback(bus.desuscribir, "wake.detected", self.wake_callback)


def start_python_runtime() -> RuntimeHandle:
    from main import configurar_logging

    configurar_logging()
    from nucleo.cerebro import inicializar, procesar_comando, sesion_activa
    from nucleo.listener_voz import listener_voz
    from nucleo.monitor_audio import monitor_audio
    from nucleo.voz import detener_tts
    from nucleo.audio.engine import audio_engine

    inicializar()

    runtime = RuntimeHandle(
        listener=listener_voz, monitor=monitor_audio,
        detener_tts=detener_tts, audio_engine=audio_engine,
    )
    try:
        _start_audio_runtime(runtime, procesar_comando, sesion_activa)
    except BaseException:
        runtime.stop()
        raise
    runtime.started = True
    return runtime


def _start_audio_runtime(runtime: RuntimeHandle, procesar_comando, sesion_activa) -> None:
    audio_engine = runtime.audio_engine
    if not audio_engine.is_running:
        if not audio_engine.start():
            raise RuntimeError(f"AudioEngine no pudo iniciar: {audio_engine.last_capture_error or audio_engine.sample_rate_negotiation}")
        runtime.audio_engine_started_here = True
    runtime.monitor.iniciar()

    try:
        from nucleo.audio.wake_word.runtime import WakeWordRuntime
        wake_runtime = WakeWordRuntime(audio_engine=audio_engine)
        runtime.wake_runtime = wake_runtime
        wake_runtime.start(start_engine=False, require_vad_speech=True)
    except Exception as exc:
        print(f"Wake word runtime no disponible: {exc}")
        if runtime.wake_runtime:
            runtime.wake_runtime.stop()
            runtime.wake_runtime = None

    from eventos.bus import bus
    last_wake = {"t": 0.0}
    def _on_wake_detected(_event, _data):
        now = time.monotonic()
        if now - last_wake["t"] < 2.0 or sesion_activa():
            return
        last_wake["t"] = now
        procesar_comando("jarvis")

    bus.suscribir("wake.detected", _on_wake_detected)
    runtime.wake_callback = _on_wake_detected
    runtime.listener.iniciar(procesar_comando)


def _stop_renderer(proc: subprocess.Popen) -> None:
    if proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()


def send_control_command(command: str, payload: dict[str, Any] | None = None, *, host: str = DEFAULT_HOST, port: int = DEFAULT_PORT) -> dict[str, Any] | None:
    payload = payload or {}
    message = {"version": 1, "type": command, "timestamp": time.time(), "payload": payload}
    with socket.create_connection((host, port), timeout=1.5) as sock:
        sock.settimeout(1.5)
        reader = sock.makefile("r", encoding="utf-8")
        try:
            hello = reader.readline()
        except OSError:
            hello = ""
        sock.sendall((json.dumps(message, ensure_ascii=False) + "\n").encode("utf-8"))
        if command == "request_status":
            deadline = time.monotonic() + 1.5
            while time.monotonic() < deadline:
                line = reader.readline()
                if not line:
                    break
                data = json.loads(line)
                if data.get("type") == "status_snapshot":
                    return data.get("payload", {})
            if hello:
                return json.loads(hello).get("payload", {})
    return None



def _proc_stat(pid: int) -> dict[str, float]:
    proc = Path(f"/proc/{pid}")
    status = proc / "status"
    stat = proc / "stat"
    rss_kib = 0.0
    if status.exists():
        for line in status.read_text(encoding="utf-8", errors="ignore").splitlines():
            if line.startswith("VmRSS:"):
                rss_kib = float(line.split()[1])
                break
    cpu_ticks = 0.0
    if stat.exists():
        parts = stat.read_text(encoding="utf-8", errors="ignore").split()
        if len(parts) > 15:
            cpu_ticks = float(parts[13]) + float(parts[14])
    return {"rss_kib": rss_kib, "cpu_ticks": cpu_ticks}



def _write_watchdog_dump(proc: subprocess.Popen, stat: dict[str, float], server: GodotIpcServer, runtime: RuntimeHandle, reason: str) -> Path:
    out_dir = ROOT / "artifacts" / "diagnostics"
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    path = out_dir / f"godot_watchdog_{stamp}.json"
    audio = {}
    if runtime.audio_engine:
        audio = {
            "is_running": bool(getattr(runtime.audio_engine, "is_running", False)),
            "stream_open": bool(getattr(runtime.audio_engine, "stream_open", False)),
            "physical_input_stream_count": int(getattr(runtime.audio_engine, "physical_input_stream_count", 0)),
            "active_sample_rate": getattr(runtime.audio_engine, "active_sample_rate", None),
            "last_capture_error": getattr(runtime.audio_engine, "last_capture_error", ""),
        }
    payload = {
        "timestamp": stamp,
        "reason": reason,
        "renderer_pid": proc.pid,
        "renderer_stat": stat,
        "ipc": server.diagnostics_snapshot(),
        "audio_engine": audio,
    }
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def _write_runtime_diag_row(path: Path, proc: subprocess.Popen | None, server: GodotIpcServer, runtime: RuntimeHandle) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    exists = path.exists()
    stat = _proc_stat(proc.pid) if proc is not None else {"rss_kib": 0, "cpu_ticks": 0}
    diag = server.diagnostics_snapshot()
    with path.open("a", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=["timestamp", "renderer_rss_kib", "state_changed", "activity_event", "status_snapshot", "audio_level", "tts_level", "wake_score", "event_total", "outbound_total", "clients", "audio_streams"])
        if not exists:
            writer.writeheader()
        outbound = diag.get("outbound_counts", {})
        events = diag.get("event_counts", {})
        writer.writerow({
            "timestamp": round(time.time(), 3),
            "renderer_rss_kib": int(stat.get("rss_kib", 0)),
            "state_changed": outbound.get("state_changed", 0),
            "activity_event": outbound.get("activity_event", 0),
            "status_snapshot": outbound.get("status_snapshot", 0),
            "audio_level": outbound.get("audio_level", 0),
            "tts_level": outbound.get("tts_level", 0),
            "wake_score": events.get("wake.score", 0),
            "event_total": sum(events.values()),
            "outbound_total": sum(outbound.values()),
            "clients": diag.get("clients", 0),
            "audio_streams": int(getattr(runtime.audio_engine, "physical_input_stream_count", 0)) if runtime.audio_engine else 0,
        })

def run_diagnostic_tts_visual(args: argparse.Namespace) -> int:
    artifacts = ROOT / "artifacts" / "diagnostics"
    artifacts.mkdir(parents=True, exist_ok=True)
    output = artifacts / "godot_memory_tts.csv"
    godot_log = artifacts / "godot_memory_tts_godot.log"
    server = GodotIpcServer(host=args.host, port=args.port)
    host, port = server.start()
    launcher = GodotRendererLauncher(godot_binary=args.godot, rendering_method=args.godot_rendering_method)
    cmd = launcher.command(port=port, demo=False, mode="COMPACT") + ["--diagnostic-metrics"]
    if args.diagnostic_disable_neural_render:
        cmd.append("--disable-neural-render")
    log_fh = godot_log.open("w", encoding="utf-8", buffering=1)
    proc = subprocess.Popen(cmd, stdout=log_fh, stderr=subprocess.STDOUT, text=True)
    memory_limit_kib = max(0, int(args.renderer_memory_limit_mb * 1024))
    renderer_killed_by_watchdog = False
    tts_started = 0
    tts_finished = 0
    tts_level = 0
    last = _proc_stat(proc.pid)
    last_time = time.monotonic()

    def sample(writer, fh, phase: str, cycle: int) -> None:
        nonlocal last, last_time
        now = time.monotonic()
        nonlocal renderer_killed_by_watchdog
        cur = _proc_stat(proc.pid)
        if memory_limit_kib and cur["rss_kib"] > memory_limit_kib and proc.poll() is None:
            renderer_killed_by_watchdog = True
            proc.terminate()
        dt = max(0.001, now - last_time)
        hz = os.sysconf(os.sysconf_names["SC_CLK_TCK"])
        cpu_percent = max(0.0, ((cur["cpu_ticks"] - last["cpu_ticks"]) / hz) / dt * 100.0)
        last = cur
        last_time = now
        writer.writerow({
            "timestamp": round(time.time(), 3),
            "phase": phase,
            "cycle": cycle,
            "rss_kib": int(cur["rss_kib"]),
            "cpu_percent": round(cpu_percent, 2),
            "tts_started_count": tts_started,
            "tts_finished_count": tts_finished,
            "tts_level_count": tts_level,
            "waveform_length": 96,
            "pulse_count": 0,
            "ipc_queue": 0,
            "fps": "",
            "object_count": "",
            "node_count": "",
            "resource_count": "",
            "orphan_node_count": "",
        })
        fh.flush()

    try:
        time.sleep(1.0)
        with output.open("w", encoding="utf-8", newline="") as fh:
            fieldnames = ["timestamp", "phase", "cycle", "rss_kib", "cpu_percent", "tts_started_count", "tts_finished_count", "tts_level_count", "waveform_length", "pulse_count", "ipc_queue", "fps", "object_count", "node_count", "resource_count", "orphan_node_count"]
            writer = csv.DictWriter(fh, fieldnames=fieldnames)
            writer.writeheader()
            for cycle in range(1, args.diagnostic_cycles + 1):
                idle_pre = args.diagnostic_idle_pre
                speaking = args.diagnostic_speaking
                idle_post = args.diagnostic_idle_post
                if renderer_killed_by_watchdog:
                    break
                deadline = time.monotonic() + idle_pre
                while time.monotonic() < deadline and not renderer_killed_by_watchdog:
                    if not args.diagnostic_no_events:
                        server.event_bus.emitir(Eventos.REPOSO, {})
                    sample(writer, fh, "idle_pre", cycle)
                    time.sleep(args.diagnostic_sample_interval)
                if args.diagnostic_no_events:
                    if speaking > 0:
                        deadline = time.monotonic() + speaking
                        while time.monotonic() < deadline and not renderer_killed_by_watchdog:
                            sample(writer, fh, "speaking", cycle)
                            time.sleep(args.diagnostic_sample_interval)
                    continue
                tts_started += 1
                server.event_bus.emitir(Eventos.HABLANDO, {"texto": "Diagnostico visual de voz"})
                server.event_bus.emitir(Eventos.VOICE_STARTED, {"texto": "Diagnostico visual de voz"})
                deadline = time.monotonic() + speaking
                while time.monotonic() < deadline and not renderer_killed_by_watchdog:
                    value = (math.sin(time.monotonic() * 8.0) + 1.0) * 0.5
                    tts_level += 1
                    server.event_bus.emitir("tts.level", {"level": value})
                    sample(writer, fh, "speaking", cycle)
                    time.sleep(args.diagnostic_sample_interval)
                tts_finished += 1
                server.event_bus.emitir(Eventos.FIN_HABLA, {"texto": "Diagnostico visual de voz"})
                server.event_bus.emitir(Eventos.VOICE_FINISHED, {"texto": "Diagnostico visual de voz"})
                deadline = time.monotonic() + idle_post
                while time.monotonic() < deadline and not renderer_killed_by_watchdog:
                    if not args.diagnostic_no_events:
                        server.event_bus.emitir(Eventos.REPOSO, {})
                    sample(writer, fh, "idle_post", cycle)
                    time.sleep(args.diagnostic_sample_interval)
        print(f"diagnostic_csv: {output}")
        print(f"tts_started_count: {tts_started}")
        print(f"tts_finished_count: {tts_finished}")
        print(f"tts_level_count: {tts_level}")
        if renderer_killed_by_watchdog:
            print(f"renderer_watchdog: RSS superó {args.renderer_memory_limit_mb} MB")
            return 137
        return 0 if tts_started == tts_finished else 2
    finally:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                proc.kill()
        server.stop()
        try:
            log_fh.close()
        except Exception:
            pass

def _control_command_from_args(args: argparse.Namespace) -> tuple[str, dict[str, Any]] | None:
    if args.status:
        return "request_status", {}
    if args.show:
        return "show_widget", {}
    if args.hide:
        return "hide_widget", {}
    if args.settings:
        return "open_settings", {}
    if args.restart_ui:
        return "restart_ui", {}
    return None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Start JARVIS with the Godot primary renderer")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--host", default=DEFAULT_HOST)
    parser.add_argument("--godot", default=shutil.which("godot") or "godot")
    parser.add_argument("--demo", action="store_true", help="Enable visual demo animation only for diagnostics")
    parser.add_argument("--godot-rendering-method", default="gl_compatibility", help="Godot renderer backend; default gl_compatibility for resident UI stability")
    parser.add_argument("--ui-only", action="store_true", help="Do not start the Python voice runtime")
    parser.add_argument("--legacy-stt", action="store_true", help="Use legacy sr.Microphone STT explicitly instead of AudioEngine/RingBuffer STT")
    parser.add_argument("--no-launch", action="store_true", help="Only start the IPC server")
    parser.add_argument("--screenshot", type=Path, help="Capture the renderer and close it after the first stable frames")
    parser.add_argument("--mode", choices=["AGENT", "COLLAPSED", "COMPACT", "EXPANDED"], default="AGENT")
    parser.add_argument("--show", action="store_true", help="Show an already running widget")
    parser.add_argument("--hide", action="store_true", help="Hide an already running widget")
    parser.add_argument("--settings", action="store_true", help="Open settings on an already running widget")
    parser.add_argument("--status", action="store_true", help="Print status from an already running JARVIS UI")
    parser.add_argument("--restart-ui", action="store_true", help="Ask the running renderer to restart")
    parser.add_argument("--diagnostic-tts-visual", action="store_true", help="Run synthetic TTS visual memory diagnostic without microphone, STT or Piper")
    parser.add_argument("--diagnostic-cycles", type=int, default=10)
    parser.add_argument("--diagnostic-idle-pre", type=float, default=30.0)
    parser.add_argument("--diagnostic-speaking", type=float, default=10.0)
    parser.add_argument("--diagnostic-idle-post", type=float, default=20.0)
    parser.add_argument("--diagnostic-sample-interval", type=float, default=1.0)
    parser.add_argument("--diagnostic-disable-neural-render", action="store_true", help="Disable neural field redraw during memory diagnostics")
    parser.add_argument("--diagnostic-no-events", action="store_true", help="Only launch Godot and sample RSS; do not emit synthetic bus events")
    parser.add_argument("--renderer-memory-limit-mb", type=int, default=1200, help="Kill Godot renderer if RSS exceeds this budget")
    parser.add_argument("--runtime-diagnostics", action="store_true", help="Record IPC/runtime memory counters while running")
    parser.add_argument("--runtime-diagnostic-interval", type=float, default=5.0)
    args = parser.parse_args(argv)

    if args.diagnostic_tts_visual:
        return run_diagnostic_tts_visual(args)

    control = _control_command_from_args(args)
    if control:
        command, payload = control
        try:
            result = send_control_command(command, payload, host=args.host, port=args.port)
            if args.status:
                print(json.dumps(result or {"running": True}, ensure_ascii=False, indent=2))
            return 0
        except OSError:
            if args.status:
                print(json.dumps({"running": False}, ensure_ascii=False, indent=2))
                return 1
            print("JARVIS no esta ejecutandose en el puerto IPC indicado.")
            return 1

    if args.demo:
        if args.no_launch:
            parser.error("--demo requiere el renderer")
        launcher = GodotRendererLauncher(godot_binary=args.godot, rendering_method=args.godot_rendering_method)
        try:
            command = launcher.command(demo=True, mode=args.mode)
            if args.screenshot:
                command.extend(["--screenshot", str(args.screenshot.resolve())])
            return subprocess.run(command).returncode
        except FileNotFoundError:
            print("No se encontró Godot.", file=sys.stderr)
            return 1

    runtime = RuntimeHandle()
    agent_token = secrets.token_hex(32) if args.mode == "AGENT" else None
    server = GodotIpcServer(
        host=args.host, port=args.port, agent_token=agent_token, agent_voice=not args.ui_only,
    )
    proc = None
    last_runtime_diag = 0.0
    runtime_diag_path = ROOT / "artifacts" / "diagnostics" / "godot_runtime_real.csv"
    try:
        host, port = server.start()
        if agent_token:
            from main import configurar_logging

            configurar_logging()
        print(f"JARVIS IPC escuchando en {host}:{port}")
        if not args.no_launch:
            launcher = GodotRendererLauncher(godot_binary=args.godot, rendering_method=args.godot_rendering_method)
            cmd = launcher.command(port=port, mode=args.mode)
            if args.screenshot:
                cmd.extend(["--screenshot", str(args.screenshot.resolve())])
            renderer_env = os.environ.copy()
            if agent_token and not args.demo:
                renderer_env["JARVIS_AGENT_TOKEN"] = agent_token
            proc = subprocess.Popen(cmd, env=renderer_env)
            print("JARVIS renderer iniciado:", " ".join(cmd))
        if not (agent_token or args.ui_only or args.demo):
            if args.legacy_stt:
                os.environ["JARVIS_LEGACY_STT"] = "1"
            else:
                os.environ.pop("JARVIS_LEGACY_STT", None)
            try:
                runtime = start_python_runtime()
            except (ImportError, RuntimeError) as exc:
                print(f"Audio no disponible: {exc}", file=sys.stderr)
        while proc is None or proc.poll() is None:
            server.tick_agent()
            if args.runtime_diagnostics and proc is not None and time.monotonic() - last_runtime_diag >= max(0.5, args.runtime_diagnostic_interval):
                last_runtime_diag = time.monotonic()
                _write_runtime_diag_row(runtime_diag_path, proc, server, runtime)
            if proc is not None and args.renderer_memory_limit_mb > 0:
                stat = _proc_stat(proc.pid)
                if stat["rss_kib"] > args.renderer_memory_limit_mb * 1024:
                    dump = _write_watchdog_dump(proc, stat, server, runtime, "renderer_memory_limit")
                    print(f"JARVIS renderer detenido por watchdog de memoria: {int(stat['rss_kib'] / 1024)} MB")
                    print(f"diagnostic_dump: {dump}")
                    return 137
            time.sleep(0.25)
        return int(proc.returncode or 0)
    except OSError as exc:
        if isinstance(exc, FileNotFoundError) and not args.no_launch and proc is None:
            print("No se encontró Godot. Prueba python main.py --text para la consola.", file=sys.stderr)
            return 1
        if exc.errno in {98, 10048} or getattr(exc, "winerror", None) == 10048:
            try:
                send_control_command("show_widget", {}, host=args.host, port=args.port)
                print("JARVIS ya estaba ejecutandose. Mostrando instancia existente.")
                return 0
            except OSError:
                raise
        raise
    except KeyboardInterrupt:
        print("Deteniendo JARVIS.")
        return 130
    finally:
        with ExitStack() as cleanup:
            cleanup.callback(runtime.stop)
            cleanup.callback(server.stop)
            if proc:
                cleanup.callback(_stop_renderer, proc)


if __name__ == "__main__":
    raise SystemExit(main())
