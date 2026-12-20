#!/usr/bin/env python3
"""Check or remove autostart entries from a legacy JARVIS installation."""

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from nucleo.ui.autostart import AutostartManager


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["remove", "status"])
    args = parser.parse_args()
    result = AutostartManager(ROOT).status(remove=args.action == "remove")
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return int(any(entry["status"] == "unverified" for entry in result["entries"]))


if __name__ == "__main__":
    raise SystemExit(main())
