"""Local TCP IPC bridge between Python JARVIS runtime and the Godot renderer.

The Godot UI is a renderer/client. It never executes OS commands, never opens a
microphone, and never mutates training/model state directly. Runtime actions are
sent back to Python as validated command messages.
"""

from __future__ import annotations

import hmac
import json
import math
import os
import re
import socket
import socketserver
import threading
import time
from collections import Counter, deque
from dataclasses import dataclass, field
from typing import Any, Callable, Optional

from eventos.bus import EventBus, Eventos, bus as default_bus
from nucleo.ui.godot_capabilities import SafeCapabilityExecutor
from nucleo.ui.godot_settings import GodotSettingsStore
from nucleo.tool_policy import ToolSession

PROTOCOL_VERSION = 1
DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8765
MAX_MESSAGE_BYTES = 64 * 1024

AGENT_COMMANDS = {"agent_attach", "agent_input", "agent_listen", "agent_stop", "agent_decide"}

OUTBOUND_TYPES = {
    "agent_snapshot",
    "hello",
    "state_changed",
    "audio_level",
    "wake_detected",
    "tts_started",
    "tts_level",
    "tts_finished",
    "memory_activity",
    "tool_started",
    "tool_finished",
    "settings_changed",
    "settings_snapshot",
    "status_snapshot",
    "activity_state",
    "command_catalog",
    "capability_result",
    "ui_command",
    "activity_event",
    "backend_disconnected",
    "ui_expand",
    "ui_collapse",
    "ui_hide",
    "ui_show",
    "ui_exit",
    "error",
}

COMMAND_TYPES = AGENT_COMMANDS | {
    "activar_escucha",
    "toggle_mic",
    "toggle_wake",
    "open_settings",
    "set_setting",
    "expand_widget",
    "collapse_widget",
    "hide_widget",
    "show_widget",
    "restart_ui",
    "exit_jarvis",
    "invoke_capability",
    "request_status",
}

STATE_MAP = {
    Eventos.REPOSO: "IDLE",
    "jarvis.reposo": "IDLE",
    Eventos.DESPERTANDO: "WAKE",
    "wake.detected": "WAKE",
    Eventos.ESCUCHANDO: "LISTENING",
    "voice.started": "LISTENING",
    Eventos.PROCESANDO: "UNDERSTANDING",
    Eventos.INTENCION: "THINKING",
    Eventos.EJECUTANDO: "EXECUTING",
    Eventos.HABLANDO: "SPEAKING",
    "jarvis.voice.started": "SPEAKING",
    Eventos.EXITO: "SUCCESS",
    Eventos.ERROR: "ERROR",
    "jarvis.error": "ERROR",
    Eventos.ESPERANDO: "AWAITING_REPLY",
    "jarvis.esperando": "AWAITING_REPLY",
    "jarvis.awaiting_reply": "AWAITING_REPLY",
}


class GodotIpcProtocolError(ValueError):
    pass


@dataclass(frozen=True)
class GodotIpcMessage:
    type: str
    payload: dict[str, Any] = field(default_factory=dict)
    version: int = PROTOCOL_VERSION
    timestamp: float = field(default_factory=time.time)

    def as_dict(self) -> dict[str, Any]:
        return {
            "version": self.version,
            "type": self.type,
            "timestamp": self.timestamp,
            "payload": self.payload,
        }


@dataclass
class AgentActivityState:
    listening_intensity: float = 0.0
    speech_processing: float = 0.0
    reasoning_activity: float = 0.0
    memory_activity: float = 0.0
    tool_activity: float = 0.0
    tts_activity: float = 0.0
    error_activity: float = 0.0
    last_event: str = ""

    def as_dict(self) -> dict[str, Any]:
        return {
            "listening_intensity": _clamp01(self.listening_intensity),
            "speech_processing": _clamp01(self.speech_processing),
            "reasoning_activity": _clamp01(self.reasoning_activity),
            "memory_activity": _clamp01(self.memory_activity),
            "tool_activity": _clamp01(self.tool_activity),
            "tts_activity": _clamp01(self.tts_activity),
            "error_activity": _clamp01(self.error_activity),
            "last_event": self.last_event,
        }


