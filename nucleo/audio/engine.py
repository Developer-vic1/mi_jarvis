"""
nucleo/audio/engine.py — AudioEngine: único productor de frames de audio.

Este es el módulo más crítico del Bloque 2. Un SOLO stream PyAudio
captura audio del micrófono y lo distribuye a todos los consumidores
a través del RingBuffer.

ANTES (problema):
  monitor_audio.py  →  pyaudio.open()  ← stream 1
  escucha.py        →  pyaudio.open()  ← stream 2 (CONFLICTO)

DESPUÉS (correcto):
  AudioEngine       →  pyaudio.open()  ← UN SOLO STREAM
      ↓
  RingBuffer
  /    |    \\
 Meter Monitor  STT-Escuchador  VAD  WakeWord ...

Compatibilidad:
- monitor_audio.py sigue funcionando: se suscribe al RingBuffer en lugar
  de abrir su propio stream.
- escucha.py sigue funcionando: puede operar en modo autónomo (su propio
  SpeechRecognition stream) O consumir del RingBuffer si el engine está activo.
- El engine es OPCIONAL: si no se inicia, todo funciona como antes.
"""

from __future__ import annotations

import array
import logging
import math
import threading
import time
from typing import Callable, Optional

from eventos.bus import bus, Eventos
from nucleo.audio.state import AudioState, AudioStateMachine
from nucleo.audio.ring_buffer import RingBuffer
from nucleo.audio.metrics import MetricsCollector
from nucleo.audio.device_manager import device_manager

logger = logging.getLogger("jarvis.audio.engine")


