#!/usr/bin/env python3
"""Install JARVIS Godot primary renderer as a local desktop application."""

from __future__ import annotations

import argparse
import os
import stat
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LAUNCHER = ROOT / "scripts" / "run_godot_ui.py"
ICON = ROOT / "interface" / "godot" / "resources" / "icons" / "jarvis.svg"


def write_launcher(bin_dir: Path, *, python_bin: Path | None = None) -> Path:
    bin_dir.mkdir(parents=True, exist_ok=True)
    target = bin_dir / "jarvis"
    python_bin = python_bin or (ROOT / "venv" / "bin" / "python")
    script = f"#!/usr/bin/env bash\nexec \"{python_bin}\" \"{LAUNCHER}\" \"$@\"\n"
    target.write_text(script, encoding="utf-8")
    target.chmod(target.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return target


def desktop_entry(exec_path: Path, *, autostart: bool = False) -> str:
    return "\n".join(
        [
            "[Desktop Entry]",
            "Type=Application",
            "Name=JARVIS",
            "Comment=Asistente de voz JARVIS",
            f"Exec={exec_path}",
            f"Icon={ICON}",
            "Terminal=false",
            "Categories=Utility;AI;Audio;",
            "StartupNotify=false",
            "X-GNOME-Autostart-enabled=true" if autostart else "X-GNOME-Autostart-enabled=false",
            "",
        ]
    )


def write_desktop_file(app_dir: Path, exec_path: Path) -> Path:
    app_dir.mkdir(parents=True, exist_ok=True)
    target = app_dir / "jarvis.desktop"
    target.write_text(desktop_entry(exec_path), encoding="utf-8")
    return target


def write_autostart_file(autostart_dir: Path, exec_path: Path) -> Path:
    autostart_dir.mkdir(parents=True, exist_ok=True)
    target = autostart_dir / "jarvis.desktop"
    target.write_text(desktop_entry(exec_path, autostart=True), encoding="utf-8")
    return target


def install(*, enable_autostart: bool = False, home: Path | None = None) -> dict[str, str]:
    home = home or Path.home()
    exec_path = write_launcher(home / ".local" / "bin")
    desktop_path = write_desktop_file(home / ".local" / "share" / "applications", exec_path)
    result = {"launcher": str(exec_path), "desktop": str(desktop_path)}
    if enable_autostart:
        result["autostart"] = str(write_autostart_file(home / ".config" / "autostart", exec_path))
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description="Install JARVIS as a local desktop application")
    parser.add_argument("--autostart", action="store_true", help="Also install the user autostart entry")
    parser.add_argument("--home", type=Path, default=Path.home(), help=argparse.SUPPRESS)
    args = parser.parse_args()
    result = install(enable_autostart=args.autostart, home=args.home)
    for key, value in result.items():
        print(f"{key}: {value}")
    local_bin = args.home / ".local" / "bin"
    if str(local_bin) not in os.environ.get("PATH", ""):
        print(f"warning: {local_bin} no esta en PATH para esta sesion")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
