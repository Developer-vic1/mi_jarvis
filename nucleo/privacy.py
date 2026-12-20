"""Minimize operational logs and redact user-visible replies crossing IPC."""
import logging
import re

_SECRET = re.compile(
    r"(?i)\b(?:api[_ -]?key|access[_ -]?token|token|password|contraseña|clave privada|secreto)"
    r"\s*[:=]\s*(?:\"[^\"\r\n]*\"|'[^'\r\n]*'|[^\s,;]+)"
    r"|\bBearer[ \t]+[A-Za-z0-9_.~+/=-]+"
)
_PATH = re.compile(r"(?i)(?:[A-Z]:[\\/]|\\\\|/(?:home|Users|root|tmp|var|etc|mnt)/)[^\s<>\"']+")


def redact(value: str) -> str:
    if _PATH.search(value):
        return "[contenido con ruta local]"
    return _SECRET.sub("[dato privado]", value)


class PrivateLogFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        return redact(super().format(record))
