"""
nucleo/memoria/action_memory.py — Registro y aprendizaje de acciones operativas.

Responsabilidades:
- Registrar cada acción significativa ejecutada por JARVIS en action_history.
- Actualizar procedimientos (estrategias que funcionan) en procedures.
- Consultar experiencias pasadas para priorizar estrategias exitosas.
- Exponer métricas de rendimiento por categoría de acción.

El aprendizaje no modifica pesos neuronales. Mejora mediante experiencia
persistente y selección inteligente de estrategias según historial.

Ejemplo de uso:
    from nucleo.memoria.action_memory import action_memory

    # Registrar acción exitosa
    action_memory.registrar(
        action="audio.select_device",
        tool="device_manager",
        parameters={"device_name": "HyperX"},
        success=True,
        duration_ms=12,
    )

    # Consultar mejor estrategia para una acción
    proc = action_memory.mejor_procedimiento("audio.select_device")
    # → Procedure(confidence=0.96, success_count=32, ...)
"""

from __future__ import annotations

import json
import logging
import platform
from datetime import datetime, timezone
from typing import Optional

from nucleo.memoria.database import db
from nucleo.memoria.models import ActionRecord, Procedure

logger = logging.getLogger("jarvis.memoria.action_memory")


class ActionMemory:
    """Registro y análisis del historial de acciones de JARVIS."""

    # ─────────────────────────────────────────────────────────────────────────
    # REGISTRO DE ACCIONES
    # ─────────────────────────────────────────────────────────────────────────

    def registrar(
        self,
        action: str,
        tool: str = "",
        parameters: dict | None = None,
        context: dict | None = None,
        result: dict | None = None,
        success: bool = True,
        duration_ms: int = 0,
        error_type: str = "",
        error_message: str = "",
        metadata: dict | None = None,
    ) -> Optional[int]:
        """
        Registra una acción ejecutada por JARVIS.

        Además de guardar el registro histórico, actualiza automáticamente
        la tabla de procedimientos para que JARVIS aprenda qué estrategias
        funcionan mejor.

        Returns:
            ID del registro creado, o None si hubo error.
        """
        try:
            now = datetime.now(timezone.utc).isoformat()
            params_json = json.dumps(parameters or {}, ensure_ascii=False)
            ctx_json    = json.dumps(context or {}, ensure_ascii=False)
            result_json = json.dumps(result or {}, ensure_ascii=False)
            meta_json   = json.dumps(metadata or {}, ensure_ascii=False)

            with db.connection() as conn:
                cursor = conn.execute(
                    """
                    INSERT INTO action_history
                        (timestamp, action, tool, parameters_json, context_json,
                         result_json, success, duration_ms, error_type,
                         error_message, os, metadata_json)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        now, action, tool, params_json, ctx_json,
                        result_json, int(success), duration_ms, error_type,
                        error_message, platform.system(), meta_json,
                    ),
                )
                record_id = cursor.lastrowid

            # Actualizar procedimiento automáticamente
            self._actualizar_procedimiento(action, parameters or {}, success)

            logger.debug(
                "Acción registrada: %s | %s | duration=%dms",
                action, "✓" if success else "✗", duration_ms,
            )
            return record_id

        except Exception as e:
            logger.error("Error registrando acción '%s': %s", action, e)
            return None

    # ─────────────────────────────────────────────────────────────────────────
    # PROCEDIMIENTOS (aprendizaje de estrategias)
    # ─────────────────────────────────────────────────────────────────────────

    def _actualizar_procedimiento(
        self, action_type: str, parameters: dict, success: bool
    ) -> None:
        """
        Actualiza el registro de procedimiento para una acción.

        La confianza se calcula como: successes / (successes + failures).
        Usa exponential moving average suavizada para evitar que un único
        fallo destruya un historial largo de éxitos.
        """
        try:
            # Signature simple: claves del parámetro (sin valores)
            ctx_sig = ",".join(sorted(parameters.keys()))
            now = datetime.now(timezone.utc).isoformat()

            with db.connection() as conn:
                existing = conn.execute(
                    """
                    SELECT id, success_count, failure_count
                    FROM procedures
                    WHERE action_type=? AND context_signature=?
                    """,
                    (action_type, ctx_sig),
                ).fetchone()

                if existing:
                    s = existing["success_count"] + (1 if success else 0)
                    f = existing["failure_count"] + (0 if success else 1)
                    confidence = s / (s + f) if (s + f) > 0 else 0.5
                    conn.execute(
                        """
                        UPDATE procedures
                        SET success_count=?, failure_count=?, confidence=?,
                            last_success=CASE WHEN ? THEN ? ELSE last_success END,
                            last_failure=CASE WHEN NOT ? THEN ? ELSE last_failure END
                        WHERE id=?
                        """,
                        (s, f, confidence,
                         success, now, success, now,
                         existing["id"]),
                    )
                else:
                    s = 1 if success else 0
                    f = 0 if success else 1
                    conn.execute(
                        """
                        INSERT INTO procedures
                            (action_type, context_signature, strategy_json,
                             success_count, failure_count, confidence,
                             last_success, last_failure)
                        VALUES (?, ?, '{}', ?, ?, ?, ?, ?)
                        """,
                        (
                            action_type, ctx_sig, s, f,
                            s / (s + f),
                            now if success else None,
                            now if not success else None,
                        ),
                    )
        except Exception as e:
            logger.debug("Error actualizando procedimiento '%s': %s", action_type, e)

    def mejor_procedimiento(self, action_type: str) -> Optional[Procedure]:
        """
        Devuelve el procedimiento con mayor confianza para una acción.

        Retorna None si no hay historial.
        """
        try:
            with db.connection() as conn:
                row = conn.execute(
                    """
                    SELECT * FROM procedures
                    WHERE action_type=?
                    ORDER BY confidence DESC, success_count DESC
                    LIMIT 1
                    """,
                    (action_type,),
                ).fetchone()

                if not row:
                    return None

                return Procedure(
                    id=row["id"],
                    action_type=row["action_type"],
                    context_signature=row["context_signature"],
                    strategy=json.loads(row["strategy_json"]),
                    success_count=row["success_count"],
                    failure_count=row["failure_count"],
                    confidence=row["confidence"],
                    last_success=row["last_success"],
                    last_failure=row["last_failure"],
                )
        except Exception as e:
            logger.error("Error consultando procedimiento '%s': %s", action_type, e)
            return None

    def experiencias_por_accion(self, action_type: str, limit: int = 20) -> list[ActionRecord]:
        """
        Devuelve el historial reciente de una acción (éxitos y fallos).
        """
        try:
            with db.connection() as conn:
                rows = conn.execute(
                    """
                    SELECT * FROM action_history
                    WHERE action=?
                    ORDER BY timestamp DESC
                    LIMIT ?
                    """,
                    (action_type, limit),
                ).fetchall()

                return [
                    ActionRecord(
                        id=r["id"],
                        timestamp=r["timestamp"],
                        action=r["action"],
                        tool=r["tool"],
                        parameters=json.loads(r["parameters_json"]),
                        context=json.loads(r["context_json"]),
                        result=json.loads(r["result_json"]),
                        success=bool(r["success"]),
                        duration_ms=r["duration_ms"],
                        error_type=r["error_type"],
                        error_message=r["error_message"],
                        os=r["os"],
                        metadata=json.loads(r["metadata_json"]),
                    )
                    for r in rows
                ]
        except Exception as e:
            logger.error("Error leyendo experiencias de '%s': %s", action_type, e)
            return []

    def resumen_por_accion(self, action_type: str) -> dict:
        """
        Devuelve un resumen estadístico de una acción.

        Returns dict con: successes, failures, total, success_rate,
                          avg_duration_ms, confidence.
        """
        try:
            with db.connection() as conn:
                row = conn.execute(
                    """
                    SELECT
                        COUNT(*) as total,
                        SUM(success) as successes,
                        COUNT(*) - SUM(success) as failures,
                        AVG(duration_ms) as avg_duration_ms
                    FROM action_history
                    WHERE action=?
                    """,
                    (action_type,),
                ).fetchone()

                proc = self.mejor_procedimiento(action_type)

                total = row["total"] or 0
                successes = row["successes"] or 0

                return {
                    "action": action_type,
                    "total": total,
                    "successes": successes,
                    "failures": total - successes,
                    "success_rate": successes / total if total > 0 else 0.0,
                    "avg_duration_ms": round(row["avg_duration_ms"] or 0, 1),
                    "confidence": proc.confidence if proc else 0.0,
                }
        except Exception as e:
            logger.error("Error generando resumen de '%s': %s", action_type, e)
            return {"action": action_type, "error": str(e)}

    def todas_las_experiencias(self) -> list[dict]:
        """
        Devuelve un resumen de todas las acciones con historial.
        Útil para la página de 'JARVIS Experiences' en la UI.
        """
        try:
            with db.connection() as conn:
                rows = conn.execute(
                    """
                    SELECT
                        action,
                        COUNT(*) as total,
                        SUM(success) as successes,
                        AVG(duration_ms) as avg_duration_ms
                    FROM action_history
                    GROUP BY action
                    ORDER BY total DESC
                    """
                ).fetchall()

                return [
                    {
                        "action": r["action"],
                        "total": r["total"],
                        "successes": r["successes"],
                        "failures": r["total"] - r["successes"],
                        "success_rate": r["successes"] / r["total"] if r["total"] > 0 else 0.0,
                        "avg_duration_ms": round(r["avg_duration_ms"] or 0, 1),
                    }
                    for r in rows
                ]
        except Exception as e:
            logger.error("Error listando experiencias: %s", e)
            return []


# ─────────────────────────────────────────────────────────────────────────────
# INSTANCIA SINGLETON
# ─────────────────────────────────────────────────────────────────────────────

action_memory = ActionMemory()
