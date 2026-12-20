#!/usr/bin/env python3
"""Measure the visible Neural Core in isolated demo mode."""

import argparse
import json
import os
import shutil
import statistics
import subprocess
import tempfile
import time
from pathlib import Path

import psutil


ROOT = Path(__file__).resolve().parents[1]
MIB = 1024 * 1024
MARKER = "JARVIS_GODOT_METRICS="


def _trial(godot: str, profile: str, state: str, seconds: int, folder: Path) -> dict:
    target = folder / f"{profile}-{state}.log"
    command = [
        godot, "--rendering-method", "gl_compatibility", "--path", str(ROOT / "interface/godot"),
        "--", "--demo", "--demo-state", state, "--profile", profile, "--diagnostic-metrics",
    ]
    env = dict(os.environ, APPDATA=str(folder), XDG_DATA_HOME=str(folder))
    with target.open("w", encoding="utf-8") as output:
        process = subprocess.Popen(command, stdout=output, stderr=subprocess.STDOUT, env=env)
        root = psutil.Process(process.pid)
        children = []
        cpu = []
        rss = []
        previous = {}
        try:
            time.sleep(3)
            start = time.monotonic()
            while time.monotonic() - start < seconds and process.poll() is None:
                children = root.children(recursive=True)
                active = [root, *children]
                totals = {}
                memory = 0
                for item in active:
                    try:
                        work = item.cpu_times()
                        memory += item.memory_info().rss
                        totals[item.pid] = work.user + work.system
                    except psutil.NoSuchProcess:
                        continue
                rss.append(memory / MIB)
                now = time.monotonic()
                if previous:
                    amount = sum(total - previous.get(pid, total) for pid, total in totals.items())
                    cpu.append(100 * amount / (now - previous_time))
                previous, previous_time = totals, now
                time.sleep(min(1.0, max(0.0, seconds - (now - start))))
        finally:
            for child in reversed(children):
                if child.is_running():
                    child.terminate()
            if process.poll() is None:
                process.terminate()
            process.wait(timeout=5)
            _, remaining = psutil.wait_procs(children, timeout=3)
            for child in remaining:
                child.kill()
    lines = target.read_text(encoding="utf-8", errors="replace").splitlines()
    metrics = [json.loads(line.split("=", 1)[1]) for line in lines if line.startswith(MARKER)][3:]
    if not metrics or not cpu:
        raise RuntimeError(f"Godot did not return samples for {profile}/{state}: {lines[-10:]}")
    frame_times = sorted(entry["frame_ms"] for entry in metrics)
    video = max(entry["video_bytes"] for entry in metrics) / MIB
    return {
        "profile": profile, "state": state, "seconds": seconds, "samples": len(metrics),
        "fps_median": round(statistics.median(entry["fps"] for entry in metrics), 2),
        "frame_ms_p95_sampled": round(frame_times[int(0.95 * (len(frame_times) - 1))], 2),
        "cpu_percent_one_logical_core": round(statistics.mean(cpu), 2),
        "peak_process_tree_rss_mib": round(max(rss), 1),
        "godot_video_mib_reported": round(video, 1) if video else None,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--godot", default=shutil.which("godot") or "godot")
    parser.add_argument("--seconds", default=60, type=int)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    if args.seconds < 10:
        parser.error("--seconds debe ser al menos 10")
    args.out.parent.mkdir(parents=True, exist_ok=True)
    results = []
    with tempfile.TemporaryDirectory(prefix="jarvis-neural-perf-") as work:
        for profile in ("LOW", "MEDIUM", "HIGH"):
            for state in ("IDLE", "LISTENING"):
                result = _trial(args.godot, profile, state, args.seconds, Path(work))
                results.append(result)
                print(json.dumps(result), flush=True)
                args.out.write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
