"""
nucleo/intelligence/social_engine.py — Motor ligero de respuestas sociales y de identidad.
"""

from __future__ import annotations

import logging
import random
import re
import unicodedata
from typing import Dict, List, Optional

logger = logging.getLogger("jarvis.intelligence.social")

RESPUESTAS_DESPIERTO: List[str] = [
    "Para usted, señor, siempre.",
    "A su completa disposición, señor.",
    "Siempre atento a sus instrucciones, señor.",
]

RESPUESTAS_GRACIAS: List[str] = [
    "A su servicio, señor.",
    "Es un placer asistirle, señor.",
    "No hay de qué, señor.",
]

RESPUESTAS_HOLA: List[str] = [
    "Hola, señor. ¿En qué puedo asistirle?",
    "A su disposición, señor. ¿Qué desea realizar?",
    "Saludos, señor. Todos los sistemas listos.",
]

RESPUESTAS_DESPEDIDA: List[str] = [
    "Hasta luego, señor.",
    "Quedo a la espera de sus instrucciones, señor.",
    "Que tenga un excelente día, señor.",
]


class SocialResponseEngine:
    """
    Gestiona interacciones sociales comunes (saludos, agradecimientos, confirmación de identidad)
    de forma instantánea y elegante, evitando el encendido innecesario del LLM.
    """

    def is_social_query(self, text: str) -> bool:
        """Verifica si el texto corresponde a una interacción puramente social o de identidad."""
        t = self._normalize(text)
        patterns = [
            r"\b(?:estas?\s+despierto|estas?\s+ahi|estas?\s+activo|sigues?\s+despierto|sigues?\s+ahi|estas?\s+por\s+ahi|me\s+escuchas?|me\s+oyes?|puedes\s+escucharme|puedes\s+oirme)\b",
            r"\b(?:muchas\s+gracias|muchisimas\s+gracias|gracias(?:\s+jarvis)?|te\s+lo\s+agradezco|muy\s+bien|perfecto|excelente)\b",
            r"\b(?:hola(?:\s+jarvis)?|buenos?\s+dias?|buenas?\s+tardes?|buenas?\s+noches?|saludos)\b",
            r"\b(?:adios|hasta\s+luego|nos\s+vemos|chao|descansa(?:\s+jarvis)?|hasta\s+pronto)\b",
        ]
        return any(re.search(p, t) for p in patterns)

    def generate_response(self, text: str) -> str:
        """Genera una respuesta determinista y protocolar."""
        t = self._normalize(text)

        # 1. ¿Estás despierto? / ¿Estás ahí?
        if re.search(r"estas?\s+despierto|estas?\s+ahi|estas?\s+activo|sigues?\s+despierto|sigues?\s+ahi|estas?\s+por\s+ahi|me\s+escuchas?|me\s+oyes?|puedes\s+escucharme|puedes\s+oirme", t):
            return "Para usted, señor, siempre."

        # 2. Agradecimientos o confirmación de satisfacción
        if re.search(r"gracias|agradezco|muy\s+bien|perfecto|excelente", t):
            return random.choice(RESPUESTAS_GRACIAS)

        # 3. Saludos
        if re.search(r"hola|buenos?\s+dias?|buenas?\s+tardes?|buenas?\s+noches?|saludos", t):
            return random.choice(RESPUESTAS_HOLA)

        # 4. Despedidas
        if re.search(r"adios|hasta\s+luego|nos\s+vemos|chao|descansa|hasta\s+pronto", t):
            return random.choice(RESPUESTAS_DESPEDIDA)

        return "A su disposición, señor."

    def _normalize(self, text: str) -> str:
        t = unicodedata.normalize("NFKD", text).encode("ASCII", "ignore").decode("utf-8")
        t = re.sub(r"[^\w\s]", " ", t)
        return re.sub(r"\s+", " ", t).strip().lower()


social_engine = SocialResponseEngine()
