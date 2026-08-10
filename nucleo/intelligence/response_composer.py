"""
nucleo/intelligence/response_composer.py — Compositor unificado de respuestas y síntesis vocal de JARVIS.
"""

from __future__ import annotations

import collections
import logging
import random
import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

from nucleo.intelligence.personality import PersonalityProfile, default_personality
from nucleo.intelligence.types import RouteType

logger = logging.getLogger("jarvis.intelligence.composer")


@dataclass
class ComposedResponse:
    """Respuesta unificada lista para síntesis de voz y presentación en UI."""
    speech_text: str
    display_text: str
    route_type: RouteType
    variant_id: str = "default"
    raw_data: Any = None


class ResponseComposer:
    """
    Compositor central de todas las respuestas generadas por JARVIS.
    Aplica el principio estricto `Content != Style`, garantizando que ningún dato
    factual sea alterado mientras rota variantes estilísticas para sonar natural y vivo.
    """

    def __init__(self, personality: Optional[PersonalityProfile] = None, max_history: int = 8) -> None:
        self.personality = personality or default_personality
        self._recent_variant_ids: collections.deque[str] = collections.deque(maxlen=max_history)

    def compose_math(self, raw_value: Any, expression: str = "", is_equation: bool = False) -> ComposedResponse:
        """Compone la presentación de un resultado matemático determinista."""
        str_val = str(raw_value).strip()

        if is_equation:
            variants = [
                ("math_eq_1", f"Las soluciones son {str_val}, señor."),
                ("math_eq_2", f"Obtenemos como resultado {str_val}."),
                ("math_eq_3", f"Las raíces calculadas son {str_val}."),
            ]
        else:
            variants = [
                ("math_val_1", f"{str_val}, señor."),
                ("math_val_2", f"El resultado es {str_val}."),
                ("math_val_3", f"Son {str_val}."),
                ("math_val_4", f"Obtenemos {str_val}, señor."),
            ]

        vid, speech = self._select_variant(variants)
        return ComposedResponse(
            speech_text=self._clean_for_tts(speech),
            display_text=speech,
            route_type=RouteType.MATH,
            variant_id=vid,
            raw_data=raw_value,
        )

    def compose_fact(self, country: str, capital: str) -> ComposedResponse:
        """Compone la presentación de un hecho factual de conocimiento."""
        variants = [
            ("fact_1", f"La capital de {country} es {capital}."),
            ("fact_2", f"{capital}, señor."),
            ("fact_3", f"{country} tiene por capital {capital}."),
        ]
        vid, speech = self._select_variant(variants)
        return ComposedResponse(
            speech_text=self._clean_for_tts(speech),
            display_text=speech,
            route_type=RouteType.LOCAL_KNOWLEDGE,
            variant_id=vid,
            raw_data={"country": country, "capital": capital},
        )

    def compose_social(self, text: str) -> ComposedResponse:
        """Compone una respuesta social o de identidad."""
        return ComposedResponse(
            speech_text=self._clean_for_tts(text),
            display_text=text,
            route_type=RouteType.SOCIAL,
            variant_id="social_direct",
            raw_data=text,
        )

    def compose_self_query(self, text: str) -> ComposedResponse:
        """Compone una respuesta de introspección del sistema."""
        return ComposedResponse(
            speech_text=self._clean_for_tts(text),
            display_text=text,
            route_type=RouteType.SELF_QUERY,
            variant_id="self_query_direct",
            raw_data=text,
        )

    def compose_llm(self, text: str) -> ComposedResponse:
        """Compone la respuesta conversacional generada por el LLM."""
        speech = self._clean_for_tts(text)
        return ComposedResponse(
            speech_text=speech,
            display_text=text,
            route_type=RouteType.CONVERSATION,
            variant_id="llm_response",
            raw_data=text,
        )

    def compose_tool(self, message: str, intent: str = "", success: bool = True, is_critical: bool = False) -> ComposedResponse:
        """Compone la respuesta tras la ejecución de una herramienta o plugin."""
        return ComposedResponse(
            speech_text=self._clean_for_tts(message),
            display_text=message,
            route_type=RouteType.TOOL,
            variant_id="tool_response",
            raw_data={"intent": intent, "success": success, "critical": is_critical},
        )

    def _select_variant(self, variants: List[Tuple[str, str]]) -> Tuple[str, str]:
        """Selecciona una variante estilística evitando repetir las usadas recientemente."""
        available = [v for v in variants if v[0] not in self._recent_variant_ids]
        if not available:
            # Si todas fueron usadas, resetear y elegir cualquiera
            available = variants

        chosen = random.choice(available)
        self._recent_variant_ids.append(chosen[0])
        return chosen

    def _clean_for_tts(self, text: str) -> str:
        """Limpia markdown, URLs, caracteres técnicos y ajusta puntuación para Piper TTS."""
        t = text.strip()
        # Quitar bloques de código y markdown
        t = re.sub(r"```[\s\S]*?```", " código omitido. ", t)
        t = re.sub(r"`([^`]+)`", r"\1", t)
        t = re.sub(r"\*\*([^*]+)\*\*", r"\1", t)
        t = re.sub(r"\*([^*]+)\*", r"\1", t)
        t = re.sub(r"#+\s*", "", t)
        # Quitar links
        t = re.sub(r"https?://\S+", " enlace web ", t)
        # Ajustar espacios y puntuación
        t = re.sub(r"\s+", " ", t).strip()
        return t


response_composer = ResponseComposer()
