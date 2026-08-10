"""
nucleo/audio/wake_word/worker.py — consumidor RingBuffer para wake word.
"""

from __future__ import annotations

import logging
import threading
import time
from typing import Optional

from eventos.bus import bus
from nucleo.audio.processing.vad import VADProcessor
from nucleo.audio.processing.vad_state import VADState
from nucleo.audio.ring_buffer import AudioFrame, RingBuffer
from nucleo.audio.wake_word.detector import WakeDetection, WakeWordDetector

logger = logging.getLogger("jarvis.audio.wake_word.worker")


class WakeWordWorker:
    """Procesa audio desde RingBuffer sin bloquear el hilo de captura."""

    def __init__(
        self,
        ring_buffer: Optional[RingBuffer] = None,
        detector: Optional[WakeWordDetector] = None,
        vad_processor: Optional[VADProcessor] = None,
        consumer_name: str = "wake_word",
        score_emit_interval_s: float = 0.5,
        require_vad_speech: bool = True,
    ) -> None:
        self._ring_buffer = ring_buffer
        self.detector = detector or WakeWordDetector()
        self.vad_processor = vad_processor or VADProcessor(emit_events=False)
        self.consumer_name = consumer_name
        self.score_emit_interval_s = score_emit_interval_s
        self.require_vad_speech = require_vad_speech
        self._thread: Optional[threading.Thread] = None
        self._stop_event = threading.Event()
        self._lock = threading.Lock()
        self._last_score_emit = 0.0
        self._last_detection: Optional[WakeDetection] = None

    @property
    def is_running(self) -> bool:
        with self._lock:
            return self._thread is not None and self._thread.is_alive()

    @property
    def last_detection(self) -> Optional[WakeDetection]:
        return self._last_detection

    def start(self) -> bool:
        with self._lock:
            if self._thread and self._thread.is_alive():
                return True
            rb = self._resolve_ring_buffer()
            if rb is None:
                bus.emitir("wake.error", {"error": "ring_buffer_unavailable"})
                return False
            rb.register_consumer(self.consumer_name)
            self._stop_event.clear()
            self._thread = threading.Thread(target=self._run_loop, daemon=True, name="JarvisWakeWordWorker")
            self._thread.start()
        bus.emitir("wake.listening", {"consumer": self.consumer_name, "backend": self.detector.backend_name})
        return True

    def stop(self) -> None:
        with self._lock:
            self._stop_event.set()
            if self._thread and self._thread.is_alive():
                self._thread.join(timeout=2.0)
            self._thread = None
            rb = self._resolve_ring_buffer()
            if rb is not None:
                rb.unregister_consumer(self.consumer_name)
            try:
                self.vad_processor.reset()
            except Exception:
                pass

    def process_frame(self, frame: AudioFrame) -> Optional[WakeDetection]:
        if self.require_vad_speech and not self._frame_has_speech(frame):
            return None
        detection = self.detector.process_pcm(frame.data, sample_rate=frame.sample_rate)
        self._last_detection = detection
        self._emit_score_throttled(detection)
        if detection.detected:
            bus.emitir("wake.detected", self._payload(detection))
        else:
            bus.emitir("wake.rejected", self._payload(detection))
        return detection

    def _run_loop(self) -> None:
        rb = self._resolve_ring_buffer()
        if rb is None:
            return
        while not self._stop_event.is_set():
            frame = rb.get(self.consumer_name, timeout=0.05)
            if frame is None:
                continue
            try:
                self.process_frame(frame)
            except Exception as exc:
                logger.debug("WakeWordWorker frame error: %s", exc)
                bus.emitir("wake.error", {"error": str(exc)})

    def _frame_has_speech(self, frame: AudioFrame) -> bool:
        try:
            metrics = self.vad_processor.process_pcm(frame.data, sample_rate=frame.sample_rate)
            return any(m.state == VADState.SPEECH or m.probability >= self.vad_processor.speech_threshold for m in metrics)
        except Exception:
            return True

    def _emit_score_throttled(self, detection: WakeDetection) -> None:
        now = time.monotonic()
        if now - self._last_score_emit >= self.score_emit_interval_s:
            self._last_score_emit = now
            bus.emitir("wake.score", self._payload(detection))

    def _payload(self, detection: WakeDetection) -> dict:
        return {
            "detected": detection.detected,
            "phrase": detection.phrase,
            "score": detection.score,
            "threshold": detection.threshold,
            "model_id": detection.model_id,
            "timestamp": detection.timestamp,
            "latency_ms": detection.latency_ms,
            "verifier_score": detection.verifier_score,
            "verifier_accepted": detection.verifier_accepted,
            "backend": detection.backend,
            "metadata": detection.metadata or {},
        }

    def _resolve_ring_buffer(self) -> Optional[RingBuffer]:
        if self._ring_buffer is not None:
            return self._ring_buffer
        try:
            from nucleo.audio.engine import audio_engine
            return audio_engine.ring_buffer
        except Exception:
            return None
