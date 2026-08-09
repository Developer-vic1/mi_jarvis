"""
nucleo/audio/processing/vad.py — Motor unificado de Voice Activity Detection (VAD).

Integra:
- Silero VAD (ONNX Runtime) como backend primario de alta precisión
- EnergyVAD (RMS/SNR adaptable) como fallback automático 100% autónomo
- FrameAdapter para reslicing continuo sin desfase de audio
- Máquina de estados VAD (SILENCE, SPEECH, UNCERTAIN) con hysteresis y hangover
- Emisión de eventos: 'voice.started', 'voice.continued', 'voice.ended'
- Consumo exclusivo de frames desde RingBuffer (sin abrir nuevos streams de hardware)
"""

from __future__ import annotations

import logging
import threading
import time
from typing import Callable, List, Optional

from eventos.bus import bus, Eventos
from nucleo.audio.ring_buffer import RingBuffer, AudioFrame
from nucleo.audio.processing.vad_state import VADState, VADMetrics, VADEvent
from nucleo.audio.processing.frame_adapter import FrameAdapter, NoiseFloorEstimator, resample_pcm16_mono
from nucleo.audio.processing.silero_onnx import SileroONNXModel
from nucleo.audio.processing.energy_vad import EnergyVAD

logger = logging.getLogger("jarvis.audio.vad")


