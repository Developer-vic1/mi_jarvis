"""
nucleo/conversacion.py — Gestor de conversaciones multi-turno y contexto para Jarvis.

Responsabilidades:
- Mantener el contexto de conversación cuando faltan parámetros para una intención.
- Gestionar estados: ESPERANDO_CONFIRMACION, ESPERANDO_DATO, ESPERANDO_COMANDO.
- Parsear respuestas de confirmación ("sí", "correcto", "afirmativo", "no", "cancela").
- Enrutar respuestas consecutivas a preguntas pendientes.
- Permitir cancelación explícita ("Jarvis, cancela").
"""

import logging
import time
from typing import Any, Dict, Optional, Tuple

from eventos.bus import bus, Eventos

logger = logging.getLogger("jarvis.conversacion")

TIMEOUT_RESPUESTA_PREGUNTA = 5.0  # Segundos máximos esperando respuesta (5.0s según especificación)

FRASES_CONFIRMACION_AFIRMATIVA = {
    "sí", "si", "sí, hazlo", "si hazlo", "correcto", "afirmativo", "adelante",
    "hazlo", "claro", "por supuesto", "de acuerdo", "confirmado", "procede",
    "sí señor", "si señor", "hazlo por favor", "sí por favor", "si por favor",
    "ok", "okay", "dale", "definitivamente", "creala", "créala", "créalo", "crealo"
}

FRASES_CONFIRMACION_NEGATIVA = {
    "no", "no quiero", "cancela", "cancelar", "abortar", "detener", "no hazlo",
    "déjalo", "dejalo", "olvídalo", "olvidalo", "olvídate", "olvidate",
    "mejor no", "no gracias", "espera", "para", "no lo hagas", "nopes"
}


