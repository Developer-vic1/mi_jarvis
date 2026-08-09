"""
tests/test_wake_word_y_configuracion.py — Test de la wake word "Jarvis" y ventana de configuración GTK4.
"""

import pytest
import os
import sys

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE_DIR)

from nucleo.cerebro import _cerebro, EstadoJarvis
from nucleo.nlp import analizar
from config import WAKE_WORDS
from temas.gestor_temas import gestor_temas


def test_wake_word_pura_no_ejecuta_comando():
    """Verifica que decir únicamente 'Jarvis' no ejecute comandos ni abra proyectos."""
    from nucleo.conversacion import gestor_conversacion
    # Probar varias variantes de wake word
    for wake in ["Jarvis", "jarvis", "yarvis", "jarbi"]:
        gestor_conversacion.cancelar()
        _cerebro._desactivar_sesion()
        assert _cerebro.estado == EstadoJarvis.REPOSO

        respuesta = _cerebro.procesar(wake)
        # Debe pasar a estado ESCUCHANDO y NO ejecutar ningún comando ni abrir proyectos
        assert _cerebro.estado == EstadoJarvis.ESCUCHANDO
        assert respuesta is not None
        assert "capacidades principales" not in respuesta.lower()




def test_wake_word_con_comando_extrae_orden():
    """Verifica que decir 'Jarvis abre Firefox' extraiga la orden y la procese."""
    _cerebro._desactivar_sesion()
    tiene_wake, resto = _cerebro.analizar_wake_word("Jarvis abre Firefox")
    assert tiene_wake is True
    assert resto == "abre firefox"


def test_nlp_ignora_wake_word_aislada():
    """Verifica que el NLP rechace procesar la wake word aislada como intención o app."""
    resultado = analizar("jarvis")
    assert resultado.tiene_intencion is False
    assert resultado.intencion is None


def test_paletas_extendidas():
    """Verifica que las 11 paletas de colores estén correctamente registradas y activables."""
    temas = gestor_temas.listar_temas()
    assert len(temas) >= 11
    assert "jarvis_vaporwave" in temas
    assert "jarvis_deep_ocean" in temas
    assert "jarvis_purple_nebula" in temas
    assert "jarvis_sunset_gold" in temas
    assert "jarvis_synthwave" in temas

    # Probar cambio de tema
    assert gestor_temas.cambiar_tema("jarvis_vaporwave") is True
    assert gestor_temas.obtener_nombre() == "jarvis_vaporwave"
    # Restaurar tema original
    gestor_temas.cambiar_tema("jarvis_classic")