class VADProcessor:
    """
    Procesa frames de audio y determina el estado de voz (SILENCE, SPEECH, UNCERTAIN).
    """

    def __init__(
        self,
        model_path: Optional[str] = None,
        sample_rate: int = 16000,
        frame_samples: int = 512,
        speech_threshold: float = 0.5,
        silence_threshold: float = 0.35,
        min_speech_frames: int = 3,
        min_silence_frames: int = 10,
        emit_events: bool = True,
    ) -> None:
        self.sample_rate = sample_rate
        self.frame_samples = frame_samples
        self.speech_threshold = speech_threshold
        self.silence_threshold = silence_threshold
        self.min_speech_frames = min_speech_frames
        self.min_silence_frames = min_silence_frames
        self.emit_events = emit_events

        # Componentes
        self.adapter = FrameAdapter(target_samples=frame_samples, sample_rate=sample_rate)
        self.silero = SileroONNXModel(model_path=model_path)
        self.energy_vad = EnergyVAD()
        self.noise_estimator = NoiseFloorEstimator()

        # Estado VAD
        self._state = VADState.SILENCE
        self._speech_frames_count = 0
        self._silence_frames_count = 0
        self._speech_start_time: Optional[float] = None
        self._current_speech_duration_ms = 0.0
        self._total_frames = 0
        self._listeners: list[Callable[[VADEvent], None]] = []
        self._lock = threading.Lock()

        self._latest_metrics = VADMetrics()
        self._last_input_sample_rate = sample_rate
        self._last_resampled = False

    @property
    def backend_name(self) -> str:
        return "silero_onnx" if self.silero.is_available else "energy_fallback"

    @property
    def state(self) -> VADState:
        with self._lock:
            return self._state

    @property
    def is_speech(self) -> bool:
        with self._lock:
            return self._state == VADState.SPEECH

    def add_listener(self, callback: Callable[[VADEvent], None]) -> None:
        """Registra un callback que recibe VADEvent en cada transición."""
        with self._lock:
            if callback not in self._listeners:
                self._listeners.append(callback)

    def remove_listener(self, callback: Callable[[VADEvent], None]) -> None:
        with self._lock:
            if callback in self._listeners:
                self._listeners.remove(callback)

    def reset(self) -> None:
        """Reinicia el procesador, buffers y estados temporales."""
        with self._lock:
            self._state = VADState.SILENCE
            self._speech_frames_count = 0
            self._silence_frames_count = 0
            self._speech_start_time = None
            self._current_speech_duration_ms = 0.0
            self.adapter.reset()
            self.silero.reset_states()
            self.energy_vad.reset()

    def process_pcm(self, pcm_bytes: bytes, sample_rate: Optional[int] = None) -> list[VADMetrics]:
        """
        Alimenta bytes PCM al adaptador y procesa todos los chunks completos generados.

        Si el AudioEngine captura a una frecuencia distinta a la requerida por
        el backend VAD, se resamplea aquí. El resampler del WakeWordDetector no
        se reutiliza implícitamente para VAD.

        Returns:
            Lista de VADMetrics generadas para cada sub-chunk procesado.
        """
        input_rate = int(sample_rate or self.sample_rate)
        self._last_input_sample_rate = input_rate
        self._last_resampled = input_rate != self.sample_rate
        if self._last_resampled:
            pcm_bytes = resample_pcm16_mono(pcm_bytes, input_rate, self.sample_rate)
        chunks = self.adapter.feed(pcm_bytes)
        metrics_list = []
        for chunk in chunks:
            m = self.process_chunk(chunk)
            metrics_list.append(m)
        return metrics_list

    def process_chunk(self, chunk_bytes: bytes) -> VADMetrics:
        """
        Procesa un único chunk de tamaño exacto frame_samples * 2 bytes.
        """
        with self._lock:
            self._total_frames += 1
            float_chunk = FrameAdapter.pcm_to_float32(chunk_bytes)
            rms = FrameAdapter.calculate_rms(float_chunk)
            peak = FrameAdapter.calculate_peak(float_chunk)

            # Inferencia según backend activo
            if self.silero.is_available:
                prob, latency_ms = self.silero.predict(float_chunk, sample_rate=self.sample_rate)
                # Actualizar estimador de ruido auxiliar para telemetría
                noise_floor = self.noise_estimator.update(rms, is_speech=(prob >= self.speech_threshold))
                snr_db = FrameAdapter.estimate_snr_db(rms, noise_floor)
                backend = "silero_onnx"
            else:
                prob, rms, peak, snr_db, latency_ms = self.energy_vad.predict(float_chunk)
                noise_floor = self.energy_vad.noise_floor
                backend = "energy_fallback"

            # Determinar estado de la muestra instantánea
            if prob >= self.speech_threshold:
                instant_state = VADState.SPEECH
            elif prob <= self.silence_threshold:
                instant_state = VADState.SILENCE
            else:
                instant_state = VADState.UNCERTAIN

            # Actualizar máquina de estados con hysteresis / hangover
            self._update_state_machine(instant_state, prob)

            # Construir métricas del frame
            metrics = VADMetrics(
                probability=round(prob, 4),
                rms=round(rms, 5),
                peak=round(peak, 4),
                snr_db=round(snr_db, 2),
                noise_floor=round(noise_floor, 5),
                inference_latency_ms=round(latency_ms, 2),
                state=self._state,
                speech_duration_ms=round(self._current_speech_duration_ms, 1),
                total_frames_processed=self._total_frames,
                backend=backend,
                timestamp=time.monotonic(),
            )
            self._latest_metrics = metrics

            return metrics

    def _update_state_machine(self, instant_state: VADState, prob: float) -> None:
        """
        Aplica contadores de confirmación de habla y silencio para evitar disparos falsos.
        """
        now = time.monotonic()

        if self._state == VADState.SILENCE:
            if instant_state == VADState.SPEECH:
                self._speech_frames_count += 1
                if self._speech_frames_count >= self.min_speech_frames:
                    # Transición SILENCE -> SPEECH
                    self._state = VADState.SPEECH
                    self._speech_start_time = now
                    self._current_speech_duration_ms = 0.0
                    self._silence_frames_count = 0
                    self._emit_vad_event("voice.started")
            else:
                self._speech_frames_count = 0

        elif self._state == VADState.SPEECH:
            if self._speech_start_time is not None:
                self._current_speech_duration_ms = (now - self._speech_start_time) * 1000.0

            if instant_state == VADState.SILENCE:
                self._silence_frames_count += 1
                if self._silence_frames_count >= self.min_silence_frames:
                    # Transición SPEECH -> SILENCE
                    duration = self._current_speech_duration_ms
                    self._state = VADState.SILENCE
                    self._speech_frames_count = 0
                    self._silence_frames_count = 0
                    self._speech_start_time = None
                    self._emit_vad_event("voice.ended", final_duration_ms=duration)
                    self._current_speech_duration_ms = 0.0
                else:
                    # En período de hangover (esperando confirmar fin de habla)
                    self._emit_vad_event("voice.continued")
            else:
                # Sigue hablando o es UNCERTAIN durante habla -> reiniciar contador de silencio
                self._silence_frames_count = 0
                self._emit_vad_event("voice.continued")

        elif self._state == VADState.UNCERTAIN:
            if instant_state == VADState.SPEECH:
                self._speech_frames_count += 1
                if self._speech_frames_count >= self.min_speech_frames:
                    self._state = VADState.SPEECH
                    self._speech_start_time = now
                    self._current_speech_duration_ms = 0.0
                    self._silence_frames_count = 0
                    self._emit_vad_event("voice.started")
            elif instant_state == VADState.SILENCE:
                self._state = VADState.SILENCE
                self._speech_frames_count = 0

    def _emit_vad_event(self, event_type: str, final_duration_ms: float = 0.0) -> None:
        """
        Emite eventos estructurados a listeners directos y a EventBus.
        """
        duration = final_duration_ms if event_type == "voice.ended" else self._current_speech_duration_ms
        event = VADEvent(
            event_type=event_type,
            state=self._state,
            metrics=self._latest_metrics,
            speech_duration_ms=round(duration, 1),
            timestamp=time.monotonic(),
        )

        # 1. Listeners directos
        for cb in list(self._listeners):
            try:
                cb(event)
            except Exception as e:
                logger.error("Error en listener de VAD '%s': %s", cb, e)

        # 2. EventBus general si está activado
        if self.emit_events:
            data = {
                "event_type": event_type,
                "state": self._state.value,
                "probability": self._latest_metrics.probability,
                "rms": self._latest_metrics.rms,
                "snr_db": self._latest_metrics.snr_db,
                "speech_duration_ms": round(duration, 1),
                "backend": self.backend_name,
            }

            # Emisión de eventos solicitados
            bus.emitir(event_type, data)

            # Mapeo a constantes de Eventos existentes para compatibilidad
            if event_type == "voice.started":
                bus.emitir(Eventos.VOICE_STARTED, data)
                bus.emitir(Eventos.MICROPHONE_ACTIVE, data)
            elif event_type == "voice.ended":
                bus.emitir(Eventos.VOICE_FINISHED, data)
                bus.emitir(Eventos.MICROPHONE_IDLE, data)
            elif event_type == "voice.continued":
                bus.emitir("jarvis.voice.continued", data)

    def get_latest_metrics(self) -> VADMetrics:
        with self._lock:
            return self._latest_metrics

    @property
    def input_sample_rate(self) -> int:
        return self._last_input_sample_rate

    @property
    def vad_input_sample_rate(self) -> int:
        return self.sample_rate

    @property
    def last_resampled(self) -> bool:
        return self._last_resampled


