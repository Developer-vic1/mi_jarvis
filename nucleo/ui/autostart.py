"""Audit and remove entries written by older JARVIS installers."""

from __future__ import annotations

import os
import re
from pathlib import Path
import platform
import shlex


class AutostartManager:
    def __init__(self, project_root: Path | None = None) -> None:
        self.project_root = (project_root or Path(__file__).resolve().parents[2]).resolve()
        self.platform = platform.system()

    def _paths(self) -> list[Path]:
        if self.platform == "Linux":
            config = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
            dirs = {config / "autostart", Path.home() / ".config" / "autostart"}
            return [d / name for d in sorted(dirs) for name in ("jarvis.desktop", "jarvis-widget.desktop")]
        if self.platform == "Windows" and (appdata := os.environ.get("APPDATA")):
            return [Path(appdata) / "Microsoft/Windows/Start Menu/Programs/Startup/jarvis-widget.cmd"]
        return []

    def _belongs_to_checkout(self, path: Path, content: str) -> bool:
        widget = self.project_root / "scripts" / "run_jarvis_widget.py"
        if self.platform == "Windows":
            command = re.fullmatch(r'@echo off\nstart "JARVIS" "[^"\n]+" "([^"\n]+)"\n?', content)
            return bool(command and Path(command[1]) == widget)

        lines = content.splitlines()
        commands = [line[5:] for line in lines if line.startswith("Exec=")]
        if lines[:1] != ["[Desktop Entry]"] or len(commands) != 1:
            return False
        # Older .desktop files sometimes omitted quoting around paths.
        command = commands[0]
        if path.name == "jarvis-widget.desktop":
            if "Name=JARVIS Widget" not in lines:
                return False
            try:
                args = shlex.split(command)
            except ValueError:
                return False
            if len(args) != 2:
                # Unquoted paths with spaces are invalid XDG launchers.
                return False
            return Path(args[1]) == widget and Path(args[0]).name.startswith("python")

        if "Name=JARVIS" not in lines:
            return False
        if command in {str(self.project_root / "jarvis_launcher.sh"), f'"{self.project_root / "jarvis_launcher.sh"}"'}:
            return True
        wrapper = Path.home() / ".local/bin/jarvis"
        if command not in {str(wrapper), f'"{wrapper}"'} or not wrapper.is_file():
            return False
        lines = wrapper.read_text(encoding="utf-8").splitlines()
        godot = self.project_root / "scripts" / "run_godot_ui.py"
        return (
            len(lines) == 2
            and lines[0] == "#!/usr/bin/env bash"
            and bool(re.fullmatch(r'exec "[^"\n]+" "' + re.escape(str(godot)) + r'" "\$@"', lines[1]))
        )

    def status(self, *, remove: bool = False) -> dict:
        entries = []
        for path in self._paths():
            if path.is_symlink():
                entries.append({"path": str(path), "status": "unverified"})
                continue
            try:
                content = path.read_text(encoding="utf-8-sig")
                verified = self._belongs_to_checkout(path, content)
                state = "verified" if verified else "unverified"
                if verified and remove:
                    path.unlink()
                    state = "removed"
                entries.append({"path": str(path), "status": state})
            except FileNotFoundError:
                continue
            except (OSError, UnicodeError):
                entries.append({"path": str(path), "status": "unverified"})
        return {"platform": self.platform, "entries": entries}
