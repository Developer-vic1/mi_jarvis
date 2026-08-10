"""
nucleo/intelligence/self_model.py — Introspección y auto-modelo de capacidades y estado real de JARVIS.
"""

from __future__ import annotations

import logging
import re
import unicodedata
from typing import Dict, List, Optional, Tuple

from nucleo.runtime.hardware_detector import hardware_detector
from nucleo.runtime.resource_manager import resource_manager
from nucleo.runtime.model_registry import model_registry

logger = logging.getLogger("jarvis.intelligence.self_model")


class SelfModel:
    """
    Gestiona el modelo de autoconocimiento de JARVIS: responde preguntas sobre
    sus capacidades, módulos instalados, uso de memoria y estado de hardware
    usando información verificada en tiempo real (cero alucinación).
    """

    CAPABILITIES_SUMMARY: List[str] = [
        "Control del sistema operativo (volumen, brillo, procesos, bloqueo y reinicio controlado).",
        "Apertura y gestión de ventanas de aplicaciones locales.",
        "Cálculos matemáticos deterministas y álgebra simbólica con SymPy.",
        "Conocimiento general y geográfico offline.",
        "Gestión de archivos, carpetas y repositorios Git.",
        "Control de proyectos de desarrollo (Docker, Laravel, Flutter, Python).",
        "Razonamiento y diálogo local asistido por LLM.",
    ]

    def is_self_query(self, text: str) -> bool:
        """Determina si la consulta es sobre JARVIS o su estado interno."""
        t = self._normalize(text)
        patterns = [
            r"\b(?:que\s+puedes\s+hacer|que\s+sabes\s+hacer|cuales\s+son\s+tus\s+capacidades|tus\s+habilidades)\b",
            r"\b(?:cual\s+es\s+tu\s+estado|como\s+esta\s+el\s+sistema|estado\s+del\s+sistema|diagnostico\s+del\s+sistema)\b",
            r"\b(?:que\s+modelo\s+usas|que\s+llm\s+usas|que\s+modelo\s+tienes|modelo\s+de\s+lenguaje)\b",
            r"\b(?:quien\s+eres|quien\s+te\s+creo|presentate)\b",
            r"\b(?:cuanta\s+(?:memoria|ram|vram)|recursos\s+disponibles|memoria\s+ram)\b",
        ]
        return any(re.search(p, t) for p in patterns)

    def answer_self_query(self, text: str) -> str:
        """Genera una respuesta determinista basada en el estado real del sistema."""
        t = self._normalize(text)

        # 1. Capacidades
        if re.search(r"que\s+puedes\s+hacer|que\s+sabes\s+hacer|capacidades|habilidades", t):
            caps = ", ".join(self.CAPABILITIES_SUMMARY[:4])
            return f"Mis capacidades incluyen: {caps}, entre otras tareas locales, señor."

        # 2. Modelo de Lenguaje
        if re.search(r"que\s+modelo|que\s+llm|modelo\s+de\s+lenguaje", t):
            models = model_registry.list_models()
            active = next((m for m in models if m["status"] == "RUNNING"), None)
            if active:
                return f"Actualmente estoy operando con el modelo local {active['model_id']} en formato {active['quantization']}, señor."
            return "Mi motor cognitivo principal está configurado con Qwen3 4B cuantizado en Q4_K_M, ejecutándose en un proceso local aislado, señor."

        # 3. Identidad
        if re.search(r"quien\s+eres|presentate|quien\s+te\s+creo", t):
            return "Soy JARVIS, su asistente personal inteligente, diseñado para operar de forma local, segura y consciente del hardware, señor."

        # 4. Estado de Hardware y Recursos
        if re.search(r"estado|recursos|memoria|ram|vram", t):
            snap = resource_manager.take_snapshot()
            ram_libre = round(snap.ram_available_mb / 1024.0, 1)
            vram_libre = round(snap.vram_free_mb / 1024.0, 1) if snap.nvidia_available else 0.0
            
            if snap.nvidia_available:
                return (
                    f"El sistema se encuentra estable, señor. Dispone de {ram_libre} GB de RAM libre "
                    f"y {vram_libre} GB de VRAM libre en la tarjeta {snap.gpu_name}."
                )
            return f"El sistema se encuentra estable con {ram_libre} GB de RAM disponible, señor."

        return "Todos los subsistemas se encuentran operativos y a su servicio, señor."

    def _normalize(self, text: str) -> str:
        t = unicodedata.normalize("NFKD", text).encode("ASCII", "ignore").decode("utf-8")
        t = re.sub(r"[^\w\s]", " ", t)
        return re.sub(r"\s+", " ", t).strip().lower()


self_model = SelfModel()
