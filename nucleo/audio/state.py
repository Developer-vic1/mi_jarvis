"""
nucleo/audio/state.py — Máquina de estados del AudioEngine de JARVIS.

AudioState modela el ciclo de vida completo del flujo de audio:
desde STOPPED hasta BARGE_IN_MONITORING, pasando por todos los
estados intermedios del pipeline de voz.

Transiciones válidas definidas como grafo dirigido — cualquier
transición no definida aquí es rechazada con AudioStateError.
"""

from __future__ import annotations

from enum import Enum
from typing import FrozenSet


class AudioState(str, Enum):
    """Estados posibles del AudioEngine."""

    # Motor detenido completamente
    STOPPED = "STOPPED"

    # Inicializando hardware y configuración
    INITIALIZING = "INITIALIZING"

    # Stream abierto, sin consumidores activos
    IDLE = "IDLE"

    # Escuchando en busca de wake word
    WAKE_LISTENING = "WAKE_LISTENING"

    # Wake word detectada — transición breve
    WAKE_DETECTED = "WAKE_DETECTED"

    # Capturando habla del usuario post-wake
    CAPTURING_SPEECH = "CAPTURING_SPEECH"

    # VAD detectó fin de habla — esperando transcripción
    END_OF_SPEECH = "END_OF_SPEECH"

    # STT procesando el audio capturado
    TRANSCRIBING = "TRANSCRIBING"

    # TTS activo — micrófono recibe audio + eco
    TTS_ACTIVE = "TTS_ACTIVE"

    # TTS activo pero monitoreando barge-in
    BARGE_IN_MONITORING = "BARGE_IN_MONITORING"

    # Barge-in detectado — interrumpiendo TTS
    INTERRUPTED = "INTERRUPTED"

    # Error recuperable — reintentando
    ERROR = "ERROR"


# Transiciones permitidas: {estado_origen: frozenset(estados_destino)}
VALID_TRANSITIONS: dict[AudioState, FrozenSet[AudioState]] = {
    AudioState.STOPPED: frozenset({
        AudioState.INITIALIZING,
    }),
    AudioState.INITIALIZING: frozenset({
        AudioState.IDLE,
        AudioState.ERROR,
        AudioState.STOPPED,
    }),
    AudioState.IDLE: frozenset({
        AudioState.WAKE_LISTENING,
        AudioState.TTS_ACTIVE,
        AudioState.ERROR,
        AudioState.STOPPED,
    }),
    AudioState.WAKE_LISTENING: frozenset({
        AudioState.WAKE_DETECTED,
        AudioState.TTS_ACTIVE,
        AudioState.IDLE,
        AudioState.ERROR,
        AudioState.STOPPED,
    }),
    AudioState.WAKE_DETECTED: frozenset({
        AudioState.CAPTURING_SPEECH,
        AudioState.WAKE_LISTENING,
        AudioState.ERROR,
    }),
    AudioState.CAPTURING_SPEECH: frozenset({
        AudioState.END_OF_SPEECH,
        AudioState.INTERRUPTED,
        AudioState.TTS_ACTIVE,
        AudioState.ERROR,
    }),
    AudioState.END_OF_SPEECH: frozenset({
        AudioState.TRANSCRIBING,
        AudioState.WAKE_LISTENING,
        AudioState.ERROR,
    }),
    AudioState.TRANSCRIBING: frozenset({
        AudioState.WAKE_LISTENING,
        AudioState.TTS_ACTIVE,
        AudioState.ERROR,
    }),
    AudioState.TTS_ACTIVE: frozenset({
        AudioState.BARGE_IN_MONITORING,
        AudioState.WAKE_LISTENING,
        AudioState.IDLE,
        AudioState.ERROR,
    }),
    AudioState.BARGE_IN_MONITORING: frozenset({
        AudioState.INTERRUPTED,
        AudioState.WAKE_LISTENING,
        AudioState.IDLE,
        AudioState.ERROR,
    }),
    AudioState.INTERRUPTED: frozenset({
        AudioState.CAPTURING_SPEECH,
        AudioState.WAKE_LISTENING,
        AudioState.IDLE,
        AudioState.ERROR,
    }),
    AudioState.ERROR: frozenset({
        AudioState.INITIALIZING,
        AudioState.IDLE,
        AudioState.STOPPED,
    }),
}


class AudioStateError(Exception):
    """Transición de estado inválida."""
    pass


class AudioStateMachine:
    """
    Máquina de estados del AudioEngine.

    Thread-safe. Todas las transiciones se validan antes de aplicarse.
    """

    def __init__(self, initial: AudioState = AudioState.STOPPED) -> None:
        self._state = initial
        import threading
        self._lock = threading.Lock()
        self._listeners: list = []

    @property
    def state(self) -> AudioState:
        """Estado actual (thread-safe)."""
        with self._lock:
            return self._state

    def transition(self, new_state: AudioState) -> None:
        """
        Realiza una transición de estado validada.

        Raises:
            AudioStateError: Si la transición no está permitida.
        """
        with self._lock:
            allowed = VALID_TRANSITIONS.get(self._state, frozenset())
            if new_state not in allowed:
                raise AudioStateError(
                    f"Transición inválida: {self._state.value} → {new_state.value}. "
                    f"Permitidas: {[s.value for s in allowed]}"
                )
            old_state = self._state
            self._state = new_state

        # Notificar fuera del lock para evitar deadlocks
        for listener in self._listeners:
            try:
                listener(old_state, new_state)
            except Exception:
                pass

    def try_transition(self, new_state: AudioState) -> bool:
        """
        Intenta una transición sin lanzar excepción.

        Returns:
            True si la transición fue exitosa.
        """
        try:
            self.transition(new_state)
            return True
        except AudioStateError:
            return False

    def add_listener(self, fn) -> None:
        """Registra un callback (old_state, new_state) → None."""
        self._listeners.append(fn)

    def is_capturing(self) -> bool:
        """True si el motor está capturando audio activamente."""
        return self._state in {
            AudioState.WAKE_LISTENING,
            AudioState.CAPTURING_SPEECH,
            AudioState.BARGE_IN_MONITORING,
        }

    def is_mic_muted(self) -> bool:
        """
        True si el micrófono debe silenciarse porque JARVIS está hablando
        y NO está en modo barge-in monitoring.
        """
        return self._state == AudioState.TTS_ACTIVE

    def __repr__(self) -> str:
        return f"AudioStateMachine(state={self._state.value})"
