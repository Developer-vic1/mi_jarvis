"""
nucleo/listener_voz.py — Listener continuo de voz para la interfaz GTK.

Ejecuta reconocimiento de voz en segundo plano para que la UI permanezca fluida.
El hilo principal GTK solo recibe eventos a través del EventBus.
"""

import logging
import os
import threading
from typing import Callable, Optional

from eventos.bus import bus, Eventos

logger = logging.getLogger("jarvis.listener_voz")


class ListenerVoz:
    """Bucle de escucha en background con parada limpia."""

    def __init__(self) -> None:
        self._thread: Optional[threading.Thread] = None
        self._stop_event = threading.Event()

    def iniciar(self, procesar: Callable[[str], object]) -> None:
        """Inicia el listener si no está ejecutándose."""
        if self._thread and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(
            target=self._run,
            args=(procesar,),
            daemon=True,
            name="JarvisVoiceListener",
        )
        self._thread.start()
        logger.info("Listener de voz iniciado.")

    def detener(self) -> None:
        """Solicita detener el listener."""
        self._stop_event.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=5.0)
        logger.info("Listener de voz detenido.")

    def _run(self, procesar: Callable[[str], object]) -> None:
        legacy_stt = os.getenv("JARVIS_LEGACY_STT", "").strip().lower() in {"1", "true", "yes", "si", "sí"}
        if legacy_stt:
            from nucleo.escucha import escuchar_microfono
            logger.warning("Listener de voz usando STT legacy explícito con sr.Microphone.")
        else:
            from nucleo.audio.stt import escuchar_desde_audio_engine as escuchar_microfono
            logger.info("Listener de voz usando STT productivo desde AudioEngine/RingBuffer.")

        while not self._stop_event.is_set():
            try:
                if not legacy_stt:
                    from nucleo.cerebro import sesion_activa
                    if not sesion_activa():
                        self._stop_event.wait(0.05)
                        continue
                texto = escuchar_microfono() if legacy_stt else escuchar_microfono(stop_event=self._stop_event)
                if self._stop_event.is_set():
                    break
                if not texto:
                    continue
                from nucleo.voz import debe_ignorar_transcripcion_por_tts
                if debe_ignorar_transcripcion_por_tts(texto):
                    logger.warning("Transcripción ignorada por protección anti-autoescucha: %s", texto)
                    bus.emitir("jarvis.self_listening.blocked", {"texto": texto})
                    continue
                bus.emitir(Eventos.COMMAND_RECEIVED, {"texto": texto})
                procesar(texto)
            except Exception as e:
                logger.error("Error en listener de voz: %s", e, exc_info=True)
                self._stop_event.wait(0.25)


listener_voz = ListenerVoz()
