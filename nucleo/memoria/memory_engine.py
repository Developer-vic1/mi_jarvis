"""
nucleo/memoria/memory_engine.py — Motor central de memoria semántica de JARVIS.

Responsabilidades:
- Guardar memorias tipadas (SEMANTIC, EPISODIC, PREFERENCE, GOAL, PROCEDURAL, SYSTEM)
- Recuperar memorias por tipo, subject, FTS o score combinado
- Detectar y gestionar contradicciones (valid_from/valid_until)
- Manejar memorias explícitas del usuario ("Jarvis, recuerda que...")
- Consolidar y deduplicar candidatos a memoria
- Exponer interfaz para la UI (Memory Page)

Uso:
    from nucleo.memoria.memory_engine import memory_engine

    # Guardar memoria explícita del usuario
    memory_engine.recordar(
        content="Mi micrófono preferido es HyperX",
        type=MemoryType.PREFERENCE,
        subject="micrófono",
        source=MemorySource.USER_EXPLICIT,
    )

    # Recuperar memorias relevantes
    mems = memory_engine.buscar("micrófono", limit=5)
"""

from __future__ import annotations

import json
import logging
import re
from datetime import datetime, timezone
from typing import Optional

from nucleo.memoria.database import db
from nucleo.memoria.models import (
    Memory, MemoryCandidate, MemoryType, MemorySource,
    EntradaHistorial, Proyecto,
)

logger = logging.getLogger("jarvis.memoria.engine")


