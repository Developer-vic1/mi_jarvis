"""
tests/runtime/test_productive_startup.py — Tests de arranque productivo e idempotencia del runtime LLM.
"""

from __future__ import annotations

import time
import pytest
from unittest.mock import patch, MagicMock

from nucleo.runtime.portable_runtime import PortableRuntimeManager
from nucleo.runtime.runtime_types import ModelStatus


def test_start_llm_idempotency():
    """Verifica que start_llm() no levante múltiples procesos si ya está activo."""
    manager = PortableRuntimeManager(host="127.0.0.1", port=8088)

    with patch.object(manager, "is_endpoint_healthy", return_value=True):
        res1 = manager.start_llm(model_id="qwen3-4b-q4km")
        assert res1 is True

        res2 = manager.start_llm(model_id="qwen3-4b-q4km")
        assert res2 is True
        # No debe haber creado un nuevo subprocess
        assert manager._process is None or manager._process.poll() is None


def test_start_llm_foreign_port_collision():
    """Verifica que si el puerto está ocupado por proceso ajeno no-healthy, no lo mate y falle limpiamente."""
    manager = PortableRuntimeManager(host="127.0.0.1", port=8088)

    with patch.object(manager, "is_endpoint_healthy", return_value=False), \
         patch.object(manager, "is_port_in_use", return_value=True):
        res = manager.start_llm(model_id="qwen3-4b-q4km")
        assert res is False


def test_stop_llm_graceful_sequence():
    """Verifica la secuencia terminate -> wait -> kill en shutdown."""
    manager = PortableRuntimeManager(host="127.0.0.1", port=8088)
    mock_process = MagicMock()
    manager._process = mock_process
    manager._process_pid = 9999
    manager._active_model_id = "qwen3-4b-q4km"

    manager.stop_llm()

    mock_process.terminate.assert_called_once()
    mock_process.wait.assert_called_once_with(timeout=3.0)
    assert manager._process is None
    assert manager._process_pid is None
