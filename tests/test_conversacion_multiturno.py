"""
tests/test_conversacion_multiturno.py — Pruebas unitarias y de integración
para la conversación multi-turno, respuestas sí/no, cancelación, timeout y cambio de tema.
"""

import time
from unittest.mock import patch, MagicMock
import pytest

from nucleo.conversacion import gestor_conversacion, GestorConversacion, ConversationContext
from nucleo.cerebro import Cerebro, EstadoJarvis


class TestGestorConversacionUnit:
    """Pruebas directas de GestorConversacion."""

    def setup_method(self):
        gestor_conversacion.limpiar()

    def teardown_method(self):
        gestor_conversacion.limpiar()

    def test_respuestas_afirmativas(self):
        afirmaciones = [
            "sí", "si", "sí señor", "si señor", "claro", "claro que sí",
            "correcto", "de acuerdo", "vale", "ok", "okay", "hazlo",
            "adelante", "procede", "por supuesto", "afirmativo", "eso",
            "exacto", "dale", "hazlo por favor", "sí por favor", "confirmo",
            "definitivamente", "creala", "créalo", "ejecuta"
        ]
        for frase in afirmaciones:
            assert gestor_conversacion.es_confirmacion_afirmativa(frase), f"Fallo en: {frase}"

    def test_respuestas_negativas(self):
        negaciones = [
            "no", "no señor", "negativo", "cancela", "cancelar", "déjalo",
            "dejalo", "mejor no", "no lo hagas", "olvídalo", "olvidalo",
            "para", "detente", "no quiero", "abortar", "no gracias", "espera"
        ]
        for frase in negaciones:
            assert gestor_conversacion.es_confirmacion_negativa(frase), f"Fallo en: {frase}"

    def test_respuestas_ambiguas(self):
        ambiguas = ["mmm", "quizás", "no sé", "no se", "puede ser", "tal vez"]
        for frase in ambiguas:
            assert gestor_conversacion.es_respuesta_ambigua(frase), f"Fallo en: {frase}"

    def test_resolucion_afirmativa(self):
        gestor_conversacion.registrar_solicitud_confirmacion(
            intencion="ABRIR_APP",
            accion="ABRIR_APP",
            pregunta="¿Desea abrir WhatsApp?",
            entidades={"app": "whatsapp"},
        )
        assert gestor_conversacion.hay_conversacion_pendiente

        res = gestor_conversacion.resolver_respuesta("sí, por favor")
        assert res.estado == "CONFIRMED"
        assert res.intencion == "ABRIR_APP"
        assert res.entidades.get("app") == "whatsapp"
        assert res.entidades.get("_confirmado") is True
        assert not gestor_conversacion.hay_conversacion_pendiente

    def test_resolucion_negativa(self):
        gestor_conversacion.registrar_solicitud_confirmacion(
            intencion="ELIMINAR",
            accion="ELIMINAR",
            pregunta="¿Desea eliminar el archivo?",
            entidades={"objeto": "datos.csv"},
        )
        res = gestor_conversacion.resolver_respuesta("no, cancela eso")
        assert res.estado == "CANCELLED"
        assert not gestor_conversacion.hay_conversacion_pendiente

    def test_resolucion_ambigua_y_reintentos(self):
        gestor_conversacion.registrar_solicitud_confirmacion(
            intencion="ELIMINAR",
            accion="ELIMINAR",
            pregunta="¿Desea eliminar el archivo?",
            entidades={"objeto": "datos.csv"},
        )
        # Primer intento ambiguo -> reintento
        res1 = gestor_conversacion.resolver_respuesta("mmm no sé")
        assert res1.estado == "AMBIGUOUS"
        assert gestor_conversacion.hay_conversacion_pendiente

        # Segundo intento ambiguo -> cancela automáticamente por superar max_attempts
        res2 = gestor_conversacion.resolver_respuesta("tal vez")
        assert res2.estado == "CANCELLED"
        assert not gestor_conversacion.hay_conversacion_pendiente

    def test_timeout_conversacion(self):
        ctx = gestor_conversacion.registrar_solicitud_confirmacion(
            intencion="ABRIR_APP",
            accion="ABRIR_APP",
            pregunta="¿Desea abrir WhatsApp?",
            timeout=0.01,
        )
        time.sleep(0.02)
        assert ctx.is_expired
        assert not gestor_conversacion.hay_conversacion_pendiente

    def test_extraccion_parametro_faltante(self):
        gestor_conversacion.registrar_pregunta(
            intencion="MOVER",
            parametro_faltante="destino",
            pregunta="¿A dónde desea moverlo?",
            entidades_existentes={"objeto": "informe.pdf", "origen": "informe.pdf"},
            question_type="PATH",
        )
        res = gestor_conversacion.resolver_respuesta("al escritorio")
        assert res.estado == "PARAM_RESOLVED"
        assert res.intencion == "MOVER"
        assert res.entidades.get("destino") == "escritorio"
        assert res.entidades.get("objeto") == "informe.pdf"


