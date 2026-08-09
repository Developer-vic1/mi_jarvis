"""
nucleo/audio/wake_word/runtime.py — conexión controlada WakeWordWorker <-> AudioEngine.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from eventos.bus import bus
from nucleo.audio.wake_word.detector import WakeWordDetector
from nucleo.audio.wake_word.registry import ModelRegistry
from nucleo.audio.wake_word.worker import WakeWordWorker


@dataclass
class WakeWordRuntimeState:
    running: bool
    engine_running: bool
    backend: str
    model_id: str
    threshold: float


class WakeWordRuntime:
    """Arranca/detiene el worker usando sólo AudioEngine.ring_buffer."""

    def __init__(self, audio_engine=None, detector: Optional[WakeWordDetector] = None, worker: Optional[WakeWordWorker] = None, registry: Optional[ModelRegistry] = None) -> None:
        self.audio_engine = audio_engine
        self.registry = registry or ModelRegistry()
        self.detector = detector or WakeWordDetector(registry=self.registry)
        self.worker = worker

    def start(self, start_engine: bool = False, require_vad_speech: bool = True) -> bool:
        engine = self._engine()
        if not getattr(engine, "is_running", False):
            if not start_engine:
                bus.emitir("wake.error", {"error": "audio_engine_not_running"})
                return False
            if not engine.start():
                bus.emitir("wake.error", {"error": "audio_engine_start_failed"})
                return False
        if self.worker is None:
            self.worker = WakeWordWorker(
                ring_buffer=engine.ring_buffer,
                detector=self.detector,
                require_vad_speech=require_vad_speech,
            )
        return self.worker.start()

    def stop(self) -> None:
        if self.worker is not None:
            self.worker.stop()

    def state(self) -> WakeWordRuntimeState:
        engine = self._engine()
        return WakeWordRuntimeState(
            running=bool(self.worker and self.worker.is_running),
            engine_running=bool(getattr(engine, "is_running", False)),
            backend=self.detector.backend_name,
            model_id=self.detector.model_id,
            threshold=self.detector.threshold,
        )

    def _engine(self):
        if self.audio_engine is not None:
            return self.audio_engine
        from nucleo.audio.engine import audio_engine
        self.audio_engine = audio_engine
        return self.audio_engine