class AudioEngine:
    """
    Único productor de frames de audio de JARVIS.

    Características:
    - Un solo stream PyAudio para todo el sistema
    - Distribución de frames a N consumidores via RingBuffer
    - Reconexión automática en caso de desconexión del micrófono
    - Máquina de estados thread-safe
    - Métricas de telemetría
    - Integración completa con EventBus

    Ciclo de vida:
        engine.start()     → STOPPED → INITIALIZING → IDLE → WAKE_LISTENING
        engine.stop()      → [cualquier estado] → STOPPED
        engine.reconnect() → ERROR → INITIALIZING → IDLE
    """

    # Parámetros de captura
    SAMPLE_RATE = 16000  # Preferencia histórica; el stream puede negociar otra frecuencia.
    PREFERRED_SAMPLE_RATES = (16000, 48000, 44100, 32000, 22050, 8000)
    CHANNELS = 1
    CHUNK = 1024         # ~64ms a 16kHz; ~23ms a 44.1kHz
    FORMAT_PA = None     # paInt16, se resuelve al importar PyAudio

    # Tiempo entre intentos de reconexión
    RECONNECT_DELAY = 2.0
    MAX_RECONNECT_ATTEMPTS = 5
    RECONNECT_BACKOFF_S = (0.5, 1.0, 2.0, 5.0)
    _SAMPLE_RATE_CACHE: dict[str, int] = {}

    def __init__(self) -> None:
        self._state_machine = AudioStateMachine()
        self._ring_buffer = RingBuffer(capacity=512)
        self._metrics = MetricsCollector()

        self._pa = None            # PyAudio instance
        self._stream = None        # PyAudio stream (único)
        self._capture_thread: Optional[threading.Thread] = None
        self._stop_event = threading.Event()
        self._device_index: Optional[int] = None
        self._device_name: Optional[str] = None
        self._device_uid: Optional[str] = None
        self._preferred_sample_rate: int = self.SAMPLE_RATE
        self._active_sample_rate: Optional[int] = None
        self._native_sample_rate: Optional[int] = None
        self._sample_rate_negotiation: dict = {}
        self._last_capture_error: str = ""

        # Callback opcional para nivel de audio (para el Meter interno)
        self._level_callbacks: list[Callable[[float], None]] = []

        # Conectar estado al EventBus
        self._state_machine.add_listener(self._on_state_change)

        # Escuchar eventos TTS para controlar estado
        bus.suscribir(Eventos.HABLANDO, self._on_tts_started)
        bus.suscribir(Eventos.VOICE_STARTED, self._on_tts_started)
        bus.suscribir(Eventos.FIN_HABLA, self._on_tts_finished)
        bus.suscribir(Eventos.VOICE_FINISHED, self._on_tts_finished)
        bus.suscribir(Eventos.VOICE_INTERRUPTED, self._on_tts_finished)

    # ─────────────────────────────────────────────────────────────────────────
    # PROPIEDADES PÚBLICAS
    # ─────────────────────────────────────────────────────────────────────────

    @property
    def state(self) -> AudioState:
        return self._state_machine.state

    @property
    def ring_buffer(self) -> RingBuffer:
        """Acceso al RingBuffer para suscribirse como consumidor."""
        return self._ring_buffer

    @property
    def metrics(self) -> MetricsCollector:
        return self._metrics

    @property
    def is_running(self) -> bool:
        return self._state_machine.state not in {AudioState.STOPPED, AudioState.ERROR}

    @property
    def device_name(self) -> Optional[str]:
        return self._device_name

    @property
    def device_uid(self) -> Optional[str]:
        return self._device_uid

    @property
    def preferred_sample_rate(self) -> int:
        return self._preferred_sample_rate

    @property
    def active_sample_rate(self) -> int:
        return self._active_sample_rate or self._preferred_sample_rate

    @property
    def native_sample_rate(self) -> Optional[int]:
        return self._native_sample_rate

    @property
    def sample_rate_negotiation(self) -> dict:
        return dict(self._sample_rate_negotiation)

    @property
    def stream_open(self) -> bool:
        return self._stream is not None

    @property
    def physical_input_stream_count(self) -> int:
        return 1 if self.stream_open else 0

    @property
    def last_capture_error(self) -> str:
        return self._last_capture_error

    # ─────────────────────────────────────────────────────────────────────────
    # CICLO DE VIDA
    # ─────────────────────────────────────────────────────────────────────────

    def start(self) -> bool:
        """
        Inicia el AudioEngine.

        Returns:
            True si arrancó correctamente.
        """
        if self._state_machine.state not in {AudioState.STOPPED, AudioState.ERROR}:
            if self.stream_open:
                logger.debug("AudioEngine ya está corriendo (estado=%s).", self._state_machine.state.value)
                return True
            logger.warning(
                "AudioEngine estaba en estado %s pero no tenía stream abierto; marcando ERROR.",
                self._state_machine.state.value,
            )
            self._state_machine.try_transition(AudioState.ERROR)
            return False

        logger.info("Iniciando AudioEngine...")
        self._state_machine.try_transition(AudioState.INITIALIZING)
        self._stop_event.clear()
        self._metrics.reset()
        self._active_sample_rate = None
        self._sample_rate_negotiation = {}
        self._last_capture_error = ""

        # Resolver micrófono
        idx, name = device_manager.resolve_microphone()
        if idx is None:
            logger.error("AudioEngine: No hay micrófono físico disponible.")
            self._state_machine.try_transition(AudioState.ERROR)
            bus.emitir(Eventos.ERROR, {"mensaje": "No hay micrófono físico disponible."})
            return False

        self._device_index = idx
        self._device_name = name
        self._device_uid = self._resolve_device_uid(idx, name)
        device_manager.log_summary()

        # Abrir PyAudio
        if not self._open_stream():
            self._state_machine.try_transition(AudioState.ERROR)
            return False

        # Iniciar hilo de captura
        self._capture_thread = threading.Thread(
            target=self._capture_loop,
            daemon=True,
            name="JarvisAudioEngine",
        )
        self._capture_thread.start()

        logger.info("AudioEngine iniciado. Dispositivo: '%s' (idx=%d)", name, idx)
        return True

    def stop(self) -> None:
        """Detiene el AudioEngine limpiamente."""
        logger.info("Deteniendo AudioEngine...")
        self._stop_event.set()

        if self._capture_thread and self._capture_thread.is_alive():
            self._capture_thread.join(timeout=3.0)

        self._close_stream()
        self._state_machine.try_transition(AudioState.STOPPED)
        logger.info("AudioEngine detenido.")

    def reconnect(self) -> bool:
        """
        Intenta reconectar el stream de audio.

        Útil cuando el micrófono se desconecta y reconecta en caliente.
        """
        logger.info("AudioEngine: Intentando reconexión...")
        self._close_stream()
        self._metrics.record_reconnection()

        # Re-enumerar dispositivos (el índice puede haber cambiado)
        idx, name = device_manager.resolve_microphone()
        if idx is None:
            logger.error("Reconexión fallida: no hay micrófono físico.")
            return False

        self._device_index = idx
        self._device_name = name
        self._device_uid = self._resolve_device_uid(idx, name)

        if self._open_stream():
            logger.info("Reconexión exitosa: '%s' (%d)", name, idx)
            return True

        logger.error("Reconexión fallida al abrir stream.")
        return False

    # ─────────────────────────────────────────────────────────────────────────
    # CONTROL DE ESTADO PARA TTS
    # ─────────────────────────────────────────────────────────────────────────

    def notify_tts_start(self) -> None:
        """Llamar cuando el TTS empieza a reproducir audio."""
        self._state_machine.try_transition(AudioState.TTS_ACTIVE)

    def notify_tts_end(self) -> None:
        """Llamar cuando el TTS termina de reproducir audio."""
        self._state_machine.try_transition(AudioState.WAKE_LISTENING)

    def enable_barge_in_monitoring(self) -> None:
        """Activar monitoreo de barge-in durante TTS."""
        if self._state_machine.state == AudioState.TTS_ACTIVE:
            self._state_machine.try_transition(AudioState.BARGE_IN_MONITORING)

    def set_wake_listening(self) -> None:
        """Transicionar al estado de escucha de wake word."""
        if self._state_machine.state == AudioState.IDLE:
            self._state_machine.try_transition(AudioState.WAKE_LISTENING)

    # ─────────────────────────────────────────────────────────────────────────
    # STREAM INTERNAL
    # ─────────────────────────────────────────────────────────────────────────

    def _open_stream(self) -> bool:
        """Abre el stream PyAudio único negociando sample rate si hace falta."""
        try:
            import pyaudio
            self.FORMAT_PA = pyaudio.paInt16

            if self._pa is not None:
                try:
                    self._pa.terminate()
                except Exception:
                    pass

            self._pa = pyaudio.PyAudio()
            candidates, negotiation = self._sample_rate_candidates()
            negotiation["attempts"] = []
            self._sample_rate_negotiation = dict(negotiation)
            last_error: Optional[Exception] = None

            for rate in candidates:
                kwargs = {
                    "format": pyaudio.paInt16,
                    "channels": self.CHANNELS,
                    "rate": rate,
                    "input": True,
                    "frames_per_buffer": self.CHUNK,
                }
                if self._device_index is not None:
                    kwargs["input_device_index"] = self._device_index

                try:
                    opened_stream = self._pa.open(**kwargs)
                    if opened_stream is None:
                        raise RuntimeError("PyAudio devolvió stream None")
                    self._stream = opened_stream
                    self._active_sample_rate = rate
                    if self._device_uid:
                        self._SAMPLE_RATE_CACHE[self._device_uid] = rate
                    negotiation["attempts"].append({"rate": rate, "status": "opened"})
                    negotiation["active_sample_rate"] = rate
                    negotiation["fallback_used"] = rate != self._preferred_sample_rate
                    self._sample_rate_negotiation = dict(negotiation)
                    logger.info(
                        "[AudioEngine] Stream abierto: %dHz, %dch, chunk=%d (preferido=%dHz, nativo=%s)",
                        rate, self.CHANNELS, self.CHUNK, self._preferred_sample_rate, self._native_sample_rate,
                    )
                    self._state_machine.try_transition(AudioState.IDLE)
                    return True
                except Exception as exc:
                    last_error = exc
                    negotiation["attempts"].append({"rate": rate, "status": "failed", "error": str(exc)})
                    self._sample_rate_negotiation = dict(negotiation)
                    logger.warning(
                        "[AudioEngine] No se pudo abrir %dHz en '%s': %s",
                        rate, self._device_name or self._device_index, exc,
                    )
                    self._stream = None
                    if not self._is_invalid_sample_rate_error(exc) and rate == candidates[-1]:
                        break

            negotiation["active_sample_rate"] = None
            negotiation["last_error"] = str(last_error) if last_error else "unknown"
            self._sample_rate_negotiation = dict(negotiation)
            logger.error("Error abriendo stream PyAudio tras negociar sample rate: %s", last_error)
            self._close_stream()
            return False

        except Exception as e:
            self._sample_rate_negotiation = {"last_error": str(e), "active_sample_rate": None}
            logger.error("Error abriendo stream PyAudio: %s", e)
            self._close_stream()
            return False


    def _sample_rate_candidates(self) -> tuple[list[int], dict]:
        preferred = int(getattr(self, "SAMPLE_RATE", 16000) or 16000)
        self._preferred_sample_rate = preferred
        try:
            selected, negotiation = device_manager.negotiate_input_sample_rate(
                self._device_index,
                preferred_rate=preferred,
                channels=self.CHANNELS,
            )
        except Exception as exc:
            native = None
            selected = preferred
            negotiation = {
                "preferred_sample_rate": preferred,
                "native_sample_rate": None,
                "supported_sample_rates": [preferred],
                "selection_source": "preferred",
                "error": str(exc),
            }
        self._native_sample_rate = negotiation.get("native_sample_rate")
        cache_key = self._device_uid or (str(self._device_index) if self._device_index is not None else None)
        cached = self._SAMPLE_RATE_CACHE.get(cache_key) if cache_key else None
        ordered: list[int] = []
        for rate in [cached, selected, self._native_sample_rate, preferred, *self.PREFERRED_SAMPLE_RATES]:
            if rate and int(rate) not in ordered:
                ordered.append(int(rate))
        for rate in negotiation.get("supported_sample_rates", []):
            if rate and int(rate) not in ordered:
                ordered.append(int(rate))
        negotiation["attempted_sample_rates"] = ordered
        return ordered, negotiation

    @staticmethod
    def _is_invalid_sample_rate_error(exc: Exception) -> bool:
        message = str(exc).lower()
        return "invalid sample rate" in message or "-9997" in message or "sample rate" in message

    def _resolve_device_uid(self, index: Optional[int], name: Optional[str]) -> Optional[str]:
        if index is None:
            return None
        try:
            for device in device_manager.enumerate():
                if device.index == index:
                    return device.uid
        except Exception:
            pass
        if name:
            return device_manager._build_uid(index, name)
        return str(index)

    def _close_stream(self) -> None:
        """Cierra el stream PyAudio de forma segura."""
        if self._stream is not None:
            try:
                self._stream.stop_stream()
                self._stream.close()
            except Exception as e:
                logger.debug("Error cerrando stream: %s", e)
            finally:
                self._stream = None

        if self._pa is not None:
            try:
                self._pa.terminate()
            except Exception as e:
                logger.debug("Error terminando PyAudio: %s", e)
            finally:
                self._pa = None

    # ─────────────────────────────────────────────────────────────────────────
    # CAPTURE LOOP
    # ─────────────────────────────────────────────────────────────────────────

    def _capture_loop(self) -> None:
        """
        Bucle principal de captura de audio.

        Lee frames del stream PyAudio y los empuja al RingBuffer.
        Gestiona xruns, dispositivos desconectados y reconexión automática.
        """
        reconnect_attempts = 0
        logger.info("[AudioEngine] Bucle de captura iniciado.")

        while not self._stop_event.is_set():
            if self._stream is None:
                if reconnect_attempts >= self.MAX_RECONNECT_ATTEMPTS:
                    logger.error("[AudioEngine] Máximo de reconexiones alcanzado. Deteniendo.")
                    self._state_machine.try_transition(AudioState.ERROR)
                    bus.emitir(Eventos.ERROR, {"mensaje": "Micrófono desconectado repetidamente."})
                    break

                time.sleep(self._reconnect_delay(reconnect_attempts))
                if self.reconnect():
                    reconnect_attempts = 0
                else:
                    reconnect_attempts += 1
                continue

            try:
                t_start = time.monotonic()
                frame_data = self._stream.read(self.CHUNK, exception_on_overflow=False)
                t_capture = time.monotonic()

                # Calcular RMS del frame
                rms = self._calculate_rms(frame_data)
                latency_ms = (t_capture - t_start) * 1000

                # Registrar métricas
                self._metrics.record_frame(rms=rms, latency_ms=latency_ms)

                # Silencio lógico si TTS activo y NO estamos en barge-in monitoring
                current_state = self._state_machine.state
                is_muted = (current_state == AudioState.TTS_ACTIVE)

                if is_muted:
                    # Empujar frame de silencio (nivel=0) para que el monitor UI
                    # muestre la barra en 0 durante el TTS, sin datos de voz real
                    silent = bytes(len(frame_data))
                    self._ring_buffer.push(silent, t_capture, self.active_sample_rate, self.CHANNELS)
                    bus.emitir(Eventos.AUDIO_LEVEL, {"nivel": 0.0})
                else:
                    # Empujar frame real
                    self._ring_buffer.push(frame_data, t_capture, self.active_sample_rate, self.CHANNELS)

                    # Emitir nivel de audio al EventBus (para UI)
                    nivel_norm = self._rms_to_level(rms)
                    bus.emitir(Eventos.AUDIO_LEVEL, {"nivel": nivel_norm})

                    # Emitir eventos de actividad/reposo del micrófono
                    self._emit_mic_activity(nivel_norm)

                # Reconexión automática si el dispositivo original desaparece
                reconnect_attempts = 0

            except OSError as e:
                err_str = str(e).lower()
                if "input overflowed" in err_str or "overflow" in err_str:
                    self._metrics.record_xrun()
                    logger.debug("[AudioEngine] xrun (overflow): %s", e)
                else:
                    # Dispositivo desconectado o stream no funcional.
                    self._last_capture_error = str(e)
                    logger.warning("[AudioEngine] Error de stream: %s. Intentando reconexión.", e)
                    self._close_stream()
                    reconnect_attempts += 1

            except Exception as e:
                self._last_capture_error = str(e)
                logger.error("[AudioEngine] Error inesperado en captura: %s", e)
                time.sleep(0.1)

        logger.info("[AudioEngine] Bucle de captura terminado.")

    # ─────────────────────────────────────────────────────────────────────────
    # HELPERS
    # ─────────────────────────────────────────────────────────────────────────

    _mic_active: bool = False
    _last_activity: float = 0.0
    _IDLE_TIMEOUT: float = 0.4
    _ACTIVITY_THRESHOLD: float = 0.02

    def _reconnect_delay(self, attempt: int) -> float:
        if attempt < len(self.RECONNECT_BACKOFF_S):
            return self.RECONNECT_BACKOFF_S[attempt]
        return self.RECONNECT_BACKOFF_S[-1]

    def _emit_mic_activity(self, nivel: float) -> None:
        """Emite eventos MICROPHONE_ACTIVE / MICROPHONE_IDLE."""
        now = time.monotonic()
        if nivel >= self._ACTIVITY_THRESHOLD:
            self._last_activity = now
            if not self._mic_active:
                self._mic_active = True
                bus.emitir(Eventos.MICROPHONE_ACTIVE, {"nivel": nivel})
        elif self._mic_active and (now - self._last_activity) > self._IDLE_TIMEOUT:
            self._mic_active = False
            bus.emitir(Eventos.MICROPHONE_IDLE, {"nivel": nivel})

    def _calculate_rms(self, data: bytes) -> float:
        """Calcula RMS normalizado de un frame PCM int16."""
        try:
            samples = array.array("h", data)
            if not samples:
                return 0.0
            ss = sum(s * s for s in samples)
            return math.sqrt(ss / len(samples))
        except Exception:
            return 0.0

    def _rms_to_level(self, rms: float) -> float:
        """Convierte RMS a nivel normalizado [0.0, 1.0] con escala logarítmica."""
        if rms <= 0:
            return 0.0
        nivel = math.log1p(rms) / math.log1p(32767)
        return max(0.0, min(1.0, nivel))

    # ─────────────────────────────────────────────────────────────────────────
    # EVENT BUS HANDLERS
    # ─────────────────────────────────────────────────────────────────────────

    def _on_state_change(self, old: AudioState, new: AudioState) -> None:
        logger.debug("[AudioEngine] Estado: %s → %s", old.value, new.value)
        bus.emitir("audio.state_changed", {"from": old.value, "to": new.value})

    def _on_tts_started(self, evento: str, datos: dict) -> None:
        """Responde a TTS iniciado — transiciona a TTS_ACTIVE."""
        if self._state_machine.state in {
            AudioState.IDLE, AudioState.WAKE_LISTENING
        }:
            self._state_machine.try_transition(AudioState.TTS_ACTIVE)

    def _on_tts_finished(self, evento: str, datos: dict) -> None:
        """Responde a TTS terminado — vuelve a WAKE_LISTENING o IDLE."""
        if self._state_machine.state in {
            AudioState.TTS_ACTIVE,
            AudioState.BARGE_IN_MONITORING,
            AudioState.INTERRUPTED,
        }:
            self._state_machine.try_transition(AudioState.WAKE_LISTENING)


# ─────────────────────────────────────────────────────────────────────────────
# INSTANCIA SINGLETON
# ─────────────────────────────────────────────────────────────────────────────

audio_engine = AudioEngine()
