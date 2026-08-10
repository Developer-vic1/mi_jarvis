"""
tests/knowledge/test_math_continuation.py — Tests de detección de expresiones matemáticas incompletas.
"""

from __future__ import annotations

import pytest
from nucleo.knowledge.math_engine import math_engine


@pytest.mark.parametrize("query", [
    "cuánto es 5 más",
    "x al cuadrado menos",
    "raíz cuadrada de",
    "17 por ciento de",
    "cuánto es",
])
def test_incomplete_math_query_detection(query: str):
    """Verifica que fragmentos matemáticos incompletos activen needs_more_input."""
    assert math_engine.is_incomplete_math_query(query) is True
    res = math_engine.evaluate(query)
    assert res.needs_more_input is True
    assert res.success is False
    assert "Continúe" in res.speech_text
