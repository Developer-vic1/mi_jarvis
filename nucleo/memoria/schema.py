"""
nucleo/memoria/schema.py — Definición completa del esquema de base de datos de JARVIS.

Todas las definiciones de tablas como constantes SQL.
Nunca crear tablas directamente en código de aplicación — usar migrations.py.
"""

# ─────────────────────────────────────────────────────────────────────────────
# VERSIÓN ACTUAL DEL SCHEMA
# ─────────────────────────────────────────────────────────────────────────────

SCHEMA_VERSION = 6  # Incrementar al añadir nuevas migraciones


# ─────────────────────────────────────────────────────────────────────────────
# MIGRATIONS TABLE (siempre presente — se crea antes que todo)
# ─────────────────────────────────────────────────────────────────────────────

SQL_SCHEMA_MIGRATIONS = """
CREATE TABLE IF NOT EXISTS schema_migrations (
    version     INTEGER PRIMARY KEY,
    name        TEXT    NOT NULL,
    applied_at  TEXT    NOT NULL,
    checksum    TEXT    NOT NULL DEFAULT ''
);
"""

# ─────────────────────────────────────────────────────────────────────────────
# MIGRATION 001 — TABLAS LEGACY (historial, preferencias, alias, proyectos, apps)
# ─────────────────────────────────────────────────────────────────────────────

SQL_001_LEGACY = """
-- Historial de interacciones (compatible con nucleo/memoria.py original)
CREATE TABLE IF NOT EXISTS historial (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    timestamp   TEXT    NOT NULL,
    texto       TEXT    NOT NULL,
    intencion   TEXT    NOT NULL DEFAULT '',
    resultado   TEXT    NOT NULL DEFAULT ''
);

-- Preferencias simples (legacy)
CREATE TABLE IF NOT EXISTS preferencias (
    clave   TEXT PRIMARY KEY,
    valor   TEXT NOT NULL
);

-- Alias de comandos
CREATE TABLE IF NOT EXISTS alias (
    alias       TEXT PRIMARY KEY,
    comando     TEXT NOT NULL,
    creado_en   TEXT NOT NULL
);

-- Proyectos de desarrollo
CREATE TABLE IF NOT EXISTS proyectos (
    nombre      TEXT PRIMARY KEY,
    ruta        TEXT NOT NULL,
    ultima_vez  TEXT NOT NULL
);

-- Apps recientes
CREATE TABLE IF NOT EXISTS apps_recientes (
    nombre      TEXT PRIMARY KEY,
    veces       INTEGER NOT NULL DEFAULT 1,
    ultima_vez  TEXT NOT NULL
);
"""

# ─────────────────────────────────────────────────────────────────────────────
# MIGRATION 002 — MEMORY ENGINE (memorias semánticas, episódicas, etc.)
# ─────────────────────────────────────────────────────────────────────────────

