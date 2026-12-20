"""
tests/intelligence/test_intelligence_router.py — Suite de más de 30 pruebas para IntelligenceRouter y compuertas semánticas.
"""

import pytest

from nucleo.intelligence.types import RouteType
from nucleo.intelligence.router import IntelligenceRouter


@pytest.fixture
def router() -> IntelligenceRouter:
    return IntelligenceRouter()


class TestIntelligenceRouterHierarchy:
    # ── 1. Pending Context ───────────────────────────────────────────────────
    def test_pending_context_priority(self, router):
        res = router.route("sí, por favor", has_pending_conversation=True)
        assert res.route_type == RouteType.PENDING_CONTEXT

    # ── 2. Math Engine (SymPy) ───────────────────────────────────────────────
    def test_math_suma_verbal(self, router):
        res = router.route("cuánto es 25 por 8")
        assert res.route_type == RouteType.MATH
        assert res.direct_response is not None
        assert "200" in res.direct_response

    def test_math_porcentaje(self, router):
        res = router.route("17 por ciento de 850")
        assert res.route_type == RouteType.MATH
        assert "144,5" in res.direct_response or "144.5" in res.direct_response

    def test_math_ecuacion(self, router):
        res = router.route("resuelve x^2 - 5*x + 6 = 0")
        assert res.route_type == RouteType.MATH
        assert "2" in res.direct_response and "3" in res.direct_response

    def test_math_raiz(self, router):
        res = router.route("raíz cuadrada de 144")
        assert res.route_type == RouteType.MATH
        assert "12" in res.direct_response

    def test_math_potencia(self, router):
        res = router.route("5 al cubo")
        assert res.route_type == RouteType.MATH
        assert "125" in res.direct_response

    # ── 3. Basic Facts (Offline Knowledge) ───────────────────────────────────
    def test_facts_capital_japon(self, router):
        res = router.route("cuál es la capital de Japón")
        assert res.route_type == RouteType.LOCAL_KNOWLEDGE
        assert "Tokio" in res.direct_response

    def test_facts_capital_francia(self, router):
        res = router.route("capital de Francia")
        assert res.route_type == RouteType.LOCAL_KNOWLEDGE
        assert "París" in res.direct_response

    def test_facts_capital_argentina(self, router):
        res = router.route("capital de Argentina")
        assert res.route_type == RouteType.LOCAL_KNOWLEDGE
        assert "Buenos Aires" in res.direct_response

    def test_facts_metros_en_km(self, router):
        res = router.route("cuántos metros tiene un kilómetro")
        assert res.route_type == RouteType.LOCAL_KNOWLEDGE
        assert "1.000 metros" in res.direct_response

    def test_facts_gramos_en_kilo(self, router):
        res = router.route("cuántos gramos tiene un kilo")
        assert res.route_type == RouteType.LOCAL_KNOWLEDGE
        assert "1.000 gramos" in res.direct_response

    # ── 4. Self Query & Introspection ────────────────────────────────────────
    def test_self_capacidades(self, router):
        res = router.route("qué puedes hacer")
        assert res.route_type == RouteType.SELF_QUERY
        assert "capacidades" in res.direct_response.lower()

    def test_self_identidad(self, router):
        res = router.route("quién eres")
        assert res.route_type == RouteType.SELF_QUERY
        assert "JARVIS" in res.direct_response

    def test_self_recursos(self, router):
        res = router.route("cuánta memoria RAM tienes disponible")
        assert res.route_type == RouteType.SELF_QUERY
        assert "RAM" in res.direct_response

    def test_self_modelo(self, router):
        res = router.route("qué modelo de lenguaje usas")
        assert res.route_type == RouteType.SELF_QUERY
        assert "deterministas" in res.direct_response

    # ── 5. Social & Wake Word Queries ─────────────────────────────────────────
    def test_social_estas_despierto(self, router):
        res = router.route("¿estás despierto?")
        assert res.route_type == RouteType.SOCIAL
        assert "Para usted, señor, siempre." in res.direct_response

    def test_social_estas_ahi(self, router):
        res = router.route("estás ahí")
        assert res.route_type == RouteType.SOCIAL
        assert "Para usted, señor, siempre." in res.direct_response

    def test_social_gracias(self, router):
        res = router.route("muchas gracias jarvis")
        assert res.route_type == RouteType.SOCIAL
        assert "señor" in res.direct_response.lower()

    def test_social_hola(self, router):
        res = router.route("hola jarvis")
        assert res.route_type == RouteType.SOCIAL
        assert "señor" in res.direct_response.lower()

    def test_social_despedida(self, router):
        res = router.route("hasta luego jarvis")
        assert res.route_type == RouteType.SOCIAL
        assert "señor" in res.direct_response.lower()

    # ── 6. Semantic Safety Gates (Compuertas Semánticas) ─────────────────────
    def test_gate_clima_never_restarts_linux(self, router):
        res = router.route("cuál es el clima hoy")
        # Jamás debe activar LINUX_REINICIAR ni TOOL de reinicio
        assert res.intent != "LINUX_REINICIAR"
        assert res.route_type in {RouteType.CONVERSATION, RouteType.UNKNOWN, RouteType.BLOCKED}

    def test_gate_tiempo_never_restarts_linux(self, router):
        res = router.route("cómo está el tiempo")
        assert res.intent != "LINUX_REINICIAR"

    def test_gate_argentina_never_opens_integrator(self, router):
        res = router.route("argentina")
        assert res.intent != "ABRIR_INTEGRADOR"

    def test_gate_capital_argentina_never_opens_integrator(self, router):
        res = router.route("cuál es la capital de Argentina")
        assert res.route_type == RouteType.LOCAL_KNOWLEDGE
        assert res.intent != "ABRIR_INTEGRADOR"

    # ── 7. Tool Intent Executions ────────────────────────────────────────────
    def test_tool_abrir_firefox(self, router):
        res = router.route("abre firefox")
        assert res.route_type == RouteType.TOOL
        assert res.intent == "ABRIR_APP"
        assert res.entities.get("app") == "firefox"

    def test_tool_abrir_integrador_explicito(self, router):
        res = router.route("abre el integrador savp")
        assert res.route_type == RouteType.TOOL
        assert res.intent == "ABRIR_INTEGRADOR"

    def test_tool_hora(self, router):
        res = router.route("qué hora es")
        assert res.route_type == RouteType.TOOL
        assert res.intent == "HORA"

    def test_tool_fecha(self, router):
        res = router.route("qué fecha es hoy")
        assert res.route_type == RouteType.TOOL
        assert res.intent == "FECHA"

    # ── 8. Consultas explicativas ──────────────────────────────────
    def test_conversation_explicame_recursividad(self, router):
        res = router.route("explícame cómo funciona la recursividad en programación")
        assert res.route_type == RouteType.CONVERSATION

    def test_conversation_que_opinas(self, router):
        res = router.route("qué opinas sobre el desarrollo de software moderno")
        assert res.route_type == RouteType.CONVERSATION

    def test_conversation_codigo_python(self, router):
        res = router.route("cómo escribirías un decorador de reintentos en python")
        assert res.route_type == RouteType.CONVERSATION
