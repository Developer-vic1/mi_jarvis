"""
nucleo/knowledge/__init__.py — Capa de conocimiento determinista y motor matemático de JARVIS.
"""

from __future__ import annotations

from nucleo.knowledge.math_engine import MathEngine, math_engine, MathResult
from nucleo.knowledge.basic_facts import BasicFacts, basic_facts, FactResult

__all__ = [
    "MathEngine",
    "math_engine",
    "MathResult",
    "BasicFacts",
    "basic_facts",
    "FactResult",
]