SQL_002_MEMORY_ENGINE = """
-- Usuarios del sistema
CREATE TABLE IF NOT EXISTS users (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT    NOT NULL DEFAULT 'owner',
    created_at  TEXT    NOT NULL,
    metadata_json TEXT  NOT NULL DEFAULT '{}'
);

-- Máquinas donde se ejecuta JARVIS
CREATE TABLE IF NOT EXISTS machines (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    hostname    TEXT    NOT NULL,
    platform    TEXT    NOT NULL,
    created_at  TEXT    NOT NULL,
    metadata_json TEXT  NOT NULL DEFAULT '{}'
);

-- Memorias principales (SEMANTIC, EPISODIC, PREFERENCE, GOAL, PROCEDURAL, SYSTEM)
CREATE TABLE IF NOT EXISTS memories (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    type            TEXT    NOT NULL CHECK(type IN (
                        'SEMANTIC','EPISODIC','PREFERENCE','GOAL','PROCEDURAL','SYSTEM'
                    )),
    subject         TEXT    NOT NULL DEFAULT '',
    content         TEXT    NOT NULL,
    normalized_key  TEXT    NOT NULL DEFAULT '',
    importance      REAL    NOT NULL DEFAULT 0.5,
    confidence      REAL    NOT NULL DEFAULT 0.5,
    source          TEXT    NOT NULL DEFAULT 'AUTO',
    created_at      TEXT    NOT NULL,
    updated_at      TEXT    NOT NULL,
    last_accessed_at TEXT   NOT NULL,
    access_count    INTEGER NOT NULL DEFAULT 0,
    valid_from      TEXT,
    valid_until     TEXT,
    metadata_json   TEXT    NOT NULL DEFAULT '{}'
);

-- FTS para búsqueda de texto completo en memorias
CREATE VIRTUAL TABLE IF NOT EXISTS memories_fts USING fts5(
    content,
    subject,
    content='memories',
    content_rowid='id'
);

-- Triggers para mantener FTS sincronizado
CREATE TRIGGER IF NOT EXISTS memories_fts_insert
AFTER INSERT ON memories BEGIN
    INSERT INTO memories_fts(rowid, content, subject)
    VALUES (new.id, new.content, new.subject);
END;

CREATE TRIGGER IF NOT EXISTS memories_fts_update
AFTER UPDATE ON memories BEGIN
    UPDATE memories_fts SET content=new.content, subject=new.subject
    WHERE rowid=new.id;
END;

CREATE TRIGGER IF NOT EXISTS memories_fts_delete
AFTER DELETE ON memories BEGIN
    DELETE FROM memories_fts WHERE rowid=old.id;
END;

-- Links entre memorias (grafo de conocimiento simple)
CREATE TABLE IF NOT EXISTS memory_links (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    from_id     INTEGER NOT NULL REFERENCES memories(id) ON DELETE CASCADE,
    to_id       INTEGER NOT NULL REFERENCES memories(id) ON DELETE CASCADE,
    relation    TEXT    NOT NULL DEFAULT 'related',
    weight      REAL    NOT NULL DEFAULT 1.0,
    created_at  TEXT    NOT NULL
);

-- Entidades extraídas (personas, lugares, objetos, etc.)
CREATE TABLE IF NOT EXISTS entities (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT    NOT NULL UNIQUE,
    type        TEXT    NOT NULL DEFAULT 'UNKNOWN',
    memory_id   INTEGER REFERENCES memories(id) ON DELETE SET NULL,
    metadata_json TEXT  NOT NULL DEFAULT '{}'
);

-- Preferencias tipadas (v2, más ricas que la tabla legacy)
CREATE TABLE IF NOT EXISTS preferences_v2 (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    category    TEXT    NOT NULL DEFAULT 'general',
    key         TEXT    NOT NULL,
    value       TEXT    NOT NULL,
    confidence  REAL    NOT NULL DEFAULT 1.0,
    source      TEXT    NOT NULL DEFAULT 'USER_EXPLICIT',
    created_at  TEXT    NOT NULL,
    updated_at  TEXT    NOT NULL,
    UNIQUE(category, key)
);

-- Objetivos del usuario
CREATE TABLE IF NOT EXISTS goals (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    title       TEXT    NOT NULL,
    description TEXT    NOT NULL DEFAULT '',
    status      TEXT    NOT NULL DEFAULT 'ACTIVE' CHECK(status IN ('ACTIVE','COMPLETED','CANCELLED')),
    priority    INTEGER NOT NULL DEFAULT 5,
    created_at  TEXT    NOT NULL,
    updated_at  TEXT    NOT NULL,
    deadline    TEXT,
    metadata_json TEXT  NOT NULL DEFAULT '{}'
);

-- Episodios (eventos significativos)
CREATE TABLE IF NOT EXISTS episodes (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    title       TEXT    NOT NULL,
    description TEXT    NOT NULL DEFAULT '',
    event_type  TEXT    NOT NULL DEFAULT 'GENERAL',
    occurred_at TEXT    NOT NULL,
    metadata_json TEXT  NOT NULL DEFAULT '{}'
);

-- Procedimientos (estrategias que funcionan)
CREATE TABLE IF NOT EXISTS procedures (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    action_type     TEXT    NOT NULL,
    context_signature TEXT  NOT NULL DEFAULT '',
    strategy_json   TEXT    NOT NULL DEFAULT '{}',
    success_count   INTEGER NOT NULL DEFAULT 0,
    failure_count   INTEGER NOT NULL DEFAULT 0,
    confidence      REAL    NOT NULL DEFAULT 0.5,
    last_success    TEXT,
    last_failure    TEXT,
    UNIQUE(action_type, context_signature)
);

-- Historial de conversaciones
CREATE TABLE IF NOT EXISTS conversations (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    started_at  TEXT    NOT NULL,
    ended_at    TEXT,
    turn_count  INTEGER NOT NULL DEFAULT 0,
    metadata_json TEXT  NOT NULL DEFAULT '{}'
);

-- Índices para búsqueda eficiente
CREATE INDEX IF NOT EXISTS idx_memories_type ON memories(type);
CREATE INDEX IF NOT EXISTS idx_memories_subject ON memories(subject);
CREATE INDEX IF NOT EXISTS idx_memories_importance ON memories(importance DESC);
CREATE INDEX IF NOT EXISTS idx_memories_valid ON memories(valid_until);
CREATE INDEX IF NOT EXISTS idx_procedures_action ON procedures(action_type);
"""