class VADWorker:
    """
    Hilo consumidor continuo que lee frames del RingBuffer del AudioEngine
    y los procesa con VADProcessor sin abrir ningún dispositivo de audio nuevo.
    """

    def __init__(
        self,
        ring_buffer: Optional[RingBuffer] = None,
        processor: Optional[VADProcessor] = None,
        consumer_name: str = "vad",
    ) -> None:
        self.consumer_name = consumer_name
        self._ring_buffer = ring_buffer
        self.processor = processor or VADProcessor()
        self._thread: Optional[threading.Thread] = None
        self._stop_event = threading.Event()
        self._lock = threading.Lock()

    def _resolve_ring_buffer(self) -> Optional[RingBuffer]:
        if self._ring_buffer is not None:
            return self._ring_buffer
        try:
            from nucleo.audio.engine import audio_engine
            return audio_engine.ring_buffer
        except Exception:
            return None

    def start(self) -> bool:
        """Inicia el worker de VAD en segundo plano."""
        with self._lock:
            if self._thread and self._thread.is_alive():
                return True

            rb = self._resolve_ring_buffer()
            if rb is None:
                logger.error("VADWorker: No hay RingBuffer disponible para consumir audio.")
                return False

            rb.register_consumer(self.consumer_name)
            self._stop_event.clear()

            self._thread = threading.Thread(
                target=self._run_loop,
                daemon=True,
                name="JarvisVADWorker",
            )
            self._thread.start()
            logger.info("VADWorker iniciado (consumidor='%s', backend='%s').", self.consumer_name, self.processor.backend_name)
            return True

    def stop(self) -> None:
        """Detiene el worker de VAD limpiamente."""
        with self._lock:
            self._stop_event.set()
            if self._thread and self._thread.is_alive():
                self._thread.join(timeout=2.0)
            self._thread = None

            rb = self._resolve_ring_buffer()
            if rb is not None:
                rb.unregister_consumer(self.consumer_name)

            self.processor.reset()
            logger.info("VADWorker detenido.")

    @property
    def is_running(self) -> bool:
        with self._lock:
            return self._thread is not None and self._thread.is_alive()

    def _run_loop(self) -> None:
        """Bucle principal de consumo de frames."""
        rb = self._resolve_ring_buffer()
        if rb is None:
            return

        while not self._stop_event.is_set():
            frame: Optional[AudioFrame] = rb.get(self.consumer_name, timeout=0.05)
            if frame is None:
                continue

            try:
                self.processor.process_pcm(frame.data, sample_rate=frame.sample_rate)
            except Exception as e:
                logger.debug("Error procesando frame en VADWorker: %s", e)


# Singleton global
vad_processor = VADProcessor()
vad_worker = VADWorker(processor=vad_processor)
