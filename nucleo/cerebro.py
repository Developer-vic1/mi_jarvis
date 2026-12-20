"""
nucleo/cerebro.py — Motor central de Jarvis. Máquina de estados conversacional.

Responsabilidades:
- Coordinar NLP → Plugin → Voz → Memoria → Log
- Gestionar el estado de la sesión conversacional (incluyendo multi-turno y AWAITING_REPLY)
- Manejar confirmaciones y preguntas pendientes
- Registrar cada interacción en logs y memoria
- Emitir eventos al EventBus para sincronizar la interfaz gráfica
"""

from __future__ import annotations

import logging
import time
from enum import Enum, auto
from typing import Any, Dict, Optional, Tuple

from nucleo.nlp import analizar, ResultadoNLP
from nucleo.voz import hablar, frase_aleatoria
from nucleo.memoria import (
    guardar_interaccion,
    resolver_alias,
    registrar_app_usada,
)
from pathlib import Path
from threading import RLock

from nucleo.conversacion import GestorConversacion, gestor_conversacion, FRASES_CONFIRMACION_AFIRMATIVA
from nucleo.privacy import redact
from nucleo.tool_policy import DISALLOWED, ToolResult, execute, valid_arguments
from config import TIMEOUT_SESION, WAKE_WORDS, SLEEP_WORDS
from eventos.bus import bus, Eventos

import plugins
import plugins.aplicaciones    # noqa: F401
import plugins.ventanas        # noqa: F401
import plugins.linux           # noqa: F401
import plugins.web             # noqa: F401
import plugins.archivos        # noqa: F401
import plugins.calculadora     # noqa: F401
import plugins.datetime_info   # noqa: F401
import plugins.definiciones    # noqa: F401
import plugins.desarrollo      # noqa: F401
import plugins.ayuda           # noqa: F401

logger = logging.getLogger("jarvis.cerebro")


# ─────────────────────────────────────────────────────────────────────────────
# MÁQUINA DE ESTADOS
# ─────────────────────────────────────────────────────────────────────────────

class EstadoJarvis(Enum):
    """Estados posibles del asistente."""
    REPOSO = auto()                 # Esperando wake word
    DESPERTANDO = auto()            # Detectó wake word, transición
    ESCUCHANDO = auto()             # Sesión activa, esperando comando
    PROCESANDO = auto()             # Analizando con NLP
    EJECUTANDO = auto()             # Ejecutando acción/plugin
    HABLANDO = auto()               # TTS activo
    EXITO = auto()                  # Acción completada con éxito
    ERROR = auto()                  # Error en ejecución
    ESPERANDO_CONFIRMACION = auto() # Esperando confirmación sí/no
    ESPERANDO_RESPUESTA = auto()    # Esperando respuesta contextual (AWAITING_REPLY)


