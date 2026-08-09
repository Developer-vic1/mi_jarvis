"""
nucleo/audio/training/dataset.py — Gestión local de datasets de voz.

Bloque 4 no entrena modelos. Este módulo sólo organiza perfiles, muestras y
metadatos persistentes para que fases posteriores puedan entrenar/evaluar con
un dataset reproducible y portable.
"""

from __future__ import annotations

import json
import os
import platform
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Optional

from eventos.bus import bus
from nucleo.memoria.database import db as default_db
from nucleo.paths import JarvisPaths


VOICE_CATEGORIES = (
    "positive",
    "negative",
    "hard_negative",
    "environment",
    "system_voice",
    "validation",
)
PROFILE_SUBDIRS = VOICE_CATEGORIES + ("models",)


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


class SampleCategory(str, Enum):
    POSITIVE = "positive"
    NEGATIVE = "negative"
    HARD_NEGATIVE = "hard_negative"
    ENVIRONMENT = "environment"
    SYSTEM_VOICE = "system_voice"
    VALIDATION = "validation"


class ValidationStatus(str, Enum):
    ACCEPTED = "ACCEPTED"
    REJECTED = "REJECTED"
    WARNING = "WARNING"


@dataclass
class VoiceProfile:
    id: str = "owner"
    name: str = "owner"
    user_id: str = ""
    role: str = "owner"
    created_at: str = field(default_factory=utc_now)
    updated_at: str = field(default_factory=utc_now)
    metadata: dict = field(default_factory=dict)


@dataclass
class AudioSample:
    id: Optional[int] = None
    profile_id: str = "owner"
    training_session_id: Optional[int] = None
    filepath: str = ""
    category: str = SampleCategory.POSITIVE.value
    label: str = "jarvis"
    sample_rate: int = 16000
    channels: int = 1
    duration_ms: int = 0
    rms: float = 0.0
    peak: float = 0.0
    snr_db: float = 0.0
    noise_floor_db: Optional[float] = None
    microphone_uid: str = ""
    os: str = ""
    machine_id: str = ""
    timestamp: str = field(default_factory=utc_now)
    sha256: str = ""
    accepted: bool = True
    validation_status: str = ValidationStatus.ACCEPTED.value
    metadata: dict = field(default_factory=dict)


