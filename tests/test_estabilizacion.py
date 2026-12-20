"""Regression tests for the first-stage startup and input policies."""

import platform
import subprocess
import sys
from pathlib import Path
from unittest.mock import Mock

import pytest

from nucleo.cerebro import Cerebro
from nucleo.conversacion import gestor_conversacion
from nucleo.ui.autostart import AutostartManager
from nucleo.ui.godot_settings import GodotSettingsStore


ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def cerebro(monkeypatch):
    gestor_conversacion.limpiar()
    monkeypatch.setattr("nucleo.cerebro.guardar_interaccion", Mock())
    monkeypatch.setattr("nucleo.cerebro.resolver_alias", lambda _: None)
    yield Cerebro(salida=Mock())
    gestor_conversacion.limpiar()


def test_manual_console_launch_and_exit(tmp_path, monkeypatch):
    monkeypatch.setenv("JARVIS_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("PYTHONUTF8", "1")
    result = subprocess.run(
        [sys.executable, str(ROOT / "main.py"), "--text"],
        input="2 + 2\nsalir\n", capture_output=True, text=True, encoding="utf-8",
        timeout=20, check=True,
    )
    responses = [line for line in result.stdout.splitlines() if "JARVIS>" in line]
    assert len(responses) == 1
    assert "4" in responses[0]
    assert result.stdout.startswith("Tú>")


def test_default_widget_requires_explicit_launch():
    result = subprocess.run(
        [sys.executable, str(ROOT / "scripts/run_jarvis_widget.py")],
        capture_output=True, text=True, timeout=10,
    )
    assert result.returncode == 2
    assert "Use --widget" in result.stderr


def test_godot_ignores_resident_legacy_settings(tmp_path):
    config = tmp_path / "settings.json"
    config.write_text('{"continue_active_on_close": true, "autostart": true, "show_widget_on_start": true}')
    settings = GodotSettingsStore(config).load()
    assert settings.initial_mode == "EXPANDED"
    assert not settings.autostart
    assert not settings.show_widget_on_start
    assert not settings.continue_active_on_close
    assert not settings.notifications_enabled


@pytest.mark.parametrize("system", ["Linux", "Windows"])
def test_autostart_removes_only_a_verified_entry(tmp_path, monkeypatch, system):
    monkeypatch.setattr(platform, "system", lambda: system)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    monkeypatch.setenv("APPDATA", str(tmp_path / "appdata"))
    monkeypatch.setattr(Path, "home", lambda: tmp_path / "home")
    manager = AutostartManager(tmp_path / "repo con espacios")
    if system == "Linux":
        entry = tmp_path / "xdg/autostart/jarvis-widget.desktop"
        original = (
            "[Desktop Entry]\nType=Application\nName=JARVIS Widget\n"
            f'Exec=/usr/bin/python3 "{manager.project_root / "scripts/run_jarvis_widget.py"}"\n'
        )
    else:
        entry = tmp_path / "appdata/Microsoft/Windows/Start Menu/Programs/Startup/jarvis-widget.cmd"
        original = f'@echo off\nstart "JARVIS" "C:/Python/python.exe" "{manager.project_root / "scripts/run_jarvis_widget.py"}"\n'
    entry.parent.mkdir(parents=True)
    assert manager.status()["entries"] == []
    entry.write_text("Otra aplicación", encoding="utf-8")
    assert manager.status(remove=True)["entries"][0]["status"] == "unverified"
    assert entry.is_file()
    entry.write_text(original, encoding="utf-8")
    assert manager.status()["entries"][0]["status"] == "verified"
    assert entry.exists()
    assert manager.status(remove=True)["entries"][0]["status"] == "removed"
    assert not entry.exists()


@pytest.mark.parametrize("order", ["reinicia el sistema", "apaga el sistema"])
@pytest.mark.parametrize("cancel", ["cancela", "no", "sí, pero no", "jarvis, no lo hagas"])
def test_cancelled_power_command_requires_fresh_confirmation(cerebro, monkeypatch, order, cancel):
    execute = Mock(return_value=(True, ""))
    monkeypatch.setattr("plugins.linux._ejecutar", execute)
    assert "confirmar" in cerebro.procesar(f"jarvis, {order}")
    assert "cancel" in cerebro.procesar(cancel).lower()
    cerebro.procesar("sí")
    execute.assert_not_called()
    assert "confirmar" in cerebro.procesar(order)
    execute.assert_not_called()
    cerebro.procesar("sí")
    execute.assert_called_once()
    cerebro.procesar("sí")
    execute.assert_called_once()


@pytest.mark.parametrize("command", [
    "no abras firefox", "por favor, nunca reinicies el sistema",
    "si, pero no abras la terminal", "mejor no elimines ese archivo",
])
def test_negation_does_not_dispatch(cerebro, monkeypatch, command):
    plugin_lookup = Mock()
    monkeypatch.setattr("plugins.obtener_plugin", plugin_lookup)
    assert "No ejecutaré" in cerebro.procesar(f"jarvis, {command}")
    plugin_lookup.assert_not_called()
    assert not gestor_conversacion.hay_conversacion_pendiente


def test_conversation_uses_local_fallback_without_network(cerebro, monkeypatch):
    request = Mock(side_effect=AssertionError("network should not be used"))
    monkeypatch.setattr("requests.sessions.Session.request", request)
    assert "respuesta local" in cerebro.procesar("jarvis, explica la relatividad general")
    request.assert_not_called()


def test_tts_shutdown_cancels_current_response_and_drops_queue(monkeypatch, tmp_path):
    import threading
    from nucleo import voz

    model = tmp_path / "voice.onnx"
    model.touch()
    monkeypatch.setattr(voz, "MODELO_VOZ", str(model))
    started = threading.Event()
    ended = threading.Event()
    piper = Mock()
    player = Mock()
    for process in (piper, player):
        process.poll.side_effect = lambda: 0 if ended.is_set() else None
        process.wait.side_effect = lambda: ended.wait(3)
        process.kill.side_effect = ended.set
    player.stdin = player.stdout = None

    def launch_player(*args, **kwargs):
        started.set()
        return player

    launch = Mock(side_effect=[piper, None])
    def popen(command, **kwargs):
        return launch(command, **kwargs) if command[0] != "aplay" else launch_player(command, **kwargs)
    monkeypatch.setattr(voz.subprocess, "Popen", popen)
    voz.hablar("Primera respuesta")
    try:
        assert started.wait(2)
        worker = voz._tts_worker
        voz.hablar("Respuesta en cola")
    finally:
        voz.detener_tts()
    assert not worker.is_alive()
    assert ended.is_set()
    assert voz._tts_queue.empty()
    launch.assert_called_once()
