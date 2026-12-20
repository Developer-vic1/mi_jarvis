"""Deterministic authorization shared by the existing tool entry points."""
from __future__ import annotations

import hashlib
import json
import re
import secrets
import time
from contextvars import ContextVar
from dataclasses import dataclass, field
from threading import Event, Lock
from subprocess import TimeoutExpired

# Execution from projects and administrative mutations require a reviewed tool
# contract and grants. Keep their legacy implementations outside this dispatcher.
DISALLOWED = frozenset({
    "PYTHON_RUN", "GIT_PULL", "GIT_PUSH", "DOCKER_UP", "DOCKER_DOWN",
    "LARAVEL_SERVE", "FLUTTER_RUN", "LINUX_ACTUALIZAR",
    "ABRIR_INTEGRADOR", "ENTORNO_FLUTTER", "ENTORNO_LARAVEL", "ENTORNO_PYTHON",
})
SENSITIVE = frozenset({
    "LINUX_APAGAR", "LINUX_REINICIAR", "LINUX_CERRAR_SESION", "LINUX_BLOQUEAR",
    "ELIMINAR", "MOVER", "COPIAR", "RENOMBRAR", "CERRAR_APP", "CREAR_ARCHIVO", "CREAR_CARPETA",
})
ARGUMENTS = {
    "ABRIR_APP": {"app"}, "CERRAR_APP": {"app"}, "CAMBIAR_VENTANA": {"app"},
    "ENFOCAR_APP": {"app"}, "MINIMIZAR_APP": {"app"}, "MAXIMIZAR_APP": {"app"},
    "MOVER": {"objeto", "origen", "destino"}, "COPIAR": {"objeto", "origen", "destino"},
    "ELIMINAR": {"objeto"}, "RENOMBRAR": {"objeto"}, "CREAR_ARCHIVO": {"nombre"}, "CREAR_CARPETA": {"nombre"},
    "ABRIR_CARPETA": {"carpeta"}, "BUSCAR_ARCHIVO": {"objeto"},
    "INFORMACION_ARCHIVO": {"objeto"}, "DEFINIR": {"palabra"}, "CALCULAR": {"expresion"},
    "BUSCAR_WEB": {"query"}, "ABRIR_WEB": {"sitio"}, "GIT_STATUS": {"git_cmd"}, "GIT_LOG": {"git_cmd"},
}
_ID = re.compile(r"[A-Za-z0-9_:-]{1,100}\Z")
_confirmed_tool: ContextVar[str | None] = ContextVar("confirmed_tool", default=None)


def is_confirmed(tool: str) -> bool:
    return _confirmed_tool.get() == tool


@dataclass(eq=False, frozen=True)
class ToolSession:
    """Server-created authority. Voice identity and input payloads never issue it."""
    actor: str
    session_id: str = field(default_factory=lambda: secrets.token_hex(16), init=False)
    _closed: Event = field(default_factory=Event, init=False, repr=False)
    _lock: Lock = field(default_factory=Lock, init=False, repr=False)

    def close(self) -> None:
        with self._lock:
            self._closed.set()

    @property
    def active(self) -> bool:
        return bool(self.actor) and not self._closed.is_set()

    def begin(self) -> bool:
        with self._lock:
            return self.active


def _fingerprint(tool: str, args: dict) -> str:
    return hashlib.sha256(json.dumps(
        [tool, args], ensure_ascii=True, sort_keys=True, separators=(",", ":"), allow_nan=False,
    ).encode("ascii")).hexdigest()


@dataclass(frozen=True)
class Confirmation:
    session: ToolSession
    tool: str
    args_digest: str
    expires_at: float
    request_id: str = field(default_factory=lambda: secrets.token_hex(16))
    token: str = field(default_factory=lambda: secrets.token_hex(24))
    _approved: Event = field(default_factory=Event, init=False, repr=False, compare=False)
    _consumed: Event = field(default_factory=Event, init=False, repr=False, compare=False)
    _lock: Lock = field(default_factory=Lock, init=False, repr=False, compare=False)

    @classmethod
    def issue(cls, session: ToolSession, tool: str, args: dict, expires_at: float) -> Confirmation:
        return cls(session, tool, _fingerprint(tool, args), expires_at)

    def matches(self, session: ToolSession, tool: str, args: dict) -> bool:
        return (
            self.session is session and session.active and self.tool == tool
            and secrets.compare_digest(self.args_digest, _fingerprint(tool, args))
        )

    def approve(self, session: ToolSession, token: str, tool: str, args: dict) -> bool:
        with self._lock:
            if (
                self._approved.is_set() or self._consumed.is_set()
                or time.time() >= self.expires_at or not self.matches(session, tool, args)
                or not secrets.compare_digest(self.token, token)
            ):
                return False
            self._approved.set()
            return True

    def claim(self, session: ToolSession, tool: str, args: dict) -> str:
        with self._lock:
            if time.time() >= self.expires_at:
                return "expired"
            if not self._approved.is_set() or self._consumed.is_set() or not self.matches(session, tool, args):
                return "denied"
            self._consumed.set()
            return "authorized"

    def revoke(self) -> None:
        with self._lock:
            self._consumed.set()


@dataclass(frozen=True)
class ToolResult:
    status: str
    reason: str
    value: object = None


def valid_arguments(tool: str, args: dict, *, capability: bool = False) -> bool:
    if not isinstance(tool, str) or not _ID.fullmatch(tool) or not isinstance(args, dict):
        return False
    fields = frozenset() if capability else ARGUMENTS.get(tool, frozenset())
    return args.keys() <= fields and all(
        isinstance(value, str) and len(value) <= 4096 and (not value or value.isprintable())
        for value in args.values()
    )


def execute(
    session: ToolSession | None, tool: str, args: dict, invoke, *,
    routed: bool, confirmation: Confirmation | None = None,
    registered: bool = True, capability: bool = False, sensitive: bool = False,
    target: str | None = None,
) -> ToolResult:
    """Linearize admission before invoking an existing adapter exactly once."""
    bound_args = args if target is None or not isinstance(args, dict) else args | {"_target": target}
    needs_confirmation = sensitive or tool in SENSITIVE or confirmation is not None
    denial = admit(
        session, tool, bound_args, routed=routed and registered and tool not in DISALLOWED,
        valid=valid_arguments(tool, args, capability=capability),
        sensitive=needs_confirmation, confirmation=confirmation,
    )
    if denial:
        return denial
    context = _confirmed_tool.set(tool if needs_confirmation else None)
    try:
        result = invoke()
    except (TimeoutError, TimeoutExpired):
        return ToolResult("timeout", "backend_timeout")
    except OSError:
        return ToolResult("failed", "backend_io_error")
    finally:
        _confirmed_tool.reset(context)
    return result if isinstance(result, ToolResult) else ToolResult("reported", "legacy_response", result)


def admit(
    session: ToolSession | None, tool: str, args: dict, *, routed: bool, valid: bool,
    sensitive: bool, confirmation: Confirmation | None = None,
) -> ToolResult | None:
    """Shared last authorization decision for legacy and registered adapters."""
    if session is None or not routed or not session.begin():
        return ToolResult("denied", "tool_not_authorized")
    if not valid:
        return ToolResult("denied", "invalid_tool_arguments")
    if not (sensitive or confirmation is not None):
        return None
    if confirmation is None:
        return ToolResult("needs_confirmation", "confirmation_required")
    status = confirmation.claim(session, tool, args)
    if status != "authorized":
        return ToolResult(status, "invalid_or_expired_confirmation")
    return None
