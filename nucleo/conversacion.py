"""
nucleo/conversacion.py — Gestor de conversaciones multi-turno y contexto para Jarvis.

Responsabilidades:
- Mantener el contexto de conversación cuando faltan parámetros para una intención
  o cuando una acción requiere confirmación.
- Gestionar ciclo de vida de ConversationContext (conversation_id, turn_id, timeout).
- Parsear respuestas afirmativas, negativas, ambiguas o de datos contextuales.
- Timeout conversacional determinista (6–10 segundos).
- Prevención de auto-confirmaciones o ejecución de acciones viejas sin contexto.
"""

from __future__ import annotations

import logging
import re
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple, Iterator

from eventos.bus import bus, Eventos

logger = logging.getLogger("jarvis.conversacion")

TIMEOUT_RESPUESTA_PREGUNTA = 8.0  # 8.0s por defecto para preguntas multi-turno

# Respuestas afirmativas normalizadas
FRASES_CONFIRMACION_AFIRMATIVA = {
    "si", "sí", "si señor", "sí señor", "si senor", "claro", "claro que si", "claro que sí",
    "correcto", "de acuerdo", "vale", "ok", "okay", "hazlo", "adelante", "procede",
    "por supuesto", "afirmativo", "eso", "exacto", "dale", "hazlo por favor",
    "si por favor", "sí por favor", "confirmo", "confirmado", "definitivamente",
    "creala", "créala", "crealo", "créalo", "ejecuta", "ejecutalo", "ejecútalo",
    "abrelo", "ábrelo", "abrela", "ábrela", "si hazlo", "sí hazlo", "afirmativa",
    "positivo", "proceda", "proceder", "bueno", "va", "hagamoslo", "hagámoslo"
}

# Respuestas negativas o de cancelación
FRASES_CONFIRMACION_NEGATIVA = {
    "no", "no señor", "no senor", "negativo", "cancela", "cancelar", "dejalo", "déjalo",
    "mejor no", "no lo hagas", "olvidalo", "olvídalo", "para", "detente", "no quiero",
    "abortar", "no gracias", "espera", "no hagas eso", "nopes", "no por favor",
    "no hagas nada", "descarta", "descartar", "ninguno", "ninguna", "olvidate", "olvídate"
}

# Respuestas ambiguas que requieren aclaración
FRASES_AMBIGUAS = {
    "mmm", "mm", "quizas", "quizás", "no se", "no sé", "puede ser", "tal vez",
    "no estoy seguro", "no estoy segura", "depende", "hum", "no se la verdad",
    "no sabria decirte", "no sabría decirte"
}


@dataclass
class ConversationContext:
    """Contexto de un turno conversacional activo esperando respuesta."""
    conversation_id: str = field(default_factory=lambda: str(uuid.uuid4())[:8])
    turn_id: int = 1
    pending_question: str = ""
    question_type: str = "YES_NO"  # YES_NO, CHOICE, TEXT, NUMBER, CONFIRMATION, APP, PATH, DATE, TIME
    expected_response: str = "YES_NO"
    created_at: float = field(default_factory=time.time)
    expires_at: float = field(default_factory=lambda: time.time() + TIMEOUT_RESPUESTA_PREGUNTA)
    origin_intent: str = ""
    origin_entities: Dict[str, Any] = field(default_factory=dict)
    pending_action: Optional[str] = None
    missing_param: str = ""
    choices: List[str] = field(default_factory=list)
    attempt_count: int = 0
    max_attempts: int = 2

    @property
    def is_expired(self) -> bool:
        return time.time() > self.expires_at


