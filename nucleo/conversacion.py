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
from threading import RLock

from nucleo.tool_policy import Confirmation, ToolSession
from typing import Any, Dict, List, Optional, Tuple, Iterator

from eventos.bus import bus, Eventos

logger = logging.getLogger("jarvis.conversacion")

TIMEOUT_RESPUESTA_PREGUNTA = 8.0
TIMEOUT_DATO = 5.0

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
    confirmation: Confirmation | None = field(default=None, repr=False)
    target: str | None = field(default=None, repr=False)
    route_text: str = field(default='', repr=False)

    @property
    def is_expired(self) -> bool:
        return time.time() >= self.expires_at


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
        *, context: ConversationContext | None = None,
    ) -> None:
        self.estado = estado
        self.intencion = intencion
        self.entidades = entidades or {}
        self.mensaje = mensaje
        self.context = context

    def __iter__(self) -> Iterator[Any]:
        return iter((self.intencion, self.entidades))

    def __getitem__(self, index: int) -> Any:
        return (self.intencion, self.entidades)[index]

    def __len__(self) -> int:
        return 2

    def __repr__(self) -> str:
        return f"ConversacionResultado(estado={self.estado!r}, intencion={self.intencion!r})"


class GestorConversacion:
    """
    Gestiona conversaciones multi-turno, confirmaciones explícitas y parámetros faltantes.
    """

    def __init__(self, session: ToolSession | None = None) -> None:
        self.session = session or ToolSession('local_desktop_user')
        self._lock = RLock()
        self._expired = False
        self._released_confirmation: Confirmation | None = None
        self._contexto_actual: Optional[ConversationContext] = None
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
        with self._lock:
            self.verificar_timeout()
            return self._contexto_actual is not None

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
        timeout: float = TIMEOUT_DATO,
        *, route_text: str = "",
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
            route_text=route_text,
        )
        with self._lock:
            self.limpiar()
            self._contexto_actual = ctx

        bus.emitir(Eventos.ESPERANDO, {
            "intencion": intencion,
            "parametro": parametro_faltante,
            "question_type": question_type,
        })
        logger.info("Conversación a la espera de un parámetro.")
        return ctx

    def registrar_solicitud_confirmacion(
        self,
        intencion: str,
        accion: str,
        pregunta: str,
        entidades: Optional[Dict[str, Any]] = None,
        timeout: float = TIMEOUT_RESPUESTA_PREGUNTA,
        *, target: str | None = None,
    ) -> ConversationContext:
        """Registra una solicitud de confirmación afirmativa/negativa."""
        now = time.time()
        args = dict(entidades or {})
        bound_args = args if target is None else args | {"_target": target}
        confirmation = Confirmation.issue(self.session, intencion, bound_args, now + timeout)
        ctx = ConversationContext(
            conversation_id=confirmation.token,
            pending_question=pregunta,
            question_type="YES_NO",
            expected_response="YES_NO",
            created_at=now,
            expires_at=confirmation.expires_at,
            origin_intent=intencion,
            origin_entities=args,
            pending_action=accion,
            confirmation=confirmation,
            target=target,
        )
        with self._lock:
            self.limpiar()
            self._contexto_actual = ctx
        bus.emitir(Eventos.ESPERANDO, {"intencion": intencion, "question_type": "YES_NO"})
        return ctx

    def es_confirmacion_afirmativa(self, texto: str) -> bool:
        """Evalúa de forma determinista y segura si el texto del usuario es afirmativo."""
        return self._normalizar_texto(texto) in FRASES_CONFIRMACION_AFIRMATIVA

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

    def resolver_respuesta(
        self, texto_usuario: str, *, token: str | None = None,
        session: ToolSession | None = None, explicit_token: bool = False,
    ) -> ConversacionResultado:
        with self._lock:
            if session is not None and session is not self.session:
                return ConversacionResultado("DENIED")
            if not self.hay_conversacion_pendiente:
                expired, self._expired = self._expired, False
                return ConversacionResultado("EXPIRED" if expired else "NO_CONTEXT")
            ctx = self._contexto_actual
            if token is not None and (not ctx.confirmation or token != ctx.conversation_id):
                return ConversacionResultado("DENIED")
            if explicit_token and ctx.confirmation and token is None:
                return ConversacionResultado("DENIED")
            return self._resolver_turno(ctx, texto_usuario.strip(), token)

    def _resolver_turno(self, ctx: ConversationContext, texto_limpio: str, token: str | None) -> ConversacionResultado:
        if ctx.confirmation:
            if self.es_confirmacion_negativa(texto_limpio):
                self.limpiar()
                return ConversacionResultado("CANCELLED", mensaje="Operación cancelada.")
            if self.es_confirmacion_afirmativa(texto_limpio):
                bound = ctx.origin_entities if ctx.target is None else ctx.origin_entities | {"_target": ctx.target}
                if not ctx.confirmation.approve(self.session, token or ctx.conversation_id, ctx.origin_intent, bound):
                    self.limpiar()
                    return ConversacionResultado("DENIED")
                self._contexto_actual = None
                self.limpiar()
                self._released_confirmation = ctx.confirmation
                return ConversacionResultado(
                    "CONFIRMED", ctx.origin_intent, ctx.origin_entities | {"_confirmado": True}, context=ctx,
                )
            ctx.attempt_count += 1
            if ctx.attempt_count >= ctx.max_attempts:
                self.limpiar()
                return ConversacionResultado("CANCELLED", mensaje="Operación cancelada por ambigüedad.")
            return ConversacionResultado("AMBIGUOUS", mensaje="¿Deseas confirmar esa única operación?")

        # ── 2. Caso Extracción de Parámetro Faltante ───────────────────────────
        intencion = ctx.origin_intent
        param = ctx.missing_param
        entidades = dict(ctx.origin_entities)

        valor = self._extraer_valor_parametro(param, texto_limpio)
        if valor:
            entidades[param] = valor
            self.limpiar()
            return ConversacionResultado("PARAM_RESOLVED", intencion, entidades, context=ctx)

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
        with self._lock:
            if self._contexto_actual and self._contexto_actual.is_expired:
                self.limpiar()
                self._expired = True
                return True
            return False

    def cancelar(self) -> None:
        self.limpiar()

    def limpiar(self) -> None:
        """Revoke the live confirmation and reset dialogue state."""
        with self._lock:
            if self._released_confirmation:
                self._released_confirmation.revoke()
                self._released_confirmation = None
            if self._contexto_actual and self._contexto_actual.confirmation:
                self._contexto_actual.confirmation.revoke()
            self._contexto_actual = None
            self._followup_hasta = 0.0
            self._expired = False


# Singleton global de conversación
gestor_conversacion = GestorConversacion()
