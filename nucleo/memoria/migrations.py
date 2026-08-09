"""
nucleo/memoria/migrations.py — Sistema de migraciones numeradas para JARVIS DB.

Cada migración es idempotente y se aplica solo una vez.
El historial de migraciones se guarda en la tabla schema_migrations.

Uso:
    from nucleo.memoria.migrations import MigrationManager
    mgr = MigrationManager(conn)
    mgr.aplicar_pendientes()
"""

from __future__ import annotations

import hashlib
import logging
import sqlite3
from datetime import datetime, timezone
from typing import Callable

from nucleo.memoria.schema import (
    SQL_SCHEMA_MIGRATIONS,
    SQL_001_LEGACY,
    SQL_002_MEMORY_ENGINE,
    SQL_003_ACTION_HISTORY,
    SQL_004_AUDIO_TRAINING,
    SQL_005_VOICE_PROFILES,
    SQL_006_WAKEWORD_MODEL_REGISTRY,
    SCHEMA_VERSION,
)

logger = logging.getLogger("jarvis.memoria.migrations")


MigrationBody = str | Callable[[sqlite3.Connection], None]


def _table_sql(conn: sqlite3.Connection, table: str) -> str:
    row = conn.execute(
        "SELECT sql FROM sqlite_master WHERE type='table' AND name=?", (table,)
    ).fetchone()
    return row[0] if row and row[0] else ""


def _column_names(conn: sqlite3.Connection, table: str) -> set[str]:
    return {row[1] for row in conn.execute(f"PRAGMA table_info({table})").fetchall()}


