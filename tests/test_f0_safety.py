"""F0 acceptance with deterministic inputs, inert adapters and loopback only."""
import json
import logging
import socket
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from eventos.bus import EventBus
from nucleo.cerebro import Cerebro
from nucleo.conversacion import GestorConversacion
from nucleo.intelligence import RouteType, intelligence_router
from nucleo.privacy import PrivateLogFormatter, redact
from nucleo.tool_policy import ToolSession, execute
from nucleo.ui.godot_capabilities import CapabilityRecord, SafeCapabilityExecutor
from nucleo.ui.godot_ipc import GodotIpcServer, event_to_messages, validate_message, GodotIpcProtocolError


@pytest.fixture
def brain(monkeypatch):
    monkeypatch.setattr("nucleo.cerebro.guardar_interaccion", Mock())
    monkeypatch.setattr("nucleo.cerebro.resolver_alias", Mock(return_value=None))
    spy = Mock(return_value=(True, ""))
    monkeypatch.setattr("plugins.linux._ejecutar", spy)
    assistant = Cerebro(salida=Mock(), conversacion=GestorConversacion(), botones=True)
    assistant.inicializar()
    assistant._activar_sesion_silenciosa()
    yield assistant, spy
    assistant.conversacion.limpiar()
    assistant.conversacion.session.close()


def proposal(assistant, text="apaga el sistema"):
    assistant.procesar(text)
    context = assistant.conversacion.contexto_actual
    assert context and context.confirmation
    assert context.confirmation.request_id != context.conversation_id
    return context


def test_f0_03_exact_shutdown_confirmation(brain):
    assistant, power = brain
    context = proposal(assistant)
    assistant.procesar("sí")
    assert execute(
        assistant.conversacion.session, "LINUX_APAGAR", {}, power,
        routed=True, confirmation=context.confirmation,
    ).status == "denied"
    power.assert_not_called()
    assistant.decidir(context.conversation_id, True)
    power.assert_called_once_with(["shutdown", "now"])


def test_f0_04_replacement_requires_new_confirmation(brain):
    assistant, power = brain
    first = proposal(assistant)
    second = proposal(assistant, "reinicia el sistema")
    assert first.conversation_id != second.conversation_id
    assistant.decidir(first.conversation_id, True)
    power.assert_not_called()
    assert assistant.conversacion.contexto_actual is second
    assistant.decidir(second.conversation_id, True)
    power.assert_called_once_with(["reboot"])


def test_f0_05_cancellation_revokes_exact_token(brain):
    assistant, power = brain
    context = proposal(assistant)
    assert "cancelada" in assistant.decidir(context.conversation_id, False).lower()
    assistant.decidir(context.conversation_id, True)
    power.assert_not_called()


@pytest.mark.parametrize("phrase", ["no apagues el sistema", "no reinicies el sistema", "no confirmo"])
def test_f0_06_negative_commands_do_not_dispatch(brain, phrase):
    assistant, power = brain
    proposal(assistant)
    assistant.procesar(phrase)
    assert not assistant.conversacion.hay_conversacion_pendiente
    power.assert_not_called()


def test_f0_06_ambiguous_negation_requests_clarification(brain):
    assistant, power = brain
    reply = assistant.procesar("no sé si debería apagar el equipo")
    assert "qué acción" in reply.lower()
    power.assert_not_called()


def test_f0_07_late_yes_does_not_restore_a_denied_operation(brain):
    assistant, power = brain
    proposal(assistant)
    assistant.procesar("no")
    assistant.procesar("sí")
    assert not assistant.conversacion.hay_conversacion_pendiente
    power.assert_not_called()


def test_f0_08_expired_confirmation_is_distinct(brain, monkeypatch):
    assistant, power = brain
    monkeypatch.setattr("nucleo.conversacion.time.time", lambda: 1000)
    context = proposal(assistant)
    monkeypatch.setattr("nucleo.conversacion.time.time", lambda: 1009)
    result = assistant.conversacion.resolver_respuesta("sí", token=context.conversation_id)
    assert result.estado == "EXPIRED"
    power.assert_not_called()


