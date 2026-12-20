"""Local grants, deterministic tool proposals and presentation."""

from __future__ import annotations

import json
import os
import platform
import re
import tempfile
from dataclasses import dataclass
from pathlib import Path

from nucleo.paths import paths
from nucleo.privacy import redact
from .filesystem import local_root
from .registry import REGISTRY, ToolError, ToolReport, ToolRuntime
from .windows import Grant, UnsupportedBackend, WindowsBackend

_ID = re.compile(r"[a-z][a-z0-9_-]{0,47}\Z")
_MAX_CONFIG = 64 * 1024


def grant_path() -> Path:
    return paths.config_dir / "platform_grants.json"


def read_grants(path: Path | None = None) -> dict:
    path = grant_path() if path is None else path
    try:
        with path.open("rb") as source:
            raw = source.read(_MAX_CONFIG + 1)
    except FileNotFoundError:
        return {"version": 1, "roots": {}, "repos": {}, "allow_power": False}
    if len(raw) > _MAX_CONFIG:
        raise ToolError("grant_store_size_limit")
    result = json.loads(raw)
    if type(result) is not dict or set(result) != {"version", "roots", "repos", "allow_power"} or (
        type(result["version"]) is not int or result["version"] != 1 or type(result["allow_power"]) is not bool
    ):
        raise ToolError("invalid_grant_store")
    for group in ("roots", "repos"):
        if type(result[group]) is not dict:
            raise ToolError("invalid_grant_store")
        for name, grant in result[group].items():
            if not _ID.fullmatch(name) or type(grant) is not dict or set(grant) != {"path", "write"} or (
                type(grant["path"]) is not str or type(grant["write"]) is not bool
            ):
                raise ToolError("invalid_grant_store")
    return result


def record_grant(kind: str, name: str, selected: str, *, write=False, path: Path | None = None) -> None:
    """Only the operator CLI invokes this. Conversation never writes grants."""
    if platform.system() != "Windows" or not _ID.fullmatch(name) or kind not in {"roots", "repos"}:
        raise ToolError("invalid_grant")
    selected = local_root(selected)
    backend = WindowsBackend()
    with backend.files.parents(selected, (".git",) if kind == "repos" else ()):
        path = grant_path() if path is None else path
        if any((folder / ".git").exists() for folder in (path.parent, *path.parent.parents)):
            raise ToolError("grant_store_inside_git_tree")
        config = read_grants(path)
        config[kind][name] = {"path": str(selected), "write": bool(write and kind == "roots")}
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as target:
            temp = Path(target.name)
            json.dump(config, target, indent=2, ensure_ascii=True)
        try:
            os.replace(temp, path)
        finally:
            temp.unlink(missing_ok=True)


def make_runtime(session) -> ToolRuntime:
    system = platform.system()
    if system != "Windows":
        return ToolRuntime(session, UnsupportedBackend(system))
    try:
        config = read_grants()
        roots = {name: Grant(local_root(value["path"]), value["write"]) for name, value in config["roots"].items()}
        repos = {name: Grant(local_root(value["path"])) for name, value in config["repos"].items()}
    except (OSError, ValueError, ToolError):
        return ToolRuntime(session, UnsupportedBackend("invalid_local_grants"))

    def grants_current():
        try:
            return config == read_grants()
        except (OSError, ValueError, ToolError):
            return False

    backend = WindowsBackend(roots, repos, power_enabled=config["allow_power"], grants_current=grants_current)
    return ToolRuntime(session, backend)


@dataclass(frozen=True)
class ProposedTool:
    key: str
    args: dict


_ALIASES = {
    "lista aplicaciones": "apps.list", "lista las aplicaciones": "apps.list",
    "recursos del sistema": "system.info", "estado del equipo": "system.info",
    "lista ventanas": "windows.list", "lista las ventanas": "windows.list", "ventana activa": "windows.active",
    "volumen de salida": "audio.get", "silencia la salida": "audio.set_mute",
    "reactiva el sonido de salida": "audio.set_mute",
    "apaga el sistema": "power.request_shutdown", "reinicia el sistema": "power.request_restart",
    "permisos de energía": "power.probe",
}