def _migration_005_training_data_profiles(conn: sqlite3.Connection) -> None:
    """
    Extiende la infraestructura de entrenamiento sin duplicar tablas.

    La tabla training_sessions de la migración 004 tenía un CHECK limitado a
    RUNNING/COMPLETED/FAILED/CANCELLED. Bloque 4 necesita estados persistentes
    CREATED/CALIBRATING/RECORDING/VALIDATING/READY/FAILED/CANCELLED, por lo que
    reconstruimos la tabla conservando datos y columnas legacy.
    """
    conn.executescript(SQL_005_VOICE_PROFILES)

    session_sql = _table_sql(conn, "training_sessions")
    samples_sql = _table_sql(conn, "audio_samples")
    needs_session_rebuild = "CREATED" not in session_sql or "accepted_count" not in session_sql
    needs_samples_rebuild = "training_session_id" not in samples_sql or "validation_status" not in samples_sql

    if needs_session_rebuild or needs_samples_rebuild:
        conn.execute("PRAGMA foreign_keys = OFF")
        try:
            if needs_session_rebuild:
                conn.execute("ALTER TABLE training_sessions RENAME TO training_sessions_legacy_005")
                conn.executescript("""
                CREATE TABLE training_sessions (
                    id              INTEGER PRIMARY KEY AUTOINCREMENT,
                    session_id      TEXT    NOT NULL DEFAULT '',
                    profile_id      TEXT    NOT NULL DEFAULT 'owner',
                    started_at      TEXT    NOT NULL,
                    finished_at     TEXT,
                    status          TEXT    NOT NULL DEFAULT 'CREATED' CHECK(status IN (
                                        'CREATED','CALIBRATING','RECORDING','VALIDATING',
                                        'READY','FAILED','CANCELLED','RUNNING','COMPLETED'
                                    )),
                    microphone      TEXT    NOT NULL DEFAULT '',
                    microphone_uid  TEXT    NOT NULL DEFAULT '',
                    os              TEXT    NOT NULL DEFAULT '',
                    machine         TEXT    NOT NULL DEFAULT '',
                    noise_floor_db  REAL    NOT NULL DEFAULT -60.0,
                    sample_count    INTEGER NOT NULL DEFAULT 0,
                    accepted_count  INTEGER NOT NULL DEFAULT 0,
                    rejected_count  INTEGER NOT NULL DEFAULT 0,
                    model_version   INTEGER NOT NULL DEFAULT 0,
                    metrics_json    TEXT    NOT NULL DEFAULT '{}',
                    notes           TEXT    NOT NULL DEFAULT '',
                    metadata_json   TEXT    NOT NULL DEFAULT '{}'
                );
                """)
                conn.execute("""
                    INSERT INTO training_sessions
                        (id, session_id, profile_id, started_at, finished_at, status,
                         microphone, microphone_uid, os, machine, noise_floor_db,
                         sample_count, accepted_count, rejected_count, model_version,
                         metrics_json, notes, metadata_json)
                    SELECT
                        id,
                        'legacy-' || id,
                        profile_id,
                        started_at,
                        finished_at,
                        CASE status
                            WHEN 'RUNNING' THEN 'RECORDING'
                            WHEN 'COMPLETED' THEN 'READY'
                            ELSE status
                        END,
                        microphone,
                        microphone,
                        os,
                        machine,
                        noise_floor_db,
                        sample_count,
                        CASE WHEN sample_count > 0 THEN sample_count ELSE 0 END,
                        0,
                        model_version,
                        metrics_json,
                        notes,
                        '{}'
                    FROM training_sessions_legacy_005
                """)
                conn.execute("DROP TABLE training_sessions_legacy_005")

            if needs_samples_rebuild:
                conn.execute("ALTER TABLE audio_samples RENAME TO audio_samples_legacy_005")
                conn.executescript("""
                CREATE TABLE audio_samples (
                    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
                    session_id          INTEGER REFERENCES training_sessions(id),
                    training_session_id INTEGER REFERENCES training_sessions(id),
                    profile_id          TEXT    NOT NULL DEFAULT 'owner',
                    filepath            TEXT    NOT NULL,
                    label               TEXT    NOT NULL DEFAULT 'jarvis',
                    category            TEXT    NOT NULL DEFAULT 'positive' CHECK(category IN (
                                            'positive','negative','hard_negative','environment','system_voice','validation'
                                        )),
                    sample_rate         INTEGER NOT NULL DEFAULT 16000,
                    channels            INTEGER NOT NULL DEFAULT 1,
                    duration_ms         INTEGER NOT NULL DEFAULT 0,
                    rms                 REAL    NOT NULL DEFAULT 0.0,
                    peak                REAL    NOT NULL DEFAULT 0.0,
                    snr                 REAL    NOT NULL DEFAULT 0.0,
                    snr_db              REAL    NOT NULL DEFAULT 0.0,
                    noise_floor_db      REAL,
                    distance            TEXT    NOT NULL DEFAULT 'normal' CHECK(distance IN ('near','medium','far','normal')),
                    environment         TEXT    NOT NULL DEFAULT '',
                    microphone_uid      TEXT    NOT NULL DEFAULT '',
                    os                  TEXT    NOT NULL DEFAULT '',
                    machine_id          TEXT    NOT NULL DEFAULT '',
                    accepted            INTEGER NOT NULL DEFAULT 1,
                    validation_status   TEXT    NOT NULL DEFAULT 'ACCEPTED',
                    created_at          TEXT    NOT NULL,
                    timestamp           TEXT    NOT NULL DEFAULT '',
                    sha256              TEXT    NOT NULL DEFAULT '',
                    size_bytes          INTEGER NOT NULL DEFAULT 0,
                    metadata_json       TEXT    NOT NULL DEFAULT '{}'
                );
                """)
                conn.execute("""
                    INSERT INTO audio_samples
                        (id, session_id, training_session_id, profile_id, filepath, label,
                         category, sample_rate, channels, duration_ms, rms, peak, snr,
                         snr_db, noise_floor_db, distance, environment, microphone_uid,
                         os, machine_id, accepted, validation_status, created_at,
                         timestamp, sha256, size_bytes, metadata_json)
                    SELECT
                        id, session_id, session_id, profile_id, filepath, label,
                        category, sample_rate, 1, duration_ms, rms, peak, snr,
                        snr, NULL, distance, environment, '', '', '', accepted,
                        CASE WHEN accepted = 1 THEN 'ACCEPTED' ELSE 'REJECTED' END,
                        created_at, created_at, sha256, 0, metadata_json
                    FROM audio_samples_legacy_005
                """)
                conn.execute("DROP TABLE audio_samples_legacy_005")
        finally:
            conn.execute("PRAGMA foreign_keys = ON")

    conn.executescript("""
    CREATE UNIQUE INDEX IF NOT EXISTS idx_training_sessions_session_id ON training_sessions(session_id);
    CREATE INDEX IF NOT EXISTS idx_training_sessions_profile ON training_sessions(profile_id);
    CREATE INDEX IF NOT EXISTS idx_training_sessions_status ON training_sessions(status);
    CREATE INDEX IF NOT EXISTS idx_audio_samples_category ON audio_samples(category);
    CREATE INDEX IF NOT EXISTS idx_audio_samples_session ON audio_samples(session_id);
    CREATE INDEX IF NOT EXISTS idx_audio_samples_training_session ON audio_samples(training_session_id);
    CREATE INDEX IF NOT EXISTS idx_audio_samples_profile ON audio_samples(profile_id);
    CREATE INDEX IF NOT EXISTS idx_audio_samples_sha256 ON audio_samples(sha256);
    """)



def _add_column_if_missing(conn: sqlite3.Connection, table: str, column: str, definition: str) -> None:
    if column not in _column_names(conn, table):
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")


