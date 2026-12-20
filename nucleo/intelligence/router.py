"""
nucleo/intelligence/router.py — Enrutador cognitivo con compuertas semánticas y jerarquía estricta.
"""

from __future__ import annotations

import logging
import re
import unicodedata
from typing import Any, Dict, Optional

from nucleo.intelligence.types import (
    IntelligenceRouteResult,
    RouteType,
)
from nucleo.intelligence.confidence import UMBRAL_EJECUCION_TOOL, normalize_nlp_confidence
from nucleo.intelligence.self_model import self_model
from nucleo.intelligence.social_engine import social_engine
from nucleo.knowledge.math_engine import math_engine
from nucleo.knowledge.basic_facts import basic_facts
from nucleo.nlp import analizar as analizar_nlp

logger = logging.getLogger("jarvis.intelligence.router")


class IntelligenceRouter:
    """
    Enrutador cognitivo de JARVIS. Evalúa las intenciones en orden de prioridad estricto,
    aplica compuertas semánticas de seguridad y despacha a módulos deterministas
    para resolver solicitudes localmente.
    """

    def route(
        self,
        raw_text: str,
        has_pending_conversation: bool = False,
        *,
        nlp_result=None,
    ) -> IntelligenceRouteResult:
        """
        Analiza una entrada de usuario y decide la ruta óptima de procesamiento.
        """
        text = raw_text.strip()
        if not text:
            return IntelligenceRouteResult(
                route_type=RouteType.UNKNOWN,
                confidence=0.0,
                direct_response="No he detectado ninguna instrucción, señor.",
                reason="Texto vacío",
                raw_query=raw_text,
            )

        norm_text = self._normalize(text)

        if self.is_negated(text):
            return IntelligenceRouteResult(
                route_type=RouteType.BLOCKED,
                confidence=1.0,
                direct_response=self.negation_response(text),
                reason="Negación explícita.",
                raw_query=raw_text,
            )

        # ── 1. Turno Conversacional Pendiente (Máxima Prioridad) ───────────────
        if has_pending_conversation:
            return IntelligenceRouteResult(
                route_type=RouteType.PENDING_CONTEXT,
                confidence=1.0,
                reason="Procesamiento en contexto de conversación multiturno activo.",
                raw_query=raw_text,
            )

        # ── 2. Respuestas Sociales e Identidad (Prioridad Alta) ────────────────
        if social_engine.is_social_query(text):
            soc_resp = social_engine.generate_response(text)
            return IntelligenceRouteResult(
                route_type=RouteType.SOCIAL,
                confidence=1.0,
                direct_response=soc_resp,
                reason="Interacción social o de identidad protocolar determinista.",
                raw_query=raw_text,
            )

        # ── 3. Introspección y Auto-Modelo (SelfModel) ─────────────────────────
        if self_model.is_self_query(text):
            answer = self_model.answer_self_query(text)
            return IntelligenceRouteResult(
                route_type=RouteType.SELF_QUERY,
                confidence=1.0,
                direct_response=answer,
                reason="Consulta sobre el estado o capacidades reales de JARVIS.",
                raw_query=raw_text,
            )

        # ── 4. Motor Matemático Determinista (SymPy) ───────────────────────────
        if math_engine.is_math_query(text):
            math_res = math_engine.evaluate(text)
            if math_res.success:
                return IntelligenceRouteResult(
                    route_type=RouteType.MATH,
                    confidence=1.0,
                    direct_response=math_res.speech_text,
                    entities={"math_result": math_res.raw_result, "expression": math_res.expression_parsed},
                    reason="Resuelto deterministamente por MathEngine con SymPy.",
                    raw_query=raw_text,
                )

        # ── 5. Base de Conocimiento Local Determinista (Offline) ───────────────
        fact_res = basic_facts.query(text)
        if fact_res.found:
            return IntelligenceRouteResult(
                route_type=RouteType.LOCAL_KNOWLEDGE,
                confidence=fact_res.confidence,
                direct_response=fact_res.answer,
                entities={"topic": fact_res.topic},
                reason="Resuelto por BasicFacts offline.",
                raw_query=raw_text,
            )

        # ── 6. Consultas Conversacionales y Explicativas Explícitas ───────
        if self._is_explicit_conversational_query(norm_text):
            return IntelligenceRouteResult(
                route_type=RouteType.CONVERSATION,
                confidence=0.90,
                reason="Consulta explicativa sin respuesta local.",
                raw_query=raw_text,
            )

        # ── 7. Herramientas, Acciones del Sistema y Plugins (NLP) ───────────────
        nlp_res = nlp_result if nlp_result is not None else analizar_nlp(text)
        confidence = normalize_nlp_confidence(getattr(nlp_res, "confianza", None))
        if confidence is None:
            return IntelligenceRouteResult(
                RouteType.UNKNOWN, confidence=0.0, confidence_source="nlp.percent.v1.invalid",
                reason="Puntuación NLP ausente o fuera de escala.",
            )
        if nlp_res and nlp_res.tiene_intencion and confidence >= UMBRAL_EJECUCION_TOOL:
            if self.has_ambiguous_action(text):
                return IntelligenceRouteResult(
                    RouteType.BLOCKED, confidence=confidence, confidence_source="nlp.percent.v1",
                    direct_response="Indica una sola acción concreta para que pueda continuar.",
                )
            # COMPUERTAS SEMÁNTICAS DE ACCIÓN EN DOS FASES
            if not self._passes_semantic_gates(norm_text, nlp_res.intencion, nlp_res.entidades):
                logger.warning("La compuerta semántica rechazó una acción.")
                return IntelligenceRouteResult(
                    route_type=RouteType.BLOCKED,
                    confidence=confidence,
                    confidence_source="nlp.percent.v1",
                    reason="Acción bloqueada por la evaluación semántica.",
                    raw_query=raw_text,
                )
            else:
                return IntelligenceRouteResult(
                    route_type=RouteType.TOOL,
                    confidence=confidence,
                    confidence_source="nlp.percent.v1",
                    intent=nlp_res.intencion,
                    entities=nlp_res.entidades,
                    reason=f"Intención {nlp_res.intencion} validada por NLP con confianza {confidence:.2f}",
                    raw_query=raw_text,
                )

        # ── 8. Consultas sin respuesta local ────────────
        if not (nlp_res and nlp_res.intencion) and self._is_conversational_query(norm_text):
            return IntelligenceRouteResult(
                route_type=RouteType.CONVERSATION,
                confidence=0.80,
                reason="Consulta sin respuesta en el catálogo local.",
                raw_query=raw_text,
            )

        # ── 9. Desconocido / Fallback ──────────────────────────────────────────
        return IntelligenceRouteResult(
            route_type=RouteType.UNKNOWN,
            confidence=0.3,
            direct_response="No estoy completamente seguro de cómo proceder con esa instrucción, señor.",
            reason="Sin coincidencia clara en enrutador.",
            raw_query=raw_text,
        )

    def _passes_semantic_gates(self, norm_text: str, intent: str, entities: Optional[Dict[str, Any]] = None) -> bool:
        """
        Compuertas semánticas de dos fases obligatorias:
        - Requiere verbo de acción explícito y entidad compatible.
        - 'clima' jamás debe activar 'LINUX_REINICIAR'
        - 'argentina' / 'capital' jamás debe activar 'ABRIR_INTEGRADOR'
        - 'deportividad', 'bateria', 'raiz', 'integral de x' jamás deben activar TOOL
        - 'pon un ejemplo' no es TOOL
        """
        entities = entities or {}

        # Gate 1: Clima / Tiempo vs Reinicio
        if any(w in norm_text for w in ["clima", "tiempo", "temperatura", "pronostico"]):
            if intent in {"LINUX_REINICIAR", "LINUX_APAGAR", "LINUX_CERRAR_SESION"}:
                return False

        # Gate 2: Argentina / Países vs Integrador
        if any(w in norm_text for w in ["argentina", "capital", "pais", "ciudad"]):
            if intent == "ABRIR_INTEGRADOR":
                return False

        # Gate 3: Integrador exige mención explícita
        if intent == "ABRIR_INTEGRADOR":
            if not any(w in norm_text for w in ["integrador", "savp", "tis3", "proyecto integrador", "entorno"]):
                return False

        # Gate 4: 'pon un ejemplo' / 'un ejemplo' -> Conversacional, no tool
        if "ejemplo" in norm_text or "pon un ejemplo" in norm_text or "dame un ejemplo" in norm_text:
            if intent in {"ABRIR_APP", "ENFOCAR_APP", "CAMBIAR_VENTANA"}:
                return False

        # Gate 5: 'busca informacion' / 'busca sobre' -> Conocimiento/Web, no File Tool
        if any(w in norm_text for w in ["informacion", "sobre ", "noticias"]):
            if intent == "BUSCAR_ARCHIVO":
                return False

        # Gate 6: 'deportividad', 'bateria', 'raiz', 'integral de x' aislados no son Tools
        if norm_text in {"deportividad", "bateria", "raiz", "integral de x", "integral", "derivada"}:
            return False

        # Gate 7: Apps aisladas sin verbo de acción no deben ejecutarse automáticamente
        tokens = set(norm_text.split())
        verbos_accion = {
            "abre", "abrir", "inicia", "iniciar", "lanza", "lanzar", "ejecuta", "ejecutar", "arranca", "arrancar",
            "cierra", "cerrar", "termina", "terminar", "apaga", "apagar", "deten", "detener", "para", "parar",
            "reinicia", "reiniciar", "bloquea", "bloquear", "suspende", "suspender", "sube", "subir", "baja", "bajar",
            "crea", "crear", "mueve", "mover", "copia", "copiar", "elimina", "eliminar", "borra", "borrar", "busca", "buscar",
        }
        comandos_dev = {"git pull", "git push", "git status", "git log", "docker up", "docker down", "docker compose", "php artisan", "flutter run", "python"}

        if intent in {"ABRIR_APP", "CERRAR_APP", "ENFOCAR_APP", "MINIMIZAR_APP", "MAXIMIZAR_APP", "LINUX_APAGAR", "LINUX_REINICIAR", "LINUX_BLOQUEAR", "LINUX_CERRAR_SESION"}:
            tiene_verbo = bool(tokens & verbos_accion) or any(cmd in norm_text for cmd in comandos_dev)
            if not tiene_verbo:
                return False

        # Gate 8: Consultas de recursos de sistema exigen términos explícitos
        if intent == "LINUX_RAM" and not any(w in norm_text for w in ["ram", "memoria"]):
            return False
        if intent == "LINUX_CPU" and not any(w in norm_text for w in ["cpu", "procesador"]):
            return False
        if intent == "LINUX_DISCO" and not any(w in norm_text for w in ["disco", "almacenamiento", "espacio"]):
            return False
        if intent == "LINUX_PROCESOS" and not any(w in norm_text for w in ["procesos", "htop", "top"]):
            return False

        return True

    def _is_explicit_conversational_query(self, norm_text: str) -> bool:
        """Identifica consultas que explícitamente solicitan explicaciones."""
        conversational_starters = [
            "que opinas", "explicame", "explica", "como funciona",
            "por que", "diferencia entre", "cual es el significado",
            "escribe", "genera", "ayudame a entender", "puedes explicar",
            "como escribirias", "como programarias", "dame un ejemplo",
            "pon un ejemplo", "un ejemplo", "busca informacion", "busca sobre",
        ]
        return any(norm_text.startswith(s) or f" {s} " in f" {norm_text} " for s in conversational_starters)

    def _is_conversational_query(self, norm_text: str) -> bool:
        """Heurística para identificar consultas generales."""
        return len(norm_text.split()) >= 4

    def negation_response(self, text: str) -> str:
        if re.search(r"\b(?:no se|no estoy segur[oa]|tal vez|quizas|deberia)\b", self._normalize(text)):
            return "No ejecutaré ninguna acción. ¿Qué acción concreta deseas solicitar?"
        return "Entendido. No ejecutaré ninguna acción."

    def has_ambiguous_action(self, text: str) -> bool:
        norm = self._normalize(text)
        conditional = re.search(r"\b(?:que pasaria si|en caso de que|supongamos|tal vez|quizas)\b", norm)
        action = r"(?:apaga|apagar|reinicia|reiniciar|bloquea|bloquear|elimina|eliminar|borra|borrar|cierra|cerrar|mueve|mover|copia|copiar|abre|abrir|crea|crear|renombra|renombrar|suspende|suspender|deten|detener)"
        multiple = re.search(rf"\b{action}\b.*?\b(?:y|o|luego|despues)\s+(?:luego\s+|despues\s+)?{action}\b", norm)
        return bool(conditional or multiple)

    def is_negated(self, text: str) -> bool:
        """Bloquea negaciones explícitas antes de resolver acciones o parámetros."""
        return bool(re.search(
            r"\b(?:no|nunca|jamas|tampoco|evita|evitar|abstente)\b"
            r"|\bsin\s+(?:abrir|cerrar|reiniciar|apagar|borrar|eliminar|ejecutar|hacer)\b",
            self._normalize(text),
        ))

    def _normalize(self, text: str) -> str:
        t = unicodedata.normalize("NFKD", text).encode("ASCII", "ignore").decode("utf-8")
        t = re.sub(r"[^\w\s]", " ", t)
        return re.sub(r"\s+", " ", t).strip().lower()


intelligence_router = IntelligenceRouter()