class TestCerebroConversacionalE2E:
    """Pruebas completas de integración del flujo conversacional con Cerebro."""

    def setup_method(self):
        self.cerebro = Cerebro()

    def teardown_method(self):
        self.cerebro.conversacion.limpiar()

    @patch("nucleo.voz.hablar")
    def test_flujo_confirmacion_afirmativa(self, mock_hablar):
        # 1. Wake word activa sesión
        r1 = self.cerebro.procesar("jarvis")
        assert "sí, señor" in r1.lower()
        assert self.cerebro.sesion_activa

        # 2. Registrar pregunta pendiente simulando confirmación requerida
        self.cerebro.conversacion.registrar_solicitud_confirmacion(
            intencion="HORA",
            accion="HORA",
            pregunta="¿Desea consultar la hora?",
            entidades={},
        )
        assert self.cerebro.sesion_activa

        # 3. Usuario responde "sí" sin repetir "Jarvis"
        with patch.object(self.cerebro, "_ejecutar_intencion_directa", return_value="Son las 8:00 PM.") as mock_exec:
            r3 = self.cerebro.procesar("sí")
            assert mock_exec.called
            assert mock_exec.call_args[0][0] == "HORA"

    @patch("nucleo.voz.hablar")
    def test_flujo_confirmacion_negativa(self, mock_hablar):
        self.cerebro._activar_sesion()
        self.cerebro.conversacion.registrar_solicitud_confirmacion(
            intencion="LINUX_APAGAR",
            accion="LINUX_APAGAR",
            pregunta="¿Desea apagar el sistema?",
            entidades={},
        )
        r = self.cerebro.procesar("no")
        assert "cancel" in r.lower()
        assert not self.cerebro.conversacion.hay_conversacion_pendiente

    @patch("nucleo.voz.hablar")
    def test_flujo_cancelacion_explicita(self, mock_hablar):
        self.cerebro._activar_sesion()
        self.cerebro.conversacion.registrar_solicitud_confirmacion(
            intencion="ABRIR_APP",
            accion="ABRIR_APP",
            pregunta="¿Desea abrir WhatsApp?",
            entidades={"app": "whatsapp"},
        )
        r = self.cerebro.procesar("cancela")
        assert "cancelad" in r.lower()
        assert not self.cerebro.conversacion.hay_conversacion_pendiente

    @patch("nucleo.voz.hablar")
    def test_si_sin_contexto_no_ejecuta_nada(self, mock_hablar):
        self.cerebro._activar_sesion()
        assert not self.cerebro.conversacion.hay_conversacion_pendiente

        r = self.cerebro.procesar("sí")
        assert r is not None
        assert "no tengo ninguna confirmación" in r.lower()

    @patch("nucleo.voz.hablar")
    def test_cambio_de_tema_durante_pregunta(self, mock_hablar):
        self.cerebro._activar_sesion()
        self.cerebro.conversacion.registrar_solicitud_confirmacion(
            intencion="ABRIR_APP",
            accion="ABRIR_APP",
            pregunta="¿Desea abrir WhatsApp?",
            entidades={"app": "whatsapp"},
        )
        # Usuario cambia de tema preguntando la hora
        r = self.cerebro.procesar("qué hora es")
        assert r is not None
        assert not self.cerebro.conversacion.hay_conversacion_pendiente
        assert "son las" in r.lower() or ":" in r

    @patch("nucleo.voz.hablar")
    def test_timeout_limpia_y_evita_ejecucion_tardia(self, mock_hablar):
        self.cerebro._activar_sesion()
        ctx = self.cerebro.conversacion.registrar_solicitud_confirmacion(
            intencion="LINUX_APAGAR",
            accion="LINUX_APAGAR",
            pregunta="¿Desea apagar el sistema?",
            timeout=0.01,
        )
        time.sleep(0.02)

        # La sesión verifica timeout
        r = self.cerebro.procesar("sí")
        # No debe apagar el sistema porque el contexto expiró
        assert "no tengo ninguna confirmación" in r.lower()
