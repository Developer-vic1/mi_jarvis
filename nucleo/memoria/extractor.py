"""
nucleo/memoria/extractor.py — Extractor de candidatos a memoria de conversaciones.

Analiza el texto de conversaciones y extrae memorias candidatas
con su tipo, importancia y confianza estimada.

No guarda automáticamente cada oración — solo extrae candidatos
que pasan el umbral mínimo de importancia.
"""

from __future__ import annotations

import logging
import re
from typing import Optional

from nucleo.memoria.models import MemoryCandidate, MemoryType, MemorySource

logger = logging.getLogger("jarvis.memoria.extractor")


# ─────────────────────────────────────────────────────────────────────────────
# PATRONES DE EXTRACCIÓN
# ─────────────────────────────────────────────────────────────────────────────

# Patrones de memorias explícitas del usuario
PATRONES_EXPLICITOS = [
    (r"(?:recuerda(?: que)?|guarda(?: que)?|quiero que recuerdes(?: que)?)\s+(.+)", MemoryType.SEMANTIC, 1.0),
    (r"(?:mi(?: micrófono| mic)? preferido es|prefiero el|prefiero la|uso el|uso la)\s+(.+)", MemoryType.PREFERENCE, 0.9),
    (r"(?:mi objetivo es|quiero lograr|mi meta es)\s+(.+)", MemoryType.GOAL, 0.9),
    (r"(?:trabajo en|mi proyecto es|el proyecto se llama)\s+(.+)", MemoryType.SEMANTIC, 0.8),
    (r"(?:soy|me llamo|mi nombre es)\s+([A-Z][a-z]+(?:\s+[A-Z][a-z]+)?)", MemoryType.SEMANTIC, 0.9),
    (r"(?:vivo en|estoy en|mi ciudad es)\s+(.+)", MemoryType.SEMANTIC, 0.8),
    (r"(?:uso|trabajo con|mi sistema es)\s+(.+dual.boot.+)", MemoryType.SEMANTIC, 0.8),
]

# Palabras que indican baja relevancia de memorias
PALABRAS_IGNORAR = [
    "ok", "okey", "bien", "gracias", "sí", "no",
    "quizás", "tal vez", "no sé",
]


class MemoryCandidateExtractor:
    """
    Extrae candidatos a memoria de texto de conversación.

    Pipeline:
        texto → analizar → candidatos con importancia/confianza
             → filtrar por umbral → deduplicar → retornar
    """

    UMBRAL_IMPORTANCIA = 0.4

    def extraer(self, texto: str, contexto: dict | None = None) -> list[MemoryCandidate]:
        """
        Extrae candidatos a memoria del texto dado.

        Args:
            texto: Texto del usuario a analizar.
            contexto: Contexto adicional (estado de la sesión, etc.)

        Returns:
            Lista de MemoryCandidate ordenada por importancia descendente.
        """
        if not texto or len(texto.strip()) < 5:
            return []

        texto_norm = texto.lower().strip()

        # Ignorar textos triviales
        if texto_norm in PALABRAS_IGNORAR:
            return []

        candidatos: list[MemoryCandidate] = []

        # 1. Extracción por patrones explícitos
        for patron, tipo, importancia in PATRONES_EXPLICITOS:
            match = re.search(patron, texto_norm)
            if match:
                contenido = match.group(1).strip().rstrip(".!?,;")
                if len(contenido) > 2:
                    candidatos.append(MemoryCandidate(
                        type=tipo,
                        subject=self._extraer_subject(contenido),
                        content=contenido,
                        importance=importancia,
                        confidence=0.95 if importancia >= 1.0 else 0.8,
                        source=MemorySource.USER_EXPLICIT if importancia >= 1.0 else MemorySource.AUTO,
                    ))

        # 2. Filtrar por umbral de importancia
        candidatos = [c for c in candidatos if c.importance >= self.UMBRAL_IMPORTANCIA]

        # 3. Deduplicar por contenido normalizado
        vistos = set()
        resultado = []
        for c in candidatos:
            clave = f"{c.type.value}:{c.content[:50]}"
            if clave not in vistos:
                vistos.add(clave)
                resultado.append(c)

        # 4. Ordenar por importancia
        resultado.sort(key=lambda c: c.importance, reverse=True)

        if resultado:
            logger.debug(
                "Extraídos %d candidatos de: '%s...'",
                len(resultado), texto[:40],
            )

        return resultado

    def _extraer_subject(self, contenido: str) -> str:
        """Intenta extraer el subject (tema) de un contenido."""
        palabras = contenido.split()
        if not palabras:
            return ""
        # Tomar las primeras 3 palabras como subject
        return " ".join(palabras[:3])

    def es_comando_recordar(self, texto: str) -> tuple[bool, str]:
        """
        Verifica si el texto es un comando explícito de "recuerda que...".

        Returns:
            (es_comando, contenido_a_recordar)
        """
        texto_norm = texto.lower().strip()
        for patron in [
            r"(?:jarvis[,\s]+)?(?:recuerda que|guarda esto|quiero que recuerdes que)\s+(.+)",
            r"(?:jarvis[,\s]+)?recuerda:?\s+(.+)",
        ]:
            match = re.search(patron, texto_norm)
            if match:
                return True, match.group(1).strip().rstrip(".!?,;")
        return False, ""


# Singleton global
extractor = MemoryCandidateExtractor()
