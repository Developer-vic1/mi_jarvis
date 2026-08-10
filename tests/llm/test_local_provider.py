"""
tests/llm/test_local_provider.py — Pruebas unitarias para LocalLLMProvider e Identity de JARVIS.
"""

from unittest.mock import MagicMock, patch
import pytest
import requests

from nucleo.llm.base import LLMResponse
from nucleo.llm.identity import JARVIS_SYSTEM_PROMPT, build_system_messages
from nucleo.llm.local_provider import LocalLLMProvider
from nucleo.runtime.runtime_types import ReasoningMode


class TestLLMIdentity:
    def test_jarvis_system_prompt_contains_directives(self):
        assert "JARVIS" in JARVIS_SYSTEM_PROMPT
        assert "señor" in JARVIS_SYSTEM_PROMPT.lower()
        assert "local" in JARVIS_SYSTEM_PROMPT.lower()

    def test_build_system_messages(self):
        msgs = build_system_messages(context_notes="Hardware RTX 4060")
        assert len(msgs) == 1
        assert msgs[0]["role"] == "system"
        assert "RTX 4060" in msgs[0]["content"]


class TestLocalLLMProvider:
    def test_generate_success_mock(self):
        provider = LocalLLMProvider(base_url="http://127.0.0.1:8088")

        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {
            "model": "qwen3-4b-q4km",
            "choices": [
                {
                    "message": {"content": "Buenos días, señor. Todos los sistemas en línea."},
                    "finish_reason": "stop",
                }
            ],
            "usage": {"prompt_tokens": 20, "completion_tokens": 10, "total_tokens": 30},
        }

        with patch("requests.Session.post", return_value=mock_resp):
            res = provider.generate(
                messages=[{"role": "user", "content": "hola jarvis"}],
                reasoning_mode=ReasoningMode.NORMAL,
            )
            assert res.success is True
            assert "Buenos días, señor." in res.content
            assert res.model == "qwen3-4b-q4km"
            assert res.tokens_per_second > 0.0

    def test_generate_offline_fallback(self):
        provider = LocalLLMProvider(base_url="http://127.0.0.1:8088")

        with patch("requests.Session.post", side_effect=requests.exceptions.ConnectionError("Connection refused")):
            res = provider.generate(
                messages=[{"role": "user", "content": "hola jarvis"}],
            )
            assert res.success is False
            assert "no se encuentra activo" in res.content

    def test_generate_http_error(self):
        provider = LocalLLMProvider(base_url="http://127.0.0.1:8088")

        mock_resp = MagicMock()
        mock_resp.status_code = 500
        mock_resp.text = "Internal Server Error"

        with patch("requests.Session.post", return_value=mock_resp):
            res = provider.generate(
                messages=[{"role": "user", "content": "hola"}],
            )
            assert res.success is False
            assert "código de error" in res.content