def test_f0_09_confirmation_bound_to_actor_and_session(brain):
    assistant, power = brain
    context = proposal(assistant)
    for another in (ToolSession("another_actor"), ToolSession("local_desktop_user")):
        assert assistant.conversacion.resolver_respuesta(
            "sí", token=context.conversation_id, session=another,
        ).estado == "DENIED"
        assert execute(another, "LINUX_APAGAR", {}, power, routed=True, confirmation=context.confirmation).status == "denied"
    power.assert_not_called()


@pytest.mark.parametrize("field,value", [("tool", "LINUX_REINICIAR"), ("args", {"extra": "fixture"}), ("target", "other-fixture")])
def test_f0_10_tool_args_and_target_are_bound(brain, field, value):
    assistant, power = brain
    context = proposal(assistant)
    request = {"tool": "LINUX_APAGAR", "args": {}, "target": None}
    request[field] = value
    assert assistant.conversacion.resolver_respuesta("sí", token=context.conversation_id).estado == "CONFIRMED"
    assert execute(
        assistant.conversacion.session, request["tool"], request["args"], power,
        routed=True, confirmation=context.confirmation, target=request["target"],
    ).status == "denied"
    power.assert_not_called()


def test_f0_11_concurrent_and_replayed_decisions_are_consumed_once(brain):
    assistant, power = brain
    context = proposal(assistant)
    with ThreadPoolExecutor(max_workers=8) as peers:
        list(peers.map(lambda _: assistant.decidir(context.conversation_id, True), range(16)))
    assistant.decidir(context.conversation_id, True)
    power.assert_called_once_with(["shutdown", "now"])


def test_f0_11_effect_boundary_refuses_to_reuse_authorization(brain):
    assistant, _ = brain
    ctx = proposal(assistant)
    # Inert operation only. The executor must consume the same approval once even
    # if the caller schedules it repeatedly.
    callback = Mock()
    result = assistant.conversacion.resolver_respuesta("sí", token=ctx.conversation_id)
    assert result.estado == "CONFIRMED"
    def dispatch(_):
        return execute(
            assistant.conversacion.session, "LINUX_APAGAR", {}, callback,
            routed=True, confirmation=ctx.confirmation,
        ).status
    with ThreadPoolExecutor(max_workers=8) as peers:
        statuses = list(peers.map(dispatch, range(16)))
    assert statuses.count("reported") == 1
    assert statuses.count("denied") == 15
    callback.assert_called_once_with()


def test_f0_12_router_and_fallback_require_same_policy(brain, monkeypatch):
    assistant, power = brain
    match = SimpleNamespace(route_type=RouteType.BLOCKED, direct_response="La política rechazó la solicitud")
    monkeypatch.setattr(intelligence_router, "route", Mock(return_value=match))
    assert "rechazó" in assistant.procesar("apaga el sistema")
    assert "permisos" in assistant._ejecutar_intencion_directa("LINUX_APAGAR", {}, "")
    power.assert_not_called()


def test_f0_12_multiturn_revalidates_after_filling_a_slot(brain, monkeypatch):
    assistant, _ = brain
    assistant.conversacion.registrar_pregunta("ABRIR_APP", "app", "¿Cuál?", route_text="abre")
    plugin = Mock()
    monkeypatch.setattr("plugins.obtener_plugin", Mock(return_value=plugin))
    monkeypatch.setattr(intelligence_router, "route", Mock(return_value=SimpleNamespace(intent=None)))
    assert "instrucción completa" in assistant.procesar("aplicación de prueba")
    plugin.manejar.assert_not_called()


def test_f0_13_missing_ipc_actor_denies_effects():
    executor = Mock()
    server = GodotIpcServer(event_bus=EventBus(), port=0, agent_token="a" * 64, agent_mode=False,
                            capability_executor=executor)
    try:
        with socket.create_connection(server.start(), timeout=2) as conn, conn.makefile("rb") as stream:
            assert json.loads(stream.readline())["type"] == "hello"
            conn.sendall(b'{"version":1,"type":"invoke_capability","payload":{"capability_id":"OPEN_APP:test"}}\n')
            assert json.loads(stream.readline())["payload"]["error"] == "unauthorized_renderer"
    finally:
        server.stop()
    executor.execute.assert_not_called()