class ActivityStateTracker:
    """Small public activity model for UI rendering, not internal reasoning."""

    def __init__(self) -> None:
        self.state = AgentActivityState()

    def apply_event(self, event_name: str, payload: dict[str, Any] | None = None) -> AgentActivityState:
        payload = payload or {}
        self._decay()
        self.state.last_event = event_name
        if event_name in {Eventos.AUDIO_LEVEL, "jarvis.audio_level"}:
            self.state.listening_intensity = _clamp01(float(payload.get("nivel", payload.get("audio_intensity", 0.0))) or 0.0)
        elif event_name in {Eventos.ESCUCHANDO, "voice.started"}:
            self.state.listening_intensity = 1.0
        elif event_name in {Eventos.ESPERANDO, "jarvis.esperando"}:
            self.state.listening_intensity = 0.85
        elif event_name in {"voice.ended", "jarvis.fin_escucha", "jarvis.microphone_idle"}:
            self.state.listening_intensity = 0.15
        elif event_name in {Eventos.PROCESANDO, "stt.started", "stt.partial", "stt.final"}:
            self.state.speech_processing = 1.0
        elif event_name in {Eventos.INTENCION, "intent.detected", "llm.started", "llm.token"}:
            self.state.reasoning_activity = 1.0
        elif event_name.startswith("memory."):
            self.state.memory_activity = 1.0
        elif event_name in {Eventos.EJECUTANDO, "tool.started"}:
            self.state.tool_activity = 1.0
        elif event_name in {Eventos.EXITO, "tool.finished"}:
            self.state.tool_activity = 0.25
        elif event_name in {Eventos.HABLANDO, "jarvis.voice.started", "tts.started"}:
            self.state.tts_activity = 1.0
        elif event_name in {Eventos.FIN_HABLA, Eventos.VOICE_FINISHED, "jarvis.voice.finished", "tts.finished"}:
            self.state.tts_activity = 0.0
        elif event_name in {Eventos.ERROR, "jarvis.error", "wake.error"} or event_name.endswith(".failed"):
            self.state.error_activity = 1.0
        return self.state

    def _decay(self) -> None:
        self.state.speech_processing *= 0.70
        self.state.reasoning_activity *= 0.80
        self.state.memory_activity *= 0.72
        self.state.tool_activity *= 0.72
        self.state.error_activity *= 0.82


def validate_message(data: Any, *, inbound: bool = False) -> GodotIpcMessage:
    if not isinstance(data, dict):
        raise GodotIpcProtocolError("message_not_object")
    version = data.get("version")
    if type(version) is not int or version != PROTOCOL_VERSION:
        raise GodotIpcProtocolError("unsupported_version")
    msg_type = data.get("type")
    if not isinstance(msg_type, str) or not msg_type:
        raise GodotIpcProtocolError("invalid_type")
    allowed = COMMAND_TYPES if inbound else OUTBOUND_TYPES
    if msg_type not in allowed:
        raise GodotIpcProtocolError("unsupported_type")
    payload = data.get("payload", {})
    if not isinstance(payload, dict):
        raise GodotIpcProtocolError("payload_not_object")
    timestamp = data.get("timestamp", time.time())
    if type(timestamp) not in (float, int) or not 0 <= timestamp < 100_000_000_000:
        raise GodotIpcProtocolError("invalid_timestamp")
    if inbound:
        if msg_type in AGENT_COMMANDS:
            _validate_agent_payload(msg_type, payload)
        elif msg_type == "invoke_capability":
            capability = payload.get("capability_id")
            if payload.keys() != {"capability_id"} or not isinstance(capability, str) or not re.fullmatch(r"[A-Za-z0-9_:-]{1,100}", capability):
                raise GodotIpcProtocolError("invalid_capability_payload")
        elif msg_type == "set_setting":
            value = payload.get("value")
            if (payload.keys() != {"key", "value"} or not isinstance(payload.get("key"), str)
                    or type(value) not in {str, int, float, bool} or (type(value) is float and not math.isfinite(value))):
                raise GodotIpcProtocolError("invalid_setting_payload")
        elif payload:
            raise GodotIpcProtocolError("unexpected_command_arguments")
    return GodotIpcMessage(type=msg_type, payload=payload, version=version, timestamp=timestamp)


