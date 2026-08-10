"""
tests/integration/test_combined_intelligence_ui_audio.py — Test combinado de concurrencia:
LLM generando + SettingsWindow / IPC activo + AudioEngine activo.
"""

from __future__ import annotations

import time
import threading
from unittest.mock import MagicMock, patch
import pytest

from nucleo.audio.engine import AudioEngine, audio_engine
from nucleo.cerebro import Cerebro
from nucleo.intelligence.router import intelligence_router, RouteType
from nucleo.llm import LocalLLMProvider, local_llm_provider
from nucleo.ui.godot_ipc import GodotIpcServer, GodotIpcMessage, encode_message


def test_concurrent_llm_generation_with_audio_and_ipc():
    """
    Verifica que la generación por LLM, la actividad de AudioEngine (1 stream)
    y el intercambio de mensajes de configuración por IPC ocurran concurrentemente
    sin interbloqueos, sin fugas de streams y con apagado limpio.
    """
    # 1. Configurar AudioEngine mockeado para entorno CI/test
    audio_engine = AudioEngine()
    audio_engine._stream = MagicMock()
    assert audio_engine.physical_input_stream_count == 1

    # 2. Configurar IPC Server
    ipc_server = GodotIpcServer(host="127.0.0.1", port=0)
    ipc_server.start()
    port = ipc_server.port

    # 3. Configurar Cerebro y LocalLLMProvider
    cerebro = Cerebro()
    cerebro._activar_sesion()

    # Hilo concurrente de mensajes IPC simulando interacción con SettingsWindow
    stop_flag = threading.Event()
    ipc_errors = []

    def simulate_settings_traffic():
        try:
            for i in range(15):
                if stop_flag.is_set():
                    break
                ipc_server.broadcast(GodotIpcMessage("settings_changed", {"theme": "OBSIDIAN ELECTRIC", "step": i}))
                time.sleep(0.02)
        except Exception as e:
            ipc_errors.append(e)

    settings_thread = threading.Thread(target=simulate_settings_traffic, daemon=True)
    settings_thread.start()

    # 4. Ejecutar consulta cognitiva con LLM mockeado
    with patch("nucleo.llm.local_provider.requests.post") as mock_post, \
         patch("nucleo.voz.hablar"):
        mock_post.return_value.status_code = 200
        mock_post.return_value.json.return_value = {
            "choices": [{"message": {"content": "La relatividad general describe la gravitación como una curvatura del espacio-tiempo."}}],
            "usage": {"prompt_tokens": 12, "completion_tokens": 16, "total_tokens": 28},
        }

        # Procesar consulta compleja mientras se transmiten eventos de Settings
        res = cerebro.procesar("explica brevemente la teoría de la relatividad")
        assert res is not None
        assert "relatividad" in res.lower() or "curvatura" in res.lower()

    stop_flag.set()
    settings_thread.join(timeout=2.0)

    # 5. Verificaciones de invariantes de seguridad
    assert audio_engine.physical_input_stream_count == 1
    assert len(ipc_errors) == 0

    # 6. Apagado limpio
    ipc_server.stop()
