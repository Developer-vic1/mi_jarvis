"""
nucleo/knowledge/basic_facts.py — Base de conocimiento local determinista y offline.
"""

from __future__ import annotations

import logging
import re
import unicodedata
from dataclasses import dataclass
from typing import Any, Dict, Optional

logger = logging.getLogger("jarvis.knowledge.facts")

DATASET_METADATA: Dict[str, str] = {
    "name": "jarvis_basic_facts",
    "version": "1.0.0",
    "source": "ISO-3166 & CIA World Factbook public domain data",
    "license": "CC0-1.0 Public Domain",
}

# Diccionario curado de capitales mundiales
CAPITALES_MUNDO: Dict[str, str] = {
    "argentina": "Buenos Aires",
    "japon": "Tokio",
    "francia": "París",
    "espana": "Madrid",
    "italia": "Roma",
    "alemania": "Berlín",
    "reino unido": "Londres",
    "estados unidos": "Washington D. C.",
    "canada": "Ottawa",
    "mexico": "Ciudad de México",
    "brasil": "Brasilia",
    "chile": "Santiago",
    "colombia": "Bogotá",
    "peru": "Lima",
    "uruguay": "Montevideo",
    "paraguay": "Asunción",
    "bolivia": "Sucre",
    "venezuela": "Caracas",
    "ecuador": "Quito",
    "australia": "Canberra",
    "china": "Pekín",
    "rusia": "Moscú",
    "india": "Nueva Delhi",
    "egipto": "El Cairo",
    "sudafrica": "Pretoria",
    "corea del sur": "Seúl",
    "corea del norte": "Pionyang",
    "portugal": "Lisboa",
    "paises bajos": "Ámsterdam",
    "belgica": "Bruselas",
    "suiza": "Berna",
    "suecia": "Estocolmo",
    "noruega": "Oslo",
    "grecia": "Atenas",
    "turquia": "Ankara",
}

# Conversiones y equivalencias métricas deterministas
CONVERSIONES_BASICAS: Dict[str, str] = {
    "metros tiene un kilometro": "Un kilómetro equivale a 1.000 metros.",
    "metros en un kilometro": "Un kilómetro equivale a 1.000 metros.",
    "gramos tiene un kilo": "Un kilogramo equivale a 1.000 gramos.",
    "gramos en un kilo": "Un kilogramo equivale a 1.000 gramos.",
    "gramos tiene un kilogramo": "Un kilogramo equivale a 1.000 gramos.",
    "minutos tiene una hora": "Una hora tiene 60 minutos.",
    "minutos en una hora": "Una hora tiene 60 minutos.",
    "segundos tiene un minuto": "Un minuto tiene 60 segundos.",
    "segundos en un minuto": "Un minuto tiene 60 segundos.",
    "segundos tiene una hora": "Una hora tiene 3.600 segundos.",
    "dias tiene un ano": "Un año estándar tiene 365 días, o 366 si es bisiesto.",
    "horas tiene un dia": "Un día tiene 24 horas.",
    "centimetros tiene un metro": "Un metro tiene 100 centímetros.",
    "milimetros tiene un metro": "Un metro tiene 1.000 milímetros.",
    "litros tiene un metro cubico": "Un metro cúbico equivale a 1.000 litros.",
}


@dataclass
class FactResult:
    """Resultado de una búsqueda de conocimiento básico."""
    found: bool
    answer: str = ""
    topic: str = ""
    confidence: float = 0.0


class BasicFacts:
    """
    Proveedor de respuestas deterministas a preguntas de conocimiento general
    sin requerir llamadas a APIs de terceros ni activación del LLM.
    """

    def __init__(self) -> None:
        self.metadata = DATASET_METADATA

    def query(self, text: str) -> FactResult:
        """Busca una respuesta en la base de hechos locales."""
        t = self._normalize(text)

        # 1. Consulta de Capitales
        cap_match = re.search(
            r"(?:cual\s+es\s+la\s+capital\s+de|capital\s+de)\s+([a-z\s]+)",
            t,
            re.IGNORECASE,
        )
        if cap_match:
            pais = cap_match.group(1).strip()
            # Limpiar signos
            pais = re.sub(r"[\?\¿\!]", "", pais).strip()
            if pais in CAPITALES_MUNDO:
                cap = CAPITALES_MUNDO[pais]
                return FactResult(
                    found=True,
                    answer=f"La capital de {pais.capitalize()} es {cap}.",
                    topic="geografia_capitales",
                    confidence=1.0,
                )

        # 2. Consulta de Unidades y Conversiones
        for pattern, response in CONVERSIONES_BASICAS.items():
            if pattern in t:
                return FactResult(
                    found=True,
                    answer=response,
                    topic="unidades_medida",
                    confidence=1.0,
                )

        return FactResult(found=False)

    def _normalize(self, text: str) -> str:
        """Normaliza texto eliminando acentos y signos."""
        t = unicodedata.normalize("NFKD", text).encode("ASCII", "ignore").decode("utf-8")
        t = re.sub(r"[^\w\s]", " ", t)
        t = re.sub(r"\s+", " ", t).strip().lower()
        return t


basic_facts = BasicFacts()
