"""
nucleo/audio/processing/__init__.py — Procesamiento de audio en tiempo real y VAD.
"""

from nucleo.audio.processing.vad_state import VADState, VADMetrics, VADEvent
from nucleo.audio.processing.frame_adapter import FrameAdapter, NoiseFloorEstimator
from nucleo.audio.processing.silero_onnx import SileroONNXModel
from nucleo.audio.processing.energy_vad import EnergyVAD
from nucleo.audio.processing.vad import VADProcessor, VADWorker, vad_processor, vad_worker

__all__ = [
    "VADState",
    "VADMetrics",
    "VADEvent",
    "FrameAdapter",
    "NoiseFloorEstimator",
    "SileroONNXModel",
    "EnergyVAD",
    "VADProcessor",
    "VADWorker",
    "vad_processor",
    "vad_worker",
]
