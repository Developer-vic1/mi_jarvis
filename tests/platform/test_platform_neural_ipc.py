import json
import os
import socket
from contextlib import closing

import pytest

from nucleo.ui.godot_ipc import GodotIpcServer
from nucleo.ui.godot_settings import GodotSettingsStore


def send(client, message, **args):
    client.sendall((json.dumps({"version": 1, "type": message, "payload": args}) + "\n").encode())


@pytest.mark.skipif(os.name != "nt", reason="Métricas Windows reales desde la sesión Godot")
def test_f1_real_result_from_authenticated_godot_text_is_correlated(tmp_path):
    token = "a" * 64
    server = GodotIpcServer(port=0, agent_token=token, agent_voice=False, platform_controls=True,
                            settings_store=GodotSettingsStore(tmp_path / "settings.json"))
    try:
        with closing(socket.create_connection(server.start(), timeout=4)) as client, client.makefile("rb") as stream:
            assert json.loads(stream.readline())["type"] == "hello"
            send(client, "agent_attach", token=token)
            send(client, "agent_input", text='herramienta system.info {"sections":["memory"]}')
            with_effect = []
            reply = None
            for _ in range(80):
                item = json.loads(stream.readline())
                payload = item["payload"]
                if item["type"] == "tool_finished" and payload.get("tool_id") == "system.info":
                    with_effect.append(payload)
                if item["type"] == "agent_snapshot" and not payload["busy"] and "total_bytes" in payload["response"]:
                    reply = payload
                    break
            assert reply is not None and reply["microphone_open"] is False
            assert len(with_effect) == 1
            assert with_effect[0]["status"] == "succeeded"
            assert with_effect[0]["verification"] == "verified"
            assert len(with_effect[0]["request_id"]) == 32 and len(with_effect[0]["correlation_id"]) == 24
            assert "data" not in with_effect[0] and "args" not in with_effect[0]
    finally:
        server.stop()
