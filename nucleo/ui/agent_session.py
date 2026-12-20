"""Lifecycle for the explicit Godot agent interaction, over the existing brain."""

from __future__ import annotations

import logging
import shutil
from pathlib import Path
import threading
import time
from collections.abc import Callable

from eventos.bus import Eventos, bus
from nucleo.conversacion import GestorConversacion
from nucleo.privacy import redact
from nucleo.tool_policy import ToolSession

logger = logging.getLogger(__name__)
ROUTES = {
    "MATH": ("Cálculo local", 0), "LOCAL_KNOWLEDGE": ("Conocimiento local", 6),
    "SELF_QUERY": ("Estado del agente", 2), "SOCIAL": ("Respuesta conversacional", 3),
    "TOOL": ("Herramientas", 2), "BLOCKED": ("Validación de la solicitud", 4),
    "CONVERSATION": ("Consulta local", 7), "UNKNOWN": ("Interpretación", 1),
}


class AgentSession:
    def __init__(self, publish: Callable[[dict], None], *, voice_enabled: bool = True, platform_controls: bool = False):
        self.publish = publish
        self.voice_enabled = voice_enabled
        self.platform_controls = platform_controls
        self._voice_allowed = voice_enabled
        self._lock = threading.RLock()
        self._worker: threading.Thread | None = None
        self._stop = threading.Event()
        self._generation = 0
        self._seq = 0
        self._connected = False
        self._busy = False
        self._capture_requested = False
        self._mic_open = False
        self._state = "IDLE"
        self._last_state = "IDLE"
        self._detail = ""
        self._response = ""
        self._route: list[str] = []
        self._route_lane = 0
        self._memory_total = None
        self._request_id = ""
        self._deadline = 0.0
        self._brain = None
        self._operation_generation = 0
        self._session = None
        bus.suscribir("*", self._on_event)

    @property
    def blocks_tools(self) -> bool:
        with self._lock:
            return self._busy or bool(self._request_id) or self._state == "SPEAKING"

    @property
    def tool_session(self) -> ToolSession | None:
        return self._session

    def set_voice_allowed(self, allowed: bool) -> None:
        with self._lock:
            self._voice_allowed = self.voice_enabled and allowed
            if not self._voice_allowed and self._capture_requested:
                self._stop.set()
            self._publish()

    def connect(self) -> None:
        total = self._count_memories()
        with self._lock:
            self._memory_total = total
            if not self._connected:
                self._session = ToolSession("local_desktop_user")
                self._brain = None
            self._connected = True
            self._publish()

    def disconnect(self) -> None:
        with self._lock:
            self._connected = False
            self._generation += 1
            self._stop.set()
            self._request_id = ""
            self._state = "IDLE"
            self._detail = ""
            self._response = ""
            self._route.clear()
            if self._session:
                self._session.close()
            self._session = None
            self._brain = None

    def close(self) -> None:
        self.disconnect()
        bus.desuscribir("*", self._on_event)
        if self._worker is None:
            return
        from nucleo.voz import detener_tts

        detener_tts()
        worker = self._worker
        if worker is not None:
            worker.join(timeout=5)
        detener_tts()

    def tick(self) -> None:
        with self._lock:
            if self._request_id and time.time() >= self._deadline:
                self._request_id = ""
                self._state = "IDLE"
                self._detail = "La solicitud de confirmación venció."
                self._publish()

    def submit(self, action: str, payload: dict) -> None:
        with self._lock:
            if not self._connected:
                return
            if action == "agent_stop":
                if self._capture_requested:
                    self._stop.set()
                    self._detail = "Cerrando el micrófono…"
                elif self._state == "SPEAKING":
                    from nucleo.voz import interrumpir_tts

                    interrumpir_tts()
                self._publish()
                return
            if self._busy or self._state == "SPEAKING":
                return
            self.tick()
            if action == "agent_decide":
                if not self._request_id or payload["id"] != self._request_id:
                    self._publish()
                    return
            elif action == "agent_listen" and (self._request_id or not self._voice_allowed):
                return
            self._operation_generation = self._generation
            self._busy = True
            self._capture_requested = action == "agent_listen"
            self._stop.clear()
            self._request_id = ""
            self._detail = "Abriendo el micrófono…" if self._capture_requested else "Procesando la solicitud…"
            self._response = ""
            self._route = ["Voz" if self._capture_requested else "Confirmación" if action == "agent_decide" else "Texto"]
            self._route_lane = 0
            self._state = "WAKE" if self._capture_requested else "UNDERSTANDING"
            self._publish()
            self._worker = threading.Thread(
                target=self._run, args=(self._generation, action, payload), name="JarvisAgentInput", daemon=True,
            )
            self._worker.start()

    def _run(self, generation: int, action: str, payload: dict) -> None:
        try:
            from nucleo.cerebro import Cerebro
            with self._lock:
                if generation != self._generation or self._session is None:
                    return
                if self._brain is None:
                    self._brain = Cerebro(
                        salida=self._speak, conversacion=GestorConversacion(self._session), botones=True,
                        platform_channel="desktop_text" if self.platform_controls else None,
                    )
                    self._brain.inicializar()
                brain = self._brain

            text = self._listen() if action == "agent_listen" else payload.get("text")
            with self._lock:
                if generation != self._generation or self._stop.is_set():
                    return
                self._capture_requested = False
            if action == "agent_decide":
                response = brain.decidir(payload["id"], payload["confirmed"])
            elif text:
                if not brain.sesion_activa:
                    brain._activar_sesion_silenciosa()
                response = brain.procesar(text)
            else:
                self._update("IDLE", "No se reconoció ninguna frase. Pulsa Hablar para intentarlo de nuevo.")
                return
            total = self._count_memories()
            with self._lock:
                if generation != self._generation:
                    return
                conversation = brain.conversacion
                context = conversation.contexto_actual if conversation.hay_conversacion_pendiente else None
                self._memory_total = total
                self._response = redact(response or "")[:600]
                if self._response and self._route[-1] != "Respuesta":
                    self._route.append("Respuesta")
                if context and context.pending_action and conversation.requiere_confirmacion:
                    self._request_id = context.conversation_id
                    self._deadline = context.expires_at
                    self._state = "CONFIRMATION"
                    self._detail = redact(context.pending_question)[:600]
                elif context:
                    self._state = "AWAITING_REPLY"
                    self._detail = redact(response or context.pending_question)[:600]
                elif self._state not in {"SPEAKING", "ERROR", "SUCCESS"}:
                    self._state = "IDLE"
                    self._detail = ""
        except Exception:
            logger.error("Falló la solicitud del agente.")
            self._update("ERROR", "No pude completar la solicitud. Revisa la conexión o el dispositivo de audio.")
        finally:
            with self._lock:
                if generation == self._generation and self._stop.is_set() and self._capture_requested:
                    self._state = "IDLE"
                    self._detail = "Escucha detenida."
                self._capture_requested = False
                self._mic_open = False
                self._busy = False
                self._publish()

    @staticmethod
    def _count_memories() -> int | None:
        from nucleo.paths import paths

        if not paths.db_path.is_file():
            return 0
        from nucleo.memoria import memory_engine

        return memory_engine.estadisticas().get("total_vigentes")

    def _speak(self, text: str) -> None:
        from nucleo.voz import MODELO_VOZ, hablar

        with self._lock:
            if self.voice_enabled and self._connected and self._operation_generation == self._generation:
                if Path(MODELO_VOZ).is_file() and shutil.which("aplay"):
                    hablar(text)

    def _listen(self) -> str | None:
        from nucleo.audio.engine import audio_engine
        from nucleo.audio.stt import RingBufferSttSource, SttCaptureTimeout
        from nucleo.monitor_audio import monitor_audio

        if self._stop.is_set():
            return None
        if not audio_engine.start():
            raise RuntimeError("Micrófono no disponible")
        try:
            source = RingBufferSttSource(audio_engine=audio_engine, start_engine=False)
            source.recognizer.operation_timeout = 3
            monitor_audio.iniciar()
            with self._lock:
                if self._stop.is_set():
                    return None
                self._mic_open = True
            self._update("LISTENING", "")
            try:
                phrase = source.capture_phrase(timeout=8, stop_event=self._stop)
            except SttCaptureTimeout:
                return None
        finally:
            monitor_audio.detener()
            audio_engine.stop()
            with self._lock:
                self._mic_open = False
        if self._stop.is_set():
            return None
        self._update("UNDERSTANDING", "Transcribiendo la frase…")
        return source.transcribe(phrase, stop_event=self._stop)

    def _on_event(self, event: str, data: dict) -> None:
        with self._lock:
            if not self._connected or self._session is None:
                return
            if event in {Eventos.VOICE_FINISHED, Eventos.VOICE_INTERRUPTED} and self._state == "SPEAKING":
                self._update(self._last_state, "" if self._last_state == "IDLE" else self._detail)
            elif event == Eventos.VOICE_STARTED and self._state not in {"CONFIRMATION", "AWAITING_REPLY", "ERROR"}:
                self._last_state = self._state if self._state == "SUCCESS" else "IDLE"
                self._update("SPEAKING", "Síntesis en reproducción")
            elif self._busy and event == Eventos.PROCESANDO:
                self._route.append("Interpretación")
                self._update("UNDERSTANDING", "Interpretando la petición…")
            elif self._busy and event == "agent.route":
                label, self._route_lane = ROUTES.get(data.get("route"), ("Interpretación", 1))
                if self._route[-1] != label:
                    self._route.append(label)
                self._update("THINKING", label)
            elif self._busy and event == Eventos.INTENCION:
                intent = str(data.get("intencion", ""))
                self._update("THINKING", intent.replace("_", " ").capitalize() if intent else "Verificando la intención…")
            elif event == "tool.started" or (self._busy and event == Eventos.EJECUTANDO):
                self._update("EXECUTING", "Acción en curso. Esta herramienta no admite interrupción.")
            elif event == "tool.finished":
                status = data.get("status")
                if status == "succeeded":
                    self._update("SUCCESS", "Acción verificada.")
                elif status == "failed":
                    self._update("ERROR", "La acción no pudo completarse.")
                elif status == "timeout":
                    self._update("ERROR", "Tiempo de espera agotado.")
                elif status == "accepted":
                    self._update("IDLE", "Solicitud enviada.")
            elif event == Eventos.ERROR and self._state not in {"CONFIRMATION", "AWAITING_REPLY"}:
                self._update("ERROR", "La operación falló.")

    def _update(self, state: str, detail: str) -> None:
        with self._lock:
            if self._session is None:
                return
            self._state = state
            self._detail = detail
            self._publish()

    def _publish(self) -> None:
        if not self._connected:
            return
        self._seq += 1
        self.publish({
            "seq": self._seq, "state": self._state, "detail": self._detail,
            "response": self._response, "busy": self._busy, "voice_enabled": self._voice_allowed,
            "microphone_open": self._mic_open, "listening_requested": self._capture_requested,
            "confirmation_id": self._request_id,
            "route": self._route[-4:], "route_lane": self._route_lane,
            "memory_total": self._memory_total,
        })
