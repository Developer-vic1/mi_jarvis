"""
tests/knowledge/test_basic_facts.py — Pruebas unitarias para BasicFacts (conocimiento determinista offline).
"""

import pytest

from nucleo.knowledge.basic_facts import BasicFacts


@pytest.fixture
def facts() -> BasicFacts:
    return BasicFacts()


class TestBasicFacts:
    def test_capital_japon(self, facts):
        res = facts.query("¿Cuál es la capital de Japón?")
        assert res.found is True
        assert "Tokio" in res.answer

    def test_capital_argentina(self, facts):
        res = facts.query("capital de Argentina")
        assert res.found is True
        assert "Buenos Aires" in res.answer

    def test_capital_francia(self, facts):
        res = facts.query("dime cuál es la capital de Francia")
        assert res.found is True
        assert "París" in res.answer

    def test_conversion_metros_en_kilometro(self, facts):
        res = facts.query("cuántos metros tiene un kilómetro")
        assert res.found is True
        assert "1.000 metros" in res.answer

    def test_conversion_gramos_en_kilo(self, facts):
        res = facts.query("cuántos gramos tiene un kilo")
        assert res.found is True
        assert "1.000 gramos" in res.answer

    def test_conversion_segundos_en_minuto(self, facts):
        res = facts.query("cuántos segundos tiene un minuto")
        assert res.found is True
        assert "60 segundos" in res.answer

    def test_pregunta_desconocida_retorna_false(self, facts):
        res = facts.query("cuál es la teoría de la relatividad general")
        assert res.found is False

    def test_metadata_registro(self, facts):
        assert facts.metadata["name"] == "jarvis_basic_facts"
        assert facts.metadata["version"] == "1.0.0"
        assert "public domain" in facts.metadata["source"].lower()
