"""
nucleo/memoria/database.py — Gestor centralizado de conexión SQLite para JARVIS.

Características:
- WAL mode para máximo rendimiento concurrente (lectura sin bloquear escritura)
- FTS5 habilitado (verificado al iniciar)
- Context manager seguro para conexiones
- Configuración de timeouts y pragmas de rendimiento
- Aplica migraciones automáticamente al primer uso

Uso:
    from nucleo.memoria.database import db
    with db.connection() as conn:
        conn.execute("SELECT ...")
"""

from __future__ import annotations

import logging
import sqlite3
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Generator, Optional

logger = logging.getLogger("jarvis.memoria.database")


class Database:
    """
    Gestor centralizado de la base de datos SQLite de JARVIS.

    Thread-safe: usa una conexión por hilo con threading.local.
    Aplica migraciones automáticamente la primera vez que se usa.
    """

    def __init__(self) -> None:
        self._db_path: Optional[Path] = None
        self._local = threading.local()
        self._initialized = False
        self._init_lock = threading.Lock()

    def configure(self, db_path: Path) -> None:
        """Configura la ruta de la base de datos. Llamar una vez al arrancar."""
        self._db_path = db_path
        db_path.parent.mkdir(parents=True, exist_ok=True)

    def _get_path(self) -> Path:
        if self._db_path is None:
            # Fallback a la ruta estándar si no se configuró explícitamente
            from nucleo.paths import paths
            self._db_path = paths.db_path
            self._db_path.parent.mkdir(parents=True, exist_ok=True)
        return self._db_path

    def _crear_conexion(self) -> sqlite3.Connection:
        """Crea una nueva conexión SQLite con pragmas optimizados."""
        conn = sqlite3.connect(
            str(self._get_path()),
            timeout=10.0,
            check_same_thread=False,
        )
        conn.row_factory = sqlite3.Row

        # Pragmas de rendimiento y seguridad
        conn.executescript("""
            PRAGMA journal_mode = WAL;
            PRAGMA synchronous = NORMAL;
            PRAGMA foreign_keys = ON;
            PRAGMA temp_store = MEMORY;
            PRAGMA cache_size = -8000;
            PRAGMA wal_autocheckpoint = 1000;
        """)

        return conn

    def _asegurar_inicializacion(self) -> None:
        """Aplica migraciones la primera vez (thread-safe)."""
        if self._initialized:
            return
        with self._init_lock:
            if self._initialized:
                return
            self._aplicar_migraciones()
            self._initialized = True

    def _aplicar_migraciones(self) -> None:
        """Aplica todas las migraciones pendientes."""
        try:
            from nucleo.memoria.migrations import MigrationManager
            conn = self._crear_conexion()
            mgr = MigrationManager(conn)
            n = mgr.aplicar_pendientes()
            conn.close()
            if n > 0:
                logger.info("DB inicializada con %d migraciones.", n)
            else:
                logger.debug("DB ya al día: %s", self._get_path())
        except Exception as e:
            logger.error("Error crítico aplicando migraciones: %s", e, exc_info=True)
            raise

    @contextmanager
    def connection(self) -> Generator[sqlite3.Connection, None, None]:
        """
        Context manager que provee una conexión SQLite por hilo.

        Hace commit al salir sin error, rollback en caso de excepción.
        No cierra la conexión — se reutiliza en el mismo hilo.

        Uso:
            with db.connection() as conn:
                conn.execute("INSERT ...")
        """
        self._asegurar_inicializacion()

        # Conexión por hilo (thread-local)
        if not hasattr(self._local, "conn") or self._local.conn is None:
            self._local.conn = self._crear_conexion()

        conn = self._local.conn
        try:
            yield conn
            conn.commit()
        except Exception as e:
            try:
                conn.rollback()
            except Exception:
                pass
            logger.error("Error en transacción DB: %s", e)
            raise

    def cerrar(self) -> None:
        """Cierra la conexión del hilo actual."""
        if hasattr(self._local, "conn") and self._local.conn:
            try:
                self._local.conn.close()
            except Exception:
                pass
            self._local.conn = None

    def verificar_fts5(self) -> bool:
        """Verifica que FTS5 esté disponible en esta instalación de SQLite."""
        try:
            with self.connection() as conn:
                conn.execute("CREATE VIRTUAL TABLE IF NOT EXISTS _fts5_test USING fts5(x)")
                conn.execute("DROP TABLE IF EXISTS _fts5_test")
            return True
        except Exception:
            logger.warning("FTS5 no disponible en esta instalación de SQLite.")
            return False

    def checkpoint(self) -> None:
        """Fuerza un WAL checkpoint (útil antes de hacer backup)."""
        try:
            with self.connection() as conn:
                conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        except Exception as e:
            logger.debug("Error en checkpoint WAL: %s", e)

    def estadisticas(self) -> dict:
        """Devuelve estadísticas de la base de datos (para diagnóstico)."""
        try:
            with self.connection() as conn:
                size = self._get_path().stat().st_size if self._get_path().exists() else 0
                tablas = conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                ).fetchall()
                from nucleo.memoria.migrations import MigrationManager
                mgr = MigrationManager(conn)
                return {
                    "path": str(self._get_path()),
                    "size_bytes": size,
                    "tablas": [r[0] for r in tablas],
                    "version_schema": mgr.version_actual(),
                    "fts5": self.verificar_fts5(),
                }
        except Exception as e:
            return {"error": str(e)}


# ─────────────────────────────────────────────────────────────────────────────
# INSTANCIA SINGLETON GLOBAL
# ─────────────────────────────────────────────────────────────────────────────

db = Database()
