"""
nucleo/intelligence/confidence.py — Métricas y umbrales de confianza para enrutamiento semántico.
"""

from __future__ import annotations

import math

# Umbrales mínimos de confianza para aceptar enrutamiento
CONFIDENCE_EXACT_MATCH = 1.0
CONFIDENCE_HIGH = 0.85
CONFIDENCE_MEDIUM = 0.70
CONFIDENCE_LOW = 0.50

# Umbral mínimo para permitir ejecución directa de herramientas sin confirmación
UMBRAL_EJECUCION_TOOL = 0.75

def normalize_nlp_confidence(value: object) -> float | None:
    """NLP v1 produces percentages."""
    if type(value) not in {float, int} or not 0 <= value <= 100 or not math.isfinite(value):
        return None
    return value / 100
