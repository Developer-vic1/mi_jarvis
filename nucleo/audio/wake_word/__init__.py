"""Wake Word Engine de JARVIS (Bloque 5 + 5.10)."""

from nucleo.audio.wake_word.personalized_runtime import (
    ArtifactError,
    PersonalizedWakeRuntime,
    PersonalizedWakeRuntimeMetrics,
    ProfileMismatchError,
    select_onnx_providers,
)
from nucleo.audio.wake_word.detector import (
    OpenWakeWordBackend,
    UnavailableWakeBackend,
    WakeBackend,
    WakeDetection,
    WakeWordDetector,
)
from nucleo.audio.wake_word.evaluator import ScoredSample, WakeWordEvaluationResult, WakeWordEvaluator
from nucleo.audio.wake_word.features import OpenWakeWordFeatureExtractor, WakeFeature, WakeFeatureExtractor
from nucleo.audio.wake_word.personalization import (
    DataLeakageError,
    FrozenPersonalizedEvaluationResult,
    FrozenPersonalizedWakeEvaluator,
    PersonalizedExperimentResult,
    PersonalizedWakeExperiment,
)
from nucleo.audio.wake_word.registry import (
    BASE_OPENWAKEWORD_MODEL_ID,
    BASE_OPENWAKEWORD_MODEL_NAME,
    DEFAULT_WAKE_THRESHOLD,
    discover_openwakeword_base_model,
    ModelRegistry,
    WakeWordModelRecord,
)
from nucleo.audio.wake_word.speaker_verifier import (
    NoOpSpeakerVerifier,
    SpeakerVerificationResult,
    SpeakerVerifier,
)
from nucleo.audio.wake_word.worker import WakeWordWorker
from nucleo.audio.wake_word.runtime import WakeWordRuntime, WakeWordRuntimeState

__all__ = [
    # Bloque 5.10 — Personalized Wake Runtime
    "ArtifactError",
    "PersonalizedWakeRuntime",
    "PersonalizedWakeRuntimeMetrics",
    "ProfileMismatchError",
    "select_onnx_providers",
    "BASE_OPENWAKEWORD_MODEL_ID",
    "BASE_OPENWAKEWORD_MODEL_NAME",
    "DEFAULT_WAKE_THRESHOLD",
    "DataLeakageError",
    "discover_openwakeword_base_model",
    "ModelRegistry",
    "NoOpSpeakerVerifier",
    "OpenWakeWordBackend",
    "SpeakerVerificationResult",
    "OpenWakeWordFeatureExtractor",
    "FrozenPersonalizedEvaluationResult",
    "FrozenPersonalizedWakeEvaluator",
    "PersonalizedExperimentResult",
    "PersonalizedWakeExperiment",
    "ScoredSample",
    "SpeakerVerifier",
    "UnavailableWakeBackend",
    "WakeBackend",
    "WakeDetection",
    "WakeFeature",
    "WakeFeatureExtractor",
    "WakeWordDetector",
    "WakeWordEvaluationResult",
    "WakeWordEvaluator",
    "WakeWordModelRecord",
    "WakeWordRuntime",
    "WakeWordRuntimeState",
    "WakeWordWorker",
]
