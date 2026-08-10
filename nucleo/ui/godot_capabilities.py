"""Safe capability catalog for the Godot voice-first UI.

The renderer can request a capability, but only Python validates and executes it.
This module intentionally avoids arbitrary shell execution.
"""

from __future__ import annotations

import configparser
import os
import shlex
import shutil
import subprocess
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Callable

from eventos.bus import EventBus, bus as default_bus


DESKTOP_DIRS = [
    Path("/usr/share/applications"),
    Path("/usr/local/share/applications"),
    Path.home() / ".local" / "share" / "applications",
]

PATH_APPS = {
    "firefox": ("Firefox", "apps", ["firefox", "navegador"]),
    "google-chrome": ("Google Chrome", "apps", ["chrome", "navegador"]),
    "chromium": ("Chromium", "apps", ["chromium", "navegador"]),
    "code": ("Visual Studio Code", "development", ["vscode", "editor"]),
    "antigravity": ("Antigravity", "development", ["antigravity", "ide"]),
    "nautilus": ("Archivos", "files", ["archivos", "files"]),
    "spotify": ("Spotify", "multimedia", ["musica", "spotify"]),
    "vlc": ("VLC", "multimedia", ["video", "vlc"]),
    "libreoffice": ("LibreOffice", "productivity", ["office", "documentos"]),
    "gnome-calculator": ("Calculadora", "productivity", ["calculadora"]),
    "gnome-control-center": ("Configuración", "system_safe", ["ajustes", "configuracion", "settings"]),
}

TERMINAL_CANDIDATES = ["gnome-terminal", "kgx", "tilix", "x-terminal-emulator", "konsole"]


@dataclass(frozen=True)
class CapabilityRecord:
    id: str
    label: str
    category: str
    status: str
    action: str
    description: str = ""
    aliases: list[str] = field(default_factory=list)
    command: list[str] = field(default_factory=list)
    icon: str = ""
    requires_confirmation: bool = False
    safe: bool = True

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


class ApplicationInventory:
    """Detects visible desktop apps and a small safe PATH-based catalog."""

    def __init__(self, *, desktop_dirs: list[Path] | None = None, which: Callable[[str], str | None] = shutil.which) -> None:
        self.desktop_dirs = desktop_dirs or DESKTOP_DIRS
        self.which = which

    def catalog(self) -> list[CapabilityRecord]:
        records: dict[str, CapabilityRecord] = {}
        for record in self._desktop_records():
            records.setdefault(record.id, record)
        for record in self._path_records():
            records.setdefault(record.id, record)
        self._add_static(records)
        return sorted(records.values(), key=lambda item: (item.category, item.label.lower()))

    def _desktop_records(self) -> list[CapabilityRecord]:
        records: list[CapabilityRecord] = []
        for directory in self.desktop_dirs:
            if not directory.exists():
                continue
            for path in sorted(directory.glob("*.desktop")):
                record = self._desktop_record(path)
                if record:
                    records.append(record)
        return records

    def _desktop_record(self, path: Path) -> CapabilityRecord | None:
        parser = configparser.ConfigParser(interpolation=None)
        try:
            parser.read(path, encoding="utf-8")
        except configparser.Error:
            return None
        if not parser.has_section("Desktop Entry"):
            return None
        section = parser["Desktop Entry"]
        if section.getboolean("NoDisplay", fallback=False) or section.getboolean("Hidden", fallback=False):
            return None
        name = section.get("Name", "").strip()
        exec_line = section.get("Exec", "").strip()
        if not name or not exec_line:
            return None
        command = _clean_exec(exec_line)
        if not command:
            return None
        app_id = _capability_id(name)
        return CapabilityRecord(
            id=f"OPEN_APP:{app_id}",
            label=name,
            category=_desktop_category(section.get("Categories", "")),
            status="available",
            action="OPEN_APP",
            description="Abrir aplicación instalada detectada desde .desktop",
            aliases=_desktop_aliases(name, app_id),
            command=command,
            icon=section.get("Icon", ""),
        )

    def _path_records(self) -> list[CapabilityRecord]:
        records: list[CapabilityRecord] = []
        for binary, (label, category, aliases) in PATH_APPS.items():
            path = self.which(binary)
            status = "available" if path else "not_installed"
            records.append(
                CapabilityRecord(
                    id=f"OPEN_APP:{_capability_id(label)}",
                    label=label,
                    category=category,
                    status=status,
                    action="OPEN_APP",
                    description=f"Abrir {label}" if path else f"{label} no esta instalado/configurado",
                    aliases=aliases,
                    command=[path] if path else [],
                )
            )
        terminal = next((self.which(binary) for binary in TERMINAL_CANDIDATES if self.which(binary)), None)
        records.append(
            CapabilityRecord(
                id="OPEN_APP:terminal",
                label="Terminal",
                category="system_safe",
                status="available" if terminal else "not_installed",
                action="OPEN_APP",
                description="Abrir terminal grafica segura, sin ejecutar comandos arbitrarios",
                aliases=["terminal", "consola"],
                command=[terminal] if terminal else [],
            )
        )
        return records

    def _add_static(self, records: dict[str, CapabilityRecord]) -> None:
        static = [
            CapabilityRecord("OPEN_PROJECT_FOLDER", "Abrir carpeta JARVIS", "files", "available", "OPEN_PROJECT_FOLDER", "Abre la carpeta del proyecto"),
            CapabilityRecord("VOICE_QUICK_CHECK", "Prueba rapida de voz", "jarvis", "not_configured", "VOICE_QUICK_CHECK", "Preparado para VoiceCalibrationService"),
            CapabilityRecord("TOGGLE_WAKE", "Pausar/activar wake word", "jarvis", "available", "TOGGLE_WAKE", "Controla escucha de palabra clave"),
            CapabilityRecord("TOGGLE_MIC", "Silenciar/activar microfono", "jarvis", "available", "TOGGLE_MIC", "Controla entrada de voz"),
        ]
        for record in static:
            records.setdefault(record.id, record)


