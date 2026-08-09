"""
nucleo/memoria/__init__.py — Paquete de memoria persistente de JARVIS v2.

Exporta la API pública del memory engine manteniendo compatibilidad
total con el código existente que importa desde nucleo.memoria.
"""

from __future__ import annotations

from nucleo.memoria.memory_engine import memory_engine
from nucleo.memoria.models import (
    Memory, MemoryType, MemorySource, MemoryCandidate,
    ActionRecord, Procedure, WakeWordModel, AudioSample,
    CalibrationProfile, EntradaHistorial, Proyecto,
)
from nucleo.memoria.action_memory import action_memory
from nucleo.memoria.database import db
from nucleo.memoria.backup import backup_service
from typing import Optional


# ─────────────────────────────────────────────────────────────────────────────
# API FUNCIONAL — compatibilidad total con nucleo/memoria.py original
# ─────────────────────────────────────────────────────────────────────────────

def guardar_interaccion(texto: str, intencion: str = "", resultado: str = "") -> None:
    """Registra una interacción en el historial."""
    memory_engine.guardar_interaccion(texto, intencion, resultado)


def obtener_ultima_app() -> Optional[str]:
    """Devuelve la última app usada."""
    return memory_engine.obtener_ultima_app()


def obtener_ultimo_proyecto() -> Optional[Proyecto]:
    """Devuelve el último proyecto registrado."""
    return memory_engine.obtener_ultimo_proyecto()


def guardar_preferencia(clave: str, valor: str) -> None:
    """Guarda una preferencia del usuario."""
    memory_engine.guardar_preferencia(clave, valor)


def obtener_preferencia(clave: str, default: str = "") -> str:
    """Obtiene una preferencia del usuario."""
    return memory_engine.obtener_preferencia(clave, default)


def registrar_alias(alias: str, comando: str) -> None:
    """Registra un alias personalizado."""
    memory_engine.registrar_alias(alias, comando)


def resolver_alias(texto: str) -> Optional[str]:
    """Resuelve un alias a su comando real."""
    return memory_engine.resolver_alias(texto)


def registrar_app_usada(nombre: str) -> None:
    """Registra uso de una aplicación."""
    memory_engine.registrar_app_usada(nombre)


def registrar_proyecto(nombre: str, ruta: str) -> None:
    """Registra un proyecto."""
    memory_engine.registrar_proyecto(nombre, ruta)


__all__ = [
    # Singletons
    "memory_engine",
    "action_memory",
    "db",
    "backup_service",
    # Models
    "Memory",
    "MemoryType",
    "MemorySource",
    "MemoryCandidate",
    "ActionRecord",
    "Procedure",
    "WakeWordModel",
    "AudioSample",
    "CalibrationProfile",
    "EntradaHistorial",
    "Proyecto",
    # API funcional legacy
    "guardar_interaccion",
    "obtener_ultima_app",
    "obtener_ultimo_proyecto",
    "guardar_preferencia",
    "obtener_preferencia",
    "registrar_alias",
    "resolver_alias",
    "registrar_app_usada",
    "registrar_proyecto",
]