def _validate_agent_payload(command: str, payload: dict) -> None:
    if command == "agent_attach":
        token = payload.get("token")
        valid = payload.keys() == {"token"} and isinstance(token, str) and re.fullmatch(r"[0-9a-f]{64}", token) is not None
    elif command == "agent_input":
        value = payload.get("text")
        valid = payload.keys() == {"text"} and isinstance(value, str) and 0 < len(value.strip()) <= 500 and value.isprintable()
    elif command == "agent_decide":
        identifier = payload.get("id")
        valid = payload.keys() == {"id", "confirmed"} and isinstance(identifier, str) and re.fullmatch(r"[0-9a-f]{48}", identifier) is not None and type(payload.get("confirmed")) is bool
    else:
        valid = not payload
    if not valid:
        raise GodotIpcProtocolError("invalid_agent_payload")


def encode_message(message: GodotIpcMessage | dict[str, Any]) -> bytes:
    msg = validate_message(message if isinstance(message, dict) else message.as_dict(), inbound=False)
    return (json.dumps(msg.as_dict(), ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")


def decode_message(line: bytes | str, *, inbound: bool = True) -> GodotIpcMessage:
    if isinstance(line, bytes):
        if len(line) > MAX_MESSAGE_BYTES:
            raise GodotIpcProtocolError("message_too_large")
        try:
            line = line.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise GodotIpcProtocolError("invalid_encoding") from exc
    try:
        data = json.loads(line)
    except json.JSONDecodeError as exc:
        raise GodotIpcProtocolError("invalid_json") from exc
    return validate_message(data, inbound=inbound)


def event_to_messages(event_name: str, data: Optional[dict[str, Any]] = None) -> list[GodotIpcMessage]:
    payload = dict(data or {})
    messages: list[GodotIpcMessage] = []
    state = STATE_MAP.get(event_name)
    if state:
        messages.append(GodotIpcMessage("state_changed", {"state": state, "event": event_name}))
    if event_name in {Eventos.AUDIO_LEVEL, "jarvis.audio_level"}:
        level = float(payload.get("nivel", payload.get("level", payload.get("audio_intensity", 0.0))) or 0.0)
        messages.append(GodotIpcMessage("audio_level", {"audio_intensity": max(0.0, min(1.0, level)), "source": "microphone"}))
    elif event_name == "wake.detected":
        messages.append(GodotIpcMessage("wake_detected", {}))
    elif event_name in {Eventos.HABLANDO, "jarvis.voice.started"}:
        messages.append(GodotIpcMessage("tts_started", {}))
    elif event_name in {"tts.level", "jarvis.tts_level"}:
        level = float(payload.get("level", payload.get("tts_level", 0.0)) or 0.0)
        messages.append(GodotIpcMessage("tts_level", {"tts_level": _clamp01(level), "source": "tts"}))
    elif event_name in {Eventos.FIN_HABLA, Eventos.VOICE_FINISHED, "jarvis.voice.finished"}:
        messages.append(GodotIpcMessage("tts_finished", {}))
    elif event_name in {Eventos.ERROR, "jarvis.error", "wake.error", "audio.error"}:
        repeated = payload.get("repeat_count")
        filtered = {"error": "No pude completar la operación."}
        if type(repeated) is int:
            filtered["repeat_count"] = repeated
        messages.append(GodotIpcMessage("error", filtered))
    elif event_name in {Eventos.EJECUTANDO, "tool.started"}:
        messages.append(GodotIpcMessage("tool_started", {}))
    elif event_name == "tool.finished":
        status = payload.get("status")
        if status not in ("accepted", "reported", "succeeded", "failed", "denied", "timeout", "expired",
                          "not_available", "unsupported", "needs_confirmation", "cancelled"):
            status = "reported"
        public = {"status": status}
        for key, pattern in (
            ("request_id", r"[0-9a-f]{32}"), ("correlation_id", r"[0-9a-f]{24}"),
            ("tool_id", r"[a-z_.]{1,48}"), ("verification", r"[a-z_]{1,24}"),
        ):
            value = payload.get(key)
            if isinstance(value, str) and re.fullmatch(pattern, value):
                public[key] = value
        messages.append(GodotIpcMessage("tool_finished", public))
    elif event_name.startswith("memory."):
        messages.append(GodotIpcMessage("memory_activity", {}))
    if _is_public_activity(event_name):
        messages.append(GodotIpcMessage("activity_event", {"event": event_name}))
    return messages


def _is_public_activity(event_name: str) -> bool:
    if event_name in {Eventos.AUDIO_LEVEL, "jarvis.audio_level", "wake.score", "wake.rejected", "tts.level", "jarvis.tts_level"}:
        return False
    return not any(token in event_name.lower() for token in {"thought", "chain", "cot", "prompt.internal"})


def _clamp01(value: float) -> float:
    return max(0.0, min(1.0, value)) if math.isfinite(value) else 0.0


class _GodotTcpServer(socketserver.ThreadingTCPServer):
    allow_reuse_address = os.name != "nt"
    daemon_threads = True

    def __init__(self, server_address, handler_cls, bridge: "GodotIpcServer") -> None:
        super().__init__(server_address, handler_cls)
        self.bridge = bridge

    def server_bind(self) -> None:
        if os.name == "nt":
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


class _GodotIpcHandler(socketserver.StreamRequestHandler):
    disable_nagle_algorithm = True

    def setup(self) -> None:
        super().setup()
        self.write_lock = threading.Lock()
        self.server.bridge._register_client(self)  # type: ignore[attr-defined]

    def handle(self) -> None:
        bridge: GodotIpcServer = self.server.bridge  # type: ignore[attr-defined]
        bridge._send_to_handler(self, GodotIpcMessage("hello", bridge.status_snapshot()))
        try:
            while raw := self.rfile.readline(MAX_MESSAGE_BYTES + 1):
                if len(raw) > MAX_MESSAGE_BYTES:
                    return
                try:
                    message = decode_message(raw.rstrip(b"\n"), inbound=True)
                    self.server.bridge.handle_command(message, source=self)  # type: ignore[attr-defined]
                except GodotIpcProtocolError as exc:
                    self.server.bridge._send_to_handler(self, GodotIpcMessage("error", {"error": str(exc)}))  # type: ignore[attr-defined]
        except (ConnectionError, OSError):
            return

    def finish(self) -> None:
        try:
            self.server.bridge._unregister_client(self)  # type: ignore[attr-defined]
        finally:
            super().finish()


class GodotIpcServer:
    """Threaded localhost JSONL server used by the Godot renderer."""

    def __init__(
        self,
        *,
        event_bus: EventBus = default_bus,
        host: str = DEFAULT_HOST,
        port: int = DEFAULT_PORT,
        status_provider: Optional[Callable[[], dict[str, Any]]] = None,
        settings_store: GodotSettingsStore | None = None,
        capability_executor: SafeCapabilityExecutor | None = None,
        agent_token: str | None = None,
        agent_voice: bool = True,
        agent_mode: bool = True,
        platform_controls: bool = False,
    ) -> None:
        if host not in {"127.0.0.1", "localhost"}:
            raise ValueError("godot_ipc_must_bind_localhost")
        self.event_bus = event_bus
        self.host = "127.0.0.1" if host == "localhost" else host
        self.port = int(port)
        self.status_provider = status_provider
        self._server: Optional[_GodotTcpServer] = None
        self._thread: Optional[threading.Thread] = None
        self._clients: set[_GodotIpcHandler] = set()
        self._lock = threading.Lock()
        self._running = False
        self.settings_store = settings_store or GodotSettingsStore()
        self.capability_executor = capability_executor or SafeCapabilityExecutor(event_bus=event_bus)
        self._agent_token = agent_token
        self._platform_controls = platform_controls
        self._agent_client: _GodotIpcHandler | None = None
        self._agent = None
        self._renderer_session = None
        if agent_token is not None and agent_mode:
            from nucleo.ui.agent_session import AgentSession

            self._agent = AgentSession(
                self._publish_agent, voice_enabled=agent_voice, platform_controls=platform_controls,
            )
        self.activity_tracker = ActivityStateTracker()
        self._last_activity_broadcast = 0.0
        self._last_high_rate_broadcast: dict[str, float] = {}
        self._high_rate_interval = 1.0 / 60.0
        self._error_dedup: dict[tuple[str, str], tuple[int, float]] = {}
        self._error_dedup_interval = 5.0
        self._event_counts: Counter[str] = Counter()
        self._outbound_counts: Counter[str] = Counter()
        self._inbound_counts: Counter[str] = Counter()
        self._recent_ipc: deque[dict[str, Any]] = deque(maxlen=50)

    @property
    def is_running(self) -> bool:
        return self._running

    @property
    def address(self) -> tuple[str, int]:
        if self._server:
            host, port = self._server.server_address[:2]
            return str(host), int(port)
        return self.host, self.port

    def start(self) -> tuple[str, int]:
        if self._running:
            return self.address
        self._server = _GodotTcpServer((self.host, self.port), _GodotIpcHandler, self)
        self._thread = threading.Thread(target=self._server.serve_forever, name="GodotIpcServer", daemon=True)
        self._thread.start()
        self.event_bus.suscribir("*", self._on_bus_event)
        self._running = True
        return self.address

    def stop(self) -> None:
        if not self._running:
            if self._agent:
                self._agent.close()
            return
        try:
            self.event_bus.desuscribir("*", self._on_bus_event)
        except Exception:
            pass
        if self._server:
            self._server.shutdown()
            with self._lock:
                clients = list(self._clients)
            for client in clients:
                try:
                    client.request.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass
            self._server.server_close()
        if self._thread:
            self._thread.join(timeout=2.0)
        with self._lock:
            self._clients.clear()
        self._server = None
        self._thread = None
        self._running = False
        if self._renderer_session:
            self._renderer_session.close()
            self._renderer_session = None
        self._agent_client = None
        if self._agent:
            self._agent.close()

    def broadcast(self, message: GodotIpcMessage | dict[str, Any]) -> None:
        msg = message if isinstance(message, GodotIpcMessage) else validate_message(message, inbound=False)
        payload = encode_message(msg)
        with self._lock:
            self._outbound_counts[msg.type] += 1
            self._recent_ipc.append({"direction": "out", "type": msg.type, "timestamp": round(time.time(), 3)})
            clients = [self._agent_client]
        for client in clients:
            if client is not None:
                self._write(client, payload)

    def _write(self, handler: _GodotIpcHandler, payload: bytes) -> None:
        try:
            with handler.write_lock:
                handler.wfile.write(payload)
        except OSError:
            try:
                handler.request.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass

    def _publish_agent(self, snapshot: dict) -> None:
        client = self._agent_client
        if client is not None:
            self._send_to_handler(client, GodotIpcMessage("agent_snapshot", snapshot))

    def tick_agent(self) -> None:
        if self._agent:
            self._agent.tick()

    def handle_command(self, message: GodotIpcMessage, source: _GodotIpcHandler | None = None) -> None:
        validate_message(message.as_dict(), inbound=True)
        if message.type == "agent_attach":
            if source is None or not self._agent_token or not hmac.compare_digest(message.payload["token"], self._agent_token):
                raise GodotIpcProtocolError("unauthorized_renderer")
            with self._lock:
                if self._agent_client is source:
                    return
                if self._agent_client is not None:
                    raise GodotIpcProtocolError("renderer_already_connected")
                self._agent_client = source
                self._renderer_session = ToolSession("local_desktop_user") if not self._agent else None
            if self._agent:
                self._agent.set_voice_allowed(not self.settings_store.load().mic_muted)
                self._agent.connect()
            self.send_status_bundle(source)
            return
        if message.type != "request_status" and (source is None or source is not self._agent_client):
            raise GodotIpcProtocolError("unauthorized_renderer")
        if message.type in AGENT_COMMANDS:
            if self._agent:
                self._agent.submit(message.type, message.payload)
            return
        if self._agent and message.type == "activar_escucha":
            self._agent.submit("agent_listen", {})
            return
        if self._agent and message.type == "invoke_capability" and self._agent.blocks_tools:
            raise GodotIpcProtocolError("interaction_busy")
        with self._lock:
            self._inbound_counts[message.type] += 1
            self._recent_ipc.append({"direction": "in", "type": message.type, "timestamp": round(time.time(), 3)})
        if message.type != "request_status":
            self.event_bus.emitir("ui.godot.command", {"command": message.type})
        if message.type == "request_status":
            if source is not None:
                self.send_status_bundle(source)
            else:
                self.broadcast_status_bundle()
        elif message.type == "activar_escucha":
            self._handle_activar_escucha()
        elif message.type == "toggle_mic":
            current = self.settings_store.load()
            settings = self.settings_store.update("mic_muted", not current.mic_muted)
            if self._agent:
                self._agent.set_voice_allowed(not settings.mic_muted)
            self.event_bus.emitir("ui.godot.setting_requested", {"key": "mic_muted", "value": settings.mic_muted})
            self.broadcast(GodotIpcMessage("settings_snapshot", settings.as_dict()))
            self.broadcast(GodotIpcMessage("status_snapshot", self.status_snapshot()))
        elif message.type == "toggle_wake":
            current = self.settings_store.load()
            settings = self.settings_store.update("wake_enabled", not current.wake_enabled)
            self.event_bus.emitir("ui.godot.setting_requested", {"key": "wake_enabled", "value": settings.wake_enabled})
            self.broadcast(GodotIpcMessage("settings_snapshot", settings.as_dict()))
            self.broadcast(GodotIpcMessage("status_snapshot", self.status_snapshot()))
        elif message.type == "set_setting":
            self._handle_set_setting(message.payload)
        elif message.type == "invoke_capability":
            capability_id = str(message.payload.get("capability_id", ""))
            if self._platform_controls and self._agent:
                if not capability_id.startswith("OPEN_APP:"):
                    raise GodotIpcProtocolError("capability_not_available")
                args = json.dumps({"app_id": capability_id.removeprefix("OPEN_APP:")})
                self._agent.submit("agent_input", {"text": "herramienta apps.open " + args})
                return
            session = self._agent.tool_session if self._agent else self._renderer_session
            result = self.capability_executor.execute(capability_id, message.payload, session=session)
            self.broadcast(GodotIpcMessage("capability_result", result))
        elif message.type in {"open_settings", "expand_widget", "collapse_widget", "hide_widget", "show_widget", "restart_ui", "exit_jarvis"}:
            ui_type = {
                "open_settings": "ui_expand",
                "expand_widget": "ui_expand",
                "collapse_widget": "ui_collapse",
                "hide_widget": "ui_hide",
                "show_widget": "ui_show",
                "exit_jarvis": "ui_exit",
                "restart_ui": "ui_show",
            }.get(message.type, "ui_show")
            self.broadcast(GodotIpcMessage(ui_type, {}))

    def _handle_activar_escucha(self) -> None:
        try:
            from nucleo.cerebro import activar_sesion
            activar_sesion()
            self.broadcast(GodotIpcMessage("capability_result", {"capability_id": "ACTIVAR_ESCUCHA", "label": "Hablar", "status": "accepted", "reason": "escucha_activada"}))
        except Exception:
            self.broadcast(GodotIpcMessage("error", {"error": "No pude activar la escucha."}))

    def broadcast_status_bundle(self) -> None:
        self.broadcast(GodotIpcMessage("status_snapshot", self.status_snapshot()))
        self.broadcast(GodotIpcMessage("settings_snapshot", self.settings_store.load().as_dict()))
        self.broadcast(GodotIpcMessage("command_catalog", {"capabilities": self._catalog()}))
        self.broadcast(GodotIpcMessage("activity_state", self.activity_tracker.state.as_dict()))

    def send_status_bundle(self, handler: _GodotIpcHandler) -> None:
        self._send_to_handler(handler, GodotIpcMessage("status_snapshot", self.status_snapshot()))
        if handler is not self._agent_client:
            return
        self._send_to_handler(handler, GodotIpcMessage("settings_snapshot", self.settings_store.load().as_dict()))
        self._send_to_handler(handler, GodotIpcMessage("command_catalog", {"capabilities": self._catalog()}))
        self._send_to_handler(handler, GodotIpcMessage("activity_state", self.activity_tracker.state.as_dict()))

    @staticmethod
    def _public_capability(record) -> dict:
        data = record.as_dict()
        data.pop("command", None)
        return data

    def _catalog(self) -> list[dict]:
        if not self._platform_controls:
            return [self._public_capability(record) for record in self.capability_executor.catalog()]
        import platform
        from nucleo.platform_tools.windows import WindowsBackend

        if platform.system() != "Windows":
            return []
        return [{"id": f"OPEN_APP:{key}", "label": label, "category": "apps", "status": "available",
                 "action": "OPEN_APP", "safe": True, "requires_confirmation": False, "aliases": [label]}
                for key, (label, _) in WindowsBackend._apps().items()]

    def status_snapshot(self) -> dict[str, Any]:
        settings = self.settings_store.load()
        base = {
            "state": "IDLE",
            "mic_muted": settings.mic_muted,
            "wake_enabled": settings.wake_enabled,
            "audio_intensity": 0.0,
            "active_model": "runtime",
            "latency_ms": 0.0,
            "connection": "local",
            "renderer": "godot_primary",
            "application_name": "JARVIS",
        }
        if self.status_provider:
            base.update(dict(self.status_provider() or {}))
        return base

    def _handle_set_setting(self, payload: dict[str, Any]) -> None:
        key = str(payload.get("key", ""))
        try:
            settings = self.settings_store.update(key, payload.get("value"))
        except ValueError:
            self.broadcast(GodotIpcMessage("error", {"error": "Ajuste inválido."}))
            return
        if self._agent and key == "mic_muted":
            self._agent.set_voice_allowed(not settings.mic_muted)
        self.event_bus.emitir("ui.godot.setting_requested", {"key": key, "value": getattr(settings, key)})
        self.broadcast(GodotIpcMessage("settings_changed", {"key": key, "value": getattr(settings, key)}))
        self.broadcast(GodotIpcMessage("settings_snapshot", settings.as_dict()))

    def _on_bus_event(self, event_name: str, data: dict[str, Any]) -> None:
        now = time.monotonic()
        with self._lock:
            self._event_counts[event_name] += 1
        if event_name == "ui.godot.command":
            return
        if event_name in {Eventos.ERROR, "jarvis.error", "wake.error", "audio.error"}:
            dedup_key = (event_name, "runtime_error")
            count, last_sent = self._error_dedup.get(dedup_key, (0, 0.0))
            count += 1
            if count > 1 and now - last_sent < self._error_dedup_interval:
                self._error_dedup[dedup_key] = (count, last_sent)
                return
            if count > 1:
                data = dict(data)
                data["repeat_count"] = count
            self._error_dedup[dedup_key] = (count, now)
        activity = self.activity_tracker.apply_event(event_name, data)
        high_rate_event = event_name in {Eventos.AUDIO_LEVEL, "jarvis.audio_level", "wake.score", "wake.rejected", "tts.level", "jarvis.tts_level"}
        should_send_raw = True
        if high_rate_event:
            last_raw = self._last_high_rate_broadcast.get(event_name, 0.0)
            should_send_raw = now - last_raw >= self._high_rate_interval
            if should_send_raw:
                self._last_high_rate_broadcast[event_name] = now
        if should_send_raw:
            for message in event_to_messages(event_name, data):
                self.broadcast(message)
        if not high_rate_event or now - self._last_activity_broadcast >= 0.08:
            self._last_activity_broadcast = now
            self.broadcast(GodotIpcMessage("activity_state", activity.as_dict()))

    def _register_client(self, handler: _GodotIpcHandler) -> None:
        with self._lock:
            self._clients.add(handler)

    def _unregister_client(self, handler: _GodotIpcHandler) -> None:
        if self._agent and handler is self._agent_client:
            self._agent.disconnect()
        with self._lock:
            self._clients.discard(handler)
            if handler is self._agent_client:
                if self._renderer_session:
                    self._renderer_session.close()
                self._renderer_session = None
                self._agent_client = None

    def diagnostics_snapshot(self) -> dict[str, Any]:
        with self._lock:
            return {
                "clients": len(self._clients),
                "event_counts": dict(self._event_counts),
                "outbound_counts": dict(self._outbound_counts),
                "inbound_counts": dict(self._inbound_counts),
                "recent_ipc": list(self._recent_ipc),
                "activity_state": self.activity_tracker.state.as_dict(),
                "error_dedup": {f"{key[0]}:{key[1]}": {"count": value[0], "last_sent_monotonic": value[1]} for key, value in self._error_dedup.items()},
            }

    def _send_to_handler(self, handler: _GodotIpcHandler, message: GodotIpcMessage) -> None:
        with self._lock:
            self._outbound_counts[message.type] += 1
            self._recent_ipc.append({"direction": "out", "type": message.type, "timestamp": round(time.time(), 3)})
        self._write(handler, encode_message(message))


class GodotRendererLauncher:
    """Starts the Godot renderer as a separate process when requested."""

    def __init__(self, project_dir: str | None = None, godot_binary: str = "godot", rendering_method: str | None = None) -> None:
        from pathlib import Path
        self.project_dir = Path(project_dir or Path(__file__).resolve().parents[2] / "interface" / "godot")
        self.godot_binary = godot_binary
        self.rendering_method = rendering_method

    def command(self, *, port: int = DEFAULT_PORT, demo: bool = False, mode: str | None = None) -> list[str]:
        cmd = [self.godot_binary]
        if self.rendering_method:
            cmd.extend(["--rendering-method", self.rendering_method])
        cmd.extend(["--path", str(self.project_dir), "--", "--ipc-host", DEFAULT_HOST, "--ipc-port", str(port)])
        if demo:
            cmd.append("--demo")
        if mode:
            cmd.extend(["--mode", mode.upper()])
        return cmd
