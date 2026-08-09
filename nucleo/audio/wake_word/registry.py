"""
nucleo/audio/wake_word/registry.py — registro persistente de modelos wake word.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from eventos.bus import bus
from nucleo.memoria.database import db as default_db
from nucleo.paths import JarvisPaths

BASE_OPENWAKEWORD_MODEL_NAME = "hey jarvis"
BASE_OPENWAKEWORD_MODEL_ID = "openwakeword:hey_jarvis:base"
DEFAULT_WAKE_THRESHOLD = 0.70


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def discover_openwakeword_base_model() -> tuple[str, str]:
    """Devuelve (filepath, model_name) para hey jarvis desde la instalación real."""
    try:
        import openwakeword
        paths = []
        getter = getattr(openwakeword, "get_pretrained_model_paths", None)
        if callable(getter):
            paths.extend(str(p) for p in getter())
        root = Path(openwakeword.__file__).resolve().parent
        paths.extend(str(p) for p in root.rglob("*.onnx"))
        candidates = sorted({Path(p).resolve() for p in paths if "jarvis" in Path(p).name.lower()})
        if candidates:
            path = candidates[0]
            return str(path), path.stem
    except Exception:
        pass
    return "", BASE_OPENWAKEWORD_MODEL_NAME


@dataclass
class WakeWordModelRecord:
    id: Optional[int] = None
    profile_id: str = "owner"
    name: str = BASE_OPENWAKEWORD_MODEL_NAME
    version: int = 1
    backend: str = "openwakeword"
    format: str = "builtin"
    filepath: str = ""
    phrase: str = BASE_OPENWAKEWORD_MODEL_NAME
    threshold: float = DEFAULT_WAKE_THRESHOLD
    source_session_id: Optional[int] = None
    precision: float = 0.0
    recall: float = 0.0
    false_accept_rate: float = 1.0
    false_accepts_per_hour: float = 0.0
    false_reject_rate: float = 1.0
    latency_ms: float = 0.0
    enabled: bool = False
    sha256: str = ""
    created_at: str = field(default_factory=utc_now)
    last_evaluated_at: Optional[str] = None
    metadata: dict = field(default_factory=dict)

    @property
    def model_id(self) -> str:
        if self.id is not None:
            return str(self.id)
        return self.metadata.get("model_id", BASE_OPENWAKEWORD_MODEL_ID)


class ModelRegistry:
    """Persistencia de modelos wake word sin acoplar a un proveedor concreto."""

    def __init__(self, paths: Optional[JarvisPaths] = None, database=default_db) -> None:
        self.paths = paths or JarvisPaths()
        self.db = database

    def models_dir(self, profile_id: str = "owner") -> Path:
        path = self.paths.voice_profile_dir(profile_id) / "models"
        path.mkdir(parents=True, exist_ok=True)
        return path

    def register_model(self, record: WakeWordModelRecord, activate: bool = False) -> WakeWordModelRecord:
        """Registra un modelo. No reemplaza activo salvo activate=True explícito."""
        record.filepath = self._normalize_filepath(record.filepath)
        if record.filepath and not record.sha256:
            path = self.absolute_model_path(record.filepath)
            if path.exists():
                record.sha256 = self.sha256(path)
        metadata = dict(record.metadata)
        metadata.setdefault("model_id", record.metadata.get("model_id", ""))
        with self.db.connection() as conn:
            cursor = conn.execute(
                """
                INSERT INTO wakeword_models
                    (profile_id, name, version, backend, format, filepath, phrase,
                     created_at, dataset_version, threshold, precision, recall,
                     false_accept_rate, false_accepts_per_hour, false_reject_rate,
                     latency_ms, enabled, sha256, source_session_id,
                     last_evaluated_at, metadata_json)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    record.profile_id,
                    record.name,
                    record.version,
                    record.backend,
                    record.format,
                    record.filepath,
                    record.phrase,
                    record.created_at,
                    int(record.metadata.get("dataset_version", 1)),
                    record.threshold,
                    record.precision,
                    record.recall,
                    record.false_accept_rate,
                    record.false_accepts_per_hour,
                    record.false_reject_rate,
                    record.latency_ms,
                    1 if record.enabled else 0,
                    record.sha256,
                    record.source_session_id,
                    record.last_evaluated_at,
                    json.dumps(metadata, ensure_ascii=False),
                ),
            )
            record.id = int(cursor.lastrowid)
            if activate:
                self._set_active_in_conn(conn, record.id, record.profile_id)
                record.enabled = True
        bus.emitir("wake.model.loaded", {"model_id": record.id, "name": record.name, "backend": record.backend})
        if activate:
            bus.emitir("wake.model.changed", {"model_id": record.id, "profile_id": record.profile_id})
        return record

    def ensure_base_model(self, profile_id: str = "owner") -> WakeWordModelRecord:
        existing = self.find_by_metadata_model_id(BASE_OPENWAKEWORD_MODEL_ID, profile_id=profile_id)
        if existing is not None:
            return existing
        model_path, model_name = discover_openwakeword_base_model()
        return self.register_model(
            WakeWordModelRecord(
                profile_id=profile_id,
                name=model_name or BASE_OPENWAKEWORD_MODEL_NAME,
                version=1,
                backend="openwakeword",
                format="onnx" if model_path else "builtin",
                filepath=model_path,
                phrase=BASE_OPENWAKEWORD_MODEL_NAME,
                threshold=DEFAULT_WAKE_THRESHOLD,
                enabled=False,
                metadata={
                    "model_id": BASE_OPENWAKEWORD_MODEL_ID,
                    "base_model": True,
                    "provider": "openWakeWord",
                    "discovered_model_path": model_path,
                    "note": "Modelo base descubierto desde la instalación local de openwakeword.",
                },
            ),
            activate=False,
        )

    def get_active_model(self, profile_id: str = "owner") -> Optional[WakeWordModelRecord]:
        with self.db.connection() as conn:
            row = conn.execute(
                "SELECT * FROM wakeword_models WHERE profile_id=? AND enabled=1 ORDER BY version DESC, id DESC LIMIT 1",
                (profile_id,),
            ).fetchone()
        return self._row_to_record(row) if row else None

    def get_model(self, model_id: int) -> Optional[WakeWordModelRecord]:
        with self.db.connection() as conn:
            row = conn.execute("SELECT * FROM wakeword_models WHERE id=?", (model_id,)).fetchone()
        return self._row_to_record(row) if row else None

    def list_models(self, profile_id: Optional[str] = None) -> list[WakeWordModelRecord]:
        sql = "SELECT * FROM wakeword_models"
        args: list[object] = []
        if profile_id is not None:
            sql += " WHERE profile_id=?"
            args.append(profile_id)
        sql += " ORDER BY profile_id, enabled DESC, version DESC, id DESC"
        with self.db.connection() as conn:
            rows = conn.execute(sql, args).fetchall()
        return [self._row_to_record(row) for row in rows]

    def set_active_model(self, model_id: int, profile_id: str = "owner") -> WakeWordModelRecord:
        with self.db.connection() as conn:
            self._set_active_in_conn(conn, model_id, profile_id)
        record = self.get_model(model_id)
        if record is None:
            raise ValueError(f"Modelo wake word no encontrado: {model_id}")
        bus.emitir("wake.model.changed", {"model_id": model_id, "profile_id": profile_id})
        return record


    def update_threshold(self, model_id: int, threshold: float, metadata: Optional[dict] = None) -> WakeWordModelRecord:
        """Actualiza el threshold de un modelo sólo por confirmación explícita."""
        record = self.get_model(model_id)
        if record is None:
            raise ValueError(f"Modelo wake word no encontrado: {model_id}")
        merged_metadata = dict(record.metadata)
        if metadata:
            merged_metadata.update(metadata)
        merged_metadata["threshold_updated_at"] = utc_now()
        with self.db.connection() as conn:
            conn.execute(
                "UPDATE wakeword_models SET threshold=?, metadata_json=? WHERE id=?",
                (float(threshold), json.dumps(merged_metadata, ensure_ascii=False), model_id),
            )
        updated = self.get_model(model_id)
        if updated is None:
            raise ValueError(f"Modelo wake word no encontrado tras actualizar threshold: {model_id}")
        bus.emitir("wake.model.changed", {"model_id": model_id, "profile_id": updated.profile_id, "threshold": threshold})
        return updated

    def update_metrics(self, model_id: int, metrics: dict) -> None:
        now = utc_now()
        with self.db.connection() as conn:
            conn.execute(
                """
                UPDATE wakeword_models
                SET precision=?, recall=?, false_accept_rate=?, false_accepts_per_hour=?,
                    false_reject_rate=?, latency_ms=?, last_evaluated_at=?
                WHERE id=?
                """,
                (
                    float(metrics.get("precision", 0.0)),
                    float(metrics.get("recall", 0.0)),
                    float(metrics.get("false_accept_rate", metrics.get("false_positive_rate", 0.0))),
                    float(metrics.get("false_accepts_per_hour", 0.0)),
                    float(metrics.get("false_reject_rate", 0.0)),
                    float(metrics.get("latency_mean_ms", metrics.get("latency_ms", 0.0))),
                    now,
                    model_id,
                ),
            )

    def find_by_metadata_model_id(self, metadata_model_id: str, profile_id: str = "owner") -> Optional[WakeWordModelRecord]:
        for record in self.list_models(profile_id=profile_id):
            if record.metadata.get("model_id") == metadata_model_id:
                return record
        return None

    def absolute_model_path(self, filepath: str | Path) -> Path:
        path = Path(filepath)
        if path.is_absolute():
            return path
        return (self.paths.data_dir / path).resolve()

    def _normalize_filepath(self, filepath: str | Path) -> str:
        if not filepath:
            return ""
        path = Path(filepath).expanduser().resolve()
        try:
            return str(path.relative_to(self.paths.data_dir.resolve()))
        except ValueError:
            return str(path)

    def _set_active_in_conn(self, conn, model_id: int, profile_id: str) -> None:
        row = conn.execute("SELECT id FROM wakeword_models WHERE id=? AND profile_id=?", (model_id, profile_id)).fetchone()
        if row is None:
            raise ValueError(f"Modelo wake word no encontrado: {model_id}")
        conn.execute("UPDATE wakeword_models SET enabled=0 WHERE profile_id=?", (profile_id,))
        conn.execute("UPDATE wakeword_models SET enabled=1 WHERE id=?", (model_id,))

    def _row_to_record(self, row) -> WakeWordModelRecord:
        metadata = json.loads(row["metadata_json"] or "{}")
        keys = set(row.keys())
        return WakeWordModelRecord(
            id=row["id"],
            profile_id=row["profile_id"],
            name=row["name"],
            version=row["version"],
            backend=row["backend"] if "backend" in keys else metadata.get("backend", "openwakeword"),
            format=row["format"],
            filepath=row["filepath"],
            phrase=row["phrase"] if "phrase" in keys else metadata.get("phrase", row["name"]),
            threshold=row["threshold"],
            source_session_id=row["source_session_id"] if "source_session_id" in keys else None,
            precision=row["precision"],
            recall=row["recall"],
            false_accept_rate=row["false_accept_rate"],
            false_accepts_per_hour=row["false_accepts_per_hour"] if "false_accepts_per_hour" in keys else 0.0,
            false_reject_rate=row["false_reject_rate"],
            latency_ms=row["latency_ms"],
            enabled=bool(row["enabled"]),
            sha256=row["sha256"],
            created_at=row["created_at"],
            last_evaluated_at=row["last_evaluated_at"] if "last_evaluated_at" in keys else None,
            metadata=metadata,
        )

    @staticmethod
    def sha256(filepath: str | Path) -> str:
        h = hashlib.sha256()
        with Path(filepath).open("rb") as f:
            for chunk in iter(lambda: f.read(1024 * 1024), b""):
                h.update(chunk)
        return h.hexdigest()
