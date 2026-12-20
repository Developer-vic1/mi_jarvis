"""
plugins/datetime_info.py — Plugin de información de fecha y hora.

Responde preguntas sobre:
- Hora actual
- Fecha de hoy
- Día de la semana
- Mes actual
- Año actual
"""

import logging
from datetime import datetime

import plugins
from nucleo.tool_policy import ToolResult

logger = logging.getLogger("jarvis.datetime")

DIAS_SEMANA = [
    "lunes", "martes", "miércoles", "jueves",
    "viernes", "sábado", "domingo",
]

MESES = [
    "enero", "febrero", "marzo", "abril", "mayo", "junio",
    "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre",
]


class PluginDateTime(plugins.BasePlugin):
    """Plugin de información temporal: hora, fecha, día, mes y año."""

    def __init__(self) -> None:
        super().__init__(
            nombre="datetime",
            intenciones=["HORA", "FECHA", "DIA_SEMANA", "MES", "AÑO"],
            descripcion="Informa la hora, fecha, día de la semana, mes y año actuales.",
            categoria="Información",
        )

    def manejar(self, intencion: str, entidades: dict, contexto: dict) -> ToolResult:
        ahora = datetime.now()
        mes = MESES[ahora.month - 1]
        lecturas = {
            "HORA": f"Son las {ahora.strftime('%I:%M %p').lstrip('0')}.",
            "FECHA": f"Hoy es {ahora.day} de {mes} de {ahora.year}.",
            "DIA_SEMANA": f"Hoy es {DIAS_SEMANA[ahora.weekday()]}.",
            "MES": f"Estamos en {mes}.",
            "AÑO": f"Estamos en el año {ahora.year}.",
        }
        if intencion in lecturas:
            return ToolResult("succeeded", "local_clock_read", lecturas[intencion])
        return ToolResult("failed", "unknown_clock_query")


plugins.registrar(PluginDateTime())
