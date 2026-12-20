from __future__ import annotations

import json
import time
import shutil
import socket
import subprocess
from pathlib import Path
import importlib.util


import pytest

from eventos.bus import EventBus
from nucleo.tool_policy import ToolSession
from nucleo.ui.godot_capabilities import CapabilityRecord, SafeCapabilityExecutor
from nucleo.ui.godot_settings import GodotSettingsStore
from nucleo.ui.godot_ipc import (
    PROTOCOL_VERSION,
    GodotIpcMessage,
    GodotIpcProtocolError,
    GodotIpcServer,
    decode_message,
    encode_message,
    event_to_messages,
    validate_message,
)


TEST_TOKEN = "a" * 64


def _renderer_server(**kwargs):
    return GodotIpcServer(agent_token=TEST_TOKEN, agent_mode=False, **kwargs)


def _attach(sock):
    message = {"version": 1, "type": "agent_attach", "payload": {"token": TEST_TOKEN}}
    sock.sendall((json.dumps(message) + "\n").encode())


def _recv_json(reader) -> dict:
    line = reader.readline()
    assert line
    if isinstance(line, bytes):
        line = line.decode("utf-8")
    return json.loads(line)


def _recv_type(reader, message_type: str) -> dict:
    for _ in range(20):
        msg = _recv_json(reader)
        if msg["type"] == message_type:
            return msg
    raise AssertionError(f"message type not received: {message_type}")


def test_godot_ipc_message_validation_roundtrip():
    encoded = encode_message(GodotIpcMessage("state_changed", {"state": "LISTENING"}))
    decoded = decode_message(encoded.strip(), inbound=False)

    assert decoded.version == PROTOCOL_VERSION
    assert decoded.type == "state_changed"
    assert decoded.payload["state"] == "LISTENING"


def test_godot_ipc_rejects_invalid_messages():
    with pytest.raises(GodotIpcProtocolError):
        validate_message({"version": 999, "type": "state_changed", "payload": {}}, inbound=False)
    with pytest.raises(GodotIpcProtocolError):
        validate_message({"version": 1, "type": "shell", "payload": {}}, inbound=True)
    with pytest.raises(GodotIpcProtocolError):
        validate_message({"version": 1, "type": "toggle_mic", "payload": []}, inbound=True)


def test_eventbus_events_translate_to_godot_protocol():
    wake = event_to_messages("wake.detected", {"score": 0.8})
    audio = event_to_messages("jarvis.audio_level", {"nivel": 0.42})

    assert any(msg.type == "state_changed" and msg.payload["state"] == "WAKE" for msg in wake)
    assert any(msg.type == "wake_detected" for msg in wake)
    assert audio[0].type == "audio_level"
    assert audio[0].payload["audio_intensity"] == pytest.approx(0.42)


def test_server_binds_only_localhost_and_sends_hello():
    server = _renderer_server(event_bus=EventBus(), port=0)
    host, port = server.start()
    try:
        assert host == "127.0.0.1"
        with socket.create_connection((host, port), timeout=2) as sock:
            sock.settimeout(2)
            reader = sock.makefile("r", encoding="utf-8")
            hello = _recv_json(reader)
        assert hello["type"] == "hello"
        assert hello["payload"]["connection"] == "local"
    finally:
        server.stop()


def test_server_rejects_non_localhost_bind():
    with pytest.raises(ValueError):
        GodotIpcServer(host="0.0.0.0")


def test_running_server_owns_port_and_stop_releases_it():
    first = _renderer_server(event_bus=EventBus(), port=0)
    host, port = first.start()
    second = _renderer_server(event_bus=EventBus(), host=host, port=port)
    try:
        with pytest.raises(OSError):
            second.start()
        with socket.create_connection((host, port), timeout=2) as client:
            with client.makefile("rb") as reader:
                assert _recv_json(reader)["type"] == "hello"
    finally:
        first.stop()
        second.stop()
    try:
        assert second.start() == (host, port)
    finally:
        second.stop()


