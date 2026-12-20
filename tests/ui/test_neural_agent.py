"""Regression coverage for explicit desktop requests and connection-owned turns."""

import json
import socket
import time
from contextlib import closing
from unittest.mock import Mock

import pytest

from nucleo.conversacion import gestor_conversacion
from nucleo.ui.godot_ipc import GodotIpcServer, GodotIpcProtocolError, validate_message
from nucleo.ui.godot_settings import GodotSettingsStore


TOKEN = "a" * 64


def send(connection, command, **payload):
    connection.sendall((json.dumps({"version": 1, "type": command, "payload": payload}) + "\n").encode())


def until(stream, kind, predicate=lambda _: True):
    while line := stream.readline():
        record = json.loads(line)
        if record["type"] == kind and predicate(record["payload"]):
            return record["payload"]
    raise AssertionError(f"Missing IPC event: {kind}")


@pytest.fixture
def agent_server(tmp_path, monkeypatch):
    gestor_conversacion.limpiar()
    monkeypatch.setattr("nucleo.cerebro.resolver_alias", lambda text: None)
    monkeypatch.setattr("nucleo.cerebro.guardar_interaccion", Mock())
    power = Mock(return_value=(True, ""))
    monkeypatch.setattr("plugins.linux._ejecutar", power)
    server = GodotIpcServer(port=0, agent_token=TOKEN, agent_voice=False, settings_store=GodotSettingsStore(tmp_path / "ui.json"))
    server.start()
    try:
        yield server, power
    finally:
        server.stop()
        gestor_conversacion.limpiar()


def connect(server):
    return socket.create_connection(server.address, timeout=4)


def attach(connection, stream):
    send(connection, "agent_attach", token=TOKEN)
    return until(stream, "agent_snapshot")


def finish(stream):
    return until(stream, "agent_snapshot", lambda p: not p["busy"])


@pytest.mark.parametrize("command,payload", [
    ("agent_input", {"text": " "}),
    ("agent_input", {"text": "a" * 501}),
    ("agent_input", {"text": "a\nb"}),
    ("agent_decide", {"id": "1", "confirmed": "false"}),
    ("agent_listen", {"device": "other"}),
])
def test_invalid_agent_payload(command, payload):
    with pytest.raises(GodotIpcProtocolError, match="invalid_agent_payload"):
        validate_message({"version": 1, "type": command, "payload": payload}, inbound=True)


def test_agent_input_requires_renderer_and_preserves_deterministic_pipeline(agent_server):
    server, power = agent_server
    with closing(connect(server)) as owner, owner.makefile("rb") as stream:
        send(owner, "agent_attach", token="b" * 64)
        assert until(stream, "error")["error"] == "unauthorized_renderer"
        with closing(connect(server)) as observer, observer.makefile("rb") as untrusted:
            send(observer, "agent_input", text="apaga el sistema")
            send(observer, "request_status")
            until(untrusted, "status_snapshot")
            assert attach(owner, stream)["microphone_open"] is False
            send(owner, "agent_listen")
            send(owner, "agent_input", text="2 + 2")
            result = finish(stream)
            assert "4" in result["response"]
            assert not result["microphone_open"]
            power.assert_not_called()


def test_agent_confirmation_rejects_cancelled_and_replaced_ids(agent_server):
    server, power = agent_server
    with closing(connect(server)) as owner, owner.makefile("rb") as stream:
        attach(owner, stream)
        send(owner, "agent_input", text="apaga el sistema")
        first = finish(stream)["confirmation_id"]
        assert first
        send(owner, "agent_decide", id=first, confirmed=False)
        assert "cancel" in finish(stream)["response"].lower()
        send(owner, "agent_input", text="reinicia el sistema")
        second = finish(stream)["confirmation_id"]
        assert second and second != first
        send(owner, "agent_decide", id=first, confirmed=True)
        assert finish(stream)["confirmation_id"] == second
        power.assert_not_called()
        send(owner, "agent_decide", id=second, confirmed=True)
        assert not finish(stream)["confirmation_id"]
        power.assert_called_once_with(["reboot"])
        send(owner, "agent_decide", id=second, confirmed=True)
        assert not finish(stream)["confirmation_id"]
        power.assert_called_once()


def test_reconnect_requires_new_confirmation(agent_server):
    server, power = agent_server
    with closing(connect(server)) as owner, owner.makefile("rb") as stream:
        attach(owner, stream)
        send(owner, "agent_input", text="apaga el sistema")
        stale = finish(stream)["confirmation_id"]
        assert stale
    until_time = time.monotonic() + 2
    while server._agent_client is not None and time.monotonic() < until_time:
        time.sleep(0.01)
    with closing(connect(server)) as replacement, replacement.makefile("rb") as stream:
        assert attach(replacement, stream)["confirmation_id"] == ""
        send(replacement, "agent_decide", id=stale, confirmed=True)
        assert finish(stream)["confirmation_id"] == ""
        send(replacement, "agent_input", text="apaga el sistema")
        assert finish(stream)["confirmation_id"] not in {"", stale}
        power.assert_not_called()


def test_godot_agent_transitions():
    import shutil
    import subprocess

    godot = shutil.which("godot")
    if not godot:
        pytest.skip("Godot no está en PATH")
    result = subprocess.run(
        [godot, "--headless", "--path", "interface/godot",
         "--script", "res://tests_or_debug/test_agent_transitions.gd"],
        capture_output=True, text=True, timeout=15,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "NEURAL_AGENT_TRANSITIONS_OK=" in result.stdout


def test_real_route_and_aggregate_memory_reach_the_agent(agent_server, monkeypatch):
    server, _ = agent_server
    counts = iter((7, 9))
    monkeypatch.setattr(server._agent, "_count_memories", lambda: next(counts))

    with closing(connect(server)) as owner, owner.makefile("rb") as stream:
        assert attach(owner, stream)["memory_total"] == 7
        send(owner, "agent_input", text="2 + 2")
        snapshot = finish(stream)
        assert snapshot["route"] == ["Texto", "Interpretación", "Cálculo local", "Respuesta"]
        assert snapshot["memory_total"] == 9
        assert "memories" not in snapshot