class ConversacionResultado:
    """
    Resultado de la resolución conversacional.
    Compatible tanto con acceso por propiedades (estado, intencion, entidades, mensaje)
    como con desempaquetado de 2 tuplas (intencion, entidades) para tests heredados.
    """

    def __init__(
        self,
        estado: str,
        intencion: Optional[str] = None,
        entidades: Optional[Dict[str, Any]] = None,
        mensaje: Optional[str] = None,
    ) -> None:
        self.estado = estado
        self.intencion = intencion
        self.entidades = entidades or {}
        self.mensaje = mensaje

    def __iter__(self) -> Iterator[Any]:
        return iter((self.intencion, self.entidades))

    def __getitem__(self, index: int) -> Any:
        return (self.intencion, self.entidades)[index]

    def __len__(self) -> int:
        return 2

    def __repr__(self) -> str:
        return f"ConversacionResultado(estado='{self.estado}', intencion='{self.intencion}', entidades={self.entidades}, mensaje='{self.mensaje}')"


class GestorConversacion:
    """
    Gestiona conversaciones multi-turno, confirmaciones explícitas y parámetros faltantes.
    """

    def __init__(self) -> None:
        self._contexto_actual: Optional[ConversationContext] = None
        self._timestamp_pregunta: float = 0.0
        self._followup_hasta: float = 0.0
        self._duracion_followup: float = 6.0

    @property
    def contexto_actual(self) -> Optional[ConversationContext]:
        return self._contexto_actual

    @property
    def estado_conversacion(self) -> str:
        if not self._contexto_actual or self._contexto_actual.is_expired:
            return "ESPERANDO_COMANDO"
        if self._contexto_actual.question_type in {"YES_NO", "CONFIRMATION"}:
            return "ESPERANDO_CONFIRMACION"
        return "ESPERANDO_DATO"

    @property
    def hay_conversacion_pendiente(self) -> bool:
        """True si hay un turno conversacional esperando respuesta del usuario y no ha expirado."""
        if not self._contexto_actual:
            return False
        if self._contexto_actual.is_expired or (self._timestamp_pregunta > 0 and time.time() - self._timestamp_pregunta > TIMEOUT_RESPUESTA_PREGUNTA):
            logger.info("Contexto conversacional expirado por timeout.")
            self.limpiar()
            return False
        return True

    @property
    def intencion_pendiente(self) -> Optional[str]:
        return self._contexto_actual.origin_intent if self._contexto_actual else None

    @property
    def parametro_pendiente(self) -> Optional[str]:
        return self._contexto_actual.missing_param if self._contexto_actual else None

    @property
    def requiere_confirmacion(self) -> bool:
        if not self._contexto_actual:
            return False
        return self._contexto_actual.question_type in {"YES_NO", "CONFIRMATION"}

    @property
    def ventana_followup_activa(self) -> bool:
        """True si estamos en una ventana de seguimiento tras responder."""
        return time.time() < self._followup_hasta

    def activar_ventana_followup(self, duracion: float = 6.0) -> None:
        """Mantiene abierta la escucha continua para seguimiento natural."""
        self._followup_hasta = time.time() + duracion

    def registrar_pregunta(
        self,
        intencion: str,
        parametro_faltante: str,
        pregunta: str,
        entidades_existentes: Optional[Dict[str, Any]] = None,
        question_type: str = "TEXT",
        timeout: float = TIMEOUT_RESPUESTA_PREGUNTA,
    ) -> ConversationContext:
        """Registra una pregunta realizada al usuario para recopilar un parámetro faltante."""
        now = time.time()
        ctx = ConversationContext(
            turn_id=1,
            pending_question=pregunta,
            question_type=question_type,
            expected_response=question_type,
            created_at=now,
            expires_at=now + timeout,
            origin_intent=intencion,
            origin_entities=dict(entidades_existentes) if entidades_existentes else {},
            missing_param=parametro_faltante,
        )
        self._contexto_actual = ctx
        self._timestamp_pregunta = now

        bus.emitir(Eventos.ESPERANDO, {
            "pregunta": pregunta,
            "intencion": intencion,
            "parametro": parametro_faltante,
            "question_type": question_type,
            "conversation_id": ctx.conversation_id,
        })
        logger.info(
            "Conversación multi-turno (ESPERANDO_DATO): intent=%s param=%s ('%s')",
            intencion, parametro_faltante, pregunta
        )
        return ctx

    def registrar_solicitud_confirmacion(
        self,
        intencion: str,
        accion: str,
        pregunta: str,
        entidades: Optional[Dict[str, Any]] = None,
        timeout: float = TIMEOUT_RESPUESTA_PREGUNTA,
    ) -> ConversationContext:
        """Registra una solicitud de confirmación afirmativa/negativa."""
        now = time.time()
        ctx = ConversationContext(
            turn_id=1,
            pending_question=pregunta,
            question_type="YES_NO",
            expected_response="YES_NO",
            created_at=now,
            expires_at=now + timeout,
            origin_intent=intencion,
            origin_entities=dict(entidades) if entidades else {},
            pending_action=accion,
        )
        self._contexto_actual = ctx
        self._timestamp_pregunta = now

        bus.emitir(Eventos.ESPERANDO, {
            "pregunta": pregunta,
            "intencion": intencion,
            "accion": accion,
            "question_type": "YES_NO",
            "conversation_id": ctx.conversation_id,
        })
        logger.info(
            "Conversación multi-turno (ESPERANDO_CONFIRMACION): intent=%s accion=%s ('%s')",
            intencion, accion, pregunta
        )
        return ctx

    def es_confirmacion_afirmativa(self, texto: str) -> bool:
        """Evalúa de forma determinista y segura si el texto del usuario es afirmativo."""
        txt = self._normalizar_texto(texto)
        if not txt:
            return False
        if txt in FRASES_CONFIRMACION_AFIRMATIVA:
            return True
        for f in ["si ", "sí ", "claro ", "ok ", "por supuesto ", "vale "]:
            if txt.startswith(f):
                resto = txt[len(f):].strip()
                if not any(neg in resto for neg in ["no ", "pero no", "cancela", "para"]):
                    return True
        return False

    def es_confirmacion_negativa(self, texto: str) -> bool:
        """Evalúa si el texto del usuario es una cancelación o rechazo."""
        txt = self._normalizar_texto(texto)
        if not txt:
            return False
        if txt in FRASES_CONFIRMACION_NEGATIVA:
            return True
        for f in ["no ", "cancela ", "cancelar ", "mejor no ", "para ", "déjalo "]:
            if txt.startswith(f):
                return True
        return False

    def es_respuesta_ambigua(self, texto: str) -> bool:
        """Evalúa si la respuesta es ambigua y no define sí/no ni un dato claro."""
        txt = self._normalizar_texto(texto)
        return txt in FRASES_AMBIGUAS or txt in {"talvez", "quizas", "no se"}

    def resolver_respuesta(self, texto_usuario: str) -> ConversacionResultado:
        """
        Resuelve la respuesta del usuario según el contexto conversacional activo.
        """
        if not self.hay_conversacion_pendiente or not self._contexto_actual:
            return ConversacionResultado("NO_CONTEXT", None, {}, None)

        ctx = self._contexto_actual
        texto_limpio = texto_usuario.strip()

        # ── 1. Caso YES_NO / CONFIRMATION ─────────────────────────────────────
        if ctx.question_type in {"YES_NO", "CONFIRMATION"}:
            if self.es_confirmacion_afirmativa(texto_limpio):
                intencion = ctx.origin_intent
                entidades = dict(ctx.origin_entities)
                entidades["_confirmado"] = True
                self.limpiar()
                return ConversacionResultado("CONFIRMED", intencion, entidades, None)

            if self.es_confirmacion_negativa(texto_limpio):
                self.limpiar()
                return ConversacionResultado("CANCELLED", "CANCELADO", {"mensaje": "Operación cancelada."}, "Entendido, cancelando la operación.")

            if self.es_respuesta_ambigua(texto_limpio):
                ctx.attempt_count += 1
                if ctx.attempt_count >= ctx.max_attempts:
                    self.limpiar()
                    return ConversacionResultado("CANCELLED", "CANCELADO", {"mensaje": "Operación cancelada por ambigüedad."}, "No pude entender su respuesta. Cancelando la operación.")
                ctx.expires_at = time.time() + TIMEOUT_RESPUESTA_PREGUNTA
                self._timestamp_pregunta = time.time()
                return ConversacionResultado("AMBIGUOUS", None, {}, "No estoy seguro de haber entendido. ¿Desea que lo haga? Diga sí o no.")

            if any(c in self._normalizar_texto(texto_limpio) for c in ["cancela", "cancelar", "olvidalo", "olvídalo", "dejalo"]):
                self.limpiar()
                return ConversacionResultado("CANCELLED", "CANCELADO", {"mensaje": "Operación cancelada por el usuario."}, "Operación cancelada.")

            ctx.attempt_count += 1
            if ctx.attempt_count >= ctx.max_attempts:
                self.limpiar()
                return ConversacionResultado("CANCELLED", "CANCELADO", {"mensaje": "Operación cancelada."}, "No comprendí la confirmación. Quedo a su disposición.")
            ctx.expires_at = time.time() + TIMEOUT_RESPUESTA_PREGUNTA
            self._timestamp_pregunta = time.time()
            return ConversacionResultado("AMBIGUOUS", None, {}, "Por favor, responda sí o no para confirmar.")

        # ── 2. Caso Extracción de Parámetro Faltante ───────────────────────────
        intencion = ctx.origin_intent
        param = ctx.missing_param
        entidades = dict(ctx.origin_entities)

        valor = self._extraer_valor_parametro(param, texto_limpio)
        if valor:
            entidades[param] = valor
            logger.info("Parámetro multi-turno '%s' resuelto: '%s' para intencion '%s'", param, valor, intencion)
            self.limpiar()
            return ConversacionResultado("PARAM_RESOLVED", intencion, entidades, None)

        ctx.attempt_count += 1
        if ctx.attempt_count >= ctx.max_attempts:
            self.limpiar()
            return ConversacionResultado("CANCELLED", "CANCELADO", {}, "No alcancé a capturar el dato. Cancelando la petición.")
        return ConversacionResultado("AMBIGUOUS", None, {}, f"¿Podría repetir el valor para {param}?")

    def _extraer_valor_parametro(self, param: str, texto: str) -> str:
        """Extrae y sanea el valor del parámetro faltante según su tipo."""
        txt = texto.strip()
        if param in {"destino", "carpeta", "origen", "path"}:
            txt_norm = re.sub(r"^(?:al?|hacia|en|para|la\s+carpeta)\s+", "", txt, flags=re.IGNORECASE).strip()
            return txt_norm if txt_norm else txt
        if param == "app":
            txt_norm = re.sub(r"^(?:abre|abrir|ejecuta|inicia|la\s+aplicacion|la\s+app)\s+", "", txt, flags=re.IGNORECASE).strip()
            return txt_norm if txt_norm else txt
        if param == "nombre":
            txt_norm = re.sub(r"^(?:llamada?|con\s+el\s+nombre|titulada?)\s+", "", txt, flags=re.IGNORECASE).strip()
            return txt_norm if txt_norm else txt
        return txt

    def _normalizar_texto(self, texto: str) -> str:
        """Normalización simple para comparación conversacional."""
        t = texto.lower().strip()
        t = re.sub(r"[^\w\s\u00f1]", " ", t)
        t = re.sub(r"\s+", " ", t).strip()
        return t

    def verificar_timeout(self) -> bool:
        """
        Comprueba si expiró el tiempo de respuesta del contexto actual.
        """
        if self._contexto_actual and (self._contexto_actual.is_expired or (self._timestamp_pregunta > 0 and time.time() - self._timestamp_pregunta > 5.0)):
            logger.info("Timeout conversacional multi-turno expirado.")
            self.limpiar()
            return True
        return False

    def cancelar(self) -> None:
        """Aborta explícitamente cualquier conversación o pregunta pendiente."""
        if self._contexto_actual:
            logger.info("Conversación pendiente cancelada explícitamente.")
            self.limpiar()

    def limpiar(self) -> None:
        """Restablece el estado conversacional a reposo."""
        self._contexto_actual = None
        self._timestamp_pregunta = 0.0
        self._followup_hasta = 0.0


# Singleton global de conversación
gestor_conversacion = GestorConversacion()
