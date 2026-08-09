"""
servicios/clima.py — Servicio de consulta meteorológica asíncrona para Jarvis.

Responsabilidades:
- Consultar el clima actual de forma asíncrona sin bloquear el inicio ni la UI.
- Soportar fallback elegante si no hay conexión a internet o el servicio no responde.
- Formatear el reporte de clima en lenguaje natural sofisticado.
"""

import logging
import threading
import time
import requests
from typing import Callable, Optional, Tuple

logger = logging.getLogger("jarvis.servicios.clima")

# Coordenadas por defecto (La Paz, Bolivia: -16.5, -68.15)
LATITUD_DEFAULT = -16.5
LONGITUD_DEFAULT = -68.15
CIUDAD_DEFAULT = "La Paz"


def obtener_clima_actual(timeout: float = 2.0) -> Optional[Tuple[float, str]]:
    """
    Obtiene la temperatura y la descripción del clima actual vía Open-Meteo API.

    Args:
        timeout: Tiempo máximo de espera en segundos.

    Returns:
        Tupla (temperatura_celsius, descripcion_clima) o None en caso de fallo.
    """
    try:
        url = (
            f"https://api.open-meteo.com/v1/forecast?"
            f"latitude={LATITUD_DEFAULT}&longitude={LONGITUD_DEFAULT}&current_weather=true"
        )
        resp = requests.get(url, timeout=timeout)
        if resp.status_code == 200:
            data = resp.json()
            curr = data.get("current_weather", {})
            temp = curr.get("temperature", 15.0)
            code = curr.get("weathercode", 0)

            # Mapeo de códigos de clima WMO
            descripciones = {
                0: "despejado y agradable",
                1: "ligeramente nublado",
                2: "parcialmente nublado",
                3: "cubierto",
                45: "con niebla",
                51: "con llovizna ligera",
                61: "con lluvia moderada",
                71: "con nieve ligera",
                80: "con chubascos",
                95: "con tormenta eléctrica",
            }
            desc = descripciones.get(code, "agradable")
            logger.info("Clima obtenido: %.1f°C (%s)", temp, desc)
            return temp, desc
    except Exception as e:
        logger.debug("No se pudo obtener el clima: %s", e)
    return None


def obtener_clima_async(callback: Callable[[Optional[Tuple[float, str]]], None], timeout: float = 2.0) -> None:
    """
    Ejecuta la consulta de clima en un hilo secundario y llama al callback con el resultado.
    """
    def _worker() -> None:
        res = obtener_clima_actual(timeout=timeout)
        try:
            callback(res)
        except Exception as e:
            logger.error("Error en callback de clima: %s", e)

    threading.Thread(target=_worker, daemon=True, name="ClimaWorker").start()
