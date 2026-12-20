"""
plugins/definiciones.py — Plugin de definiciones del diccionario.

Usa la API pública de dictionaryapi.dev para obtener definiciones en español.
Fallback a wiktionary si la primera API falla.
"""

import logging
from typing import Optional

import plugins

logger = logging.getLogger("jarvis.definiciones")

API_URL = "https://api.dictionaryapi.dev/api/v2/entries/es/{palabra}"
API_WIKTIONARY = "https://es.wiktionary.org/api/rest_v1/page/definition/{palabra}"
TIMEOUT_API = 6  # segundos


def _buscar_dictionaryapi(palabra: str) -> Optional[str]:
    """
    Consulta dictionaryapi.dev para obtener la definición en español.

    Args:
        palabra: Palabra a definir.

    Returns:
        Definición encontrada o None.
    """
    import requests

    try:
        resp = requests.get(
            API_URL.format(palabra=palabra.lower()),
            timeout=TIMEOUT_API,
            headers={"Accept": "application/json"},
        )
        if resp.status_code != 200:
            return None

        data = resp.json()
        if isinstance(data, list) and data:
            meanings = data[0].get("meanings", [])
            for meaning in meanings:
                defs = meaning.get("definitions", [])
                if defs:
                    definicion = defs[0].get("definition", "")
                    ejemplo = defs[0].get("example", "")
                    resultado = definicion
                    if ejemplo:
                        resultado += f" Ejemplo: '{ejemplo}'."
                    return resultado
    except requests.RequestException as e:
        logger.warning("Error en dictionaryapi: %s", e)
    except Exception as e:
        logger.error("Error inesperado en definiciones: %s", e)
    return None


def _buscar_wiktionary(palabra: str) -> Optional[str]:
    """
    Consulta la API de Wiktionary en español como fallback.

    Args:
        palabra: Palabra a definir.

    Returns:
        Definición encontrada o None.
    """
    import requests

    try:
        resp = requests.get(
            API_WIKTIONARY.format(palabra=palabra.lower()),
            timeout=TIMEOUT_API,
        )
        if resp.status_code != 200:
            return None

        data = resp.json()
        for parte_oracion, definiciones in data.items():
            if isinstance(definiciones, list) and definiciones:
                primera = definiciones[0]
                if isinstance(primera, dict):
                    definicion = primera.get("definition", "")
                    if definicion:
                        # Limpiar HTML básico
                        import re
                        definicion = re.sub(r"<[^>]+>", "", definicion).strip()
                        return definicion
    except requests.RequestException as e:
        logger.warning("Error en Wiktionary: %s", e)
    except Exception as e:
        logger.error("Error inesperado en Wiktionary: %s", e)
    return None


def _buscar_pydictionary(palabra: str) -> Optional[str]:
    """
    Consulta la librería de Python PyDictionary como fallback.

    Args:
        palabra: Palabra a definir.

    Returns:
        Definición o None.
    """
    try:
        from PyDictionary import PyDictionary
        dictionary = PyDictionary()
        meaning = dictionary.meaning(palabra)
        if meaning:
            partes = []
            for pos, defs in meaning.items():
                if defs:
                    partes.append(f"{pos}: {defs[0]}")
            if partes:
                return ". ".join(partes)
    except Exception as e:
        logger.debug("Error en PyDictionary: %s", e)
    return None


class PluginDefiniciones(plugins.BasePlugin):
    """Plugin de definiciones usando PyDictionary y diccionarios libres."""

    def __init__(self) -> None:
        super().__init__(
            nombre="definiciones",
            intenciones=["DEFINIR"],
            descripcion=(
                "Define palabras usando librería PyDictionary y diccionarios en línea. "
                "Ej: '¿qué significa algoritmo?', 'define resiliencia'."
            ),
            categoria="Información",
        )

    def manejar(self, intencion: str, entidades: dict, contexto: dict) -> str:
        palabra = entidades.get("palabra", "").strip()

        if not palabra:
            return "¿Qué palabra deseas que defina?"

        # Limpiar artículos y partículas comunes
        import re
        palabra = re.sub(r"^(la\s+|el\s+|los\s+|las\s+|un\s+|una\s+)", "", palabra).strip()

        logger.info("Buscando definición de: '%s'", palabra)

        # 1. Intentar primera API
        definicion = _buscar_dictionaryapi(palabra)

        # 2. Fallback a Wiktionary
        if not definicion:
            definicion = _buscar_wiktionary(palabra)

        # 3. Fallback a librería PyDictionary
        if not definicion:
            definicion = _buscar_pydictionary(palabra)

        if definicion:
            return f"Señor, la definición de {palabra} es: {definicion}"
        else:
            return (
                f"No he localizado una definición para '{palabra}'. "
                f"¿Desea que la busque en la web, señor?"
            )


plugins.registrar(PluginDefiniciones())
