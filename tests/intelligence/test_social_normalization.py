"""
tests/intelligence/test_social_normalization.py — Tests de normalización social y respuestas identitarias.
"""

from __future__ import annotations

import pytest
from nucleo.intelligence.router import intelligence_router
from nucleo.intelligence.types import RouteType


@pytest.mark.parametrize("phrase", [
    "estas despierto",
    "estás despierto",
    "esta despierto",
    "está despierto",
    "jarvis estas despierto",
    "jarvis estás despierto",
    "sigues despierto",
    "estas ahi",
    "estás ahí",
    "estas por ahi",
    "me escuchas",
    "me oyes",
    "puedes escucharme",
])
def test_identity_awake_variations(phrase: str):
    """Todas las variantes de despertar/escucha deben enrutar a SOCIAL con la respuesta identitaria."""
    res = intelligence_router.route(phrase)
    assert res.route_type == RouteType.SOCIAL
    assert res.direct_response == "Para usted, señor, siempre."
    assert res.intent != "CALCULAR"


@pytest.mark.parametrize("phrase", [
    "gracias jarvis",
    "muchas gracias",
    "muchisimas gracias",
    "te lo agradezco",
    "muy bien",
    "perfecto",
    "excelente",
])
def test_gratitude_variations(phrase: str):
    """Agradecimientos y confirmaciones de satisfacción deben enrutar a SOCIAL."""
    res = intelligence_router.route(phrase)
    assert res.route_type == RouteType.SOCIAL
    assert res.direct_response is not None
    assert len(res.direct_response) > 0


@pytest.mark.parametrize("phrase", [
    "hola jarvis",
    "buenos dias",
    "buenas tardes",
    "buenas noches",
    "saludos jarvis",
])
def test_greeting_variations(phrase: str):
    """Saludos deben enrutar a SOCIAL."""
    res = intelligence_router.route(phrase)
    assert res.route_type == RouteType.SOCIAL
    assert res.direct_response is not None