def test_server_broadcasts_audio_and_state_messages():
    bus = EventBus()
    server = _renderer_server(event_bus=bus, port=0)
    host, port = server.start()
    try:
        with socket.create_connection((host, port), timeout=2) as sock:
            sock.settimeout(2)
            reader = sock.makefile("r", encoding="utf-8")
            _recv_json(reader)
            _attach(sock)
            _recv_type(reader, "command_catalog")
            bus.emitir("jarvis.audio_level", {"nivel": 0.61})
            msg = _recv_type(reader, "audio_level")
            assert msg["type"] == "audio_level"
            assert msg["payload"]["audio_intensity"] == pytest.approx(0.61)
            bus.emitir("jarvis.intencion", {"label": "voice"})
            state = _recv_type(reader, "state_changed")
            assert state["type"] == "state_changed"
            assert state["payload"]["state"] == "THINKING"
    finally:
        server.stop()


def test_server_accepts_reconnects():
    server = _renderer_server(event_bus=EventBus(), port=0)
    host, port = server.start()
    try:
        for _ in range(2):
            with socket.create_connection((host, port), timeout=2) as sock:
                sock.settimeout(2)
                reader = sock.makefile("r", encoding="utf-8")
                assert _recv_json(reader)["type"] == "hello"
    finally:
        server.stop()


def test_godot_command_emits_python_event():
    bus = EventBus()
    seen = []
    bus.suscribir("ui.godot.command", lambda event, data: seen.append(data))
    server = _renderer_server(event_bus=bus, port=0)
    host, port = server.start()
    try:
        with socket.create_connection((host, port), timeout=2) as sock:
            sock.settimeout(2)
            reader = sock.makefile("r", encoding="utf-8")
            _recv_json(reader)
            _attach(sock)
            command = {"version": 1, "type": "toggle_mic", "payload": {}}
            sock.sendall((json.dumps(command) + "\n").encode("utf-8"))
            deadline = time.monotonic() + 1.0
            while not seen and time.monotonic() < deadline:
                time.sleep(0.01)
        assert seen
        assert seen[0]["command"] == "toggle_mic"
    finally:
        server.stop()


def test_godot_renderer_sources_do_not_open_microphone_or_train():
    source = "\n".join(path.read_text(encoding="utf-8") for path in Path("interface/godot").rglob("*.gd"))
    forbidden = ["AudioStreamMicrophone", "AudioEffectRecord", "capture", "record_bus", "fit(", "retrain", "promote", "set_active_model"]
    assert not any(token in source for token in forbidden)


def test_godot_project_loads_headless_when_binary_available():
    godot = shutil.which("godot")
    if not godot:
        pytest.skip("godot binary unavailable")
    result = subprocess.run(
        [godot, "--headless", "--path", "interface/godot", "--quit-after", "5", "--", "--demo"],
        cwd=Path.cwd(),
        text=True,
        capture_output=True,
        timeout=8,
    )
    assert result.returncode == 0
    assert "SCRIPT ERROR" not in result.stdout + result.stderr


class _FakeCapabilityExecutor:
    def __init__(self):
        self.executed = []

    def catalog(self):
        return [
            CapabilityRecord("OPEN_APP:terminal", "Terminal", "system_safe", "available", "OPEN_APP", command=["/usr/bin/terminal"]),
            CapabilityRecord("VOICE_QUICK_CHECK", "Prueba rapida", "jarvis", "not_configured", "VOICE_QUICK_CHECK"),
        ]

    def execute(self, capability_id, payload=None, *, session=None):
        assert session is not None and session.active
        self.executed.append((capability_id, payload or {}))
        return {"capability_id": capability_id, "label": capability_id, "status": "accepted", "reason": "test"}


