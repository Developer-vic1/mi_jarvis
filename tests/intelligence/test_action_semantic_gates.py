"""
tests/intelligence/test_action_semantic_gates.py — Pruebas de regresión para compuertas semánticas de acción en dos fases.
"""

from __future__ import annotations

import pytest
from nucleo.intelligence.router import intelligence_router
from nucleo.intelligence.types import RouteType


def test_clima_does_not_restart_system():
    """'clima' jamás debe reiniciar el sistema."""
    res = intelligence_router.route("clima")
    assert res.intent != "LINUX_REINICIAR"
    assert res.intent != "LINUX_APAGAR"


def test_argentina_does_not_open_integrador():
    """'argentina' o 'capital de argentina' jamás debe abrir el integrador."""
    res1 = intelligence_router.route("argentina")
    assert res1.intent != "ABRIR_INTEGRADOR"

    res2 = intelligence_router.route("capital de argentina")
    assert res2.intent != "ABRIR_INTEGRADOR"


def test_deportividad_does_not_open_app():
    """'deportividad' aislada no debe abrir ninguna aplicación."""
    res = intelligence_router.route("deportividad")
    assert res.intent != "ABRIR_APP"
    assert res.route_type != RouteType.TOOL


def test_bateria_does_not_close_app():
    """'bateria' aislada no debe cerrar aplicaciones."""
    res = intelligence_router.route("bateria")
    assert res.intent != "CERRAR_APP"


def test_raiz_does_not_trigger_linux_ram():
    """'raiz' o 'raiz cuadrada' no debe disparar reporte de memoria RAM."""
    res = intelligence_router.route("raiz")
    assert res.intent != "LINUX_RAM"


def test_integral_de_x_does_not_open_integrador():
    """'integral de x' no debe abrir el proyecto integrador."""
    res = intelligence_router.route("integral de x")
    assert res.intent != "ABRIR_INTEGRADOR"


def test_esta_despierto_does_not_calculate():
    """'esta despierto' debe enrutar a SOCIAL y nunca a cálculo o tool."""
    res = intelligence_router.route("esta despierto")
    assert res.route_type == RouteType.SOCIAL
    assert res.intent != "CALCULAR"
    assert "Para usted, señor, siempre." in res.direct_response


def test_isolated_app_name_does_not_open_app():
    """'firefox' o 'pgadmin' aislados sin verbo de acción no deben abrir app."""
    res1 = intelligence_router.route("firefox")
    assert res1.route_type != RouteType.TOOL

    res2 = intelligence_router.route("pgadmin")
    assert res2.route_type != RouteType.TOOL


def test_explicit_action_verbs_trigger_tools():
    """'abre firefox', 'cierra firefox', 'abre pgadmin' sí deben ser reconocidos como TOOL."""
    res1 = intelligence_router.route("abre firefox")
    assert res1.route_type == RouteType.TOOL
    assert res1.intent == "ABRIR_APP"

    res2 = intelligence_router.route("cierra firefox")
    assert res2.route_type == RouteType.TOOL
    assert res2.intent == "CERRAR_APP"


def test_pon_un_ejemplo_is_conversational_not_tool():
    """'pon un ejemplo' debe ser conversacional hacia LLM, no una acción de sistema."""
    res = intelligence_router.route("pon un ejemplo de recursividad")
    assert res.route_type == RouteType.CONVERSATION
    assert res.intent != "ABRIR_APP"


def test_busca_informacion_vs_busca_archivo():
    """'busca información de Japón' es conocimiento/conversación, no búsqueda de archivos."""
    res1 = intelligence_router.route("busca informacion sobre Japon")
    assert res1.intent != "BUSCAR_ARCHIVO"

    res2 = intelligence_router.route("busca archivo notas.txt")
    assert res2.route_type == RouteType.TOOL
    assert res2.intent == "BUSCAR_ARCHIVO"