class SafeCapabilityExecutor:
    def __init__(
        self,
        *,
        inventory: ApplicationInventory | None = None,
        event_bus: EventBus = default_bus,
        launcher: Callable[[list[str]], Any] | None = None,
        project_root: Path | None = None,
    ) -> None:
        self.inventory = inventory or ApplicationInventory()
        self.event_bus = event_bus
        self.launcher = launcher or (lambda cmd: subprocess.Popen(cmd, start_new_session=True))
        self.project_root = project_root or Path(__file__).resolve().parents[2]

    def catalog(self) -> list[CapabilityRecord]:
        return self.inventory.catalog()

    def execute(self, capability_id: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        payload = payload or {}
        record = self._find(capability_id)
        started = time.time()
        if not record:
            return self._result(capability_id, "failed", "capability_not_found", started)
        if record.status != "available":
            return self._result(record.id, "failed", f"capability_{record.status}", started, record)
        self.event_bus.emitir("tool.started", {"capability_id": record.id, "label": record.label})
        try:
            if record.action == "OPEN_APP":
                if not record.command:
                    return self._result(record.id, "failed", "missing_command", started, record)
                self.launcher(list(record.command))
            elif record.action == "OPEN_PROJECT_FOLDER":
                opener = shutil.which("xdg-open") or shutil.which("gio")
                if opener and Path(opener).name == "gio":
                    self.launcher([opener, "open", str(self.project_root)])
                elif opener:
                    self.launcher([opener, str(self.project_root)])
                else:
                    return self._result(record.id, "failed", "no_file_opener", started, record)
            elif record.action in {"TOGGLE_WAKE", "TOGGLE_MIC", "VOICE_QUICK_CHECK"}:
                self.event_bus.emitir("ui.godot.capability_requested", {"capability_id": record.id, **payload})
            else:
                return self._result(record.id, "failed", "unsupported_action", started, record)
        except OSError as exc:
            result = self._result(record.id, "failed", str(exc), started, record)
            self.event_bus.emitir("tool.finished", result)
            return result
        result = self._result(record.id, "ok", "accepted", started, record)
        self.event_bus.emitir("tool.finished", result)
        return result

    def _find(self, capability_id: str) -> CapabilityRecord | None:
        for record in self.catalog():
            if record.id == capability_id:
                return record
        return None

    def _result(self, capability_id: str, status: str, reason: str, started: float, record: CapabilityRecord | None = None) -> dict[str, Any]:
        return {
            "capability_id": capability_id,
            "label": record.label if record else capability_id,
            "status": status,
            "reason": reason,
            "duration_ms": round((time.time() - started) * 1000.0, 2),
        }


def _clean_exec(exec_line: str) -> list[str]:
    cleaned = " ".join(part for part in exec_line.split() if not part.startswith("%"))
    try:
        command = shlex.split(cleaned)
    except ValueError:
        return []
    return command if command and not _looks_unsafe(command) else []


def _looks_unsafe(command: list[str]) -> bool:
    joined = " ".join(command)
    return any(token in joined for token in [";", "&&", "||", "`", "$("])


def _desktop_category(categories: str) -> str:
    lower = categories.lower()
    if "development" in lower:
        return "development"
    if "audio" in lower or "video" in lower:
        return "multimedia"
    if "office" in lower:
        return "productivity"
    if "settings" in lower or "system" in lower:
        return "system_safe"
    if "network" in lower:
        return "web"
    return "apps"


def _capability_id(name: str) -> str:
    value = "".join(ch.lower() if ch.isalnum() else "_" for ch in name.strip())
    while "__" in value:
        value = value.replace("__", "_")
    return value.strip("_") or "app"


def _desktop_aliases(name: str, app_id: str) -> list[str]:
    aliases = {name.lower(), app_id.replace("_", " ")}
    lowered = name.lower()
    if "whatsapp" in lowered:
        aliases.update({"whatsapp", "whatsapp web", "wsp", "guasap", "wasap"})
    if "antigravity" in lowered:
        aliases.update({"antigravity", "antigravity ide"})
    return sorted(aliases)