def test_settings_snapshot_and_set_setting_persist(tmp_path):
    store = GodotSettingsStore(tmp_path / "settings.json")
    server = _renderer_server(event_bus=EventBus(), port=0, settings_store=store, capability_executor=_FakeCapabilityExecutor())
    host, port = server.start()
    try:
        with socket.create_connection((host, port), timeout=2) as sock:
            sock.settimeout(2)
            reader = sock.makefile("r", encoding="utf-8")
            assert _recv_json(reader)["type"] == "hello"
            _attach(sock)
            settings = _recv_type(reader, "settings_snapshot")
            assert settings["payload"]["theme"] == "OBSIDIAN ELECTRIC"
            command = {"version": 1, "type": "set_setting", "payload": {"key": "effect_intensity", "value": 2.0}}
            sock.sendall((json.dumps(command) + "\n").encode("utf-8"))
            changed = _recv_type(reader, "settings_changed")
            assert changed["payload"]["value"] == pytest.approx(1.0)
        assert store.load().effect_intensity == pytest.approx(1.0)
    finally:
        server.stop()


def test_command_catalog_and_capability_result_are_ipc_messages():
    executor = _FakeCapabilityExecutor()
    server = _renderer_server(event_bus=EventBus(), port=0, capability_executor=executor)
    host, port = server.start()
    try:
        with socket.create_connection((host, port), timeout=2) as sock:
            sock.settimeout(2)
            reader = sock.makefile("r", encoding="utf-8")
            _recv_json(reader)
            _attach(sock)
            request = {"version": 1, "type": "request_status", "payload": {}}
            sock.sendall((json.dumps(request) + "\n").encode("utf-8"))
            catalog = _recv_type(reader, "command_catalog")
            assert catalog["payload"]["capabilities"][0]["id"] == "OPEN_APP:terminal"
            invoke = {"version": 1, "type": "invoke_capability", "payload": {"capability_id": "OPEN_APP:terminal"}}
            sock.sendall((json.dumps(invoke) + "\n").encode("utf-8"))
            result = _recv_type(reader, "capability_result")
            assert result["payload"]["status"] == "accepted"
        assert executor.executed[0][0] == "OPEN_APP:terminal"
    finally:
        server.stop()


def test_activity_state_tracks_simultaneous_public_activity():
    bus = EventBus()
    server = _renderer_server(event_bus=bus, port=0, capability_executor=_FakeCapabilityExecutor())
    host, port = server.start()
    try:
        with socket.create_connection((host, port), timeout=2) as sock:
            sock.settimeout(2)
            reader = sock.makefile("r", encoding="utf-8")
            _recv_json(reader)
            _attach(sock)
            _recv_type(reader, "settings_snapshot")
            _recv_type(reader, "activity_state")
            bus.emitir("voice.started", {})
            msg = _recv_type(reader, "activity_state")
            assert msg["payload"]["listening_intensity"] == pytest.approx(1.0)
            bus.emitir("memory.search", {})
            msg = _recv_type(reader, "activity_state")
            assert msg["payload"]["memory_activity"] == pytest.approx(1.0)
            assert msg["payload"]["listening_intensity"] > 0.0
    finally:
        server.stop()


def test_ui_window_commands_are_broadcast():
    server = _renderer_server(event_bus=EventBus(), port=0, capability_executor=_FakeCapabilityExecutor())
    host, port = server.start()
    try:
        with socket.create_connection((host, port), timeout=2) as sock:
            sock.settimeout(2)
            reader = sock.makefile("r", encoding="utf-8")
            _recv_json(reader)
            _attach(sock)
            command = {"version": 1, "type": "hide_widget", "payload": {}}
            sock.sendall((json.dumps(command) + "\n").encode("utf-8"))
            msg = _recv_type(reader, "ui_hide")
            assert msg["type"] == "ui_hide"
    finally:
        server.stop()


def test_safe_capability_executor_uses_argument_list_and_no_shell():
    calls = []

    class Inventory:
        def catalog(self):
            return [CapabilityRecord("OPEN_APP:test", "Test", "apps", "available", "OPEN_APP", command=["/bin/echo", "ok"])]

    executor = SafeCapabilityExecutor(inventory=Inventory(), event_bus=EventBus(), launcher=lambda cmd: calls.append(cmd))
    result = executor.execute("OPEN_APP:test", session=ToolSession("fixture"))

    assert result["status"] == "accepted"
    assert calls == [["/bin/echo", "ok"]]