class Cerebro:
    """
    Motor central de Jarvis con gestión de estado conversacional multi-turno.
    """

    def __init__(
        self, salida=None, *, conversacion: GestorConversacion | None = None, botones=False,
        platform_channel: str | None = None,
    ) -> None:
        self.conversacion = GestorConversacion() if conversacion is None else conversacion
        self._botones = botones
        self._entrada = RLock()
        self._platform_channel = platform_channel
        self._platform_runtime = None
        self._platform_pending = None
        self._salida = salida if salida is not None else lambda texto: hablar(texto)
        self._estado = EstadoJarvis.REPOSO
        self._ultima_actividad = 0.0
        self._contexto: Dict[str, Any] = {}

    def inicializar(self) -> None:
        """Inicializa el cerebro: carga plugins y macros."""
        logger.info("Inicializando cerebro de Jarvis...")
        plugins.cargar_todos()
        from macros.gestor_macros import cargar_macros
        cargar_macros()
        logger.info(
            "Plugins cargados: %d (%d intenciones).",
            len(plugins.listar_plugins()),
            sum(len(p.intenciones) for p in plugins.listar_plugins()),
        )

    @property
    def estado(self) -> EstadoJarvis:
        return self._estado

    @property
    def sesion_activa(self) -> bool:
        """True si la sesión conversacional está activa o hay turno pendiente."""
        if self._estado == EstadoJarvis.REPOSO:
            return False
        if self.conversacion.hay_conversacion_pendiente:
            return True
        if self._estado in {EstadoJarvis.ESPERANDO_RESPUESTA, EstadoJarvis.ESPERANDO_CONFIRMACION}:
            return True
        if self._ultima_actividad == 0.0:
            return False
        elapsed = time.time() - self._ultima_actividad
        return elapsed < TIMEOUT_SESION or self.conversacion.ventana_followup_activa

    def _activar_sesion(self) -> None:
        """Activa la sesión conversacional."""
        self._estado = EstadoJarvis.DESPERTANDO
        bus.emitir(Eventos.DESPERTANDO)
        bus.emitir(Eventos.STATE_CHANGED, {"estado": "despertando"})
        time.sleep(0.05)
        self._estado = EstadoJarvis.ESCUCHANDO
        self._ultima_actividad = time.time()
        self._contexto = {}
        bus.emitir(Eventos.ESCUCHANDO)
        bus.emitir(Eventos.STATE_CHANGED, {"estado": "escuchando"})
        logger.info("Sesión activada.")

    def _activar_sesion_silenciosa(self) -> None:
        """Activa la sesión conversacional sin saludo."""
        self._estado = EstadoJarvis.ESCUCHANDO
        self._ultima_actividad = time.time()
        self._contexto = {}
        bus.emitir(Eventos.ESCUCHANDO)
        bus.emitir(Eventos.STATE_CHANGED, {"estado": "escuchando"})

    def _actualizar_actividad(self) -> None:
        """Actualiza el timestamp de última actividad."""
        self._ultima_actividad = time.time()

    def _desactivar_sesion(self) -> None:
        """Pone a Jarvis en modo reposo."""
        self._estado = EstadoJarvis.REPOSO
        self._contexto = {}
        self.conversacion.limpiar()
        bus.emitir(Eventos.REPOSO)
        bus.emitir(Eventos.STATE_CHANGED, {"estado": "reposo"})
        logger.info("Sesión desactivada. Modo reposo.")

    def _timeout_expirado(self) -> bool:
        """Verifica si la sesión ha expirado por inactividad."""
        if self.conversacion.hay_conversacion_pendiente:
            return False
        if self._estado == EstadoJarvis.REPOSO:
            return False
        return (time.time() - self._ultima_actividad) >= TIMEOUT_SESION and not self.conversacion.ventana_followup_activa

    def verificar_timeout(self) -> bool:
        """Verifica y maneja el timeout de sesión o de conversación."""
        if self.conversacion.verificar_timeout():
            logger.info("Pregunta pendiente expiró por timeout.")
            if self._estado in {EstadoJarvis.ESPERANDO_RESPUESTA, EstadoJarvis.ESPERANDO_CONFIRMACION}:
                self._estado = EstadoJarvis.ESCUCHANDO
                bus.emitir(Eventos.ESCUCHANDO)
            return True
        if self._timeout_expirado():
            logger.info("Sesión expirada por inactividad.")
            self._desactivar_sesion()
            return True
        return False

    def es_wake_word(self, texto: str) -> bool:
        es_wake, _ = self.analizar_wake_word(texto)
        return es_wake

    def analizar_wake_word(self, texto: str) -> Tuple[bool, str]:
        if not texto:
            return False, ""
        import re
        texto_norm = texto.lower().strip()
        texto_limpio = re.sub(r"^[^\w\s]+|[^\w\s]+$", "", texto_norm).strip()

        for wake in sorted(WAKE_WORDS, key=len, reverse=True):
            wake_norm = wake.lower().strip()
            if texto_norm == wake_norm or texto_limpio == wake_norm:
                return True, ""
            if texto_norm.startswith(wake_norm):
                resto = texto_norm[len(wake_norm):].strip()
                resto = re.sub(r"^[\s,.:;!?-]+", "", resto).strip()
                return True, resto
            if texto_limpio.startswith(wake_norm):
                resto = texto_limpio[len(wake_norm):].strip()
                resto = re.sub(r"^[\s,.:;!?-]+", "", resto).strip()
                return True, resto

        return False, texto

    def es_sleep_word(self, texto: str) -> bool:
        texto_norm = texto.lower().strip()
        return any(w in texto_norm for w in SLEEP_WORDS)

    def decidir(self, token: str, confirmar: bool) -> str:
        with self._entrada:
            resolved = self.conversacion.resolver_respuesta(
                "sí" if confirmar else "cancela", token=token, explicit_token=True,
            )
            return self._resolver_decision(resolved)

    def _resolver_decision(self, res) -> str:
        if res.estado == "CONFIRMED" and res.context:
            ctx = res.context
            args = {key: value for key, value in res.entidades.items() if key != "_confirmado"}
            if self._platform_pending and res.intencion == self._platform_pending.tool_id:
                request = self._platform_pending
                self._platform_pending = None
                if args == request.bound_args:
                    return self._present_platform(self._platform_runtime.run(request, ctx.confirmation))
                respuesta = "La decisión no corresponde a los argumentos de la solicitud."
                self._salida(respuesta)
                return respuesta
            return self._ejecutar_intencion_directa(
                res.intencion, args, "", routed=True, confirmation=ctx.confirmation, target=ctx.target,
            )
        if res.estado == "EXPIRED":
            message = "La confirmación venció. No tengo ninguna confirmación pendiente."
        elif res.estado == "CANCELLED":
            message = res.mensaje or "Operación cancelada."
        else:
            message = "La decisión no corresponde a la solicitud vigente."
        self._estado = EstadoJarvis.ESCUCHANDO
        self._salida(message)
        return message

    def _platform_input(self, texto: str, *, legacy_intent: str | None = None, entities=None) -> str | None:
        from nucleo.platform_tools.local import legacy_proposal, make_runtime, proposal, summary
        from nucleo.platform_tools.registry import ToolError

        try:
            proposed = proposal(texto) if legacy_intent is None else legacy_proposal(legacy_intent, entities)
            if proposed is None:
                return None
            self.conversacion.cancelar()
            self._platform_pending = None
            if self._platform_runtime is None:
                self._platform_runtime = make_runtime(self.conversacion.session)
            request = self._platform_runtime.prepare(proposed.key, proposed.args, self._platform_channel)
            report = self._platform_runtime.run(request)
        except ToolError as error:
            self.conversacion.cancelar()
            self._platform_pending = None
            heading = "Capacidad no disponible" if error.status in {"unsupported", "not_available"} else "Solicitud denegada"
            respuesta = f"{heading}. {error.code}."
            self._salida(respuesta)
            return respuesta
        if report.status == "needs_confirmation":
            self._platform_pending = request
            pregunta = f"¿Confirmas esta operación? {summary(request.tool_id)}."
            self.conversacion.registrar_solicitud_confirmacion(
                request.tool_id, request.tool_id, pregunta, request.bound_args,
            )
            bus.emitir("tool.finished", report.public_event())
            self._estado = EstadoJarvis.ESPERANDO_CONFIRMACION
            self._salida(pregunta)
            return pregunta
        return self._present_platform(report)

    def _present_platform(self, report) -> str:
        from nucleo.platform_tools.local import describe

        respuesta = describe(report)
        bus.emitir("tool.finished", report.public_event())
        self._estado = EstadoJarvis.ESCUCHANDO
        self._salida(respuesta)
        return respuesta

    def procesar(self, texto_crudo: str) -> Optional[str]:
        with self._entrada:
            if not self.conversacion.session.active:
                return None
            return self._procesar_entrada(texto_crudo)

    def _procesar_entrada(self, texto_crudo: str) -> Optional[str]:
        """
        Procesa una entrada de texto del usuario a través del pipeline completo:
        Barge-in → Cancelación → Multi-turno → Wake Word → NLP → Plugin → Respuesta.
        """
        if not texto_crudo or not texto_crudo.strip():
            return None

        # ── 1. Interrupción Barge-in si TTS está hablando ─────────────────────
        from nucleo.voz import interrumpir_tts, esta_hablando_tts
        if esta_hablando_tts():
            interrumpir_tts()

        tiene_wake, comando_restante = self.analizar_wake_word(texto_crudo)
        if tiene_wake and not comando_restante:
            self.conversacion.cancelar()
        if tiene_wake and comando_restante:
            if not self.sesion_activa:
                self._activar_sesion_silenciosa()
            texto_crudo = comando_restante

        texto_norm = texto_crudo.lower().strip()
        if self._platform_channel and texto_norm.startswith("herramienta "):
            return self._platform_input(texto_crudo)
        from nucleo.intelligence import intelligence_router

        negado = intelligence_router.is_negated(texto_crudo)
        if negado and (self.sesion_activa or tiene_wake):
            if self.conversacion.hay_conversacion_pendiente:
                self.conversacion.cancelar()
                respuesta = "Operación cancelada."
            else:
                respuesta = intelligence_router.negation_response(texto_crudo)
            self._estado = EstadoJarvis.ESCUCHANDO
            self._salida(respuesta)
            return respuesta

        if self._platform_channel:
            platform_result = self._platform_input(texto_crudo)
            if platform_result is not None:
                return platform_result

        # ── 2. Cancelación explícita durante conversación activa ──────────────
        if any(c == texto_norm or texto_norm.startswith(c + " ") for c in ["cancelar", "cancela", "olvidate", "olvidalo", "olvídate", "olvídalo", "dejalo", "déjalo", "no importa"]):
            if self.conversacion.hay_conversacion_pendiente or self._estado in {EstadoJarvis.ESPERANDO_RESPUESTA, EstadoJarvis.ESPERANDO_CONFIRMACION}:
                self.conversacion.cancelar()
                self._estado = EstadoJarvis.ESCUCHANDO
                bus.emitir(Eventos.ESCUCHANDO)
                bus.emitir(Eventos.STATE_CHANGED, {"estado": "escuchando"})
                respuesta = "Operación cancelada, señor."
                self._salida(respuesta)
                return respuesta

        # ── 3. Verificar timeout conversacional ───────────────────────────────
        if self.conversacion.verificar_timeout():
            if self._estado in {EstadoJarvis.ESPERANDO_RESPUESTA, EstadoJarvis.ESPERANDO_CONFIRMACION}:
                self._estado = EstadoJarvis.ESCUCHANDO
                bus.emitir(Eventos.ESCUCHANDO)

        # ── 4. Manejo de Turno Conversacional Pendiente (AWAITING_REPLY) ───────
        if self.conversacion.hay_conversacion_pendiente:
            self._actualizar_actividad()

            # Comprobar si el usuario cambió de tema con un comando completo nuevo
            resultado_nuevo = analizar(texto_crudo)
            es_confirmacion = self.conversacion.es_confirmacion_afirmativa(texto_crudo) or self.conversacion.es_confirmacion_negativa(texto_crudo)

            if resultado_nuevo.tiene_intencion and not es_confirmacion and resultado_nuevo.intencion not in {"CONFIRMAR_ESCUCHA"}:
                logger.info(
                    "Cambio de tema detectado durante pregunta pendiente: cancelando '%s' y ejecutando '%s'",
                    self.conversacion.intencion_pendiente, resultado_nuevo.intencion
                )
                self.conversacion.cancelar()
                return self._procesar_comando(texto_crudo)

            # Resolver con el gestor de conversación
            res = self.conversacion.resolver_respuesta(
                texto_crudo, explicit_token=self._botones and es_confirmacion,
            )
            if res.estado == "CONFIRMED" and res.intencion:
                return self._resolver_decision(res)
            if res.estado == "DENIED":
                respuesta = "Usa los botones de la solicitud vigente para decidir."
                self._salida(respuesta)
                return respuesta
            if res.estado == "PARAM_RESOLVED" and res.intencion:
                ctx = res.context
                extra = " a " if ctx.missing_param == "destino" else " "
                full_command = ctx.route_text + extra + res.entidades[ctx.missing_param]
                route = intelligence_router.route(full_command)
                if route.intent == res.intencion:
                    return self._ejecutar_intencion_directa(
                        res.intencion, route.entities, full_command, routed=True,
                    )
                respuesta = "Repite la instrucción completa con el dato solicitado."
                self._salida(respuesta)
                return respuesta

            if res.estado == "CANCELLED":
                self._estado = EstadoJarvis.ESCUCHANDO
                bus.emitir(Eventos.ESCUCHANDO)
                bus.emitir(Eventos.STATE_CHANGED, {"estado": "escuchando"})
                resp = res.mensaje or "Operación cancelada."
                self._salida(resp)
                self._guardar_interaccion(texto_crudo, "CANCELADO", resp)
                return resp

            elif res.estado == "AMBIGUOUS":
                self._estado = EstadoJarvis.ESPERANDO_RESPUESTA
                bus.emitir(Eventos.ESPERANDO, {"tipo": "AMBIGUO"})
                bus.emitir(Eventos.STATE_CHANGED, {"estado": "esperando"})
                resp = res.mensaje or "No entendí claramente. ¿Desea confirmar? Diga sí o no."
                self._salida(resp)
                return resp

        # ── 5. Análisis de Wake Word ──────────────────────────────────────────
        if tiene_wake and not comando_restante:
            # Wake word pura: activar sesión
            self.conversacion.cancelar()
            self._activar_sesion()
            respuesta = "Sí, señor. ¿En qué puedo ayudarle?"
            self._salida(respuesta)
            return respuesta

        if tiene_wake and comando_restante:
            # Wake word + comando
            self._activar_sesion_silenciosa()
            return self._procesar_comando(comando_restante)

        # ── 6. Protección: "sí" / "no" sueltos sin contexto no ejecutan nada ─
        if self.conversacion._normalizar_texto(texto_crudo) in FRASES_CONFIRMACION_AFIRMATIVA:
            res = self.conversacion.resolver_respuesta(texto_crudo, explicit_token=True)
            if res.estado == "EXPIRED":
                return self._resolver_decision(res)
            respuesta = "No tengo ninguna confirmación pendiente, señor."
            self._salida(respuesta)
            return respuesta

        # ── 7. Estado REPOSO sin wake word: ignorar ───────────────────────────
        if not self.sesion_activa:
            return None

        # ── 8. Verificar timeout general de sesión ────────────────────────────
        if self.verificar_timeout():
            return None

        # ── 9. Estado activo: procesar comando ────────────────────────────────
        self._actualizar_actividad()

        if self.es_sleep_word(texto_crudo):
            self._desactivar_sesion()
            self._salida(frase_aleatoria("reposo"))
            self._guardar_interaccion(texto_crudo, "DESCANSAR", "Modo reposo")
            return None

        return self._procesar_comando(texto_crudo)

    def _ejecutar_intencion_directa(
        self, intencion: str, entidades: Dict[str, Any], texto_crudo: str,
        *, routed=False, confirmation=None, target=None,
    ) -> str:
        """Single dispatch for initial, completed and confirmed tool requests."""
        from macros.gestor_macros import es_macro

        session = self.conversacion.session
        if not (routed and session.active and valid_arguments(intencion, entidades)):
            outcome = ToolResult("denied", "invalid_tool_request")
        elif intencion in DISALLOWED or es_macro(intencion):
            outcome = ToolResult("denied", "tool_not_authorized")
        elif self._platform_channel and (
            platform_result := self._platform_input(texto_crudo, legacy_intent=intencion, entities=entidades)
        ) is not None:
            return platform_result
        elif not (plugin := plugins.obtener_plugin(intencion)):
            outcome = ToolResult("denied", "tool_not_registered")
        else:
            context = dict(self._contexto)
            if intencion in {"ELIMINAR", "MOVER", "COPIAR", "RENOMBRAR", "CREAR_ARCHIVO", "CREAR_CARPETA"}:
                root = str(Path(context.get("ubicacion_actual") or Path.home()).resolve())
                context["ubicacion_actual"] = root
                if intencion != "ELIMINAR":
                    target = root
            outcome = execute(
                session, intencion, entidades,
                lambda: self._invocar_plugin(plugin, intencion, entidades, context, target, confirmation),
                routed=routed, confirmation=confirmation, target=target,
            )
            if outcome.status == "needs_confirmation":
                return self._pedir_confirmacion(plugin, intencion, entidades, context, target)

        respuesta = self._procesar_respuesta_plugin(outcome, intencion, entidades, texto_crudo)
        self._salida(respuesta)
        if outcome.status in {"reported", "succeeded", "accepted"} and texto_crudo:
            self._guardar_interaccion(texto_crudo, intencion, respuesta)
        bus.emitir("tool.finished", {"status": outcome.status, "reason": outcome.reason})
        if outcome.status == "succeeded":
            bus.emitir(Eventos.EXITO, {"status": "succeeded"})
        bus.emitir(Eventos.COMMAND_COMPLETED)
        pending = self.conversacion.hay_conversacion_pendiente
        self._estado = EstadoJarvis.ESPERANDO_RESPUESTA if pending else EstadoJarvis.ESCUCHANDO
        if not pending:
            bus.emitir(Eventos.ESCUCHANDO)
            bus.emitir(Eventos.STATE_CHANGED, {"estado": "escuchando"})
            self.conversacion.activar_ventana_followup(6.0)
        return respuesta

    def _invocar_plugin(self, plugin, intencion, entidades, context, target, confirmation):
        self._estado = EstadoJarvis.EJECUTANDO
        bus.emitir(Eventos.EJECUTANDO, {"accion": intencion})
        bus.emitir(Eventos.STATE_CHANGED, {"estado": "ejecutando"})
        args = dict(entidades)
        if confirmation and intencion == "ELIMINAR":
            return plugin.eliminar_confirmado(target, context)
        return plugin.manejar(intencion, args, context)

    def _pedir_confirmacion(self, plugin, intencion, entidades, context, target) -> str:
        if intencion == "ELIMINAR":
            target, pregunta = plugin.preparar_eliminacion(entidades, context)
            if target is None:
                respuesta = self._procesar_respuesta_plugin(
                    ToolResult("reported", "legacy_response", pregunta), intencion, entidades, "elimina",
                )
                self._salida(respuesta)
                return respuesta
        else:
            actions = {
                "LINUX_APAGAR": "apagar el sistema", "LINUX_REINICIAR": "reiniciar el sistema",
                "LINUX_CERRAR_SESION": "cerrar la sesión", "LINUX_BLOQUEAR": "bloquear la pantalla",
                "MOVER": "mover el elemento", "COPIAR": "copiar el elemento", "RENOMBRAR": "renombrar el elemento",
                "CERRAR_APP": "cerrar la aplicación", "CREAR_ARCHIVO": "crear el archivo",
                "CREAR_CARPETA": "crear la carpeta",
            }
            action = actions[intencion]
            if any(entidades.values()):
                action += " (" + ", ".join(redact(value) for value in entidades.values() if value) + ")"
            pregunta = f"¿Deseas {action}? Di sí para confirmar o no para cancelar."
        self.conversacion.registrar_solicitud_confirmacion(
            intencion=intencion, accion=intencion, pregunta=pregunta, entidades=entidades, target=target,
        )
        self._estado = EstadoJarvis.ESPERANDO_CONFIRMACION
        self._salida(pregunta)
        return pregunta

    @staticmethod
    def _guardar_interaccion(texto: str, intencion: str, respuesta: str) -> None:
        if redact(texto) == texto and redact(respuesta) == respuesta:
            guardar_interaccion(texto, intencion, respuesta)

    def _procesar_comando(self, texto_crudo: str) -> Optional[str]:
        """Procesa un comando NLP general."""
        tiene_wake, resto = self.analizar_wake_word(texto_crudo)
        if tiene_wake and not resto:
            self._estado = EstadoJarvis.ESCUCHANDO
            bus.emitir(Eventos.ESCUCHANDO)
            respuesta = "Sí, señor. ¿En qué puedo ayudarle?"
            self._salida(respuesta)
            return respuesta
        if tiene_wake and resto:
            texto_crudo = resto

        self._estado = EstadoJarvis.PROCESANDO
        bus.emitir(Eventos.PROCESANDO)
        bus.emitir(Eventos.STATE_CHANGED, {"estado": "procesando"})

        try:
            # ── 1. Resolver alias ─────────────────────────────────────────────
            comando_real = resolver_alias(texto_crudo)
            if comando_real:
                texto_crudo = comando_real

            # ── 1.5 Enrutador Cognitivo de Inteligencia (Intelligence Core V1.1) ─
            from nucleo.intelligence import intelligence_router, response_composer, RouteType

            resultado_nlp = analizar(texto_crudo)
            route_res = intelligence_router.route(texto_crudo, nlp_result=resultado_nlp)
            bus.emitir("agent.route", {"route": route_res.route_type.value})
            if route_res.route_type in {
                RouteType.MATH,
                RouteType.LOCAL_KNOWLEDGE,
                RouteType.SELF_QUERY,
                RouteType.SOCIAL,
            }:
                if route_res.route_type == RouteType.MATH:
                    math_raw = route_res.entities.get("math_result")
                    expr = str(route_res.entities.get("expression", ""))
                    comp = response_composer.compose_math(math_raw if math_raw is not None else route_res.direct_response, expression=expr)
                    respuesta = comp.speech_text
                elif route_res.route_type == RouteType.LOCAL_KNOWLEDGE:
                    comp = response_composer.compose_fact(country=str(route_res.entities.get("topic", "")), capital=str(route_res.direct_response or ""))
                    respuesta = comp.speech_text
                elif route_res.route_type == RouteType.SELF_QUERY:
                    comp = response_composer.compose_self_query(route_res.direct_response or "")
                    respuesta = comp.speech_text
                else:
                    comp = response_composer.compose_social(route_res.direct_response or "Para usted, señor, siempre.")
                    respuesta = comp.speech_text

                self._salida(respuesta)
                self._guardar_interaccion(texto_crudo, route_res.route_type.value, respuesta)
                bus.emitir(Eventos.EXITO)
                bus.emitir(Eventos.COMMAND_COMPLETED)
                self._estado = EstadoJarvis.ESCUCHANDO
                bus.emitir(Eventos.ESCUCHANDO)
                bus.emitir(Eventos.STATE_CHANGED, {"estado": "escuchando"})
                self.conversacion.activar_ventana_followup(6.0)
                return respuesta

            if comando_real and route_res.route_type == RouteType.TOOL:
                respuesta = "Indica la acción directamente para poder validarla."
                self._salida(respuesta)
                self._estado = EstadoJarvis.ESCUCHANDO
                bus.emitir(Eventos.ESCUCHANDO)
                return respuesta

            if route_res.route_type in {RouteType.BLOCKED, RouteType.CONVERSATION}:
                respuesta = route_res.direct_response or (
                    "No tengo una respuesta local para esa consulta."
                    if route_res.route_type == RouteType.CONVERSATION
                    else "No puedo ejecutar esa instrucción."
                )
                self._salida(respuesta)
                self._guardar_interaccion(texto_crudo, route_res.route_type.value, respuesta)
                self._estado = EstadoJarvis.ESCUCHANDO
                bus.emitir(Eventos.ESCUCHANDO)
                bus.emitir(Eventos.STATE_CHANGED, {"estado": "escuchando"})
                return respuesta

            bus.emitir(Eventos.INTENCION, {
                "intencion": resultado_nlp.intencion or "DESCONOCIDO",
                "confianza": route_res.confidence,
                "confidence_source": route_res.confidence_source,
            })

            # ── 3. Si no hay intención clara ──────────────────────────────────
            if route_res.route_type != RouteType.TOOL:
                # Comprobar si es una petición incompleta que amerita pregunta
                intencion_tentativa = resultado_nlp.intencion
                if intencion_tentativa == "MOVER" and "objeto" in resultado_nlp.entidades:
                    ctx = self.conversacion.registrar_pregunta(
                        intencion="MOVER",
                        parametro_faltante="destino",
                        pregunta="¿A dónde desea moverlo?",
                        entidades_existentes=resultado_nlp.entidades,
                        question_type="PATH", route_text=texto_crudo,
                    )
                    self._estado = EstadoJarvis.ESPERANDO_RESPUESTA
                    bus.emitir(Eventos.ESPERANDO, {"intencion": "MOVER"})
                    bus.emitir(Eventos.STATE_CHANGED, {"estado": "esperando"})
                    self._salida(ctx.pending_question)
                    return ctx.pending_question

                if intencion_tentativa == "ABRIR_APP" and resultado_nlp.texto_normalizado in {"abre", "abrir", "abre la aplicacion", "abre una aplicacion"}:
                    ctx = self.conversacion.registrar_pregunta(
                        intencion="ABRIR_APP",
                        parametro_faltante="app",
                        pregunta="¿Qué aplicación desea abrir?",
                        entidades_existentes=resultado_nlp.entidades,
                        question_type="APP", route_text=texto_crudo,
                    )
                    self._estado = EstadoJarvis.ESPERANDO_RESPUESTA
                    bus.emitir(Eventos.ESPERANDO, {"intencion": "ABRIR_APP"})
                    bus.emitir(Eventos.STATE_CHANGED, {"estado": "esperando"})
                    self._salida(ctx.pending_question)
                    return ctx.pending_question

                respuesta = frase_aleatoria("sin_funcion")
                self._salida(respuesta)
                self._guardar_interaccion(texto_crudo, "DESCONOCIDO", respuesta)
                self._estado = EstadoJarvis.ESCUCHANDO
                bus.emitir(Eventos.ESCUCHANDO)
                return respuesta

            return self._ejecutar_intencion_directa(
                route_res.intent, route_res.entities, texto_crudo, routed=True,
            )

        except Exception:
            logger.error("Falló el procesamiento de una solicitud.")
            respuesta = "Hubo un problema al procesar tu solicitud."
            self._salida(respuesta)
            self._estado = EstadoJarvis.ESCUCHANDO
            bus.emitir(Eventos.ERROR, {"code": "request_failed"})
            bus.emitir(Eventos.ESCUCHANDO)
            bus.emitir(Eventos.STATE_CHANGED, {"estado": "escuchando"})
            return respuesta

    def _procesar_respuesta_plugin(self, result, intencion, entidades, route_text) -> str:
        if result.status == "denied":
            return "No puedo ejecutar esa acción con los permisos actuales."
        if result.status == "expired":
            return "La confirmación de la operación venció."
        if result.status == "timeout":
            return "La operación agotó el tiempo de espera. Comprueba su estado antes de repetirla."
        raw = result.value
        if not isinstance(raw, str) or not raw:
            return "La herramienta no devolvió un resultado verificable."
        if raw.startswith("__abriendo__"):
            nombre = raw.removeprefix("__abriendo__")
            registrar_app_usada(nombre)
            return f"{frase_aleatoria('abriendo').rstrip('.')} {nombre}."
        params = {
            "ELIMINAR": "objeto", "CREAR_CARPETA": "nombre", "CREAR_ARCHIVO": "nombre",
            "ABRIR_CARPETA": "carpeta", "BUSCAR_ARCHIVO": "objeto", "DEFINIR": "palabra",
            "MOVER": "destino", "ABRIR_APP": "app",
        }
        if raw.endswith("?") and intencion in params:
            param = params[intencion]
            self.conversacion.registrar_pregunta(
                intencion, param, raw, entidades, route_text=route_text,
            )
        return raw

# ─────────────────────────────────────────────────────────────────────────────
# INSTANCIA SINGLETON Y API FUNCIONAL
# ─────────────────────────────────────────────────────────────────────────────

_cerebro = Cerebro(conversacion=gestor_conversacion, botones=True, platform_channel="voice")


def inicializar() -> None:
    _cerebro.inicializar()


def procesar_comando(texto: str) -> Optional[str]:
    return _cerebro.procesar(texto)


def activar_sesion() -> None:
    _cerebro._activar_sesion()


def obtener_estado() -> EstadoJarvis:
    return _cerebro.estado


def sesion_activa() -> bool:
    return _cerebro.sesion_activa


def verificar_timeout() -> bool:
    return _cerebro.verificar_timeout()