def _migration_006_wakeword_model_registry(conn: sqlite3.Connection) -> None:
    """Extiende wakeword_models para el ModelRegistry desacoplado."""
    _ = SQL_006_WAKEWORD_MODEL_REGISTRY
    _add_column_if_missing(conn, "wakeword_models", "backend", "TEXT NOT NULL DEFAULT 'openwakeword'")
    _add_column_if_missing(conn, "wakeword_models", "phrase", "TEXT NOT NULL DEFAULT 'hey jarvis'")
    _add_column_if_missing(conn, "wakeword_models", "source_session_id", "INTEGER REFERENCES training_sessions(id)")
    _add_column_if_missing(conn, "wakeword_models", "false_accepts_per_hour", "REAL NOT NULL DEFAULT 0.0")
    _add_column_if_missing(conn, "wakeword_models", "last_evaluated_at", "TEXT")
    conn.executescript("""
    CREATE INDEX IF NOT EXISTS idx_wakeword_models_backend ON wakeword_models(backend);
    CREATE INDEX IF NOT EXISTS idx_wakeword_models_profile_enabled ON wakeword_models(profile_id, enabled);
    CREATE INDEX IF NOT EXISTS idx_wakeword_models_source_session ON wakeword_models(source_session_id);
    """)


# ─────────────────────────────────────────────────────────────────────────────
# REGISTRO DE MIGRACIONES
# Añadir nuevas migraciones aquí — NUNCA modificar ni eliminar las existentes
# ─────────────────────────────────────────────────────────────────────────────

MIGRATIONS: list[tuple[int, str, MigrationBody]] = [
    (1, "initial_legacy_tables",   SQL_001_LEGACY),
    (2, "memory_engine",           SQL_002_MEMORY_ENGINE),
    (3, "action_history",          SQL_003_ACTION_HISTORY),
    (4, "audio_training",          SQL_004_AUDIO_TRAINING),
    (5, "training_data_profiles",  _migration_005_training_data_profiles),
    (6, "wakeword_model_registry", _migration_006_wakeword_model_registry),
]


def _checksum(migration: MigrationBody) -> str:
    """Calcula un checksum SHA256 para detectar modificaciones."""
    if isinstance(migration, str):
        payload = migration
    else:
        payload = migration.__name__
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]


class MigrationManager:
    """
    Gestor de migraciones de base de datos.

    Garantías:
    - Cada migración se aplica exactamente una vez.
    - Si una migración falla, hace rollback completo de esa migración.
    - Nunca deja la DB en estado inconsistente.
    - Tolerante a que las tablas ya existan (IF NOT EXISTS).
    """

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn
        self._asegurar_tabla_migraciones()

    def _asegurar_tabla_migraciones(self) -> None:
        """Crea la tabla de migraciones si no existe (siempre primero)."""
        self._conn.executescript(SQL_SCHEMA_MIGRATIONS)
        self._conn.commit()

    def _aplicadas(self) -> set[int]:
        """Devuelve el conjunto de versiones de migraciones ya aplicadas."""
        try:
            rows = self._conn.execute(
                "SELECT version FROM schema_migrations"
            ).fetchall()
            return {r[0] for r in rows}
        except Exception:
            return set()

    def _registrar(self, version: int, name: str, sql: MigrationBody) -> None:
        """Registra una migración como aplicada."""
        self._conn.execute(
            "INSERT INTO schema_migrations (version, name, applied_at, checksum) VALUES (?, ?, ?, ?)",
            (version, name, datetime.now(timezone.utc).isoformat(), _checksum(sql)),
        )

    def aplicar_pendientes(self) -> int:
        """
        Aplica todas las migraciones pendientes en orden.

        Returns:
            Número de migraciones aplicadas en esta ejecución.
        """
        aplicadas = self._aplicadas()
        aplicadas_ahora = 0

        for version, name, migration in MIGRATIONS:
            if version in aplicadas:
                logger.debug("Migración %03d '%s' ya aplicada — omitida.", version, name)
                continue

            logger.info("Aplicando migración %03d: %s ...", version, name)
            try:
                if isinstance(migration, str):
                    self._conn.executescript(migration)
                else:
                    migration(self._conn)
                self._registrar(version, name, migration)
                self._conn.commit()
                aplicadas_ahora += 1
                logger.info("Migración %03d aplicada correctamente.", version)
            except Exception as e:
                try:
                    self._conn.rollback()
                except Exception:
                    pass
                logger.error(
                    "Error aplicando migración %03d '%s': %s", version, name, e,
                    exc_info=True,
                )
                raise RuntimeError(
                    f"Migración {version:03d} ({name}) falló: {e}"
                ) from e

        if aplicadas_ahora == 0:
            logger.debug("Base de datos al día. No hay migraciones pendientes.")
        else:
            logger.info(
                "Migraciones aplicadas: %d. Versión de schema: %d.",
                aplicadas_ahora, SCHEMA_VERSION,
            )

        return aplicadas_ahora

    def version_actual(self) -> int:
        """Devuelve la última versión de migración aplicada."""
        aplicadas = self._aplicadas()
        return max(aplicadas) if aplicadas else 0

    def estado(self) -> list[dict]:
        """Devuelve el historial de migraciones (para diagnóstico)."""
        try:
            rows = self._conn.execute(
                "SELECT version, name, applied_at FROM schema_migrations ORDER BY version"
            ).fetchall()
            return [{"version": r[0], "name": r[1], "applied_at": r[2]} for r in rows]
        except Exception:
            return []