class GestorConversacion:
    """
    Gestiona conversaciones de múltiples turnos, confirmaciones y parámetros faltantes.
    """

    def __init__(self) -> None:
        self._intencion_pendiente: Optional[str] = None
        self._parametro_pendiente: Optional[str] = None
        self._entidades_acumuladas: Dict[str, Any] = {}
        self._pregunta_formulada: Optional[str] = None
        self._timestamp_pregunta: float = 0.0
        self._contexto_adicional: Dict[str, Any] = {}
        self._estado_conversacion: str = "ESPERANDO_COMANDO"  # ESPERANDO_COMANDO, ESPERANDO_DATO, ESPERANDO_CONFIRMACION
        self._comando_previo: Optional[str] = None
        self._requiere_confirmacion: bool = False
        self._accion_pendiente: Optional[str] = None

    @property
    def estado_conversacion(self) -> str:
        return self._estado_conversacion

    @property
    def hay_conversacion_pendiente(self) -> bool:
        """True si hay un turno conversacional esperando respuesta del usuario."""
        if not self._intencion_pendiente and not self._requiere_confirmacion:
            return False
        if (time.time() - self._timestamp_pregunta) > TIMEOUT_RESPUESTA_PREGUNTA:
            self.limpiar()
            return False
        return True

    @property
    def intencion_pendiente(self) -> Optional[str]:
        return self._intencion_pendiente

    @property
    def parametro_pendiente(self) -> Optional[str]:
        return self._parametro_pendiente

    @property
    def requiere_confirmacion(self) -> bool:
        return self._requiere_confirmacion

    def registrar_pregunta(
        self,
        intencion: str,
        parametro_faltante: str,
        pregunta: str,
        entidades_existentes: Optional[Dict[str, Any]] = None,
    ) -> None:
        """Registra una pregunta realizada al usuario para recopilar un dato faltante."""
        self._intencion_pendiente = intencion
        self._parametro_pendiente = parametro_faltante
        self._entidades_acumuladas = dict(entidades_existentes) if entidades_existentes else {}
        self._pregunta_formulada = pregunta
        self._timestamp_pregunta = time.time()
        self._estado_conversacion = "ESPERANDO_DATO"

        bus.emitir(Eventos.ESPERANDO, {
            "pregunta": pregunta,
            "intencion": intencion,
            "parametro": parametro_faltante,
        })
        logger.info(
            "Conversación multi-turno (ESPERANDO_DATO): intent=%s esperando=%s ('%s')",
            intencion, parametro_faltante, pregunta
        )

    def registrar_solicitud_confirmacion(
        self,
        intencion: str,
        accion: str,
        pregunta: str,
        entidades: Optional[Dict[str, Any]] = None,
    ) -> None:
        """Registra una solicitud de confirmación afirmativa/negativa (ej. eliminar archivo)."""
        self._intencion_pendiente = intencion
        self._accion_pendiente = accion
        self._requiere_confirmacion = True
        self._pregunta_formulada = pregunta
        self._entidades_acumuladas = dict(entidades) if entidades else {}
        self._timestamp_pregunta = time.time()
        self._estado_conversacion = "ESPERANDO_CONFIRMACION"

        bus.emitir(Eventos.ESPERANDO, {
            "pregunta": pregunta,
            "intencion": intencion,
            "accion": accion,
        })
        logger.info(
            "Conversación multi-turno (ESPERANDO_CONFIRMACION): intent=%s accion=%s",
            intencion, accion
        )

    def es_confirmacion_afirmativa(self, texto: str) -> bool:
        """Evalúa si el texto del usuario es una confirmación afirmativa."""
        txt = texto.lower().strip()
        return txt in FRASES_CONFIRMACION_AFIRMATIVA or any(txt.startswith(f) for f in ["si ", "sí "])

    def es_confirmacion_negativa(self, texto: str) -> bool:
        """Evalúa si el texto del usuario es una cancelación o negativa."""
        txt = texto.lower().strip()
        return txt in FRASES_CONFIRMACION_NEGATIVA or any(txt.startswith(f) for f in ["no ", "cancela "])

    def resolver_respuesta(self, texto_usuario: str) -> Tuple[Optional[str], Dict[str, Any]]:
        """
        Resuelve la respuesta del usuario para el dato o confirmación pendiente.
        """
        if not self.hay_conversacion_pendiente:
            return None, {}

        self._comando_previo = texto_usuario.strip()

        # Si estábamos esperando confirmación
        if self._requiere_confirmacion:
            if self.es_confirmacion_afirmativa(texto_usuario):
                intencion = self._intencion_pendiente
                entidades = dict(self._entidades_acumuladas)
                entidades["_confirmado"] = True
                self.limpiar()
                return intencion, entidades
            else:
                # Cancelado por el usuario
                self.limpiar()
                return "CANCELADO", {"mensaje": "Operación cancelada por el usuario."}

        # Si estábamos esperando un dato (parámetro)
        valor = texto_usuario.strip()
        intencion = self._intencion_pendiente
        param = self._parametro_pendiente

        if param:
            self._entidades_acumuladas[param] = valor

        entidades_completas = dict(self._entidades_acumuladas)
        logger.info(
            "Parámetro '%s' resuelto con valor: '%s' para intencion '%s'",
            param, valor, intencion
        )

        self.limpiar()
        return intencion, entidades_completas

    def verificar_timeout(self) -> bool:
        """
        Comprueba si han transcurrido más de 5 segundos desde la pregunta.

        Returns:
            True si expiró el tiempo de respuesta.
        """
        if self._intencion_pendiente and (time.time() - self._timestamp_pregunta) > TIMEOUT_RESPUESTA_PREGUNTA:
            logger.info("Timeout conversacional expirado.")
            self.limpiar()
            return True
        return False

    def cancelar(self) -> None:
        """Aborta cualquier conversación o pregunta pendiente."""

        if self._intencion_pendiente or self._requiere_confirmacion:
            logger.info("Conversación pendiente cancelada por el usuario.")
            self.limpiar()

    def limpiar(self) -> None:
        """Restablece el estado a ESPERANDO_COMANDO."""
        self._intencion_pendiente = None
        self._parametro_pendiente = None
        self._entidades_acumuladas.clear()
        self._pregunta_formulada = None
        self._timestamp_pregunta = 0.0
        self._requiere_confirmacion = False
        self._accion_pendiente = None
        self._estado_conversacion = "ESPERANDO_COMANDO"


# Singleton global de conversación
gestor_conversacion = GestorConversacion()
