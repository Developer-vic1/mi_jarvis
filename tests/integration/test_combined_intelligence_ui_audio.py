"""Regresión de IPC y consultas deterministas durante la sesión de escritorio."""

import json
import socket
from unittest.mock import Mock

from nucleo.cerebro import Cerebro
from nucleo.ui.godot_ipc import GodotIpcServer, GodotIpcMessage


def test_deterministic_query_and_ipc_release(monkeypatch):
    monkeypatch.setattr("nucleo.cerebro.guardar_interaccion", Mock())
    monkeypatch.setattr("nucleo.cerebro.resolver_alias", lambda _: None)
    cerebro = Cerebro(salida=Mock())
    server = GodotIpcServer(port=0)
    address = server.start()
    try:
        with socket.create_connection(address, timeout=3) as client:
            assert client.recv(4096)
            request = GodotIpcMessage("request_status", {}).as_dict()
            client.sendall(json.dumps(request).encode() + b"\n")
            assert "4" in cerebro.procesar("jarvis, 2 + 2")
            server.stop()
            while client.recv(4096):
                pass
    finally:
        server.stop()
    assert not server.is_running
    with socket.socket() as probe:
        probe.settimeout(1)
        assert probe.connect_ex(address) != 0
