"""
nucleo/knowledge/math_engine.py — Motor matemático determinista con SymPy y protección de cómputo.
"""

from __future__ import annotations

import concurrent.futures
import logging
import re
import unicodedata
from dataclasses import dataclass
from typing import Any, Dict, Optional, Tuple

import math
import sympy
from sympy import symbols, sympify, solve, Eq, sqrt, sin, cos, tan, log, exp, pi, E

logger = logging.getLogger("jarvis.knowledge.math")

# Símbolos matemáticos seguros permitidos en la evaluación
SAFE_MATH_LOCALS: Dict[str, Any] = {
    "x": symbols("x"),
    "y": symbols("y"),
    "z": symbols("z"),
    "n": symbols("n"),
    "sqrt": sqrt,
    "sin": sin,
    "cos": cos,
    "tan": tan,
    "log": log,
    "ln": log,
    "exp": exp,
    "pi": pi,
    "e": E,
    "E": E,
    "math": math,
}


@dataclass
class MathResult:
    """Resultado estructurado de una consulta matemática."""
    success: bool
    expression_parsed: str = ""
    raw_result: Any = None
    speech_text: str = ""
    is_equation: bool = False
    needs_more_input: bool = False
    error_message: Optional[str] = None


class MathEngine:
    """
    Motor determinista de cálculo y álgebra simbólica basado en SymPy.
    Nunca usa `eval()` ni `exec()`, impone límites de complejidad y tiempo de cómputo,
    y se ejecuta fuera del hilo crítico de audio.
    """

    def __init__(self, max_input_len: int = 180, timeout_sec: float = 2.5) -> None:
        self._max_input_len = max_input_len
        self._timeout_sec = timeout_sec
        self._executor = concurrent.futures.ThreadPoolExecutor(max_workers=2, thread_name_prefix="jarvis_math")

    def is_incomplete_math_query(self, text: str) -> bool:
        """Determina si una expresión matemática fue interrumpida o está incompleta."""
        t = self._clean_text(text).strip()
        if not t:
            return False
        incomplete_patterns = [
            r"(?:mas|menos|por|entre|dividido\s+por|\+|\-|\*|\/|\^)\s*$",
            r"\b(?:raiz\s+cuadrada\s+de|raiz\s+de|elevado\s+a|por\s+ciento\s+de)\s*$",
            r"^(?:cuanto\s+es|calcula|calcular|resuelve|resolver)\s*$",
        ]
        return any(re.search(p, t, re.IGNORECASE) for p in incomplete_patterns)

    def is_math_query(self, text: str) -> bool:
        """Determina si un texto corresponde a una solicitud de cálculo o matemática."""
        t = self._clean_text(text)
        if not t:
            return False

        # Patrones explícitos
        math_patterns = [
            r"^(?:cuanto\s+es|calcula|calcular|resuelve|resolver|despeja|despejar|evalua|evaluar)\b",
            r"\b(?:\+|\-|\*|\/|\^|\=)\b",
            r"\b(?:por\s+ciento\s+de|%\s*de)\b",
            r"\b(?:raiz\s+cuadrada|elevado\s+a|al\s+cuadrado|al\s+cubo)\b",
            r"^\d+\s*(?:mas|menos|por|entre|\+|\-|\*|\/|\^)\s*\d+",
        ]
        return any(re.search(p, t, re.IGNORECASE) for p in math_patterns)

    def evaluate(self, text: str) -> MathResult:
        """
        Evalúa de forma síncrona o con timeout una expresión en lenguaje natural.
        """
        if self.is_incomplete_math_query(text):
            return MathResult(
                success=False,
                needs_more_input=True,
                expression_parsed=text,
                speech_text="Continúe la operación, señor.",
            )

        if len(text) > self._max_input_len:
            return MathResult(
                success=False,
                error_message="La expresión excede la longitud máxima de seguridad permitida.",
                speech_text="La expresión es demasiado extensa para ser evaluada, señor.",
            )

        future = self._executor.submit(self._evaluate_internal, text)
        try:
            return future.result(timeout=self._timeout_sec)
        except concurrent.futures.TimeoutError:
            logger.warning("Timeout de cómputo matemático para: '%s'", text)
            return MathResult(
                success=False,
                error_message="Cálculo cancelado por exceder el tiempo de seguridad.",
                speech_text="El cálculo requiere demasiado tiempo de procesamiento y fue detenido por seguridad.",
            )
        except Exception as e:
            logger.error("Error inesperado en MathEngine: %s", e, exc_info=True)
            return MathResult(
                success=False,
                error_message=str(e),
                speech_text="Ocurrió un error al resolver la operación matemática.",
            )

    def _evaluate_internal(self, raw_text: str) -> MathResult:
        """Lógica interna de parseo y cálculo con SymPy."""
        text = self._clean_text(raw_text)

        # 1. Tratar caso de Porcentaje ("17 por ciento de 850")
        pct_match = re.search(r"(\d+(?:\.\d+)?)\s*(?:por\s+ciento|%)\s*(?:de)?\s*(\d+(?:\.\d+)?)", text)
        if pct_match:
            pct_val = float(pct_match.group(1))
            total_val = float(pct_match.group(2))
            res = (pct_val / 100.0) * total_val
            res_str = self._format_number(res)
            return MathResult(
                success=True,
                expression_parsed=f"{pct_val}% * {total_val}",
                raw_result=res,
                speech_text=f"El {self._format_number(pct_val)}% de {self._format_number(total_val)} es {res_str}.",
            )

        # 2. Convertir lenguaje natural a fórmula matemática
        expr_str, is_eq = self._natural_to_math(text)
        if not expr_str:
            return MathResult(
                success=False,
                error_message="No se pudo extraer una expresión matemática válida.",
                speech_text="No pude interpretar la expresión matemática, señor.",
            )

        # 3. Resolver ecuación o evaluar expresión
        if is_eq:
            return self._solve_equation(expr_str)

        try:
            # Parseo seguro con SymPy
            parsed = sympify(expr_str, locals=SAFE_MATH_LOCALS, evaluate=True)
            
            # Evaluación numérica si no hay símbolos libres
            if not parsed.free_symbols:
                val = float(parsed)
                val_formatted = self._format_number(val)
                return MathResult(
                    success=True,
                    expression_parsed=expr_str,
                    raw_result=val,
                    speech_text=f"El resultado es {val_formatted}.",
                )
            else:
                # Expresión simbólica simplificada
                simplified = sympy.simplify(parsed)
                return MathResult(
                    success=True,
                    expression_parsed=expr_str,
                    raw_result=simplified,
                    speech_text=f"La expresión simplificada es {str(simplified)}.",
                )
        except Exception as e:
            return MathResult(
                success=False,
                expression_parsed=expr_str,
                error_message=str(e),
                speech_text="No pude resolver la expresión matemática proporcionada.",
            )

    def _solve_equation(self, eq_str: str) -> MathResult:
        """Resuelve una ecuación simbólica (ej. 'x^2 - 5*x + 6 = 0')."""
        try:
            parts = eq_str.split("=")
            left_str = parts[0].strip()
            right_str = parts[1].strip() if len(parts) > 1 else "0"

            left_expr = sympify(left_str, locals=SAFE_MATH_LOCALS)
            right_expr = sympify(right_str, locals=SAFE_MATH_LOCALS)
            eq = Eq(left_expr, right_expr)

            solutions = solve(eq)
            if not solutions:
                return MathResult(
                    success=True,
                    expression_parsed=eq_str,
                    is_equation=True,
                    raw_result=[],
                    speech_text="La ecuación no tiene soluciones reales.",
                )

            # Formatear soluciones para habla
            sol_strings = [str(s) for s in solutions]
            if len(sol_strings) == 1:
                sol_text = f"La solución es {sol_strings[0]}."
            else:
                sol_text = f"Las soluciones son {', '.join(sol_strings[:-1])} y {sol_strings[-1]}."

            return MathResult(
                success=True,
                expression_parsed=eq_str,
                is_equation=True,
                raw_result=solutions,
                speech_text=sol_text,
            )
        except Exception as e:
            return MathResult(
                success=False,
                expression_parsed=eq_str,
                is_equation=True,
                error_message=str(e),
                speech_text="No pude encontrar una solución para esa ecuación.",
            )

    def _natural_to_math(self, text: str) -> Tuple[str, bool]:
        """Convierte texto en español a expresión SymPy estándar."""
        t = text.lower().strip()

        # Eliminar prefijos conversacionales
        t = re.sub(r"^(?:cuanto\s+es|calcula|calcular|resuelve|resolver|despeja|despejar|evalua|evaluar|simplifica|simplificar)\s+", "", t)
        t = re.sub(r"^(?:la\s+ecuacion|la\s+expresion)\s+", "", t)
        t = re.sub(r"^([a-zA-Z])\s+(?:en|de)\s+", "", t)

        # Detectar si es una ecuación
        is_equation = "=" in t or " igual a " in t or " igual " in t
        t = re.sub(r"\s+(?:igual\s+a|igual)\s+", " = ", t)

        # Reemplazos léxicos a operadores
        replacements = [
            (r"\braiz\s+cuadrada\s+de\s+([0-9a-zA-Z_\.\+\-\*\/\(\)]+)", r"sqrt(\1)"),
            (r"\braiz\s+cuadrada\s+([0-9a-zA-Z_\.\+\-\*\/\(\)]+)", r"sqrt(\1)"),
            (r"\bmas\b", "+"),
            (r"\bmenos\b", "-"),
            (r"\bmultiplicado\s+por\b", "*"),
            (r"\bpor\b", "*"),
            (r"\bdividido\s+entre\b", "/"),
            (r"\bdividido\s+por\b", "/"),
            (r"\bentre\b", "/"),
            (r"\belevado\s+al\s+cuadrado\b", "^2"),
            (r"\bal\s+cuadrado\b", "^2"),
            (r"\belevado\s+al\s+cubo\b", "^3"),
            (r"\bal\s+cubo\b", "^3"),
            (r"\belevado\s+a\s+la\b", "^"),
            (r"\belevado\s+a\b", "^"),
            (r"\bx\s*\^", "x^"),
        ]

        for pat, rep in replacements:
            t = re.sub(pat, rep, t)

        # Reemplazar '^' por '**' para SymPy
        t = t.replace("^", "**")

        # Insertar multiplicación implícita ej. 5x -> 5*x
        t = re.sub(r"(\d+)\s*([a-zA-Z])", r"\1*\2", t)

        # Limpiar caracteres sobrantes no matemáticos
        t = re.sub(r"[^\d\+\-\*\/\(\)\=\.\,\^a-zA-Z\s]", "", t)
        t = t.replace(",", ".")
        t = re.sub(r"\s+", " ", t).strip()

        return t, is_equation

    def _clean_text(self, text: str) -> str:
        """Normaliza tildes y caracteres."""
        t = unicodedata.normalize("NFKD", text).encode("ASCII", "ignore").decode("utf-8")
        t = re.sub(r"\s+", " ", t).strip().lower()
        return t

    def _format_number(self, val: float) -> str:
        """Formatea números para lectura en voz alta en español."""
        if math.isnan(val) or math.isinf(val):
            return str(val)
        if abs(val - round(val)) < 1e-9:
            return f"{int(round(val)):,}".replace(",", ".")
        return f"{val:.2f}".rstrip("0").rstrip(".").replace(".", ",")


math_engine = MathEngine()
