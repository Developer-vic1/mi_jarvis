"""
nucleo/memoria/backup.py — Backup seguro y consistente de la base de datos de JARVIS.

Un simple 'cp jarvis.db backup.db' mientras hay escrituras activas puede
producir un archivo corrupto. Este módulo usa la API de backup de SQLite
que garantiza consistencia sin necesidad de detener la aplicación.
"""

from __future__ import annotations

import logging
import shutil
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from nucleo.memoria.database import db

logger = logging.getLogger("jarvis.memoria.backup")


class BackupService:
    """Servicio de backup consistente usando SQLite online backup API."""

    def crear_backup(self, nombre: Optional[str] = None) -> Optional[Path]:
        """
        Crea un backup consistente de jarvis.db.

        Usa sqlite3.Connection.backup() que maneja correctamente WAL mode
        y es seguro incluso con escrituras activas.

        Args:
            nombre: Nombre del archivo de backup (sin extensión).
                    Por defecto: jarvis_backup_YYYY-MM-DD_HHMMSS

        Returns:
            Path del backup creado, o None si falló.
        """
        try:
            from nucleo.paths import paths
            backups_dir = paths.backups_dir

            if nombre is None:
                ts = datetime.now(timezone.utc).strftime("%Y-%m-%d_%H%M%S")
                nombre = f"jarvis_backup_{ts}"

            dest_path = backups_dir / f"{nombre}.db"

            # Forzar WAL checkpoint antes del backup
            db.checkpoint()

            # Backup consistente usando la API nativa de SQLite
            src_path = paths.db_path
            src_conn = sqlite3.connect(str(src_path))
            dst_conn = sqlite3.connect(str(dest_path))

            try:
                src_conn.backup(dst_conn, pages=100)
                dst_conn.close()
                src_conn.close()
            except Exception:
                try:
                    src_conn.close()
                    dst_conn.close()
                except Exception:
                    pass
                raise

            size_mb = dest_path.stat().st_size / 1_048_576
            logger.info(
                "Backup creado: %s (%.2f MB)", dest_path.name, size_mb
            )
            return dest_path

        except Exception as e:
            logger.error("Error creando backup: %s", e)
            return None

    def listar_backups(self) -> list[dict]:
        """Lista todos los backups disponibles con metadata."""
        try:
            from nucleo.paths import paths
            backups_dir = paths.backups_dir

            backups = []
            for f in sorted(backups_dir.glob("*.db"), reverse=True):
                stat = f.stat()
                backups.append({
                    "name": f.stem,
                    "path": str(f),
                    "size_bytes": stat.st_size,
                    "created_at": datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc).isoformat(),
                })
            return backups
        except Exception as e:
            logger.error("Error listando backups: %s", e)
            return []

    def restaurar(self, backup_path: Path) -> bool:
        """
        Restaura un backup como base de datos activa.

        CUIDADO: Reemplaza la DB actual. Crea un backup de seguridad
        antes de restaurar.

        Args:
            backup_path: Path al archivo .db de backup.

        Returns:
            True si la restauración fue exitosa.
        """
        try:
            from nucleo.paths import paths
            db_path = paths.db_path

            if not backup_path.exists():
                logger.error("Backup no encontrado: %s", backup_path)
                return False

            # Verificar que el backup es un SQLite válido
            try:
                test_conn = sqlite3.connect(str(backup_path))
                test_conn.execute("PRAGMA integrity_check").fetchone()
                test_conn.close()
            except Exception as e:
                logger.error("Backup corrupto o inválido: %s", e)
                return False

            # Crear backup de seguridad de la DB actual antes de restaurar
            seguridad = self.crear_backup(nombre="pre_restore_safety")
            if seguridad is None:
                logger.warning("No se pudo crear backup de seguridad antes de restaurar.")

            # Copiar backup como nueva DB principal
            shutil.copy2(str(backup_path), str(db_path))

            # Invalidar conexiones existentes
            from nucleo.memoria.database import db as db_instance
            db_instance.cerrar()
            db_instance._initialized = False

            logger.info("Base de datos restaurada desde: %s", backup_path.name)
            return True

        except Exception as e:
            logger.error("Error restaurando backup: %s", e)
            return False

    def limpiar_backups_antiguos(self, mantener: int = 10) -> int:
        """
        Elimina backups antiguos manteniendo solo los N más recientes.

        Args:
            mantener: Número de backups a conservar.

        Returns:
            Número de backups eliminados.
        """
        try:
            from nucleo.paths import paths
            backups_dir = paths.backups_dir

            todos = sorted(backups_dir.glob("*.db"), reverse=True)
            a_eliminar = todos[mantener:]
            eliminados = 0

            for f in a_eliminar:
                try:
                    f.unlink()
                    eliminados += 1
                    logger.debug("Backup eliminado: %s", f.name)
                except Exception as e:
                    logger.debug("Error eliminando backup %s: %s", f.name, e)

            if eliminados > 0:
                logger.info("Backups limpiados: %d eliminados, %d conservados.", eliminados, mantener)

            return eliminados
        except Exception as e:
            logger.error("Error limpiando backups: %s", e)
            return 0


# Singleton global
backup_service = BackupService()