def test_install_script_writes_local_launcher_and_desktop_entry(tmp_path):
    spec = importlib.util.spec_from_file_location("install_jarvis_app", Path("scripts/install_jarvis_app.py"))
    module = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(module)

    result = module.install(home=tmp_path)

    launcher = Path(result["launcher"])
    desktop = Path(result["desktop"])
    assert launcher.name == "jarvis"
    assert launcher.exists()
    assert desktop.read_text(encoding="utf-8").splitlines()[2] == "Name=JARVIS"
    assert "run_godot_ui.py" in launcher.read_text(encoding="utf-8")
    assert not (tmp_path / ".config" / "autostart").exists()



def test_activar_escucha_command_is_allowed_and_emits_result(monkeypatch):
    import types
    import sys

    called = []
    fake = types.ModuleType("nucleo.cerebro")
    fake.activar_sesion = lambda: called.append(True)
    monkeypatch.setitem(sys.modules, "nucleo.cerebro", fake)

    server = _renderer_server(event_bus=EventBus(), port=0, capability_executor=_FakeCapabilityExecutor())
    host, port = server.start()
    try:
        with socket.create_connection((host, port), timeout=2) as sock:
            sock.settimeout(2)
            reader = sock.makefile("r", encoding="utf-8")
            _recv_json(reader)
            _attach(sock)
            command = {"version": 1, "type": "activar_escucha", "payload": {}}
            sock.sendall((json.dumps(command) + "\n").encode("utf-8"))
            result = _recv_type(reader, "capability_result")
            assert result["payload"]["capability_id"] == "ACTIVAR_ESCUCHA"
            assert result["payload"]["status"] == "accepted"
        assert called == [True]
    finally:
        server.stop()


def test_toggle_wake_and_mic_persist_settings(tmp_path):
    store = GodotSettingsStore(tmp_path / "settings.json")
    server = _renderer_server(event_bus=EventBus(), port=0, settings_store=store, capability_executor=_FakeCapabilityExecutor())
    host, port = server.start()
    try:
        with socket.create_connection((host, port), timeout=2) as sock:
            sock.settimeout(2)
            reader = sock.makefile("r", encoding="utf-8")
            _recv_json(reader)
            _attach(sock)
            _recv_type(reader, "settings_snapshot")
            _recv_type(reader, "activity_state")
            sock.sendall((json.dumps({"version": 1, "type": "toggle_wake", "payload": {}}) + "\n").encode("utf-8"))
            snapshot = _recv_type(reader, "settings_snapshot")
            assert snapshot["payload"]["wake_enabled"] is False
            sock.sendall((json.dumps({"version": 1, "type": "toggle_mic", "payload": {}}) + "\n").encode("utf-8"))
            snapshot = _recv_type(reader, "settings_snapshot")
            assert snapshot["payload"]["mic_muted"] is True
        loaded = store.load()
        assert loaded.wake_enabled is False
        assert loaded.mic_muted is True
    finally:
        server.stop()



def test_ipc_throttles_high_rate_visual_events():
    server = _renderer_server(event_bus=EventBus(), port=0, capability_executor=_FakeCapabilityExecutor())
    sent = []
    server.broadcast = lambda message: sent.append(message.type if hasattr(message, "type") else message["type"])

    for idx in range(30):
        server._on_bus_event("tts.level", {"level": idx / 30.0})

    assert sent.count("tts_level") <= 1
    assert sent.count("activity_state") <= 1


