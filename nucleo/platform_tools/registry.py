"""Versioned tool contracts and an execution boundary over the F0 policy."""

from __future__ import annotations

import json
import secrets
import time
from dataclasses import asdict, dataclass
from queue import Empty, Queue
from threading import Lock, Thread
from types import MappingProxyType

from nucleo.tool_policy import Confirmation, ToolSession, admit

_MISSING = object()
SCHEMA_VERSION = 1


class ToolError(Exception):
    def __init__(self, code: str, status: str = "denied"):
        super().__init__(code)
        self.code = code
        self.status = status


@dataclass(frozen=True)
class Param:
    kind: type
    default: object = _MISSING
    limit: int = 256
    choices: tuple[str, ...] = ()
    multiline: bool = False

    def read(self, value):
        if type(value) is not self.kind:
            raise ToolError("invalid_argument_type")
        if self.kind is int and not 0 <= value <= self.limit:
            raise ToolError("argument_out_of_range")
        text_to_check = value.replace("\n", "").replace("\r", "").replace("\t", "") if self.multiline else value
        if self.kind is str and (len(value) > self.limit or (
            not self.multiline and not value
        ) or (text_to_check and not text_to_check.isprintable())):
            raise ToolError("invalid_argument_text")
        if self.kind is str and self.choices and value not in self.choices:
            raise ToolError("unknown_argument_choice")
        if self.kind is list and (
            not 0 < len(value) <= self.limit or any(type(item) is not str or item not in self.choices for item in value)
            or len(set(value)) != len(value)
        ):
            raise ToolError("invalid_argument_choices")
        return value


@dataclass(frozen=True)
class ToolSpec:
    tool_id: str
    summary: str
    complete_when: str
    params: dict[str, Param]
    output: tuple[str, ...]
    risk: str = "read_only"
    grant: str = "local_session"
    timeout_ms: int = 5000
    platforms: tuple[str, ...] = ("Windows",)
    version: int = SCHEMA_VERSION

    def __post_init__(self):
        object.__setattr__(self, "params", MappingProxyType(dict(self.params)))

    @property
    def requires_confirmation(self):
        return self.risk == "sensitive"

    def validate(self, supplied: dict) -> dict:
        if type(supplied) is not dict or supplied.keys() - self.params.keys():
            raise ToolError("unexpected_tool_arguments")
        result = {}
        for name, param in self.params.items():
            if name in supplied:
                result[name] = param.read(supplied[name])
            elif param.default is _MISSING:
                raise ToolError("missing_tool_argument")
            else:
                result[name] = param.default
        return result


_ID = Param(str, limit=96)
_ROOT_PATH = {"root_id": _ID, "relative_path": Param(str, limit=512)}
_REPO = {"repo_id": _ID}
_DEVICE = {"output_device_id": Param(str, "default_output", choices=("default_output",))}
_SECTIONS = ("cpu", "memory", "disk", "os", "process_summary")


def _spec(tool_id, summary, condition, params, output, **limits):
    return ToolSpec(tool_id, summary, condition, params, tuple(output.split()), **limits)