class MemoryEngine:
    """
    Motor central de memoria semántica y episódica de JARVIS.
    """

    # ─────────────────────────────────────────────────────────────────────────
    # GUARDAR MEMORIAS
    # ─────────────────────────────────────────────────────────────────────────

    def recordar(
        self,
        content: str,
        type: MemoryType = MemoryType.SEMANTIC,
        subject: str = "",
        importance: float = 0.8,
        confidence: float = 1.0,
        source: str = MemorySource.USER_EXPLICIT,
        metadata: dict | None = None,
    ) -> Optional[int]:
        """
        Guarda una memoria. Si hay una memoria contradictoria previa,
        la invalida (valid_until) en lugar de eliminarla.

        Returns:
            ID de la memoria creada, o None si hubo error.
        """
        try:
            now = datetime.now(timezone.utc).isoformat()
            normalized_key = self._normalizar_clave(subject or content)

            # Detectar contradicción y marcar la anterior como expirada
            self._invalidar_contradicciones(type, normalized_key, now)

            with db.connection() as conn:
                cursor = conn.execute(
                    """
                    INSERT INTO memories
                        (type, subject, content, normalized_key, importance,
                         confidence, source, created_at, updated_at,
                         last_accessed_at, access_count, valid_from, metadata_json)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?)
                    """,
                    (
                        type.value, subject, content, normalized_key,
                        importance, confidence, source, now, now, now,
                        now,  # valid_from = ahora
                        json.dumps(metadata or {}, ensure_ascii=False),
                    ),
                )
                mem_id = cursor.lastrowid

            logger.info(
                "Memoria guardada [%s] subject='%s' source=%s id=%d",
                type.value, subject, source, mem_id,
            )
            return mem_id

        except Exception as e:
            logger.error("Error guardando memoria: %s", e)
            return None

    def guardar_candidato(self, candidato: MemoryCandidate) -> Optional[int]:
        """Guarda un candidato a memoria (extracción automática de conversación)."""
        return self.recordar(
            content=candidato.content,
            type=candidato.type,
            subject=candidato.subject,
            importance=candidato.importance,
            confidence=candidato.confidence,
            source=candidato.source,
            metadata=candidato.metadata,
        )

    # ─────────────────────────────────────────────────────────────────────────
    # BUSCAR MEMORIAS
    # ─────────────────────────────────────────────────────────────────────────

    def buscar(
        self,
        query: str,
        type: MemoryType | None = None,
        limit: int = 10,
        solo_vigentes: bool = True,
    ) -> list[Memory]:
        """
        Busca memorias combinando FTS5 con filtros estructurados.

        El ranking combina:
        - Relevancia FTS
        - Importancia de la memoria
        - Confianza
        - Recencia (last_accessed_at)

        Returns:
            Lista de memorias ordenadas por relevancia.
        """
        try:
            results: list[Memory] = []
            query_escaped = query.replace('"', '""')

            with db.connection() as conn:
                # Búsqueda FTS5
                try:
                    fts_rows = conn.execute(
                        """
                        SELECT m.*,
                               rank AS fts_rank
                        FROM memories m
                        JOIN memories_fts f ON m.id = f.rowid
                        WHERE memories_fts MATCH ?
                        ORDER BY (importance * confidence) DESC, rank
                        LIMIT ?
                        """,
                        (f'"{query_escaped}"', limit * 2),
                    ).fetchall()
                except Exception:
                    # Fallback a LIKE si FTS falla
                    fts_rows = conn.execute(
                        """
                        SELECT *, 0 AS fts_rank FROM memories
                        WHERE content LIKE ? OR subject LIKE ?
                        ORDER BY importance DESC
                        LIMIT ?
                        """,
                        (f"%{query}%", f"%{query}%", limit * 2),
                    ).fetchall()

                for r in fts_rows:
                    mem = self._row_to_memory(r)
                    if solo_vigentes and not mem.is_valid:
                        continue
                    if type and mem.type != type:
                        continue
                    results.append(mem)

                    # Actualizar last_accessed_at y access_count
                    self._marcar_acceso(conn, mem.id)

            return results[:limit]

        except Exception as e:
            logger.error("Error buscando memorias: %s", e)
            return []

    def obtener_por_tipo(
        self,
        type: MemoryType,
        limit: int = 50,
        solo_vigentes: bool = True,
    ) -> list[Memory]:
        """Devuelve memorias de un tipo específico ordenadas por importancia."""
        try:
            with db.connection() as conn:
                rows = conn.execute(
                    """
                    SELECT * FROM memories
                    WHERE type=?
                    ORDER BY importance DESC, confidence DESC
                    LIMIT ?
                    """,
                    (type.value, limit),
                ).fetchall()

                mems = [self._row_to_memory(r) for r in rows]
                if solo_vigentes:
                    mems = [m for m in mems if m.is_valid]
                return mems

        except Exception as e:
            logger.error("Error obteniendo memorias por tipo '%s': %s", type, e)
            return []

    def obtener_por_id(self, memory_id: int) -> Optional[Memory]:
        """Devuelve una memoria por ID."""
        try:
            with db.connection() as conn:
                row = conn.execute(
                    "SELECT * FROM memories WHERE id=?", (memory_id,)
                ).fetchone()
                return self._row_to_memory(row) if row else None
        except Exception as e:
            logger.error("Error obteniendo memoria %d: %s", memory_id, e)
            return None

    # ─────────────────────────────────────────────────────────────────────────
    # ACTUALIZAR / INVALIDAR
    # ─────────────────────────────────────────────────────────────────────────

    def actualizar(
        self,
        memory_id: int,
        content: str | None = None,
        importance: float | None = None,
        confidence: float | None = None,
    ) -> bool:
        """Actualiza el contenido o metadatos de una memoria existente."""
        try:
            now = datetime.now(timezone.utc).isoformat()
            with db.connection() as conn:
                if content is not None:
                    conn.execute(
                        "UPDATE memories SET content=?, updated_at=? WHERE id=?",
                        (content, now, memory_id),
                    )
                if importance is not None:
                    conn.execute(
                        "UPDATE memories SET importance=?, updated_at=? WHERE id=?",
                        (importance, now, memory_id),
                    )
                if confidence is not None:
                    conn.execute(
                        "UPDATE memories SET confidence=?, updated_at=? WHERE id=?",
                        (confidence, now, memory_id),
                    )
            return True
        except Exception as e:
            logger.error("Error actualizando memoria %d: %s", memory_id, e)
            return False

    def olvidar(self, memory_id: int) -> bool:
        """
        'Olvida' una memoria marcándola como expirada (valid_until = ahora).
        No la elimina — mantiene el historial.
        """
        try:
            now = datetime.now(timezone.utc).isoformat()
            with db.connection() as conn:
                conn.execute(
                    "UPDATE memories SET valid_until=?, updated_at=? WHERE id=?",
                    (now, now, memory_id),
                )
            logger.info("Memoria %d invalidada (olvidada).", memory_id)
            return True
        except Exception as e:
            logger.error("Error invalidando memoria %d: %s", memory_id, e)
            return False

    # ─────────────────────────────────────────────────────────────────────────
    # API LEGACY (compatible con nucleo/memoria.py original)
    # ─────────────────────────────────────────────────────────────────────────

    def guardar_interaccion(
        self, texto: str, intencion: str = "", resultado: str = ""
    ) -> None:
        """Registra una interacción en la tabla historial (API legacy)."""
        try:
            with db.connection() as conn:
                conn.execute(
                    "INSERT INTO historial (timestamp, texto, intencion, resultado) VALUES (?, ?, ?, ?)",
                    (datetime.now(timezone.utc).isoformat(), texto, intencion, resultado),
                )
                # Rotar historial si supera el máximo
                from config import HISTORIAL_MAX_ROWS
                conn.execute(
                    f"DELETE FROM historial WHERE id NOT IN "
                    f"(SELECT id FROM historial ORDER BY id DESC LIMIT {HISTORIAL_MAX_ROWS})"
                )
        except Exception as e:
            logger.error("Error guardando interacción: %s", e)

    def obtener_historial_reciente(self, n: int = 10) -> list[EntradaHistorial]:
        """Devuelve las últimas N interacciones (API legacy)."""
        try:
            with db.connection() as conn:
                rows = conn.execute(
                    "SELECT id, timestamp, texto, intencion, resultado "
                    "FROM historial ORDER BY id DESC LIMIT ?",
                    (n,),
                ).fetchall()
                return [
                    EntradaHistorial(
                        id=r["id"],
                        timestamp=r["timestamp"],
                        texto_usuario=r["texto"],
                        intencion=r["intencion"],
                        resultado=r["resultado"],
                    )
                    for r in rows
                ]
        except Exception as e:
            logger.error("Error leyendo historial: %s", e)
            return []

    def guardar_preferencia(self, clave: str, valor: str) -> None:
        """Guarda preferencia simple (API legacy)."""
        try:
            with db.connection() as conn:
                conn.execute(
                    "INSERT OR REPLACE INTO preferencias (clave, valor) VALUES (?, ?)",
                    (clave, str(valor)),
                )
        except Exception as e:
            logger.error("Error guardando preferencia '%s': %s", clave, e)

    def obtener_preferencia(self, clave: str, default: str = "") -> str:
        """Obtiene preferencia simple (API legacy)."""
        try:
            with db.connection() as conn:
                row = conn.execute(
                    "SELECT valor FROM preferencias WHERE clave=?", (clave,)
                ).fetchone()
                return row["valor"] if row else default
        except Exception as e:
            logger.error("Error leyendo preferencia '%s': %s", clave, e)
            return default

    def registrar_alias(self, alias: str, comando: str) -> None:
        """Registra alias (API legacy)."""
        try:
            with db.connection() as conn:
                conn.execute(
                    "INSERT OR REPLACE INTO alias (alias, comando, creado_en) VALUES (?, ?, ?)",
                    (alias.lower().strip(), comando, datetime.now(timezone.utc).isoformat()),
                )
        except Exception as e:
            logger.error("Error registrando alias: %s", e)

    def resolver_alias(self, texto: str) -> Optional[str]:
        """Resuelve alias (API legacy)."""
        try:
            with db.connection() as conn:
                row = conn.execute(
                    "SELECT comando FROM alias WHERE alias=?",
                    (texto.lower().strip(),),
                ).fetchone()
                return row["comando"] if row else None
        except Exception as e:
            logger.error("Error resolviendo alias: %s", e)
            return None

    def registrar_app_usada(self, nombre_app: str) -> None:
        """Registra uso de app (API legacy)."""
        try:
            with db.connection() as conn:
                conn.execute(
                    "INSERT INTO apps_recientes (nombre, veces, ultima_vez) VALUES (?, 1, ?) "
                    "ON CONFLICT(nombre) DO UPDATE SET veces=veces+1, ultima_vez=excluded.ultima_vez",
                    (nombre_app.lower(), datetime.now(timezone.utc).isoformat()),
                )
        except Exception as e:
            logger.error("Error registrando app: %s", e)

    def obtener_ultima_app(self) -> Optional[str]:
        """Devuelve la última app usada (API legacy)."""
        try:
            with db.connection() as conn:
                row = conn.execute(
                    "SELECT nombre FROM apps_recientes ORDER BY ultima_vez DESC LIMIT 1"
                ).fetchone()
                return row["nombre"] if row else None
        except Exception as e:
            logger.error("Error obteniendo última app: %s", e)
            return None

    def registrar_proyecto(self, nombre: str, ruta: str) -> None:
        """Registra proyecto (API legacy)."""
        try:
            with db.connection() as conn:
                conn.execute(
                    "INSERT OR REPLACE INTO proyectos (nombre, ruta, ultima_vez) VALUES (?, ?, ?)",
                    (nombre.lower(), ruta, datetime.now(timezone.utc).isoformat()),
                )
        except Exception as e:
            logger.error("Error registrando proyecto: %s", e)

    def obtener_ultimo_proyecto(self) -> Optional[Proyecto]:
        """Devuelve el último proyecto (API legacy)."""
        try:
            with db.connection() as conn:
                row = conn.execute(
                    "SELECT nombre, ruta, ultima_vez FROM proyectos ORDER BY ultima_vez DESC LIMIT 1"
                ).fetchone()
                return (
                    Proyecto(nombre=row["nombre"], ruta=row["ruta"], ultima_vez=row["ultima_vez"])
                    if row else None
                )
        except Exception as e:
            logger.error("Error obteniendo último proyecto: %s", e)
            return None

    def listar_alias(self) -> list[dict]:
        """Lista todos los alias (API legacy)."""
        try:
            with db.connection() as conn:
                rows = conn.execute("SELECT alias, comando FROM alias").fetchall()
                return [{"alias": r["alias"], "comando": r["comando"]} for r in rows]
        except Exception:
            return []

    def obtener_apps_frecuentes(self, n: int = 5) -> list[str]:
        """Devuelve las N apps más usadas (API legacy)."""
        try:
            with db.connection() as conn:
                rows = conn.execute(
                    "SELECT nombre FROM apps_recientes ORDER BY veces DESC LIMIT ?", (n,)
                ).fetchall()
                return [r["nombre"] for r in rows]
        except Exception:
            return []

    # ─────────────────────────────────────────────────────────────────────────
    # HELPERS INTERNOS
    # ─────────────────────────────────────────────────────────────────────────

    def _normalizar_clave(self, texto: str) -> str:
        """Normaliza una clave para búsqueda y deduplicación."""
        return re.sub(r"\s+", " ", texto.lower().strip())

    def _invalidar_contradicciones(
        self, type: MemoryType, normalized_key: str, now: str
    ) -> None:
        """
        Invalida memorias anteriores con la misma clave y tipo,
        marcándolas con valid_until=now en lugar de eliminarlas.
        """
        if not normalized_key:
            return
        try:
            with db.connection() as conn:
                conn.execute(
                    """
                    UPDATE memories
                    SET valid_until=?, updated_at=?
                    WHERE type=? AND normalized_key=? AND valid_until IS NULL
                    """,
                    (now, now, type.value, normalized_key),
                )
        except Exception as e:
            logger.debug("Error invalidando contradicciones: %s", e)

    def _marcar_acceso(self, conn, memory_id: int) -> None:
        """Actualiza el timestamp y contador de acceso de una memoria."""
        try:
            now = datetime.now(timezone.utc).isoformat()
            conn.execute(
                "UPDATE memories SET last_accessed_at=?, access_count=access_count+1 WHERE id=?",
                (now, memory_id),
            )
        except Exception:
            pass

    def _row_to_memory(self, row) -> Memory:
        """Convierte una fila SQLite en un objeto Memory."""
        return Memory(
            id=row["id"],
            type=MemoryType(row["type"]),
            subject=row["subject"] or "",
            content=row["content"],
            normalized_key=row["normalized_key"] or "",
            importance=row["importance"],
            confidence=row["confidence"],
            source=row["source"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
            last_accessed_at=row["last_accessed_at"],
            access_count=row["access_count"],
            valid_from=row["valid_from"],
            valid_until=row["valid_until"],
            metadata=json.loads(row["metadata_json"] or "{}"),
        )

    def estadisticas(self) -> dict:
        """Devuelve estadísticas del memory engine (para diagnóstico/UI)."""
        try:
            with db.connection() as conn:
                total = conn.execute(
                    "SELECT COUNT(*) FROM memories WHERE valid_until IS NULL"
                ).fetchone()[0]
                por_tipo = conn.execute(
                    "SELECT type, COUNT(*) as n FROM memories WHERE valid_until IS NULL GROUP BY type"
                ).fetchall()
                return {
                    "total_vigentes": total,
                    "por_tipo": {r["type"]: r["n"] for r in por_tipo},
                }
        except Exception as e:
            return {"error": str(e)}


# ─────────────────────────────────────────────────────────────────────────────
# INSTANCIA SINGLETON
# ─────────────────────────────────────────────────────────────────────────────

memory_engine = MemoryEngine()
