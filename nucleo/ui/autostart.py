"""User-level autostart helpers for JARVIS UI."""

from __future__ import annotations

import platform
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Optional


@dataclass
class AutostartStatus:
    supported: bool
    installed: bool
    path: Optional[Path]
    platform: str
    detail: str = ""

    def as_dict(self) -> dict:
        return {"supported": self.supported, "installed": self.installed, "path": str(self.path) if self.path else "", "platform": self.platform, "detail": self.detail}


class AutostartManager:
    def __init__(self, project_root: Optional[Path] = None, python_executable: Optional[Path] = None) -> None:
        self.project_root = project_root or Path(__file__).resolve().parents[2]
        self.python_executable = python_executable or Path(sys.executable)
        self.platform = platform.system()

    def target_path(self) -> Optional[Path]:
        if self.platform == "Linux":
            return Path.home() / ".config" / "autostart" / "jarvis-widget.desktop"
        if self.platform == "Windows":
            try:
                import os
                appdata = os.environ.get("APPDATA")
                return Path(appdata) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup" / "jarvis-widget.cmd" if appdata else None
            except Exception:
                return None
        return None

    def status(self) -> AutostartStatus:
        path = self.target_path()
        supported = path is not None and self.platform in {"Linux", "Windows"}
        return AutostartStatus(supported, bool(path and path.exists()), path, self.platform)

    def install(self) -> AutostartStatus:
        path = self.target_path()
        if path is None:
            return AutostartStatus(False, False, None, self.platform, "unsupported_platform")
        path.parent.mkdir(parents=True, exist_ok=True)
        if self.platform == "Linux":
            content = self._desktop_entry()
        elif self.platform == "Windows":
            content = self._windows_cmd()
        else:
            return AutostartStatus(False, False, path, self.platform, "unsupported_platform")
        path.write_text(content, encoding="utf-8")
        return self.status()

    def remove(self) -> AutostartStatus:
        path = self.target_path()
        if path and path.exists():
            path.unlink()
        return self.status()

    def _desktop_entry(self) -> str:
        script = self.project_root / "scripts" / "run_jarvis_widget.py"
        return "\n".join([
            "[Desktop Entry]",
            "Type=Application",
            "Name=JARVIS Widget",
            "Comment=Start JARVIS desktop widget",
            f"Exec={self.python_executable} {script}",
            "Terminal=false",
            "X-GNOME-Autostart-enabled=true",
            "Categories=Utility;Qt;",
            "",
        ])

    def _windows_cmd(self) -> str:
        script = self.project_root / "scripts" / "run_jarvis_widget.py"
        return f'@echo off\r\nstart "JARVIS" "{self.python_executable}" "{script}"\r\n'
