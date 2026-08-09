"""
nucleo/audio/__init__.py — Paquete de audio unificado de JARVIS.
"""

from nucleo.audio.engine import audio_engine, AudioEngine
from nucleo.audio.state import AudioState, AudioStateMachine, AudioStateError
from nucleo.audio.ring_buffer import RingBuffer, AudioFrame
from nucleo.audio.metrics import MetricsCollector, AudioMetrics
from nucleo.audio.device_manager import device_manager, DeviceManager, AudioDevice
from nucleo.audio.preflight import AudioCaptureUnavailable, AudioPreflightResult, SpeechDetectionTimeout, run_audio_capture_preflight
from nucleo.audio.processing import (
    VADState,
    VADMetrics,
    VADEvent,
    VADProcessor,
    VADWorker,
    vad_processor,
    vad_worker,
)

__all__ = [
    "audio_engine",
    "AudioEngine",
    "AudioState",
    "AudioStateMachine",
    "AudioStateError",
    "RingBuffer",
    "AudioFrame",
    "MetricsCollector",
    "AudioMetrics",
    "device_manager",
    "DeviceManager",
    "AudioDevice",
    "AudioCaptureUnavailable",
    "AudioPreflightResult",
    "SpeechDetectionTimeout",
    "run_audio_capture_preflight",
    "VADState",
    "VADMetrics",
    "VADEvent",
    "VADProcessor",
    "VADWorker",
    "vad_processor",
    "vad_worker",
]



from nucleo.audio.wake_word import (
    ModelRegistry,
    NoOpSpeakerVerifier,
    SpeakerVerificationResult,
    SpeakerVerifier,
    WakeDetection,
    WakeWordDetector,
    WakeWordEvaluator,
    WakeWordEvaluationResult,
    WakeWordModelRecord,
    WakeWordRuntime,
    WakeWordRuntimeState,
    WakeWordWorker,
)

__all__ += [
    "ModelRegistry",
    "NoOpSpeakerVerifier",
    "SpeakerVerificationResult",
    "SpeakerVerifier",
    "WakeDetection",
    "WakeWordDetector",
    "WakeWordEvaluator",
    "WakeWordEvaluationResult",
    "WakeWordModelRecord",
    "WakeWordRuntime",
    "WakeWordRuntimeState",
    "WakeWordWorker",
]