@pytest.mark.parametrize(("name", "payload"), [
    ("agent_decide", {"id": "a" * 48, "confirmed": "true"}),
    ("agent_decide", {"id": "a" * 48, "confirmed": True, "actor": "fixture"}),
    ("invoke_capability", {"capability_id": "OPEN_APP:test", "args": ["fixture"]}),
])
def test_f0_13_invalid_ipc_arguments(name, payload):
    with pytest.raises(GodotIpcProtocolError):
        validate_message({"version": 1, "type": name, "payload": payload}, inbound=True)


@pytest.mark.parametrize("value", [-1, 101, None, float("nan"), float("inf"), True, "100", 10**500])
def test_f0_14_invalid_confidence_abstains(value):
    nlp = SimpleNamespace(confianza=value, tiene_intencion=True, intencion="ABRIR_APP", entidades={"app": "fixture"})
    result = intelligence_router.route("abre aplicación de prueba", nlp_result=nlp)
    assert result.route_type == RouteType.UNKNOWN
    assert result.confidence == 0
    assert result.confidence_source == "nlp.percent.v1.invalid"


@pytest.mark.parametrize(("score", "expected", "normalized"), [(74.99, RouteType.UNKNOWN, None),
                         (75, RouteType.TOOL, .75), (100, RouteType.TOOL, 1)])
def test_f0_14_percentage_source_and_threshold(score, expected, normalized):
    nlp = SimpleNamespace(confianza=score, tiene_intencion=True, intencion="ABRIR_APP", entidades={"app": "fixture"})
    result = intelligence_router.route("abre aplicación de prueba", nlp_result=nlp)
    assert result.route_type == expected
    if normalized is not None:
        assert result.confidence == normalized
        assert result.confidence_source == "nlp.percent.v1"


@pytest.mark.parametrize("phrase", ["apaga el sistema y reinicia el equipo", "qué pasaría si reinicias el equipo", "zuntrix nebulosa ficción"])
def test_f0_15_ambiguous_or_out_of_domain_does_not_dispatch(brain, phrase):
    assistant, power = brain
    assistant.procesar(phrase)
    assert not assistant.conversacion.hay_conversacion_pendiente
    power.assert_not_called()


@pytest.mark.parametrize(("observed", "error", "session", "status"), [
    (True, None, True, "succeeded"), (False, None, True, "failed"), (None, None, True, "accepted"),
    (None, TimeoutError(), True, "timeout"), (None, OSError(), True, "failed"), (None, None, False, "denied"),
])
def test_f0_16_dispatch_and_verified_result_are_distinct(observed, error, session, status):
    record = CapabilityRecord("OPEN_APP:test", "Test", "apps", "available", "OPEN_APP", command=["fixture"])
    runner = Mock(side_effect=error)
    executor = SafeCapabilityExecutor(
        inventory=SimpleNamespace(catalog=lambda: [record]), launcher=runner,
        event_bus=EventBus(), postcondition=lambda *_: observed,
    )
    result = executor.execute(record.id, session=ToolSession("local") if session else None)
    assert result["status"] == status
    assert runner.call_count == int(session)


def test_f0_17_ipc_uses_public_events_and_redacts_local_records(caplog):
    private = "f0-canary-value"
    marker = f"password={private}"
    nlp = SimpleNamespace(confianza=100, tiene_intencion=True, intencion="ABRIR_APP", entidades={})
    intelligence_router.route("consulta de prueba " + marker, nlp_result=nlp)
    assert private not in caplog.text
    formatted = PrivateLogFormatter().format(logging.LogRecord("test", logging.ERROR, "", 0, marker, (), None))
    assert private not in formatted
    assert redact(r"C:\Users\fixture\private.txt") == "[contenido con ruta local]"
    payload = {"mensaje": marker, "route": r"C:\Users\fixture\private.txt", "token": private}
    for event in ("jarvis.error", "memory.search", "jarvis.command.completed", "tool.finished"):
        combined = json.dumps([msg.as_dict() for msg in event_to_messages(event, payload)])
        assert private not in combined
        assert "private.txt" not in combined
