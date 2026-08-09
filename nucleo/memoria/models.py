"""
nucleo/memoria/models.py — Dataclasses para todos los tipos de memoria de JARVIS.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Optional


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


# ─────────────────────────────────────────────────────────────────────────────
# ENUMERACIONES
# ─────────────────────────────────────────────────────────────────────────────

class MemoryType(str, Enum):
    SEMANTIC    = "SEMANTIC"     # Hechos sobre el mundo / el usuario
    EPISODIC    = "EPISODIC"     # Eventos ocurridos
    PREFERENCE  = "PREFERENCE"   # Preferencias del usuario
    GOAL        = "GOAL"         # Objetivos
    PROCEDURAL  = "PROCEDURAL"   # Cómo hacer las cosas
    SYSTEM      = "SYSTEM"       # Estado interno de JARVIS


class MemorySource(str, Enum):
    USER_EXPLICIT = "USER_EXPLICIT"  # El usuario lo dijo directamente
    AUTO          = "AUTO"           # Extraído automáticamente
    SYSTEM        = "SYSTEM"         # Generado por el sistema
    TRAINING      = "TRAINING"       # Resultado de entrenamiento


class ActionStatus(str, Enum):
    SUCCESS = "success"
    FAILURE = "failure"


# ─────────────────────────────────────────────────────────────────────────────
# MODELOS DE MEMORIA
# ─────────────────────────────────────────────────────────────────────────────

@dataclass
class Memory:
    """Representa una memoria almacenada en JARVIS."""
    id: int
    type: MemoryType
    subject: str
    content: str
    normalized_key: str
    importance: float
    confidence: float
    source: str
    created_at: str
    updated_at: str
    last_accessed_at: str
    access_count: int
    valid_from: Optional[str]
    valid_until: Optional[str]
    metadata: dict = field(default_factory=dict)

    @property
    def is_valid(self) -> bool:
        """True si la memoria está vigente (no expirada)."""
        if self.valid_until is None:
            return True
        try:
            now = datetime.now(timezone.utc).isoformat()
            return self.valid_until > now
        except Exception:
            return True

    @property
    def score(self) -> float:
        """Score combinado para ranking en búsquedas."""
        return self.importance * self.confidence


@dataclass
class MemoryCandidate:
    """Candidato a memoria extraído de una conversación antes de ser guardado."""
    type: MemoryType
    subject: str
    content: str
    importance: float = 0.5
    confidence: float = 0.5
    source: str = MemorySource.AUTO
    metadata: dict = field(default_factory=dict)


@dataclass
class ActionRecord:
    """Registro de una acción ejecutada por JARVIS."""
    id: int
    timestamp: str
    action: str
    tool: str
    parameters: dict
    context: dict
    result: dict
    success: bool
    duration_ms: int
    error_type: str
    error_message: str
    os: str
    metadata: dict = field(default_factory=dict)


@dataclass
class Procedure:
    """Estrategia aprendida para una categoría de acciones."""
    id: int
    action_type: str
    context_signature: str
    strategy: dict
    success_count: int
    failure_count: int
    confidence: float
    last_success: Optional[str]
    last_failure: Optional[str]

    @property
    def total(self) -> int:
        return self.success_count + self.failure_count

    @property
    def success_rate(self) -> float:
        if self.total == 0:
            return 0.0
        return self.success_count / self.total


@dataclass
class WakeWordModel:
    """Modelo de wake word registrado."""
    id: int
    profile_id: str
    name: str
    version: int
    filepath: str
    format: str
    created_at: str
    threshold: float
    precision: float
    recall: float
    false_accept_rate: float
    false_reject_rate: float
    latency_ms: float
    enabled: bool
    sha256: str
    metadata: dict = field(default_factory=dict)


@dataclass
class AudioSample:
    """Muestra de audio del dataset de entrenamiento."""
    id: int
    session_id: Optional[int]
    profile_id: str
    filepath: str
    label: str
    category: str
    sample_rate: int
    duration_ms: int
    rms: float
    peak: float
    snr: float
    distance: str
    environment: str
    accepted: bool
    created_at: str
    sha256: str
    metadata: dict = field(default_factory=dict)


@dataclass
class CalibrationProfile:
    """Perfil de calibración de audio para un dispositivo."""
    id: int
    device_uid: str
    device_name: str
    platform: str
    noise_floor_db: float
    speech_floor_db: float
    speech_peak_db: float
    snr_db: float
    input_gain: float
    vad_threshold: float
    wake_threshold: float
    barge_in_threshold: float
    aec_enabled: bool
    aec_verified: bool
    ns_enabled: bool
    agc_enabled: bool
    audio_mode: str
    created_at: str
    updated_at: str


# ─────────────────────────────────────────────────────────────────────────────
# MODELOS LEGACY (compatibilidad con memoria.py original)
# ─────────────────────────────────────────────────────────────────────────────

@dataclass
class EntradaHistorial:
    """Interacción registrada en el historial (compatible con API original)."""
    id: int
    timestamp: str
    texto_usuario: str
    intencion: str
    resultado: str


@dataclass
class Proyecto:
    """Proyecto de desarrollo registrado (compatible con API original)."""
    nombre: str
    ruta: str
    ultima_vez: str
