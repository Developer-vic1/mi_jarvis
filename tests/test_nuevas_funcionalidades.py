"""
tests/test_nuevas_funcionalidades.py — Pruebas unitarias para las nuevas capacidades de JARVIS.

Pruebas incluidas:
1. Interrupción instantánea TTS (Barge-in).
2. Gestor de conversaciones multi-turno y parámetros pendientes.
3. Timeout conversacional de 5 segundos y cancelación.
4. Saludo dinámico con hora, fecha y clima.
5. Aislamiento de audio y selección de micrófono físico.
6. Consulta de definiciones con PyDictionary.
"""

import time
import pytest
from unittest.mock import MagicMock, patch

from eventos.bus import bus, Eventos
from nucleo.voz import interrumpir_tts, generar_saludo_dinamico
from nucleo.conversacion import gestor_conversacion, GestorConversacion
from nucleo.audio_security import gestor_audio_security
from servicios.clima import obtener_clima_actual


def test_barge_in_interrupcion_tts():
    """Verifica que interrumpir_tts detiene el habla y emite los eventos requeridos."""
    eventos_recibidos = []
    
    def _cb(ev, d):
        eventos_recibidos.append(ev)

    bus.suscribir(Eventos.VOICE_INTERRUPTED, _cb)
    bus.suscribir(Eventos.FIN_HABLA, _cb)

    interrumpir_tts()

    assert Eventos.VOICE_INTERRUPTED in eventos_recibidos
    assert Eventos.FIN_HABLA in eventos_recibidos


def test_gestor_conversacion_multi_turno():
    """Verifica el flujo conversacional multi-turno con parámetros pendientes."""
    gc = GestorConversacion()
    gc.limpiar()

    gc.registrar_pregunta(
        intencion="CREAR_CARPETA",
        parametro_faltante="nombre",
        pregunta="¿Qué nombre desea para la carpeta?",
        entidades_existentes={}
    )

    assert gc.hay_conversacion_pendiente is True
    assert gc.intencion_pendiente == "CREAR_CARPETA"
    assert gc.parametro_pendiente == "nombre"

    intencion, entidades = gc.resolver_respuesta("Universidad")

    assert intencion == "CREAR_CARPETA"
    assert entidades == {"nombre": "Universidad"}
    assert gc.hay_conversacion_pendiente is False


def test_gestor_conversacion_cancelacion():
    """Verifica la cancelación explícita de una conversación pendiente."""
    gc = GestorConversacion()
    gc.limpiar()

    gc.registrar_pregunta(
        intencion="CREAR_CARPETA",
        parametro_faltante="nombre",
        pregunta="¿Qué nombre desea?",
    )
    assert gc.hay_conversacion_pendiente is True

    gc.cancelar()

    assert gc.hay_conversacion_pendiente is False
    assert gc.intencion_pendiente is None


def test_gestor_conversacion_timeout():
    """Verifica el timeout de 5 segundos para respuestas del usuario."""
    gc = GestorConversacion()
    gc.limpiar()

    gc.registrar_pregunta(
        intencion="CREAR_CARPETA",
        parametro_faltante="nombre",
        pregunta="¿Qué nombre desea?",
    )
    
    # Simular paso del tiempo > 5s
    gc._timestamp_pregunta = time.time() - 6.0

    assert gc.verificar_timeout() is True
    assert gc.hay_conversacion_pendiente is False


def test_saludo_dinamico():
    """Verifica la generación de saludos dinámicos contextualizados."""
    # Con clima
    saludo_con_clima = generar_saludo_dinamico((18.5, "despejado y agradable"))
    assert "señor" in saludo_con_clima
    assert "18 grados" in saludo_con_clima
    assert "despejado y agradable" in saludo_con_clima

    # Sin clima (fallback elegante)
    saludo_sin_clima = generar_saludo_dinamico(None)
    assert "señor" in saludo_sin_clima
    assert "No pude consultar el clima" in saludo_sin_clima


def test_audio_security_bloqueo_monitores():
    """Verifica que los monitores de salida del sistema sean estrictamente bloqueados."""
    dev_monitor = gestor_audio_security.clasificar_dispositivo(
        index=0,
        nombre="Monitor of Built-in Audio Analog Stereo",
        max_inputs=2,
        max_outputs=0,
    )
    assert dev_monitor.tipo == "SYSTEM_MONITOR_BLOCKED"

    dev_mic = gestor_audio_security.clasificar_dispositivo(
        index=1,
        nombre="USB Composite Device: Audio Microphone",
        max_inputs=1,
        max_outputs=0,
    )
    assert dev_mic.tipo == "INPUT_PHYSICAL"


def test_definiciones_plugin():
    """Verifica la consulta de definiciones con el plugin de definiciones."""
    from plugins.definiciones import PluginDefiniciones
    plugin = PluginDefiniciones()
    
    res = plugin.manejar("DEFINIR", {"palabra": "computadora"}, {})
    assert "computadora" in res.lower()