# ─────────────────────────────────────────────────────────────────────────────
# MIGRATION 003 — ACTION HISTORY (aprendizaje operativo)
# ─────────────────────────────────────────────────────────────────────────────

SQL_003_ACTION_HISTORY = """
-- Historial de todas las acciones ejecutadas por JARVIS
CREATE TABLE IF NOT EXISTS action_history (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    timestamp       TEXT    NOT NULL,
    action          TEXT    NOT NULL,
    tool            TEXT    NOT NULL DEFAULT '',
    parameters_json TEXT    NOT NULL DEFAULT '{}',
    context_json    TEXT    NOT NULL DEFAULT '{}',
    result_json     TEXT    NOT NULL DEFAULT '{}',
    success         INTEGER NOT NULL DEFAULT 1,
    duration_ms     INTEGER NOT NULL DEFAULT 0,
    error_type      TEXT    NOT NULL DEFAULT '',
    error_message   TEXT    NOT NULL DEFAULT '',
    machine_id      INTEGER REFERENCES machines(id),
    os              TEXT    NOT NULL DEFAULT '',
    metadata_json   TEXT    NOT NULL DEFAULT '{}'
);

-- Eventos del sistema (logs estructurados)
CREATE TABLE IF NOT EXISTS system_events (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    timestamp   TEXT    NOT NULL,
    subsystem   TEXT    NOT NULL,
    event       TEXT    NOT NULL,
    severity    TEXT    NOT NULL DEFAULT 'INFO' CHECK(severity IN ('DEBUG','INFO','WARNING','ERROR','CRITICAL')),
    session_id  TEXT    NOT NULL DEFAULT '',
    metadata_json TEXT  NOT NULL DEFAULT '{}'
);

-- Índices
CREATE INDEX IF NOT EXISTS idx_action_history_action ON action_history(action);
CREATE INDEX IF NOT EXISTS idx_action_history_timestamp ON action_history(timestamp DESC);
CREATE INDEX IF NOT EXISTS idx_action_history_success ON action_history(success);
CREATE INDEX IF NOT EXISTS idx_system_events_timestamp ON system_events(timestamp DESC);
CREATE INDEX IF NOT EXISTS idx_system_events_subsystem ON system_events(subsystem);
"""

# ─────────────────────────────────────────────────────────────────────────────
# MIGRATION 004 — AUDIO & TRAINING (wake word, calibración, muestras, modelos)
# ─────────────────────────────────────────────────────────────────────────────

