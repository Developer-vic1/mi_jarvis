#!/usr/bin/env python3
"""Install JARVIS Godot primary renderer as a local desktop application."""

from __future__ import annotations

import argparse
import os
import stat
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LAUNCHER = ROOT / "scripts" / "run_godot_ui.py"
ICON = ROOT / "interface" / "godot" / "resources" / "icons" / "jarvis-neural.png"


def write_launcher(bin_dir: Path, *, python_bin: Path | None = None) -> Path:
    bin_dir.mkdir(parents=True, exist_ok=True)
    target = bin_dir / "jarvis"
    python_bin = python_bin or (ROOT / "venv" / "bin" / "python")
    script = f"#!/usr/bin/env bash\nexec \"{python_bin}\" \"{LAUNCHER}\" \"$@\"\n"
    target.write_text(script, encoding="utf-8")
    target.chmod(target.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return target


def desktop_entry(exec_path: Path) -> str:
    return "\n".join(
        [
            "[Desktop Entry]",
            "Type=Application",
            "Name=JARVIS",
            "Comment=Asistente de voz JARVIS",
            f'Exec="{exec_path}"',
            f"Icon={ICON}",
            "Terminal=false",
            "Categories=Utility;AI;Audio;",
            "StartupNotify=false",
            "",
        ]
    )


def write_desktop_file(app_dir: Path, exec_path: Path) -> Path:
    app_dir.mkdir(parents=True, exist_ok=True)
    target = app_dir / "jarvis.desktop"
    target.write_text(desktop_entry(exec_path), encoding="utf-8")
    return target


def install(*, home: Path | None = None) -> dict[str, str]:
    home = home or Path.home()
    exec_path = write_launcher(home / ".local" / "bin")
    desktop_path = write_desktop_file(home / ".local" / "share" / "applications", exec_path)
    return {"launcher": str(exec_path), "desktop": str(desktop_path)}


def main() -> int:
    parser = argparse.ArgumentParser(description="Install JARVIS as a local desktop application")
    parser.add_argument("--home", type=Path, default=Path.home(), help=argparse.SUPPRESS)
    args = parser.parse_args()
    result = install(home=args.home)
    for key, value in result.items():
        print(f"{key}: {value}")
    local_bin = args.home / ".local" / "bin"
    if str(local_bin) not in os.environ.get("PATH", ""):
        print(f"warning: {local_bin} no esta en PATH para esta sesion")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
