"""
nucleo/audio/training/session.py — Sesiones persistentes de captura de voz.
"""

from __future__ import annotations

import json
import platform
import uuid
from dataclasses import dataclass, field
from enum import Enum
from typing import Optional

from eventos.bus import bus
from nucleo.audio.training.dataset import DatasetManager, utc_now
from nucleo.memoria.database import db as default_db
from nucleo.memoria.memory_engine import MemoryEngine
from nucleo.memoria.models import MemorySource, MemoryType


class TrainingSessionStatus(str, Enum):
    CREATED = "CREATED"
    CALIBRATING = "CALIBRATING"
    RECORDING = "RECORDING"
    VALIDATING = "VALIDATING"
    READY = "READY"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"


VALID_TRANSITIONS: dict[str, set[str]] = {
    TrainingSessionStatus.CREATED.value: {
        TrainingSessionStatus.CALIBRATING.value,
        TrainingSessionStatus.RECORDING.value,
        TrainingSessionStatus.FAILED.value,
        TrainingSessionStatus.CANCELLED.value,
    },
    TrainingSessionStatus.CALIBRATING.value: {
        TrainingSessionStatus.RECORDING.value,
        TrainingSessionStatus.FAILED.value,
        TrainingSessionStatus.CANCELLED.value,
    },
    TrainingSessionStatus.RECORDING.value: {
        TrainingSessionStatus.VALIDATING.value,
        TrainingSessionStatus.FAILED.value,
        TrainingSessionStatus.CANCELLED.value,
    },
    TrainingSessionStatus.VALIDATING.value: {
        TrainingSessionStatus.READY.value,
        TrainingSessionStatus.FAILED.value,
        TrainingSessionStatus.CANCELLED.value,
    },
    TrainingSessionStatus.READY.value: set(),
    TrainingSessionStatus.FAILED.value: set(),
    TrainingSessionStatus.CANCELLED.value: set(),
}


class TrainingSessionStateError(RuntimeError):
    pass


@dataclass
class TrainingSession:
    id: Optional[int] = None
    session_id: str = field(default_factory=lambda: uuid.uuid4().hex)
    profile_id: str = "owner"
    started_at: str = field(default_factory=utc_now)
    finished_at: Optional[str] = None
    status: str = TrainingSessionStatus.CREATED.value
    microphone_uid: str = ""
    os: str = field(default_factory=platform.system)
    machine: str = field(default_factory=platform.node)
    sample_count: int = 0
    accepted_count: int = 0
    rejected_count: int = 0
    noise_floor_db: Optional[float] = None
    metadata: dict = field(default_factory=dict)