SPECS = (
    _spec("apps.list", "Listar aplicaciones permitidas", "inventario leído", {"query": Param(str, "", 80)}, "items"),
    _spec("apps.open", "Abrir aplicación permitida", "proceso de la aplicación observado", {"app_id": _ID}, "app_id observed",
          risk="reversible_write"),
    _spec("system.info", "Consultar recursos del sistema", "métricas medidas", {
        "sections": Param(list, _SECTIONS, 5, _SECTIONS), "max_items": Param(int, 8, 32),
    }, "sections unavailable"),
    _spec("files.list", "Listar carpeta concedida", "directorio leído", _ROOT_PATH | {"limit": Param(int, 50, 200)},
          "root_id relative_path entries truncated", grant="file_read"),
    _spec("files.read", "Leer archivo de texto concedido", "contenido leído y acotado", _ROOT_PATH,
          "root_id relative_path size_bytes kind text", grant="file_read"),
    _spec("files.create", "Crear texto en carpeta concedida", "archivo nuevo y contenido verificado",
          _ROOT_PATH | {"content": Param(str, limit=16384, multiline=True), "conflict_policy": Param(str, "fail", choices=("fail",))},
          "root_id relative_path size_bytes kind sha256", grant="file_write", risk="reversible_write"),
    _spec("files.copy", "Copiar archivo entre carpetas concedidas", "destino nuevo y contenido verificado",
          _ROOT_PATH | {"destination_root_id": _ID, "destination_relative_path": Param(str, limit=512),
                        "conflict_policy": Param(str, "fail", choices=("fail",))},
          "root_id relative_path size_bytes kind sha256", grant="file_copy", risk="reversible_write"),
    _spec("git.status", "Consultar estado Git", "Git de lectura terminó correctamente", _REPO,
          "repo_id branch detached dirty entries truncated", grant="git_read"),
    _spec("git.log", "Consultar historial Git", "Git de lectura terminó correctamente",
          _REPO | {"limit": Param(int, 10, 50)}, "repo_id commits truncated", grant="git_read"),
    _spec("git.diff", "Consultar diferencia Git sin ejecutar drivers", "Git de lectura terminó correctamente",
          _REPO | {"scope": Param(str, "worktree", choices=("worktree", "staged"))},
          "repo_id diff truncated", grant="git_read"),
    _spec("audio.get", "Leer volumen de salida", "lectura nativa de salida", _DEVICE, "output_device_id volume_percent muted"),
    _spec("audio.set_volume", "Ajustar volumen de salida", "lectura posterior coincide dentro de la granularidad",
          _DEVICE | {"volume_percent": Param(int, limit=100)}, "output_device_id volume_percent muted", risk="reversible_write"),
    _spec("audio.set_mute", "Cambiar silencio de salida", "lectura posterior coincide",
          _DEVICE | {"muted": Param(bool)}, "output_device_id volume_percent muted", risk="reversible_write"),
    _spec("windows.list", "Listar ventanas permitidas", "ventanas observadas", {"limit": Param(int, 20, 50)},
          "windows truncated"),
    _spec("windows.active", "Consultar ventana activa", "foco observado", {}, "window_id app_id"),
    _spec("windows.focus", "Enfocar ventana de la sesión", "foco observado en el mismo identificador", {"window_id": _ID},
          "window_id focused", risk="reversible_write"),
    _spec("power.probe", "Consultar disponibilidad de energía", "permisos existentes consultados", {},
          "available reason os_privilege_enabled"),
    _spec("power.request_shutdown", "Solicitar apagado de Windows", "solicitud aceptada por el sistema", {}, "",
          risk="sensitive", grant="power_request"),
    _spec("power.request_restart", "Solicitar reinicio de Windows", "solicitud aceptada por el sistema", {}, "",
          risk="sensitive", grant="power_request"),
)


@dataclass(frozen=True)
class ToolRequest:
    request_id: str
    correlation_id: str
    tool_id: str
    args_json: str
    actor_id: str
    session_id: str
    channel: str
    created_at: float
    version: int = SCHEMA_VERSION

    @property
    def args(self) -> dict:
        return json.loads(self.args_json)

    @property
    def bound_args(self) -> dict:
        return {"request_id": self.request_id, "args": self.args}


@dataclass(frozen=True)
class ToolReport:
    request_id: str
    correlation_id: str
    tool_id: str
    status: str
    code: str
    backend: str
    started_at: float
    finished_at: float
    verification: str
    data: dict

    def public_event(self) -> dict:
        event = asdict(self)
        event.pop("data")
        return event


class Registry:
    def __init__(self, specs=SPECS):
        self.specs = {spec.tool_id: spec for spec in specs}
        if len(self.specs) != len(specs):
            raise ValueError("duplicate_tool_id")


REGISTRY = Registry()
_OUTPUT_TYPES = {
    **dict.fromkeys(("app_id", "root_id", "relative_path", "kind", "text", "sha256", "repo_id",
                     "branch", "diff", "output_device_id", "window_id", "reason"), str),
    **dict.fromkeys(("items", "commits", "unavailable", "windows"), list),
    **dict.fromkeys(("observed", "truncated", "detached", "dirty", "muted", "focused", "available",
                     "os_privilege_enabled"), bool),
    "entries": (list, int), "sections": dict, "size_bytes": int, "volume_percent": int,
}


