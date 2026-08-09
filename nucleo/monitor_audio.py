"""
nucleo/monitor_audio.py — Monitor de entrada de micrófono de Jarvis.

Responsabilidades:
- Capturar niveles de audio reales del micrófono en segundo plano.
- Publicar eventos a EventBus sin acoplarse a la interfaz GTK.
- Emitir eventos de actividad / reposo del micrófono.
- Ser thread-safe y no bloquear el hilo principal.

MODO DUAL:
  Si el AudioEngine está activo, consume frames del RingBuffer compartido
  (sin abrir un segundo stream PyAudio — eliminando el doble stream).

  Si el AudioEngine NO está activo, abre su propio stream PyAudio
  (comportamiento legacy — compatibilidad total).
"""

import array
import logging
import math
import threading
import time
from typing import Optional

from eventos.bus import bus, Eventos

logger = logging.getLogger("jarvis.monitor_audio")


class MonitorAudio:
    """Monitor de audio que publica niveles reales y estados de micrófono."""

    def __init__(
        self,
        rate: int = 16000,
        chunk: int = 1024,
        threshold: float = 0.02,
        idle_timeout: float = 0.4,
        poll_interval: float = 0.02,
    ) -> None:
        self.rate = rate
        self.chunk = chunk
        self.threshold = threshold
        self.idle_timeout = idle_timeout
        self.poll_interval = poll_interval

        self._pyaudio = None
        self._pyaudio_module = None
        self._stream = None
        self._thread: Optional[threading.Thread] = None
        self._stop_event = threading.Event()
        self._active_state = False
        self._ultima_actividad = 0.0
        self._use_engine = False  # True si consumimos del AudioEngine

    def _usar_engine_disponible(self) -> bool:
        """Detecta si el AudioEngine está activo y disponible."""
        try:
            from nucleo.audio.engine import audio_engine
            from nucleo.audio.state import AudioState
            return audio_engine.is_running
        except Exception:
            return False

    def _crear_pyaudio(self):
        if self._pyaudio is None:
            try:
                import pyaudio  # type: ignore[import]
                self._pyaudio_module = pyaudio
                self._pyaudio = pyaudio.PyAudio()
            except ImportError as e:
                logger.error("PyAudio no está instalado: %s", e)
                self._pyaudio = None
                self._pyaudio_module = None
            except Exception as e:
                logger.error("Error inicializando PyAudio: %s", e)
                self._pyaudio = None
                self._pyaudio_module = None

    def iniciar(self) -> None:
        """Inicia el monitor de audio en un hilo separado."""
        if self._thread and self._thread.is_alive():
            return

        self._stop_event.clear()
        self._use_engine = self._usar_engine_disponible()

        if self._use_engine:
            logger.info("MonitorAudio: modo AudioEngine (RingBuffer compartido).")
            # Registrar como consumidor del RingBuffer
            try:
                from nucleo.audio.engine import audio_engine
                audio_engine.ring_buffer.register_consumer("monitor_audio")
            except Exception as e:
                logger.warning("No se pudo registrar en RingBuffer: %s. Modo legacy.", e)
                self._use_engine = False

        if not self._use_engine:
            logger.info("MonitorAudio: modo legacy (stream PyAudio propio).")
            self._crear_pyaudio()
            if self._pyaudio is None:
                bus.emitir(Eventos.ERROR, {"mensaje": "Micrófono no disponible"})
                return

        self._thread = threading.Thread(target=self._run, daemon=True, name="MonitorAudio")
        self._thread.start()
        logger.info("MonitorAudio iniciado (modo=%s).", "engine" if self._use_engine else "legacy")

    def detener(self) -> None:
        """Detiene el monitor de audio y cierra el stream con limpieza."""
        self._stop_event.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=2.0)

        # Desregistrar del RingBuffer si estábamos en modo engine
        if self._use_engine:
            try:
                from nucleo.audio.engine import audio_engine
                audio_engine.ring_buffer.unregister_consumer("monitor_audio")
            except Exception:
                pass

        # Cerrar stream PyAudio legacy si existía
        if self._stream is not None:
            try:
                self._stream.stop_stream()
                self._stream.close()
            except Exception as e:
                logger.debug("Error cerrando stream de audio: %s", e)
            finally:
                self._stream = None

        try:
            if self._pyaudio is not None:
                self._pyaudio.terminate()
        except Exception as e:
            logger.debug("Error terminando PyAudio: %s", e)
        finally:
            self._pyaudio = None
            self._pyaudio_module = None

        logger.info("MonitorAudio detenido.")

    def _abrir_stream(self) -> bool:
        """(Modo legacy) Intenta abrir el stream del micrófono físico."""
        if self._pyaudio_module is None:
            logger.error("No hay módulo PyAudio disponible para abrir el stream.")
            return False

        from nucleo.audio_security import gestor_audio_security
        idx, nombre = gestor_audio_security.resolver_microfono_fisico()
        if idx is None:
            logger.error("MonitorAudio: No se encontró ningún micrófono físico.")
            return False

        try:
            kwargs = {
                "format": self._pyaudio_module.paInt16,
                "channels": 1,
                "rate": self.rate,
                "input": True,
                "frames_per_buffer": self.chunk,
            }
            if idx is not None:
                kwargs["input_device_index"] = idx

            self._stream = self._pyaudio.open(**kwargs)
            logger.info("MonitorAudio: Stream legacy abierto en '%s' (Índice %d).", nombre, idx)
            return True
        except Exception as e:
            logger.error("No se pudo abrir el stream de micrófono físico: %s", e)
            return False

    def _calcular_nivel(self, frame_data: bytes) -> float:
        """Calcula el nivel normalizado del audio a partir del frame de PCM."""
        try:
            samples = array.array("h", frame_data)
            if not samples:
                return 0.0
            suma_cuadrados = sum(s * s for s in samples)
            rms = math.sqrt(suma_cuadrados / len(samples))
        except Exception:
            return 0.0

        nivel = math.log1p(rms) / math.log1p(32767)
        return max(0.0, min(1.0, nivel))

    def _run(self) -> None:
        """Bucle principal del monitor de audio."""
        if self._use_engine:
            self._run_engine_mode()
        else:
            self._run_legacy_mode()

    def _run_engine_mode(self) -> None:
        """
        Modo AudioEngine: consume frames del RingBuffer.
        El AudioEngine ya maneja la emisión de AUDIO_LEVEL y MICROPHONE_ACTIVE/IDLE.
        El MonitorAudio en este modo solo mantiene la lógica de actividad propia
        sin emitir eventos duplicados.
        """
        try:
            from nucleo.audio.engine import audio_engine
        except Exception as e:
            logger.error("Error importando AudioEngine: %s. Cambiando a modo legacy.", e)
            self._use_engine = False
            self._run_legacy_mode()
            return

        logger.debug("MonitorAudio: bucle engine iniciado.")

        while not self._stop_event.is_set():
            frame = audio_engine.ring_buffer.get("monitor_audio", timeout=0.1)
            if frame is None:
                continue

            nivel = self._calcular_nivel(frame.data)
            # El AudioEngine ya emite AUDIO_LEVEL y MICROPHONE_ACTIVE/IDLE.
            # Solo actualizamos estado interno sin duplicar eventos.
            ahora = time.time()
            if nivel >= self.threshold:
                self._ultima_actividad = ahora
                self._active_state = True
            elif self._active_state and (ahora - self._ultima_actividad) > self.idle_timeout:
                self._active_state = False

        logger.debug("MonitorAudio: bucle engine terminado.")

    def _run_legacy_mode(self) -> None:
        """Modo legacy: usa stream PyAudio propio (comportamiento original)."""
        if not self._abrir_stream():
            bus.emitir(Eventos.ERROR, {"mensaje": "Micrófono no disponible"})
            return

        from nucleo.audio_security import gestor_audio_security

        while not self._stop_event.is_set():
            try:
                frame = self._stream.read(self.chunk, exception_on_overflow=False)
            except Exception as e:
                logger.debug("Error leyendo frame de audio: %s", e)
                time.sleep(0.15)
                continue

            # Si JARVIS está hablando por TTS, forzar nivel a 0
            if gestor_audio_security.esta_mic_pausado_por_tts():
                bus.emitir(Eventos.AUDIO_LEVEL, {"nivel": 0.0})
                if self._active_state:
                    self._active_state = False
                    bus.emitir(Eventos.MICROPHONE_IDLE, {"nivel": 0.0})
                time.sleep(self.poll_interval)
                continue

            nivel = self._calcular_nivel(frame)
            eventos = {"nivel": nivel}
            bus.emitir(Eventos.AUDIO_LEVEL, eventos)

            ahora = time.time()
            if nivel >= self.threshold:
                self._ultima_actividad = ahora
                if not self._active_state:
                    self._active_state = True
                    bus.emitir(Eventos.MICROPHONE_ACTIVE, eventos)
            elif self._active_state and (ahora - self._ultima_actividad) > self.idle_timeout:
                self._active_state = False
                bus.emitir(Eventos.MICROPHONE_IDLE, eventos)

            time.sleep(self.poll_interval)


# Singleton global para el monitor de audio
monitor_audio = MonitorAudio()
