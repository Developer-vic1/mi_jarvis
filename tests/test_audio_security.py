"""
tests/test_audio_security.py — Pruebas unitarias de aislamiento de audio y seguridad de micrófono.
"""

import time
from unittest.mock import patch, MagicMock
import pytest

from nucleo.audio_security import GestorSeguridadAudio, DispositivoAudio
from eventos.bus import bus, Eventos


def test_clasificacion_dispositivos_permitidos_vs_bloqueados():
    gestor = GestorSeguridadAudio()

    # ── PERMITIDOS ──
    permitidos = [
        "Built-in Microphone",
        "USB Microphone",
        "Webcam Microphone",
        "External Microphone",
        "HD-Audio Generic: ALC257 Analog (hw:1,0)",
        "front:CARD=Generic,DEV=0",
        "sysdefault:CARD=Generic",
    ]

    for nombre in permitidos:
        dev = gestor.clasificar_dispositivo(index=1, nombre=nombre, max_inputs=2, max_outputs=0)
        assert dev.tipo == "INPUT_PHYSICAL", f"Esperado INPUT_PHYSICAL para '{nombre}', obtenido '{dev.tipo}'"
        assert dev.es_fisico is True

    # ── BLOQUEADOS ──
    bloqueados = [
        "Monitor of Built-in Audio",
        "Monitor of USB Audio",
        "PulseAudio Monitor",
        "PipeWire Monitor",
        "alsa_output.pci-0000_00_1f.3.analog-stereo.monitor",
        "Loopback Audio",
        "Null Output Sink",
        "Stereo Mix",
        "Desktop Audio Capture",
    ]

    for nombre in bloqueados:
        dev = gestor.clasificar_dispositivo(index=2, nombre=nombre, max_inputs=2, max_outputs=2)
        assert dev.tipo == "SYSTEM_MONITOR_BLOCKED", f"Esperado SYSTEM_MONITOR_BLOCKED para '{nombre}', obtenido '{dev.tipo}'"
        assert dev.es_fisico is False


def test_prevencion_auto_escucha_tts():
    gestor = GestorSeguridadAudio()
    assert gestor.esta_mic_pausado_por_tts() is False

    # Simular evento VOICE_STARTED / HABLANDO
    bus.emitir(Eventos.VOICE_STARTED, {"texto": "Hablando JARVIS"})
    assert gestor.esta_mic_pausado_por_tts() is True

    # Simular evento VOICE_FINISHED / FIN_HABLA
    bus.emitir(Eventos.VOICE_FINISHED, {"texto": "Fin habla"})
    # Debe seguir pausado por la ventana de estabilización (0.35s)
    assert gestor.esta_mic_pausado_por_tts() is True

    # Tras esperar el tiempo de estabilización, se reactiva
    time.sleep(0.4)
    assert gestor.esta_mic_pausado_por_tts() is False


def test_failsafe_sin_microfono_fisico():
    gestor = GestorSeguridadAudio()

    # Mockear que solo existen dispositivos monitor bloqueados
    monitores = [
        DispositivoAudio(index=0, nombre="PipeWire Monitor", es_fisico=False, tipo="SYSTEM_MONITOR_BLOCKED", max_inputs=2, max_outputs=2),
        DispositivoAudio(index=1, nombre="Monitor of Built-in", es_fisico=False, tipo="SYSTEM_MONITOR_BLOCKED", max_inputs=2, max_outputs=2),
    ]

    with patch.object(gestor, "listar_dispositivos", return_value=monitores):
        idx, nombre = gestor.resolver_microfono_fisico()
        assert idx is None
        assert nombre is None
        # Prohibido usar fuentes monitor como fallback
        assert gestor.fijar_microfono_seleccionado(0) is False



def test_tts_self_listening_guard_blocks_own_phrase(monkeypatch):
    import nucleo.voz as voz

    with voz._proc_lock:
        old_active = voz._tts_active
        old_text = voz._last_tts_text
        old_finished = voz._last_tts_finished_at
        old_piper = voz._proc_piper
        old_aplay = voz._proc_aplay
        voz._tts_active = False
        voz._proc_piper = None
        voz._proc_aplay = None
        voz._last_tts_text = "Sí, señor. ¿En qué puedo ayudarle?"
        voz._last_tts_finished_at = time.time() - 10.0
    try:
        assert voz.debe_ignorar_transcripcion_por_tts("en que puedo ayudarle") is True
        assert voz.debe_ignorar_transcripcion_por_tts("abre firefox") is False
        with voz._proc_lock:
            voz._tts_active = True
        assert voz.debe_ignorar_transcripcion_por_tts("cualquier texto durante tts") is True
    finally:
        with voz._proc_lock:
            voz._tts_active = old_active
            voz._last_tts_text = old_text
            voz._last_tts_finished_at = old_finished
            voz._proc_piper = old_piper
            voz._proc_aplay = old_aplay


def test_listener_blocks_tts_transcription_before_intent(monkeypatch):
    import nucleo.escucha as escucha
    import nucleo.voz as voz
    from nucleo.listener_voz import ListenerVoz

    listener = ListenerVoz()
    processed = []
    blocked = []
    def _blocked_cb(e, d):
        blocked.append(d)
    bus.suscribir("jarvis.self_listening.blocked", _blocked_cb)
    values = iter(["en que puedo ayudarle", None])

    def fake_listen():
        value = next(values)
        if value is None:
            listener._stop_event.set()
        return value

    with voz._proc_lock:
        old_active = voz._tts_active
        old_text = voz._last_tts_text
        old_finished = voz._last_tts_finished_at
        old_piper = voz._proc_piper
        old_aplay = voz._proc_aplay
        voz._tts_active = False
        voz._proc_piper = None
        voz._proc_aplay = None
        voz._last_tts_text = "Sí, señor. ¿En qué puedo ayudarle?"
        voz._last_tts_finished_at = time.time() - 10.0
    monkeypatch.setenv("JARVIS_LEGACY_STT", "1")
    monkeypatch.setattr(escucha, "escuchar_microfono", fake_listen)
    try:
        listener.iniciar(lambda texto: processed.append(texto))
        deadline = time.monotonic() + 1.0
        while listener._thread and listener._thread.is_alive() and time.monotonic() < deadline:
            time.sleep(0.01)
        listener.detener()
    finally:
        with voz._proc_lock:
            voz._tts_active = old_active
            voz._last_tts_text = old_text
            voz._last_tts_finished_at = old_finished
            voz._proc_piper = old_piper
            voz._proc_aplay = old_aplay
        bus.desuscribir("jarvis.self_listening.blocked", _blocked_cb)

    assert processed == []
    assert blocked and blocked[0]["texto"] == "en que puedo ayudarle"
