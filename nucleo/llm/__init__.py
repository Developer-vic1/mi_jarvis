"""
nucleo/llm/__init__.py — Capa de integración y proveedores LLM locales de JARVIS.
"""

from __future__ import annotations

from nucleo.llm.base import LLMProvider, LLMResponse
from nucleo.llm.identity import JARVIS_SYSTEM_PROMPT, build_system_messages
from nucleo.llm.local_provider import LocalLLMProvider, local_llm_provider

__all__ = [
    "LLMProvider",
    "LLMResponse",
    "JARVIS_SYSTEM_PROMPT",
    "build_system_messages",
    "LocalLLMProvider",
    "local_llm_provider",
]
