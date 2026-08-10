"""
tests/knowledge/test_math_engine.py — Suite de más de 20 pruebas para MathEngine (SymPy y seguridad).
"""

import pytest

from nucleo.knowledge.math_engine import MathEngine, MathResult


@pytest.fixture
def engine() -> MathEngine:
    return MathEngine(max_input_len=150, timeout_sec=2.0)


class TestMathEngineOperations:
    # ── Operaciones Aritméticas Básicas ───────────────────────────────────────
    def test_suma_simple(self, engine):
        res = engine.evaluate("cuánto es 2 más 2")
        assert res.success is True
        assert res.raw_result == 4.0
        assert "4" in res.speech_text

    def test_resta_simple(self, engine):
        res = engine.evaluate("100 menos 35")
        assert res.success is True
        assert res.raw_result == 65.0

    def test_multiplicacion_verbal(self, engine):
        res = engine.evaluate("25 por 8")
        assert res.success is True
        assert res.raw_result == 200.0

    def test_multiplicacion_multiplicado_por(self, engine):
        res = engine.evaluate("calcula 12 multiplicado por 12")
        assert res.success is True
        assert res.raw_result == 144.0

    def test_division_verbal(self, engine):
        res = engine.evaluate("150 dividido entre 3")
        assert res.success is True
        assert res.raw_result == 50.0

    def test_division_con_decimales(self, engine):
        res = engine.evaluate("10 entre 4")
        assert res.success is True
        assert abs(res.raw_result - 2.5) < 1e-6

    # ── Porcentajes ───────────────────────────────────────────────────────────
    def test_porcentaje_verbal(self, engine):
        res = engine.evaluate("17 por ciento de 850")
        assert res.success is True
        assert abs(res.raw_result - 144.5) < 1e-6

    def test_porcentaje_con_simbolo(self, engine):
        res = engine.evaluate("calcula 20% de 500")
        assert res.success is True
        assert res.raw_result == 100.0

    # ── Potencias y Raíces ───────────────────────────────────────────────────
    def test_al_cuadrado(self, engine):
        res = engine.evaluate("15 al cuadrado")
        assert res.success is True
        assert res.raw_result == 225.0

    def test_al_cubo(self, engine):
        res = engine.evaluate("5 al cubo")
        assert res.success is True
        assert res.raw_result == 125.0

    def test_potencia_arbitraria(self, engine):
        res = engine.evaluate("2 elevado a la 8")
        assert res.success is True
        assert res.raw_result == 256.0

    def test_raiz_cuadrada_verbal(self, engine):
        res = engine.evaluate("raíz cuadrada de 144")
        assert res.success is True
        assert res.raw_result == 12.0

    def test_raiz_cuadrada_decimal(self, engine):
        res = engine.evaluate("calcula raíz cuadrada de 2")
        assert res.success is True
        assert abs(res.raw_result - 1.41421356) < 1e-4

    # ── Operaciones Combinadas y Paréntesis ────────────────────────────────────
    def test_operacion_combinada(self, engine):
        res = engine.evaluate("calcula (10 + 5) * 4 - 20 / 2")
        assert res.success is True
        assert res.raw_result == 50.0

    def test_operacion_con_decimales_y_comas(self, engine):
        res = engine.evaluate("3,5 más 2,5")
        assert res.success is True
        assert res.raw_result == 6.0

    # ── Ecuaciones y Álgebra Simbólica ────────────────────────────────────────
    def test_ecuacion_lineal(self, engine):
        res = engine.evaluate("resuelve 2*x + 4 = 10")
        assert res.success is True
        assert res.is_equation is True
        assert res.raw_result == [3]
        assert "3" in res.speech_text

    def test_ecuacion_cuadratica(self, engine):
        res = engine.evaluate("resuelve x^2 - 5*x + 6 = 0")
        assert res.success is True
        assert res.is_equation is True
        assert set(res.raw_result) == {2, 3}
        assert "2" in res.speech_text and "3" in res.speech_text

    def test_despejar_ecuacion_con_texto(self, engine):
        res = engine.evaluate("despeja x en 3*x - 9 igual a 0")
        assert res.success is True
        assert res.raw_result == [3]

    def test_simplificacion_simbolica(self, engine):
        res = engine.evaluate("simplifica 2*x + 3*x - x")
        assert res.success is True
        assert str(res.raw_result) == "4*x"

    # ── Detección y Filtro de Expresiones ─────────────────────────────────────
    def test_is_math_query_true(self, engine):
        assert engine.is_math_query("cuánto es 5 más 5") is True
        assert engine.is_math_query("calcula 20 * 4") is True
        assert engine.is_math_query("resuelve 2x + 1 = 5") is True
        assert engine.is_math_query("15% de 80") is True

    def test_is_math_query_false(self, engine):
        assert engine.is_math_query("hola jarvis") is False
        assert engine.is_math_query("abre firefox") is False
        assert engine.is_math_query("qué hora es") is False

    # ── Seguridad y Límites de Cómputo ────────────────────────────────────────
    def test_seguridad_longitud_maxima(self, engine):
        expresion_larga = "1 + " * 80 + "1"
        res = engine.evaluate(expresion_larga)
        assert res.success is False
        assert "longitud máxima" in res.error_message.lower()

    def test_expresion_invalida(self, engine):
        res = engine.evaluate("calcula tres manzanas más dos peras")
        assert res.success is False
