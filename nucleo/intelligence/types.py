"""
nucleo/intelligence/types.py — Tipos y estructuras para el enrutador de inteligencia de JARVIS.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, Optional


class RouteType(str, Enum):
    """Tipos de enrutamiento soportados por el IntelligenceRouter."""
    PENDING_CONTEXT = "PENDING_CONTEXT"  # Respuesta a una pregunta previa del sistema
    MATH = "MATH"                        # Operación o ecuación matemática determinista
    LOCAL_KNOWLEDGE = "LOCAL_KNOWLEDGE"  # Hechos y datos locales offline
    SELF_QUERY = "SELF_QUERY"            # Introspección y estado real de JARVIS
    TOOL = "TOOL"                        # Acción, comando de sistema o plugin
    SOCIAL = "SOCIAL"                    # Saludos, cortesía e identidad
    CONVERSATION = "CONVERSATION"        # Consulta explicativa sin respuesta local
    BLOCKED = "BLOCKED"                  # Acción rechazada por las compuertas
    UNKNOWN = "UNKNOWN"                  # Entrada no clasificable


@dataclass
class IntelligenceRouteResult:
    """Resultado del análisis y decisión del IntelligenceRouter."""
    route_type: RouteType
    confidence: float = 1.0
    intent: Optional[str] = None
    entities: Dict[str, Any] = field(default_factory=dict)
    direct_response: Optional[str] = None
    reason: str = ""
    raw_query: str = ""
    confidence_source: str = "deterministic.v1"

    def to_dict(self) -> Dict[str, Any]:
        return {
            "route_type": self.route_type.value,
            "confidence": round(self.confidence, 2),
            "confidence_source": self.confidence_source,
            "intent": self.intent,
            "entities": self.entities,
            "direct_response": self.direct_response,
            "reason": self.reason,
            "raw_query": self.raw_query,
        }