def test_start_python_runtime_starts_audio_engine_before_monitor(monkeypatch):
    import sys
    import types
    import scripts.run_godot_ui as launcher

    calls = []

    main_mod = types.ModuleType("main")
    main_mod.configurar_logging = lambda: calls.append("logging")
    cerebro_mod = types.ModuleType("nucleo.cerebro")
    cerebro_mod.inicializar = lambda: calls.append("inicializar")
    cerebro_mod.procesar_comando = lambda texto: calls.append(f"procesar:{texto}")
    cerebro_mod.sesion_activa = lambda: False

    class FakeAudioEngine:
        is_running = False
        last_capture_error = ""
        sample_rate_negotiation = {"attempts": []}
        def start(self):
            calls.append("audio_engine.start")
            self.is_running = True
            return True
        def stop(self):
            calls.append("audio_engine.stop")

    audio_mod = types.ModuleType("nucleo.audio.engine")
    audio_mod.audio_engine = FakeAudioEngine()

    class FakeMonitor:
        def iniciar(self): calls.append("monitor.iniciar")
        def detener(self): calls.append("monitor.detener")

    monitor_mod = types.ModuleType("nucleo.monitor_audio")
    monitor_mod.monitor_audio = FakeMonitor()

    class FakeListener:
        def iniciar(self, cb): calls.append("listener.iniciar")
        def detener(self): calls.append("listener.detener")

    listener_mod = types.ModuleType("nucleo.listener_voz")
    listener_mod.listener_voz = FakeListener()
    voz_mod = types.ModuleType("nucleo.voz")
    voz_mod.detener_tts = lambda: calls.append("detener_tts")

    monkeypatch.setitem(sys.modules, "main", main_mod)
    monkeypatch.setitem(sys.modules, "nucleo.cerebro", cerebro_mod)
    monkeypatch.setitem(sys.modules, "nucleo.audio.engine", audio_mod)
    monkeypatch.setitem(sys.modules, "nucleo.monitor_audio", monitor_mod)
    monkeypatch.setitem(sys.modules, "nucleo.listener_voz", listener_mod)
    monkeypatch.setitem(sys.modules, "nucleo.voz", voz_mod)

    runtime = launcher.start_python_runtime()
    assert calls.index("audio_engine.start") < calls.index("monitor.iniciar")
    assert calls.index("audio_engine.start") < calls.index("listener.iniciar")
    runtime.stop()
    assert "audio_engine.stop" in calls



def test_ipc_deduplicates_repeated_audio_errors():
    from eventos.bus import Eventos

    server = _renderer_server(event_bus=EventBus(), port=0, capability_executor=_FakeCapabilityExecutor())
    sent = []
    server.broadcast = lambda message: sent.append(message.type if hasattr(message, "type") else message["type"])

    for _ in range(20):
        server._on_bus_event(Eventos.ERROR, {"mensaje": "Micrófono no disponible"})

    assert sent.count("state_changed") == 1
    assert sent.count("error") == 1



def test_desktop_capability_whatsapp_aliases_and_label(tmp_path):
    from nucleo.ui.godot_capabilities import ApplicationInventory

    desktop_dir = tmp_path / "applications"
    desktop_dir.mkdir()
    (desktop_dir / "whatsapp.desktop").write_text(
        "[Desktop Entry]\nName=WhatsApp\nExec=google-chrome --app=https://web.whatsapp.com %U\nType=Application\nCategories=Network;\n",
        encoding="utf-8",
    )

    catalog = ApplicationInventory(desktop_dirs=[desktop_dir], which=lambda _name: None).catalog()
    whatsapp = next(item for item in catalog if item.id == "OPEN_APP:whatsapp")

    assert whatsapp.label == "WhatsApp"
    assert whatsapp.status == "available"
    assert "whatsapp" in whatsapp.aliases
    assert all("%U" not in part for part in whatsapp.command)



def test_ipc_diagnostics_snapshot_tracks_counts_and_recent_messages():
    bus = EventBus()
    server = _renderer_server(event_bus=bus, port=0, capability_executor=_FakeCapabilityExecutor())

    server._on_bus_event("jarvis.intencion", {"intencion": "HORA"})
    server._on_bus_event("jarvis.audio_level", {"nivel": 0.2})
    snap = server.diagnostics_snapshot()

    assert snap["event_counts"]["jarvis.intencion"] == 1
    assert snap["event_counts"]["jarvis.audio_level"] == 1
    assert snap["recent_ipc"]
    assert snap["clients"] == 0
