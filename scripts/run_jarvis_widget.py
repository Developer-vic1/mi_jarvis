#!/usr/bin/env python3
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from nucleo.ui.qt_app import run_widget

parser = argparse.ArgumentParser(description="Run JARVIS desktop widget (PySide6/QML)")
parser.add_argument("--demo", action="store_true")
parser.add_argument("--screenshot", type=Path)
parser.add_argument("--duration-ms", type=int)
args = parser.parse_args()
raise SystemExit(run_widget(demo=args.demo, screenshot=args.screenshot, duration_ms=args.duration_ms))
