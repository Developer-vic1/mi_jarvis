"""
nucleo/llm/base.py — Interfaces y estructuras de datos para proveedores de modelos de lenguaje.
"""

from __future__ import annotations

import time
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from nucleo.runtime.runtime_types import ReasoningMode


@dataclass
class LLMResponse:
    """Respuesta estandarizada generada por un proveedor LLM."""
    content: str
    model: str = ""
    usage: Dict[str, int] = field(default_factory=dict)
    latency_sec: float = 0.0
    tokens_per_second: float = 0.0
    finish_reason: str = "stop"
    success: bool = True
    error: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "content": self.content,
            "model": self.model,
            "usage": self.usage,
            "latency_sec": round(self.latency_sec, 3),
            "tokens_per_second": round(self.tokens_per_second, 1),
            "finish_reason": self.finish_reason,
            "success": self.success,
            "error": self.error,
        }


class LLMProvider(ABC):
    """Interfaz abstracta para proveedores de inferencia LLM."""

    @abstractmethod
    def generate(
        self,
        messages: List[Dict[str, str]],
        reasoning_mode: ReasoningMode = ReasoningMode.NORMAL,
        temperature: float = 0.7,
        max_tokens: int = 512,
        timeout_sec: float = 15.0,
    ) -> LLMResponse:
        """Genera una respuesta basada en la lista de mensajes conversacionales."""
        pass

    @abstractmethod
    def is_available(self) -> bool:
        """Verifica si el backend del proveedor está listo para recibir peticiones."""
        pass

    @abstractmethod
    def cancel_current_generation(self) -> bool:
        """Aborta la generación en curso si es posible."""
        pass