_LEGACY_ALIASES = {
    "ABRIR_APP": "apps.open", "LINUX_APAGAR": "power.request_shutdown",
    "LINUX_REINICIAR": "power.request_restart", "LISTAR_APLICACIONES": "apps.list",
    "VENTANA_ACTIVA": "windows.active", "LINUX_CPU": "system.info", "LINUX_RAM": "system.info",
    "LINUX_DISCO": "system.info", "LINUX_PROCESOS": "system.info",
}
_LEGACY_RESTRICTED = {
    "LINUX_VOL_UP", "LINUX_VOL_DOWN", "LINUX_VOL_MUTE", "LINUX_BRILLO_UP", "LINUX_BRILLO_DOWN",
    "LINUX_CERRAR_SESION", "LINUX_BLOQUEAR", "CERRAR_APP", "ENFOCAR_APP", "CAMBIAR_VENTANA",
    "MINIMIZAR_APP", "MAXIMIZAR_APP", "ABRIR_CARPETA", "CREAR_ARCHIVO", "CREAR_CARPETA",
    "ELIMINAR", "MOVER", "COPIAR", "RENOMBRAR", "BUSCAR_ARCHIVO", "GIT_STATUS", "GIT_LOG",
}
_APP_ALIASES = {
    "mapa de caracteres": "character_map", "charmap": "character_map",
    "notepad": "notepad", "bloc de notas": "notepad", "calculadora": "calculator",
}


def legacy_proposal(intent: str, entities: dict) -> ProposedTool | None:
    if intent in _LEGACY_RESTRICTED:
        raise ToolError("typed_tool_and_grant_required")
    if intent not in _LEGACY_ALIASES:
        return None
    args = {}
    if intent == "ABRIR_APP":
        key = _APP_ALIASES.get(str(entities.get("app", "")).casefold().strip())
        if not key:
            raise ToolError("app_id_not_in_inventory")
        args["app_id"] = key
    return ProposedTool(_LEGACY_ALIASES[intent], args)


def _unique_pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ToolError("duplicate_tool_arguments")
        result[key] = value
    return result


def proposal(text: str) -> ProposedTool | None:
    """Explicit syntax or small deterministic aliases; never interpret a shell string."""
    clean = text.strip()
    normalized = clean.casefold().strip("¿?¡!. ")
    if key := _ALIASES.get(normalized):
        if key == "audio.set_mute":
            return ProposedTool(key, {"muted": normalized.startswith("silencia")})
        return ProposedTool(key, {})
    if match := re.fullmatch(r"(?:pon|ajusta) el volumen(?: de salida)? al? (\d{1,3}) ?%?", normalized):
        return ProposedTool("audio.set_volume", {"volume_percent": int(match[1])})
    if not clean.casefold().startswith("herramienta "):
        return None
    if len(clean) > 20_000:
        raise ToolError("tool_input_size_limit")
    key, _, raw = clean[len("herramienta "):].strip().partition(" ")
    try:
        args = json.loads(raw.strip() or "{}", object_pairs_hook=_unique_pairs)
    except (ValueError, RecursionError) as exc:
        raise ToolError("invalid_tool_arguments") from exc
    if type(args) is not dict:
        raise ToolError("invalid_tool_arguments")
    return ProposedTool(key.casefold(), args)


def describe(report: ToolReport) -> str:
    if report.tool_id == "files.read" and report.status == "succeeded":
        return redact(report.data["text"])
    status = {
        "accepted": "Solicitud enviada", "succeeded": "Resultado verificado", "denied": "Solicitud denegada",
        "unsupported": "Capacidad no compatible", "not_available": "Capacidad no disponible",
        "failed": "La operación falló", "timeout": "Tiempo de espera agotado", "expired": "La confirmación venció",
    }.get(report.status, "Resultado de herramienta")
    if report.data:
        result = json.dumps(report.data, ensure_ascii=False)
        return f"{status}. {redact(result)[:850]}"
    return f"{status}. {report.code}."


def summary(tool: str) -> str:
    return REGISTRY.specs[tool].summary
