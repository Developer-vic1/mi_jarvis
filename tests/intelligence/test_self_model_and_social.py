"""
tests/intelligence/test_self_model_and_social.py — Pruebas para SelfModel y SocialResponseEngine.
"""

import pytest

from nucleo.intelligence.self_model import SelfModel
from nucleo.intelligence.social_engine import SocialResponseEngine


class TestSelfModel:
    def test_is_self_query_true(self):
        sm = SelfModel()
        assert sm.is_self_query("¿Qué puedes hacer?") is True
        assert sm.is_self_query("¿Cuáles son tus habilidades?") is True
        assert sm.is_self_query("¿Qué modelo usas?") is True
        assert sm.is_self_query("¿Quién eres?") is True
        assert sm.is_self_query("¿Cuánta memoria RAM tienes?") is True

    def test_is_self_query_false(self):
        sm = SelfModel()
        assert sm.is_self_query("abre la terminal") is False
        assert sm.is_self_query("cuánto es 5 por 5") is False
        assert sm.is_self_query("capital de Alemania") is False

    def test_answers_contain_sir(self):
        sm = SelfModel()
        ans1 = sm.answer_self_query("quién eres")
        assert "señor" in ans1.lower()
        ans2 = sm.answer_self_query("qué puedes hacer")
        assert "señor" in ans2.lower()


class TestSocialEngine:
    def test_despierto(self):
        engine = SocialResponseEngine()
        assert engine.is_social_query("¿estás despierto?") is True
        assert engine.generate_response("¿estás despierto?") == "Para usted, señor, siempre."

    def test_gracias(self):
        engine = SocialResponseEngine()
        assert engine.is_social_query("muchas gracias") is True
        resp = engine.generate_response("muchas gracias")
        assert "señor" in resp.lower()

    def test_despedida(self):
        engine = SocialResponseEngine()
        assert engine.is_social_query("hasta luego") is True
        resp = engine.generate_response("hasta luego")
        assert "señor" in resp.lower()