class DatasetManager:
    """Crea estructura local y registra muestras de voz en SQLite."""

    def __init__(self, paths: Optional[JarvisPaths] = None, database=default_db) -> None:
        self.paths = paths or JarvisPaths()
        self.db = database

    def profile_dir(self, profile_id: str = "owner") -> Path:
        return self.paths.voice_profile_dir(profile_id)

    def category_dir(self, profile_id: str = "owner", category: str = "positive") -> Path:
        self._validate_category(category)
        return self.paths.voice_samples_dir(profile_id, category)

    def create_profile(
        self,
        profile_id: str = "owner",
        name: Optional[str] = None,
        user_id: str = "",
        role: str = "owner",
        metadata: Optional[dict] = None,
    ) -> VoiceProfile:
        """Crea o actualiza un perfil de voz y asegura su estructura en disco."""
        profile_id = self._clean_profile_id(profile_id)
        now = utc_now()
        existing = self.get_profile(profile_id)
        created_at = existing.created_at if existing else now
        profile = VoiceProfile(
            id=profile_id,
            name=name or profile_id,
            user_id=user_id,
            role=role,
            created_at=created_at,
            updated_at=now,
            metadata=metadata or (existing.metadata if existing else {}),
        )
        self.ensure_profile_structure(profile_id)
        with self.db.connection() as conn:
            conn.execute(
                """
                INSERT INTO voice_profiles
                    (id, name, user_id, role, created_at, updated_at, metadata_json)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    name=excluded.name,
                    user_id=excluded.user_id,
                    role=excluded.role,
                    updated_at=excluded.updated_at,
                    metadata_json=excluded.metadata_json
                """,
                (
                    profile.id,
                    profile.name,
                    profile.user_id,
                    profile.role,
                    profile.created_at,
                    profile.updated_at,
                    json.dumps(profile.metadata, ensure_ascii=False),
                ),
            )
        return profile

    def get_profile(self, profile_id: str = "owner") -> Optional[VoiceProfile]:
        with self.db.connection() as conn:
            row = conn.execute(
                "SELECT * FROM voice_profiles WHERE id=?", (profile_id,)
            ).fetchone()
        return self._row_to_profile(row) if row else None

    def ensure_profile_structure(self, profile_id: str = "owner") -> Path:
        profile_id = self._clean_profile_id(profile_id)
        root = self.profile_dir(profile_id)
        for subdir in PROFILE_SUBDIRS:
            (root / subdir).mkdir(parents=True, exist_ok=True)
        return root

    def relative_to_data(self, path: str | Path) -> str:
        p = Path(path).expanduser().resolve()
        data_dir = self.paths.data_dir.resolve()
        try:
            return str(p.relative_to(data_dir))
        except ValueError:
            return str(p)

    def absolute_sample_path(self, filepath: str | Path) -> Path:
        p = Path(filepath)
        if p.is_absolute():
            return p
        return (self.paths.data_dir / p).resolve()

    def register_sample(self, sample: AudioSample) -> AudioSample:
        """Registra una muestra. No deduce datos desde el nombre de archivo."""
        self._validate_category(sample.category)
        if not sample.os:
            sample.os = platform.system()
        if not sample.machine_id:
            sample.machine_id = platform.node()
        if sample.filepath:
            sample.filepath = self.relative_to_data(sample.filepath)
        if not sample.timestamp:
            sample.timestamp = utc_now()
        if sample.validation_status == ValidationStatus.REJECTED.value:
            sample.accepted = False

        with self.db.connection() as conn:
            cursor = conn.execute(
                """
                INSERT INTO audio_samples
                    (session_id, training_session_id, profile_id, filepath, label, category,
                     sample_rate, channels, duration_ms, rms, peak, snr, snr_db,
                     noise_floor_db, microphone_uid, os, machine_id, accepted,
                     validation_status, created_at, timestamp, sha256, size_bytes,
                     metadata_json)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    sample.training_session_id,
                    sample.training_session_id,
                    sample.profile_id,
                    sample.filepath,
                    sample.label,
                    sample.category,
                    sample.sample_rate,
                    sample.channels,
                    sample.duration_ms,
                    sample.rms,
                    sample.peak,
                    sample.snr_db,
                    sample.snr_db,
                    sample.noise_floor_db,
                    sample.microphone_uid,
                    sample.os,
                    sample.machine_id,
                    1 if sample.accepted else 0,
                    sample.validation_status,
                    sample.timestamp,
                    sample.timestamp,
                    sample.sha256,
                    int(sample.metadata.get("size_bytes", 0) or 0),
                    json.dumps(sample.metadata, ensure_ascii=False),
                ),
            )
            sample.id = int(cursor.lastrowid)
            if sample.training_session_id is not None:
                accepted_delta = 1 if sample.accepted else 0
                rejected_delta = 0 if sample.accepted else 1
                conn.execute(
                    """
                    UPDATE training_sessions
                    SET sample_count=sample_count+1,
                        accepted_count=accepted_count+?,
                        rejected_count=rejected_count+?
                    WHERE id=?
                    """,
                    (accepted_delta, rejected_delta, sample.training_session_id),
                )
        payload = {
            "id": sample.id,
            "profile_id": sample.profile_id,
            "training_session_id": sample.training_session_id,
            "category": sample.category,
            "validation_status": sample.validation_status,
            "sha256": sample.sha256,
        }
        bus.emitir("training.validation.completed", payload)
        if sample.accepted:
            bus.emitir("training.sample.accepted", payload)
        else:
            bus.emitir("training.sample.rejected", payload)
        return sample

    def get_sample(self, sample_id: int) -> Optional[AudioSample]:
        with self.db.connection() as conn:
            row = conn.execute("SELECT * FROM audio_samples WHERE id=?", (sample_id,)).fetchone()
        return self._row_to_sample(row) if row else None

    def list_samples(
        self,
        profile_id: Optional[str] = None,
        category: Optional[str] = None,
        training_session_id: Optional[int] = None,
        accepted: Optional[bool] = None,
        validation_status: Optional[str | tuple[str, ...] | list[str]] = None,
        session_status: Optional[str | tuple[str, ...] | list[str]] = None,
    ) -> list[AudioSample]:
        clauses: list[str] = []
        args: list[object] = []
        join_sessions = session_status is not None
        prefix = "s." if join_sessions else ""
        if profile_id is not None:
            clauses.append(f"{prefix}profile_id=?")
            args.append(profile_id)
        if category is not None:
            self._validate_category(category)
            clauses.append(f"{prefix}category=?")
            args.append(category)
        if training_session_id is not None:
            clauses.append(f"{prefix}training_session_id=?")
            args.append(training_session_id)
        if accepted is not None:
            clauses.append(f"{prefix}accepted=?")
            args.append(1 if accepted else 0)
        if validation_status is not None:
            statuses = self._normalize_filter_values(validation_status)
            clauses.append(f"{prefix}validation_status IN ({','.join('?' for _ in statuses)})")
            args.extend(statuses)
        if session_status is not None:
            statuses = self._normalize_filter_values(session_status)
            clauses.append(f"ts.status IN ({','.join('?' for _ in statuses)})")
            args.extend(statuses)

        sql = "SELECT s.* FROM audio_samples s" if join_sessions else "SELECT * FROM audio_samples"
        if join_sessions:
            sql += " LEFT JOIN training_sessions ts ON ts.id=s.training_session_id"
        if clauses:
            sql += " WHERE " + " AND ".join(clauses)
        sql += " ORDER BY s.id" if join_sessions else " ORDER BY id"
        with self.db.connection() as conn:
            rows = conn.execute(sql, args).fetchall()
        return [self._row_to_sample(row) for row in rows]

    def update_sample_metadata(self, sample_id: int | None, metadata_patch: dict) -> Optional[AudioSample]:
        if sample_id is None:
            return None
        sample = self.get_sample(sample_id)
        if sample is None:
            return None
        metadata = dict(sample.metadata)
        metadata.update(metadata_patch)
        with self.db.connection() as conn:
            conn.execute(
                "UPDATE audio_samples SET metadata_json=? WHERE id=?",
                (json.dumps(metadata, ensure_ascii=False), sample_id),
            )
        return self.get_sample(sample_id)

    def find_duplicate(self, sha256: str, profile_id: Optional[str] = None) -> Optional[AudioSample]:
        if not sha256:
            return None
        sql = "SELECT * FROM audio_samples WHERE sha256=?"
        args: list[object] = [sha256]
        if profile_id is not None:
            sql += " AND profile_id=?"
            args.append(profile_id)
        sql += " ORDER BY id LIMIT 1"
        with self.db.connection() as conn:
            row = conn.execute(sql, args).fetchone()
        return self._row_to_sample(row) if row else None

    def stats(
        self,
        profile_id: str = "owner",
        category: Optional[str] = None,
        validation_status: Optional[str | tuple[str, ...] | list[str]] = None,
        session_status: Optional[str | tuple[str, ...] | list[str]] = None,
    ) -> dict:
        return self._stats(
            profile_id=profile_id,
            category=category,
            validation_status=validation_status,
            session_status=session_status,
            scope="profile",
        )

    def stats_for_session(
        self,
        training_session_id: int,
        category: Optional[str] = None,
        validation_status: Optional[str | tuple[str, ...] | list[str]] = None,
        accepted: Optional[bool] = None,
    ) -> dict:
        return self._stats(
            training_session_id=training_session_id,
            category=category,
            validation_status=validation_status,
            accepted=accepted,
            scope="session",
        )

    def list_session_summaries(
        self,
        profile_id: str = "owner",
        session: Optional[int | str] = None,
        category: Optional[str] = None,
    ) -> list[dict]:
        if category is not None:
            self._validate_category(category)
        clauses = ["ts.profile_id=?"]
        where_args: list[object] = [profile_id]
        join_args: list[object] = []
        resolved = self.resolve_training_session(session) if session is not None else None
        if resolved is not None:
            clauses.append("ts.id=?")
            where_args.append(resolved["id"])
        sample_category_clause = ""
        if category is not None:
            sample_category_clause = " AND s.category=?"
            join_args.append(category)
        sql = f"""
            SELECT ts.*,
                   COUNT(s.id) AS total_samples,
                   SUM(CASE WHEN s.accepted=1 THEN 1 ELSE 0 END) AS accepted_samples,
                   SUM(CASE WHEN s.accepted=0 THEN 1 ELSE 0 END) AS rejected_samples,
                   GROUP_CONCAT(DISTINCT s.category) AS categories,
                   GROUP_CONCAT(s.filepath, '\n') AS paths
            FROM training_sessions ts
            LEFT JOIN audio_samples s
              ON s.training_session_id=ts.id{sample_category_clause}
            WHERE {' AND '.join(clauses)}
            GROUP BY ts.id
            ORDER BY ts.id DESC
        """
        with self.db.connection() as conn:
            rows = conn.execute(sql, join_args + where_args).fetchall()
        summaries: list[dict] = []
        for row in rows:
            paths = [p for p in (row["paths"] or "").split("\n") if p]
            summaries.append({
                "id": row["id"],
                "session_uuid": row["session_id"],
                "timestamp": row["started_at"],
                "finished_at": row["finished_at"],
                "status": row["status"],
                "profile_id": row["profile_id"],
                "microphone_uid": row["microphone_uid"],
                "accepted": row["accepted_samples"] or 0,
                "rejected": row["rejected_samples"] or 0,
                "total_samples": row["total_samples"] or 0,
                "categories": sorted(c for c in (row["categories"] or "").split(",") if c),
                "paths": paths,
                "noise_floor_db": row["noise_floor_db"],
                "metadata": json.loads(row["metadata_json"] or "{}"),
            })
        return summaries

    def resolve_training_session(self, identifier: int | str | None) -> Optional[dict]:
        if identifier is None:
            return None
        with self.db.connection() as conn:
            if isinstance(identifier, int) or str(identifier).isdigit():
                row = conn.execute("SELECT * FROM training_sessions WHERE id=?", (int(identifier),)).fetchone()
            else:
                row = conn.execute("SELECT * FROM training_sessions WHERE session_id=?", (str(identifier),)).fetchone()
        if row is None:
            return None
        return {key: row[key] for key in row.keys()}

    def latest_ready_session(self, profile_id: str = "owner") -> Optional[dict]:
        with self.db.connection() as conn:
            row = conn.execute(
                """
                SELECT * FROM training_sessions
                WHERE profile_id=? AND status='READY'
                ORDER BY id DESC
                LIMIT 1
                """,
                (profile_id,),
            ).fetchone()
        if row is None:
            return None
        return {key: row[key] for key in row.keys()}

    def _stats(
        self,
        profile_id: Optional[str] = None,
        training_session_id: Optional[int] = None,
        category: Optional[str] = None,
        validation_status: Optional[str | tuple[str, ...] | list[str]] = None,
        accepted: Optional[bool] = None,
        session_status: Optional[str | tuple[str, ...] | list[str]] = None,
        scope: str = "custom",
    ) -> dict:
        clauses: list[str] = []
        args: list[object] = []
        join_sessions = session_status is not None
        prefix = "s." if join_sessions else ""
        if profile_id is not None:
            clauses.append(f"{prefix}profile_id=?")
            args.append(profile_id)
        if training_session_id is not None:
            clauses.append(f"{prefix}training_session_id=?")
            args.append(training_session_id)
        if category is not None:
            self._validate_category(category)
            clauses.append(f"{prefix}category=?")
            args.append(category)
        if validation_status is not None:
            statuses = self._normalize_filter_values(validation_status)
            clauses.append(f"{prefix}validation_status IN ({','.join('?' for _ in statuses)})")
            args.extend(statuses)
        if accepted is not None:
            clauses.append(f"{prefix}accepted=?")
            args.append(1 if accepted else 0)
        if session_status is not None:
            statuses = self._normalize_filter_values(session_status)
            clauses.append(f"ts.status IN ({','.join('?' for _ in statuses)})")
            args.extend(statuses)
        sql = """
            SELECT {cat} AS category,
                   COUNT(*) AS total,
                   SUM(CASE WHEN {acc}=1 THEN 1 ELSE 0 END) AS accepted,
                   SUM(CASE WHEN {acc}=0 THEN 1 ELSE 0 END) AS rejected
            FROM audio_samples {alias}
        """.format(cat=f"{prefix}category", acc=f"{prefix}accepted", alias="s" if join_sessions else "")
        if join_sessions:
            sql += " LEFT JOIN training_sessions ts ON ts.id=s.training_session_id"
        if clauses:
            sql += " WHERE " + " AND ".join(clauses)
        sql += f" GROUP BY {prefix}category"
        with self.db.connection() as conn:
            rows = conn.execute(sql, args).fetchall()
        by_category = {
            row["category"]: {
                "total": row["total"],
                "accepted": row["accepted"] or 0,
                "rejected": row["rejected"] or 0,
            }
            for row in rows
        }
        return {
            "scope": scope,
            "profile_id": profile_id,
            "training_session_id": training_session_id,
            "category": category,
            "validation_status": validation_status,
            "session_status": session_status,
            "total": sum(v["total"] for v in by_category.values()),
            "accepted": sum(v["accepted"] for v in by_category.values()),
            "rejected": sum(v["rejected"] for v in by_category.values()),
            "by_category": by_category,
        }

    def delete_sample(self, sample_id: int, remove_file: bool = True) -> bool:
        sample = self.get_sample(sample_id)
        if sample is None:
            return False
        path = self.absolute_sample_path(sample.filepath)
        data_dir = self.paths.data_dir.resolve()
        with self.db.connection() as conn:
            conn.execute("DELETE FROM audio_samples WHERE id=?", (sample_id,))
        if remove_file and path.exists():
            try:
                path.relative_to(data_dir)
                path.unlink()
            except (ValueError, OSError):
                return False
        return True

    def build_partition_manifest(
        self,
        profile_id: str = "owner",
        validation_ratio: float = 0.2,
    ) -> dict:
        """Construye particiones determinísticas futuras; no entrena nada."""
        samples = self.list_samples(profile_id=profile_id, accepted=True)
        samples.sort(key=lambda s: (s.sha256, s.id or 0))
        validation_size = int(round(len(samples) * validation_ratio))
        validation = samples[:validation_size]
        train = samples[validation_size:]
        return {
            "profile_id": profile_id,
            "train": [s.filepath for s in train],
            "validation": [s.filepath for s in validation],
        }


    @staticmethod
    def _normalize_filter_values(value: str | tuple[str, ...] | list[str]) -> list[str]:
        if isinstance(value, str):
            return [value]
        values = [str(item) for item in value]
        if not values:
            raise ValueError("Filtro vacío no válido")
        return values

    def _row_to_profile(self, row) -> VoiceProfile:
        return VoiceProfile(
            id=row["id"],
            name=row["name"],
            user_id=row["user_id"],
            role=row["role"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
            metadata=json.loads(row["metadata_json"] or "{}"),
        )

    def _row_to_sample(self, row) -> AudioSample:
        metadata = json.loads(row["metadata_json"] or "{}")
        return AudioSample(
            id=row["id"],
            profile_id=row["profile_id"],
            training_session_id=row["training_session_id"] if "training_session_id" in row.keys() else row["session_id"],
            filepath=row["filepath"],
            category=row["category"],
            label=row["label"],
            sample_rate=row["sample_rate"],
            channels=row["channels"] if "channels" in row.keys() else 1,
            duration_ms=row["duration_ms"],
            rms=row["rms"],
            peak=row["peak"],
            snr_db=row["snr_db"] if "snr_db" in row.keys() else row["snr"],
            noise_floor_db=row["noise_floor_db"] if "noise_floor_db" in row.keys() else None,
            microphone_uid=row["microphone_uid"] if "microphone_uid" in row.keys() else "",
            os=row["os"] if "os" in row.keys() else "",
            machine_id=row["machine_id"] if "machine_id" in row.keys() else "",
            timestamp=row["timestamp"] if "timestamp" in row.keys() else row["created_at"],
            sha256=row["sha256"],
            accepted=bool(row["accepted"]),
            validation_status=row["validation_status"] if "validation_status" in row.keys() else ValidationStatus.ACCEPTED.value,
            metadata=metadata,
        )

    def _validate_category(self, category: str) -> None:
        if category not in VOICE_CATEGORIES:
            raise ValueError(f"Categoría de muestra no soportada: {category}")

    def _clean_profile_id(self, profile_id: str) -> str:
        cleaned = profile_id.strip().replace(os.sep, "_")
        if os.altsep:
            cleaned = cleaned.replace(os.altsep, "_")
        if not cleaned or cleaned in {".", ".."}:
            raise ValueError("profile_id inválido")
        return cleaned