class ToolRuntime:
    def __init__(self, session: ToolSession, backend, registry: Registry = REGISTRY):
        self.session = session
        self.backend = backend
        self.registry = registry
        self._lock = Lock()
        self._effect_in_progress = Lock()
        self._requests: dict[str, ToolRequest] = {}
        self._consumed: set[str] = set()

    def catalog(self) -> list[dict]:
        return [
            {
                "tool_id": spec.tool_id, "version": spec.version, "summary": spec.summary, "risk": spec.risk,
                "grant": spec.grant, "confirmation_required": spec.requires_confirmation,
                "status": status, "reason": reason,
            }
            for spec in self.registry.specs.values()
            for status, reason in [
                self.backend.availability(spec) if self.backend.platform in spec.platforms
                else ("unsupported", "platform_backend_unavailable")
            ]
        ]

    def prepare(self, key: str, supplied: dict, channel: str) -> ToolRequest:
        spec = self.registry.specs.get(key)
        if not spec:
            raise ToolError("unknown_tool")
        if not self.session.active or channel not in {"desktop_text", "local_text", "voice", "renderer"}:
            raise ToolError("session_not_authorized")
        if self.backend.platform not in spec.platforms:
            raise ToolError("platform_backend_unavailable", "unsupported")
        args = spec.validate(supplied)
        self.backend.check_grant(spec.grant, args)
        request = ToolRequest(
            secrets.token_hex(16), secrets.token_hex(12), key,
            json.dumps(args, ensure_ascii=True, sort_keys=True, separators=(",", ":")),
            self.session.actor, self.session.session_id, channel, time.time(),
        )
        with self._lock:
            if len(self._requests) >= 4096:
                raise ToolError("session_request_limit")
            self._requests[request.request_id] = request
        return request

    def run(self, request: ToolRequest, confirmation: Confirmation | None = None) -> ToolReport:
        start = time.time()
        spec = self.registry.specs.get(request.tool_id)
        with self._lock:
            original = self._requests.get(request.request_id)
            if not spec or original != request or request.request_id in self._consumed:
                return self._report(request, start, "denied", "request_unknown_or_consumed")
            if request.created_at + 30 <= start:
                return self._report(request, start, "expired", "request_expired")
            try:
                self.backend.check_grant(spec.grant, request.args)
            except ToolError as error:
                return self._report(request, start, error.status, error.code)
            if not self._effect_in_progress.acquire(blocking=False):
                return self._report(request, start, "denied", "prior_effect_in_progress")
            denied = admit(
                self.session, request.tool_id, request.bound_args,
                routed=request.actor_id == self.session.actor and request.session_id == self.session.session_id,
                valid=True, sensitive=spec.requires_confirmation, confirmation=confirmation,
            )
            if denied:
                self._effect_in_progress.release()
                return self._report(request, start, denied.status, denied.reason)
            self._consumed.add(request.request_id)

        result = Queue(1)
        deadline = time.monotonic() + spec.timeout_ms / 1000
        if spec.tool_id == "windows.focus":
            # Keep the short focus operation in the calling thread. A new worker
            # can have different foreground eligibility under Windows rules.
            self._perform(request, spec, result, deadline)
        else:
            worker = Thread(target=self._perform, args=(request, spec, result, deadline), daemon=True)
            try:
                worker.start()
            except RuntimeError:
                self._effect_in_progress.release()
                return self._report(request, start, "failed", "worker_start_failed")
        try:
            status, code, data = result.get(timeout=max(0, deadline - time.monotonic()))
        except Empty:
            return self._report(request, start, "timeout", "effect_unverified")
        return self._report(request, start, status, code, data)

    def _perform(self, request, spec, result, deadline):
        try:
            if not self.session.active or time.monotonic() >= deadline:
                outcome = "denied", "request_expired_before_dispatch", {}
            else:
                outcome = self.backend.perform(request.tool_id, request.args, spec.timeout_ms)
                if not self._valid_output(spec, outcome):
                    outcome = "failed", "invalid_backend_response", {}
        except ToolError as error:
            outcome = error.status, error.code, {}
        except Exception:
            outcome = "failed", "backend_operation_failed", {}
        finally:
            self._effect_in_progress.release()
        result.put(outcome)

    @staticmethod
    def _valid_output(spec, outcome):
        status, _, data = outcome
        expected = set(spec.output)
        if data.keys() - expected or (status in {"accepted", "succeeded"} and data.keys() != expected):
            return False
        return all(
            type(value) in (kind if isinstance(kind, tuple) else (kind,))
            for name, value in data.items()
            if (kind := _OUTPUT_TYPES.get(name)) is not None
        )

    def _report(self, req, start, status, code, data=None):
        verification = {"succeeded": "verified", "accepted": "pending", "timeout": "unknown"}.get(status, "not_verified")
        return ToolReport(req.request_id, req.correlation_id, req.tool_id, status, code, self.backend.platform,
                          start, time.time(), verification, data or {})
