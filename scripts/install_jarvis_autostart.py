#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from nucleo.ui.autostart import AutostartManager

parser = argparse.ArgumentParser(description="Install/remove/status user autostart for JARVIS widget")
parser.add_argument("action", choices=["install", "remove", "status"])
args = parser.parse_args()
manager = AutostartManager(project_root=ROOT)
if args.action == "install":
    status = manager.install()
elif args.action == "remove":
    status = manager.remove()
else:
    status = manager.status()
print(json.dumps(status.as_dict(), ensure_ascii=False, indent=2))
raise SystemExit(0 if status.supported or args.action == "status" else 1)
