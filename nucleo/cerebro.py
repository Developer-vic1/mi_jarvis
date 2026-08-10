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
from nucleo.voz import hablar, hablar_contexto, frase_aleatoria
from nucleo.memoria import (
    guardar_interaccion,
    resolver_alias,
    registrar_app_usada,
)
from nucleo.conversacion import gestor_conversacion, FRASES_CONFIRMACION_AFIRMATIVA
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

    def __init__(self) -> None:
        self._estado = EstadoJarvis.REPOSO
        self._ultima_actividad = 0.0
        self._contexto: Dict[str, Any] = {}
        self._confirmacion_pendiente: Optional[Dict[str, Any]] = None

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
        if gestor_conversacion.hay_conversacion_pendiente or self._confirmacion_pendiente is not None:
            return True
        if self._estado in {EstadoJarvis.ESPERANDO_RESPUESTA, EstadoJarvis.ESPERANDO_CONFIRMACION}:
            return True
        if self._ultima_actividad == 0.0:
            return False
        elapsed = time.time() - self._ultima_actividad
        return elapsed < TIMEOUT_SESION or gestor_conversacion.ventana_followup_activa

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
        self._confirmacion_pendiente = None
        gestor_conversacion.limpiar()
        bus.emitir(Eventos.REPOSO)
        bus.emitir(Eventos.STATE_CHANGED, {"estado": "reposo"})
        logger.info("Sesión desactivada. Modo reposo.")

    def _timeout_expirado(self) -> bool:
        """Verifica si la sesión ha expirado por inactividad."""
        if gestor_conversacion.hay_conversacion_pendiente:
            return False
        if self._estado == EstadoJarvis.REPOSO:
            return False
        return (time.time() - self._ultima_actividad) >= TIMEOUT_SESION and not gestor_conversacion.ventana_followup_activa

    def verificar_timeout(self) -> bool:
        """Verifica y maneja el timeout de sesión o de conversación."""
        if gestor_conversacion.verificar_timeout():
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

    def procesar(self, texto_crudo: str) -> Optional[str]:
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

        texto_norm = texto_crudo.lower().strip()

        # ── 2. Cancelación explícita durante conversación activa ──────────────
        if any(c == texto_norm or texto_norm.startswith(c + " ") for c in ["cancelar", "cancela", "olvidate", "olvidalo", "olvídate", "olvídalo", "dejalo", "déjalo", "no importa"]):
            if gestor_conversacion.hay_conversacion_pendiente or self._estado in {EstadoJarvis.ESPERANDO_RESPUESTA, EstadoJarvis.ESPERANDO_CONFIRMACION}:
                gestor_conversacion.cancelar()
                self._confirmacion_pendiente = None
                self._estado = EstadoJarvis.ESCUCHANDO
                bus.emitir(Eventos.ESCUCHANDO)
                bus.emitir(Eventos.STATE_CHANGED, {"estado": "escuchando"})
                respuesta = "Operación cancelada, señor."
                hablar(respuesta)
                return respuesta

        # ── 3. Verificar timeout conversacional ───────────────────────────────
        if gestor_conversacion.verificar_timeout():
            if self._estado in {EstadoJarvis.ESPERANDO_RESPUESTA, EstadoJarvis.ESPERANDO_CONFIRMACION}:
                self._estado = EstadoJarvis.ESCUCHANDO
                bus.emitir(Eventos.ESCUCHANDO)

        # ── 4. Manejo de Turno Conversacional Pendiente (AWAITING_REPLY) ───────
        if self._confirmacion_pendiente is not None:
            self._actualizar_actividad()
            if gestor_conversacion.es_confirmacion_afirmativa(texto_crudo):
                accion = self._confirmacion_pendiente.get("accion", "")
                if accion == "eliminar":
                    from plugins.archivos import PluginArchivos
                    p_arch = PluginArchivos()
                    ruta = self._confirmacion_pendiente.get("ruta", "")
                    resp = p_arch.confirmar_eliminar(ruta)
                    self._confirmacion_pendiente = None
                    self._estado = EstadoJarvis.ESCUCHANDO
                    bus.emitir(Eventos.ESCUCHANDO)
                    hablar(resp)
                    return resp
                self._confirmacion_pendiente = None
            elif gestor_conversacion.es_confirmacion_negativa(texto_crudo):
                self._confirmacion_pendiente = None
                self._estado = EstadoJarvis.ESCUCHANDO
                bus.emitir(Eventos.ESCUCHANDO)
                resp = "Operación cancelada."
                hablar(resp)
                return resp

        if gestor_conversacion.hay_conversacion_pendiente:
            self._actualizar_actividad()

            # Comprobar si el usuario cambió de tema con un comando completo nuevo
            resultado_nuevo = analizar(texto_crudo)
            es_confirmacion = gestor_conversacion.es_confirmacion_afirmativa(texto_crudo) or gestor_conversacion.es_confirmacion_negativa(texto_crudo)
            
            if resultado_nuevo.tiene_intencion and not es_confirmacion and resultado_nuevo.intencion not in {"CONFIRMAR_ESCUCHA"}:
                logger.info(
                    "Cambio de tema detectado durante pregunta pendiente: cancelando '%s' y ejecutando '%s'",
                    gestor_conversacion.intencion_pendiente, resultado_nuevo.intencion
                )
                gestor_conversacion.cancelar()
                return self._procesar_comando(texto_crudo)

            # Resolver con el gestor de conversación
            res = gestor_conversacion.resolver_respuesta(texto_crudo)

            if res.estado == "CONFIRMED" and res.intencion:
                self._estado = EstadoJarvis.EJECUTANDO
                return self._ejecutar_intencion_directa(res.intencion, res.entidades, texto_crudo)

            elif res.estado == "PARAM_RESOLVED" and res.intencion:
                self._estado = EstadoJarvis.EJECUTANDO
                return self._ejecutar_intencion_directa(res.intencion, res.entidades, texto_crudo)

            elif res.estado == "CANCELLED":
                self._estado = EstadoJarvis.ESCUCHANDO
                bus.emitir(Eventos.ESCUCHANDO)
                bus.emitir(Eventos.STATE_CHANGED, {"estado": "escuchando"})
                resp = res.mensaje or "Operación cancelada."
                hablar(resp)
                guardar_interaccion(texto_crudo, "CANCELADO", resp)
                return resp

            elif res.estado == "AMBIGUOUS":
                self._estado = EstadoJarvis.ESPERANDO_RESPUESTA
                bus.emitir(Eventos.ESPERANDO, {"pregunta": res.mensaje, "tipo": "AMBIGUO"})
                bus.emitir(Eventos.STATE_CHANGED, {"estado": "esperando"})
                resp = res.mensaje or "No entendí claramente. ¿Desea confirmar? Diga sí o no."
                hablar(resp)
                return resp

        # ── 5. Análisis de Wake Word ──────────────────────────────────────────
        tiene_wake, comando_restante = self.analizar_wake_word(texto_crudo)

        if tiene_wake and not comando_restante:
            # Wake word pura: activar sesión
            gestor_conversacion.cancelar()
            self._activar_sesion()
            respuesta = "Sí, señor. ¿En qué puedo ayudarle?"
            hablar(respuesta)
            return respuesta

        if tiene_wake and comando_restante:
            # Wake word + comando
            self._activar_sesion_silenciosa()
            return self._procesar_comando(comando_restante)

        # ── 6. Protección: "sí" / "no" sueltos sin contexto no ejecutan nada ─
        if gestor_conversacion._normalizar_texto(texto_crudo) in FRASES_CONFIRMACION_AFIRMATIVA:
            if not gestor_conversacion.hay_conversacion_pendiente:
                if self.sesion_activa:
                    resp = "No tengo ninguna confirmación pendiente, señor."
                    hablar(resp)
                    return resp
                return None

        # ── 7. Estado REPOSO sin wake word: ignorar ───────────────────────────
        if not self.sesion_activa:
            return None

        # ── 8. Verificar timeout general de sesión ────────────────────────────
        if self.verificar_timeout():
            hablar_contexto("reposo")
            return None

        # ── 9. Estado activo: procesar comando ────────────────────────────────
        self._actualizar_actividad()

        if self.es_sleep_word(texto_crudo):
            self._desactivar_sesion()
            hablar_contexto("reposo")
            guardar_interaccion(texto_crudo, "DESCANSAR", "Modo reposo")
            return None

        return self._procesar_comando(texto_crudo)

    def _ejecutar_intencion_directa(
        self, intencion: str, entidades: Dict[str, Any], texto_crudo: str
    ) -> Optional[str]:
        """Ejecuta un plugin directamente con parámetros resueltos."""
        self._estado = EstadoJarvis.EJECUTANDO
        bus.emitir(Eventos.EJECUTANDO, {
            "accion": intencion,
            "descripcion": f"Ejecutando {intencion} con parámetros completados",
        })
        bus.emitir(Eventos.STATE_CHANGED, {"estado": "ejecutando"})

        plugin = plugins.obtener_plugin(intencion)
        if not plugin:
            respuesta = f"No encontré la función para {intencion}."
            hablar(respuesta)
            self._estado = EstadoJarvis.ESCUCHANDO
            bus.emitir(Eventos.ESCUCHANDO)
            return respuesta

        respuesta_raw = plugin.manejar(intencion, entidades, self._contexto)
        respuesta = self._procesar_respuesta_plugin_con_pregunta(
            respuesta_raw, intencion, entidades
        )

        if respuesta:
            hablar(respuesta)
            guardar_interaccion(texto_crudo, intencion, respuesta)
            bus.emitir(Eventos.EXITO, {"resultado": respuesta})
            bus.emitir(Eventos.COMMAND_COMPLETED, {"texto": texto_crudo, "respuesta": respuesta})

        # Si tras la respuesta quedó una pregunta pendiente, quedar en ESPERANDO_RESPUESTA
        if gestor_conversacion.hay_conversacion_pendiente:
            self._estado = EstadoJarvis.ESPERANDO_RESPUESTA
            bus.emitir(Eventos.ESPERANDO, {"intencion": intencion, "pregunta": respuesta})
            bus.emitir(Eventos.STATE_CHANGED, {"estado": "esperando"})
        else:
            self._estado = EstadoJarvis.ESCUCHANDO
            bus.emitir(Eventos.ESCUCHANDO)
            bus.emitir(Eventos.STATE_CHANGED, {"estado": "escuchando"})
            gestor_conversacion.activar_ventana_followup(6.0)

        return respuesta

    def _procesar_comando(self, texto_crudo: str) -> Optional[str]:
        """Procesa un comando NLP general."""
        tiene_wake, resto = self.analizar_wake_word(texto_crudo)
        if tiene_wake and not resto:
            self._estado = EstadoJarvis.ESCUCHANDO
            bus.emitir(Eventos.ESCUCHANDO)
            respuesta = "Sí, señor. ¿En qué puedo ayudarle?"
            hablar(respuesta)
            return respuesta
        if tiene_wake and resto:
            texto_crudo = resto

        self._estado = EstadoJarvis.PROCESANDO
        bus.emitir(Eventos.TEXTO_USUARIO, {"texto": texto_crudo})
        bus.emitir(Eventos.PROCESANDO, {"texto": texto_crudo})
        bus.emitir(Eventos.STATE_CHANGED, {"estado": "procesando"})

        try:
            # ── 1. Resolver alias ─────────────────────────────────────────────
            comando_real = resolver_alias(texto_crudo)
            if comando_real:
                logger.info("Alias resuelto: '%s' → '%s'", texto_crudo, comando_real)
                texto_crudo = comando_real

            # ── 1.5 Enrutador Cognitivo de Inteligencia (Intelligence Core V1.1) ─
            from nucleo.intelligence import intelligence_router, response_composer, RouteType
            from nucleo.llm import local_llm_provider

            route_res = intelligence_router.route(texto_crudo)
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

                hablar(respuesta)
                guardar_interaccion(texto_crudo, route_res.route_type.value, respuesta)
                bus.emitir(Eventos.EXITO, {"resultado": respuesta})
                bus.emitir(Eventos.COMMAND_COMPLETED, {"texto": texto_crudo, "respuesta": respuesta})
                self._estado = EstadoJarvis.ESCUCHANDO
                bus.emitir(Eventos.ESCUCHANDO)
                bus.emitir(Eventos.STATE_CHANGED, {"estado": "escuchando"})
                gestor_conversacion.activar_ventana_followup(6.0)
                return respuesta

            elif route_res.route_type == RouteType.CONVERSATION:
                llm_res = local_llm_provider.generate([{"role": "user", "content": texto_crudo}])
                comp = response_composer.compose_llm(llm_res.content)
                respuesta = comp.speech_text
                hablar(respuesta)
                guardar_interaccion(texto_crudo, "CONVERSATION", respuesta)
                bus.emitir(Eventos.EXITO, {"resultado": respuesta})
                bus.emitir(Eventos.COMMAND_COMPLETED, {"texto": texto_crudo, "respuesta": respuesta})
                self._estado = EstadoJarvis.ESCUCHANDO
                bus.emitir(Eventos.ESCUCHANDO)
                bus.emitir(Eventos.STATE_CHANGED, {"estado": "escuchando"})
                gestor_conversacion.activar_ventana_followup(6.0)
                return respuesta

            # ── 2. Análisis NLP de Herramientas y Acciones ─────────────────────
            resultado_nlp = analizar(texto_crudo)

            print(
                f"\n  🧠 NLP: '{resultado_nlp.texto_normalizado}' "
                f"→ intención={resultado_nlp.intencion} "
                f"({resultado_nlp.confianza:.0f}%) "
                f"entidades={resultado_nlp.entidades}"
            )

            bus.emitir(Eventos.INTENCION, {
                "intencion": resultado_nlp.intencion or "DESCONOCIDO",
                "confianza": resultado_nlp.confianza,
                "texto_normalizado": resultado_nlp.texto_normalizado,
                "entidades": resultado_nlp.entidades,
            })

            # ── 3. Si no hay intención clara ──────────────────────────────────
            if not resultado_nlp.tiene_intencion:
                # Comprobar si es una petición incompleta que amerita pregunta
                intencion_tentativa = resultado_nlp.intencion
                if intencion_tentativa == "MOVER" and "objeto" in resultado_nlp.entidades:
                    ctx = gestor_conversacion.registrar_pregunta(
                        intencion="MOVER",
                        parametro_faltante="destino",
                        pregunta="¿A dónde desea moverlo?",
                        entidades_existentes=resultado_nlp.entidades,
                        question_type="PATH",
                    )
                    self._estado = EstadoJarvis.ESPERANDO_RESPUESTA
                    bus.emitir(Eventos.ESPERANDO, {"pregunta": ctx.pending_question, "intencion": "MOVER"})
                    bus.emitir(Eventos.STATE_CHANGED, {"estado": "esperando"})
                    hablar(ctx.pending_question)
                    return ctx.pending_question

                if intencion_tentativa == "ABRIR_APP" and not resultado_nlp.entidades.get("app"):
                    ctx = gestor_conversacion.registrar_pregunta(
                        intencion="ABRIR_APP",
                        parametro_faltante="app",
                        pregunta="¿Qué aplicación desea abrir?",
                        entidades_existentes=resultado_nlp.entidades,
                        question_type="APP",
                    )
                    self._estado = EstadoJarvis.ESPERANDO_RESPUESTA
                    bus.emitir(Eventos.ESPERANDO, {"pregunta": ctx.pending_question, "intencion": "ABRIR_APP"})
                    bus.emitir(Eventos.STATE_CHANGED, {"estado": "esperando"})
                    hablar(ctx.pending_question)
                    return ctx.pending_question

                respuesta = frase_aleatoria("sin_funcion")
                hablar(respuesta)
                guardar_interaccion(texto_crudo, "DESCONOCIDO", respuesta)
                self._estado = EstadoJarvis.ESCUCHANDO
                bus.emitir(Eventos.ESCUCHANDO)
                return respuesta

            # ── 3.5 Enrutamiento mediante Motor de Macros ─────────────────────
            from macros.gestor_macros import es_macro, ejecutar_macro
            if resultado_nlp.intencion and es_macro(resultado_nlp.intencion):
                self._estado = EstadoJarvis.EJECUTANDO
                bus.emitir(Eventos.MACRO_INICIADA, {"intencion": resultado_nlp.intencion})
                bus.emitir(Eventos.EJECUTANDO, {
                    "accion": resultado_nlp.intencion,
                    "descripcion": f"Ejecutando macro {resultado_nlp.intencion}",
                })
                bus.emitir(Eventos.STATE_CHANGED, {"estado": "ejecutando"})
                try:
                    exito, respuesta = ejecutar_macro(resultado_nlp.intencion)
                except Exception as e:
                    logger.error("Error al ejecutar macro %s: %s", resultado_nlp.intencion, e, exc_info=True)
                    respuesta = f"Ocurrió un error inesperado al ejecutar la macro {resultado_nlp.intencion}."
                    hablar(respuesta)
                    bus.emitir(Eventos.ERROR, {"mensaje": str(e)})

                if exito:
                    bus.emitir(Eventos.MACRO_COMPLETADA, {
                        "intencion": resultado_nlp.intencion,
                        "resultado": respuesta,
                        "exito": True,
                    })
                    bus.emitir(Eventos.EXITO, {"resultado": respuesta})
                else:
                    bus.emitir(Eventos.MACRO_COMPLETADA, {
                        "intencion": resultado_nlp.intencion,
                        "resultado": respuesta,
                        "exito": False,
                    })

                guardar_interaccion(texto_crudo, resultado_nlp.intencion, respuesta)
                self._estado = EstadoJarvis.ESCUCHANDO
                bus.emitir(Eventos.ESCUCHANDO)
                bus.emitir(Eventos.COMMAND_COMPLETED, {"texto": texto_crudo, "respuesta": respuesta})
                bus.emitir(Eventos.STATE_CHANGED, {"estado": "escuchando"})
                gestor_conversacion.activar_ventana_followup(6.0)
                return respuesta

            # ── 4. Buscar plugin ──────────────────────────────────────────────
            plugin = plugins.obtener_plugin(resultado_nlp.intencion)

            if not plugin:
                respuesta = f"Entendí que quieres {resultado_nlp.intencion}, pero aún no tengo esa función implementada."
                hablar(respuesta)
                guardar_interaccion(texto_crudo, resultado_nlp.intencion, respuesta)
                self._estado = EstadoJarvis.ESCUCHANDO
                bus.emitir(Eventos.ESCUCHANDO)
                return respuesta

            # ── 5. Ejecutar plugin ────────────────────────────────────────────
            self._estado = EstadoJarvis.EJECUTANDO
            bus.emitir(Eventos.EJECUTANDO, {
                "accion": resultado_nlp.intencion,
                "descripcion": f"Plugin: {type(plugin).__name__}",
            })
            bus.emitir(Eventos.STATE_CHANGED, {"estado": "ejecutando"})
            respuesta_raw = plugin.manejar(
                resultado_nlp.intencion,
                resultado_nlp.entidades,
                self._contexto,
            )

            # ── 6. Procesar señales especiales de los plugins ─────────────────
            respuesta = self._procesar_respuesta_plugin(
                respuesta_raw, resultado_nlp
            )

            # ── 7. Registrar y vocalizar ──────────────────────────────────────
            if respuesta:
                hablar(respuesta)
                guardar_interaccion(
                    texto_crudo,
                    resultado_nlp.intencion or "",
                    respuesta,
                )
                bus.emitir(Eventos.EXITO, {"resultado": respuesta})
                bus.emitir(Eventos.COMMAND_COMPLETED, {"texto": texto_crudo, "respuesta": respuesta})

            # Si quedó una pregunta pendiente tras el plugin
            if gestor_conversacion.hay_conversacion_pendiente:
                self._estado = EstadoJarvis.ESPERANDO_RESPUESTA
                bus.emitir(Eventos.ESPERANDO, {"intencion": resultado_nlp.intencion, "pregunta": respuesta})
                bus.emitir(Eventos.STATE_CHANGED, {"estado": "esperando"})
            else:
                self._estado = EstadoJarvis.ESCUCHANDO
                bus.emitir(Eventos.ESCUCHANDO)
                bus.emitir(Eventos.STATE_CHANGED, {"estado": "escuchando"})
                gestor_conversacion.activar_ventana_followup(6.0)

            return respuesta

        except Exception as e:
            logger.error("Error inesperado en _procesar_comando: %s", e, exc_info=True)
            respuesta = "Hubo un problema al procesar tu solicitud."
            hablar(respuesta)
            self._estado = EstadoJarvis.ESCUCHANDO
            bus.emitir(Eventos.ERROR, {"mensaje": str(e)})
            bus.emitir(Eventos.ESCUCHANDO)
            bus.emitir(Eventos.STATE_CHANGED, {"estado": "escuchando"})
            return respuesta

    def _procesar_respuesta_plugin(
        self, respuesta_raw: str, resultado_nlp: ResultadoNLP
    ) -> str:
        """Procesa señales de plugins y registra preguntas si corresponde."""
        if not respuesta_raw:
            return frase_aleatoria("exito")

        if respuesta_raw.startswith("__abriendo__"):
            nombre_app = respuesta_raw[len("__abriendo__"):]
            registrar_app_usada(nombre_app)
            frase = frase_aleatoria("abriendo")
            if frase.endswith("."):
                frase = frase[:-1]
            return f"{frase} {nombre_app}."

        # Si el plugin formuló una pregunta que requiere confirmación o dato
        if "?" in respuesta_raw or "¿" in respuesta_raw:
            if "confirmas" in respuesta_raw.lower() or "deseas eliminar" in respuesta_raw.lower() or "sí" in respuesta_raw.lower():
                gestor_conversacion.registrar_solicitud_confirmacion(
                    intencion=resultado_nlp.intencion or "CONFIRMACION",
                    accion=resultado_nlp.intencion or "ACCION",
                    pregunta=respuesta_raw,
                    entidades=resultado_nlp.entidades,
                )
            else:
                param_map = {
                    "CREAR_CARPETA": "nombre",
                    "CREAR_ARCHIVO": "nombre",
                    "ABRIR_CARPETA": "carpeta",
                    "BUSCAR_ARCHIVO": "objeto",
                    "DEFINIR": "palabra",
                    "MOVER": "destino",
                    "ABRIR_APP": "app",
                }
                param_faltante = param_map.get(resultado_nlp.intencion or "", "parametro")
                q_type = "PATH" if param_faltante in {"destino", "carpeta"} else "APP" if param_faltante == "app" else "TEXT"
                gestor_conversacion.registrar_pregunta(
                    intencion=resultado_nlp.intencion or "GENERAL",
                    parametro_faltante=param_faltante,
                    pregunta=respuesta_raw,
                    entidades_existentes=resultado_nlp.entidades,
                    question_type=q_type,
                )

        return respuesta_raw

    def _procesar_respuesta_plugin_con_pregunta(
        self, respuesta_raw: str, intencion: str, entidades: Dict[str, Any]
    ) -> str:
        """Procesa respuestas devueltas durante ejecuciones directas multi-turno."""
        if not respuesta_raw:
            return frase_aleatoria("exito")

        if "?" in respuesta_raw or "¿" in respuesta_raw:
            gestor_conversacion.registrar_pregunta(
                intencion=intencion,
                parametro_faltante="parametro",
                pregunta=respuesta_raw,
                entidades_existentes=entidades,
            )
        return respuesta_raw


# ─────────────────────────────────────────────────────────────────────────────
# INSTANCIA SINGLETON Y API FUNCIONAL
# ─────────────────────────────────────────────────────────────────────────────

_cerebro = Cerebro()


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
