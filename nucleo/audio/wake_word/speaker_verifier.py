"""
nucleo/audio/wake_word/speaker_verifier.py — interfaz de verificación de hablante.

No es autenticación biométrica segura. Sólo provee un punto de extensión para
scoring adicional del perfil de voz en fases futuras.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol


@dataclass
class SpeakerVerificationResult:
    score: float
    accepted: bool
    threshold: float
    backend: str = "none"
    metadata: dict | None = None


class SpeakerVerifier(Protocol):
    threshold: float

    def verify(self, pcm: bytes, sample_rate: int = 16000, profile_id: str = "owner") -> SpeakerVerificationResult:
        ...


class NoOpSpeakerVerifier:
    """Verifier permisivo para mantener el pipeline desacoplado."""

    def __init__(self, threshold: float = 0.0) -> None:
        self.threshold = threshold

    def verify(self, pcm: bytes, sample_rate: int = 16000, profile_id: str = "owner") -> SpeakerVerificationResult:
        return SpeakerVerificationResult(
            score=1.0,
            accepted=True,
            threshold=self.threshold,
            backend="noop",
            metadata={"profile_id": profile_id, "secure_authentication": False},
        )