SQL_004_AUDIO_TRAINING = """
-- Perfiles de calibración de audio
CREATE TABLE IF NOT EXISTS calibration_profiles (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    device_uid          TEXT    NOT NULL,
    device_name         TEXT    NOT NULL DEFAULT '',
    platform            TEXT    NOT NULL DEFAULT '',
    noise_floor_db      REAL    NOT NULL DEFAULT -60.0,
    speech_floor_db     REAL    NOT NULL DEFAULT -40.0,
    speech_peak_db      REAL    NOT NULL DEFAULT -20.0,
    snr_db              REAL    NOT NULL DEFAULT 20.0,
    input_gain          REAL    NOT NULL DEFAULT 1.0,
    vad_threshold       REAL    NOT NULL DEFAULT 0.5,
    wake_threshold      REAL    NOT NULL DEFAULT 0.7,
    barge_in_threshold  REAL    NOT NULL DEFAULT 0.6,
    aec_enabled         INTEGER NOT NULL DEFAULT 1,
    aec_verified        INTEGER NOT NULL DEFAULT 0,
    ns_enabled          INTEGER NOT NULL DEFAULT 1,
    agc_enabled         INTEGER NOT NULL DEFAULT 1,
    audio_mode          TEXT    NOT NULL DEFAULT 'BASIC' CHECK(audio_mode IN ('FULL','STANDARD','BASIC')),
    created_at          TEXT    NOT NULL,
    updated_at          TEXT    NOT NULL
);

-- Sesiones de entrenamiento de wake word
CREATE TABLE IF NOT EXISTS training_sessions (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    profile_id      TEXT    NOT NULL DEFAULT 'owner',
    started_at      TEXT    NOT NULL,
    finished_at     TEXT,
    status          TEXT    NOT NULL DEFAULT 'RUNNING' CHECK(status IN ('RUNNING','COMPLETED','FAILED','CANCELLED')),
    microphone      TEXT    NOT NULL DEFAULT '',
    os              TEXT    NOT NULL DEFAULT '',
    machine         TEXT    NOT NULL DEFAULT '',
    noise_floor_db  REAL    NOT NULL DEFAULT -60.0,
    sample_count    INTEGER NOT NULL DEFAULT 0,
    model_version   INTEGER NOT NULL DEFAULT 0,
    metrics_json    TEXT    NOT NULL DEFAULT '{}',
    notes           TEXT    NOT NULL DEFAULT ''
);

-- Muestras de audio del dataset
CREATE TABLE IF NOT EXISTS audio_samples (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id      INTEGER REFERENCES training_sessions(id),
    profile_id      TEXT    NOT NULL DEFAULT 'owner',
    filepath        TEXT    NOT NULL,
    label           TEXT    NOT NULL DEFAULT 'jarvis',
    category        TEXT    NOT NULL DEFAULT 'positive' CHECK(category IN (
                        'positive','negative','hard_negative','environment','system_voice','validation'
                    )),
    sample_rate     INTEGER NOT NULL DEFAULT 16000,
    duration_ms     INTEGER NOT NULL DEFAULT 0,
    rms             REAL    NOT NULL DEFAULT 0.0,
    peak            REAL    NOT NULL DEFAULT 0.0,
    snr             REAL    NOT NULL DEFAULT 0.0,
    distance        TEXT    NOT NULL DEFAULT 'normal' CHECK(distance IN ('near','medium','far','normal')),
    environment     TEXT    NOT NULL DEFAULT '',
    accepted        INTEGER NOT NULL DEFAULT 1,
    created_at      TEXT    NOT NULL,
    sha256          TEXT    NOT NULL DEFAULT '',
    metadata_json   TEXT    NOT NULL DEFAULT '{}'
);

-- Modelos de wake word entrenados
CREATE TABLE IF NOT EXISTS wakeword_models (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    profile_id      TEXT    NOT NULL DEFAULT 'owner',
    name            TEXT    NOT NULL,
    version         INTEGER NOT NULL DEFAULT 1,
    filepath        TEXT    NOT NULL,
    format          TEXT    NOT NULL DEFAULT 'onnx',
    created_at      TEXT    NOT NULL,
    dataset_version INTEGER NOT NULL DEFAULT 1,
    threshold       REAL    NOT NULL DEFAULT 0.7,
    precision       REAL    NOT NULL DEFAULT 0.0,
    recall          REAL    NOT NULL DEFAULT 0.0,
    false_accept_rate REAL  NOT NULL DEFAULT 1.0,
    false_reject_rate REAL  NOT NULL DEFAULT 1.0,
    latency_ms      REAL    NOT NULL DEFAULT 0.0,
    enabled         INTEGER NOT NULL DEFAULT 0,
    sha256          TEXT    NOT NULL DEFAULT '',
    metadata_json   TEXT    NOT NULL DEFAULT '{}'
);

-- Índices
CREATE INDEX IF NOT EXISTS idx_audio_samples_category ON audio_samples(category);
CREATE INDEX IF NOT EXISTS idx_audio_samples_session ON audio_samples(session_id);
CREATE INDEX IF NOT EXISTS idx_wakeword_models_enabled ON wakeword_models(enabled);
CREATE INDEX IF NOT EXISTS idx_wakeword_models_version ON wakeword_models(version DESC);
"""


# ─────────────────────────────────────────────────────────────────────────────
# MIGRATION 005 — TRAINING DATA PROFILES (infraestructura Bloque 4)
# ─────────────────────────────────────────────────────────────────────────────

SQL_005_VOICE_PROFILES = """
-- Perfiles persistentes de voz. Los archivos privados viven fuera de Git
-- bajo JARVIS_DATA/voice/profiles/<id>/.
CREATE TABLE IF NOT EXISTS voice_profiles (
    id              TEXT PRIMARY KEY,
    name            TEXT    NOT NULL,
    user_id         TEXT    NOT NULL DEFAULT '',
    role            TEXT    NOT NULL DEFAULT 'owner',
    created_at      TEXT    NOT NULL,
    updated_at      TEXT    NOT NULL,
    metadata_json   TEXT    NOT NULL DEFAULT '{}'
);

CREATE INDEX IF NOT EXISTS idx_voice_profiles_role ON voice_profiles(role);
"""


# ─────────────────────────────────────────────────────────────────────────────
# MIGRATION 006 — WAKE WORD MODEL REGISTRY (Bloque 5)
# ─────────────────────────────────────────────────────────────────────────────

SQL_006_WAKEWORD_MODEL_REGISTRY = """
-- Columnas explícitas para desacoplar el registro de modelos wake word
-- del backend concreto (openWakeWord hoy, modelos owner ONNX después).
-- Se añaden mediante migrations.py con ALTER TABLE idempotente.
"""