class TrainingSessionManager:
    """Persistencia y máquina de estados para sesiones de entrenamiento."""

    def __init__(
        self,
        dataset_manager: Optional[DatasetManager] = None,
        database=default_db,
        memory_engine: Optional[MemoryEngine] = None,
        record_memory: bool = True,
    ) -> None:
        self.dataset = dataset_manager or DatasetManager(database=database)
        self.db = database
        self.memory_engine = memory_engine or MemoryEngine()
        self.record_memory = record_memory

    def create_session(
        self,
        profile_id: str = "owner",
        microphone_uid: str = "",
        noise_floor_db: Optional[float] = None,
        metadata: Optional[dict] = None,
    ) -> TrainingSession:
        self.dataset.create_profile(profile_id=profile_id)
        session = TrainingSession(
            profile_id=profile_id,
            microphone_uid=microphone_uid,
            noise_floor_db=noise_floor_db,
            metadata=metadata or {},
        )
        with self.db.connection() as conn:
            cursor = conn.execute(
                """
                INSERT INTO training_sessions
                    (session_id, profile_id, started_at, finished_at, status,
                     microphone, microphone_uid, os, machine, noise_floor_db,
                     sample_count, accepted_count, rejected_count, metadata_json)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    session.session_id,
                    session.profile_id,
                    session.started_at,
                    session.finished_at,
                    session.status,
                    session.microphone_uid,
                    session.microphone_uid,
                    session.os,
                    session.machine,
                    session.noise_floor_db if session.noise_floor_db is not None else -60.0,
                    session.sample_count,
                    session.accepted_count,
                    session.rejected_count,
                    json.dumps(session.metadata, ensure_ascii=False),
                ),
            )
            session.id = int(cursor.lastrowid)
        bus.emitir("training.session.created", {"id": session.id, "session_id": session.session_id, "profile_id": profile_id})
        self._record_trace(session, "created")
        return session

    def get_session(self, session_id: int) -> Optional[TrainingSession]:
        with self.db.connection() as conn:
            row = conn.execute("SELECT * FROM training_sessions WHERE id=?", (session_id,)).fetchone()
        return self._row_to_session(row) if row else None

    def transition(self, session_id: int, new_status: str, metadata: Optional[dict] = None) -> TrainingSession:
        session = self.get_session(session_id)
        if session is None:
            raise TrainingSessionStateError(f"Sesión no encontrada: {session_id}")
        new_status = TrainingSessionStatus(new_status).value
        allowed = VALID_TRANSITIONS.get(session.status, set())
        if new_status not in allowed:
            raise TrainingSessionStateError(f"Transición inválida: {session.status} -> {new_status}")

        merged_metadata = dict(session.metadata)
        if metadata:
            merged_metadata.update(metadata)
        finished_at = utc_now() if new_status in {TrainingSessionStatus.READY.value, TrainingSessionStatus.FAILED.value, TrainingSessionStatus.CANCELLED.value} else session.finished_at
        with self.db.connection() as conn:
            conn.execute(
                """
                UPDATE training_sessions
                SET status=?, finished_at=?, metadata_json=?
                WHERE id=?
                """,
                (new_status, finished_at, json.dumps(merged_metadata, ensure_ascii=False), session_id),
            )
        updated = self.get_session(session_id)
        if updated is None:
            raise TrainingSessionStateError(f"Sesión no encontrada tras transición: {session_id}")
        self._emit_transition_event(updated, new_status)
        if new_status in {
            TrainingSessionStatus.READY.value,
            TrainingSessionStatus.FAILED.value,
            TrainingSessionStatus.CANCELLED.value,
        }:
            self._record_trace(updated, new_status.lower())
        return updated

    def start_calibration(self, session_id: int) -> TrainingSession:
        return self.transition(session_id, TrainingSessionStatus.CALIBRATING.value)

    def start_recording(self, session_id: int) -> TrainingSession:
        session = self.transition(session_id, TrainingSessionStatus.RECORDING.value)
        bus.emitir("training.started", {"id": session.id, "profile_id": session.profile_id})
        return session

    def start_validation(self, session_id: int) -> TrainingSession:
        return self.transition(session_id, TrainingSessionStatus.VALIDATING.value)

    def mark_ready(self, session_id: int, metadata: Optional[dict] = None) -> TrainingSession:
        return self.transition(session_id, TrainingSessionStatus.READY.value, metadata=metadata)

    def fail(self, session_id: int, reason: str = "", metadata: Optional[dict] = None) -> TrainingSession:
        merged = dict(metadata or {})
        if reason:
            merged["reason"] = reason
        return self.transition(session_id, TrainingSessionStatus.FAILED.value, metadata=merged)

    def cancel(self, session_id: int, reason: str = "") -> TrainingSession:
        metadata = {"reason": reason} if reason else None
        return self.transition(session_id, TrainingSessionStatus.CANCELLED.value, metadata=metadata)

    def recover_failed_session(self, session_id: int) -> TrainingSession:
        session = self.get_session(session_id)
        if session is None:
            raise TrainingSessionStateError(f"Sesión no encontrada: {session_id}")
        if session.status != TrainingSessionStatus.FAILED.value:
            raise TrainingSessionStateError("Sólo se recuperan sesiones FAILED")
        metadata = dict(session.metadata)
        metadata["recovered_from_failed_at"] = session.finished_at
        with self.db.connection() as conn:
            conn.execute(
                "UPDATE training_sessions SET status=?, finished_at=NULL, metadata_json=? WHERE id=?",
                (TrainingSessionStatus.CREATED.value, json.dumps(metadata, ensure_ascii=False), session_id),
            )
        recovered = self.get_session(session_id)
        bus.emitir("training.session.created", {"id": session_id, "recovered": True})
        return recovered

    def update_noise_floor(self, session_id: int, noise_floor_db: float) -> TrainingSession:
        session = self.get_session(session_id)
        if session is None:
            raise TrainingSessionStateError(f"Sesión no encontrada: {session_id}")
        metadata = dict(session.metadata)
        metadata["noise_floor_dbfs"] = noise_floor_db
        with self.db.connection() as conn:
            conn.execute(
                "UPDATE training_sessions SET noise_floor_db=?, metadata_json=? WHERE id=?",
                (noise_floor_db, json.dumps(metadata, ensure_ascii=False), session_id),
            )
        updated = self.get_session(session_id)
        if updated is None:
            raise TrainingSessionStateError(f"Sesión no encontrada tras actualizar noise floor: {session_id}")
        return updated

    def refresh_counts(self, session_id: int) -> TrainingSession:
        with self.db.connection() as conn:
            counts = conn.execute(
                """
                SELECT COUNT(*) AS total,
                       SUM(CASE WHEN accepted=1 THEN 1 ELSE 0 END) AS accepted,
                       SUM(CASE WHEN accepted=0 THEN 1 ELSE 0 END) AS rejected
                FROM audio_samples
                WHERE training_session_id=?
                """,
                (session_id,),
            ).fetchone()
            conn.execute(
                """
                UPDATE training_sessions
                SET sample_count=?, accepted_count=?, rejected_count=?
                WHERE id=?
                """,
                (counts["total"] or 0, counts["accepted"] or 0, counts["rejected"] or 0, session_id),
            )
        updated = self.get_session(session_id)
        if updated is None:
            raise TrainingSessionStateError(f"Sesión no encontrada: {session_id}")
        return updated

    def _row_to_session(self, row) -> TrainingSession:
        return TrainingSession(
            id=row["id"],
            session_id=row["session_id"],
            profile_id=row["profile_id"],
            started_at=row["started_at"],
            finished_at=row["finished_at"],
            status=row["status"],
            microphone_uid=row["microphone_uid"],
            os=row["os"],
            machine=row["machine"],
            sample_count=row["sample_count"],
            accepted_count=row["accepted_count"],
            rejected_count=row["rejected_count"],
            noise_floor_db=row["noise_floor_db"],
            metadata=json.loads(row["metadata_json"] or "{}"),
        )

    def _emit_transition_event(self, session: TrainingSession, status: str) -> None:
        payload = {"id": session.id, "session_id": session.session_id, "profile_id": session.profile_id, "status": status}
        if status == TrainingSessionStatus.READY.value:
            bus.emitir("training.validation.completed", payload)
            bus.emitir("training.ready", payload)
        elif status == TrainingSessionStatus.FAILED.value:
            bus.emitir("training.failed", payload)
        elif status == TrainingSessionStatus.CANCELLED.value:
            bus.emitir("training.cancelled", payload)

    def _record_trace(self, session: TrainingSession, event: str) -> None:
        if not self.record_memory:
            return
        content = (
            f"Training session {session.session_id} for profile {session.profile_id} {event}. "
            f"Microphone={session.microphone_uid or 'unknown'}, noise_floor_db={session.noise_floor_db}, "
            f"samples={session.sample_count}, accepted={session.accepted_count}, rejected={session.rejected_count}."
        )
        self.memory_engine.recordar(
            content=content,
            type=MemoryType.SYSTEM,
            subject=f"training_session:{session.session_id}",
            importance=0.4,
            confidence=1.0,
            source=MemorySource.TRAINING,
            metadata={
                "session_id": session.session_id,
                "profile_id": session.profile_id,
                "event": event,
                "microphone_uid": session.microphone_uid,
                "noise_floor_db": session.noise_floor_db,
                "sample_count": session.sample_count,
                "accepted_count": session.accepted_count,
                "rejected_count": session.rejected_count,
            },
        )
