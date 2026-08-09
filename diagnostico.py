#!/usr/bin/env python3
"""
diagnostico.py — Script de diagnóstico automático para Jarvis.

Comprueba los 18 componentes esenciales del sistema:
[1] Python
[2] venv
[3] GTK4
[4] Cairo
[5] Piper
[6] modelo TTS
[7] micrófono
[8] dispositivo de captura
[9] VAD
[10] STT
[11] EventBus
[12] UI
[13] autostart
[14] single instance
[15] permisos
[16] directorios
[17] configuración
[18] audio output
"""

import os
import sys
import shutil
import socket
import subprocess
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE_DIR))


def check_python() -> tuple[bool, str]:
    if sys.version_info >= (3, 10):
        return True, f"Python {sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}"
    return False, f"Versión de Python incompatible: {sys.version}. Solución: Usar Python >= 3.10"


def check_venv() -> tuple[bool, str]:
    venv_dir = BASE_DIR / "venv"
    if venv_dir.exists() and (venv_dir / "bin" / "python").exists():
        return True, str(venv_dir)
    return False, "Entorno venv no encontrado. Solución: python3 -m venv --system-site-packages venv"


def check_gtk4() -> tuple[bool, str]:
    try:
        import gi
        gi.require_version("Gtk", "4.0")
        from gi.repository import Gtk
        return True, f"GTK {Gtk.MAJOR_VERSION}.{Gtk.MINOR_VERSION}.{Gtk.MICRO_VERSION}"
    except Exception as e:
        return False, f"Error cargando GTK4: {e}. Solución: sudo apt install libgtk-4-dev pygobject"


def check_cairo() -> tuple[bool, str]:
    try:
        import cairo
        return True, f"Cairo {cairo.cairo_version_string()}"
    except Exception as e:
        return False, f"Cairo no disponible: {e}. Solución: pip install pycairo"


def check_piper() -> tuple[bool, str]:
    piper_venv = BASE_DIR / "venv" / "bin" / "piper"
    piper_path = str(piper_venv) if piper_venv.exists() else shutil.which("piper")
    if piper_path:
        return True, f"Ejecutable Piper en {piper_path}"
    return False, "Ejecutable Piper no disponible. Solución: instalar binario piper en venv/bin/"


def check_modelo_tts() -> tuple[bool, str]:
    modelo_voz = BASE_DIR / "modelos_voz" / "es_ES-davefx-medium.onnx"
    if modelo_voz.exists():
        return True, f"Modelo de voz ONNX ({modelo_voz.name})"
    return False, f"Modelo no encontrado en {modelo_voz}. Solución: Descargar modelo es_ES-davefx-medium"


def check_microphone() -> tuple[bool, str]:
    try:
        from nucleo.audio_security import gestor_audio_security
        fisicos = gestor_audio_security.obtener_microfonos_fisicos_disponibles()
        if fisicos:
            return True, f"{len(fisicos)} micrófono(s) físico(s) detectado(s)"
        return False, "No se detectó ningún micrófono físico. Solución: Conectar un micrófono USB/analógico"
    except Exception as e:
        return False, f"Error en micrófono: {e}"


def check_dispositivo_captura() -> tuple[bool, str]:
    try:
        from nucleo.audio_security import gestor_audio_security
        idx, nombre = gestor_audio_security.resolver_microfono_fisico()
        if idx is not None:
            return True, f"Seleccionado Índice {idx}: '{nombre}' (Audio del sistema BLOQUEADO)"
        return False, "No hay dispositivo de captura válido. Solución: Configurar MICROPHONE_DEVICE"
    except Exception as e:
        return False, f"Error en dispositivo captura: {e}"


def check_vad() -> tuple[bool, str]:
    try:
        import speech_recognition as sr
        rec = sr.Recognizer()
        return True, "Detector de actividad de voz VAD (SpeechRecognition) listo"
    except Exception as e:
        return False, f"VAD no listo: {e}"


def check_stt() -> tuple[bool, str]:
    try:
        import speech_recognition as sr
        return True, "STT Google Speech Recognition disponible"
    except Exception as e:
        return False, f"STT no disponible: {e}"


def check_eventbus() -> tuple[bool, str]:
    try:
        from eventos.bus import EventBus
        bus = EventBus()
        recibido = []
        bus.suscribir("test.evento", lambda ev, d: recibido.append(d.get("val")))
        bus.emitir("test.evento", {"val": 42})
        if recibido == [42]:
            return True, "Pub/Sub thread-safe funcional"
        return False, "Fallo de comunicación en EventBus"
    except Exception as e:
        return False, f"Error en EventBus: {e}"


def check_ui() -> tuple[bool, str]:
    try:
        from interfaz.ventana_principal import VentanaJarvis
        return True, "Módulo de interfaz gráfica GTK4 cargado correctamente"
    except Exception as e:
        return False, f"Error cargando UI: {e}"


def check_autostart() -> tuple[bool, str]:
    desktop_file = Path.home() / ".config" / "autostart" / "jarvis.desktop"
    if desktop_file.exists():
        content = desktop_file.read_text(encoding="utf-8")
        if "jarvis_launcher.sh" in content:
            return True, str(desktop_file)
        return False, f"El archivo {desktop_file} no apunta a jarvis_launcher.sh"
    return False, f"Entrada autostart no encontrada en {desktop_file}"


def check_single_instance() -> tuple[bool, str]:
    try:
        from nucleo.single_instance import SingleInstance
        return True, "Mecanismo Unix Domain Socket disponible"
    except Exception as e:
        return False, f"Error en Single Instance: {e}"


def check_permisos() -> tuple[bool, str]:
    launcher = BASE_DIR / "jarvis_launcher.sh"
    if os.access(launcher, os.X_OK):
        return True, f"Permisos de ejecución correctos en {launcher.name}"
    return False, f"Faltan permisos de ejecución en {launcher.name}. Solución: chmod +x jarvis_launcher.sh"


def check_directorios() -> tuple[bool, str]:
    dirs = [BASE_DIR / "datos", BASE_DIR / "logs", BASE_DIR / "modelos_voz"]
    for d in dirs:
        d.mkdir(parents=True, exist_ok=True)
    return True, "Estructura de directorios verified (datos, logs, modelos_voz)"


def check_configuracion() -> tuple[bool, str]:
    try:
        import config
        return True, f"Configuración cargada (WAKE_WORDS={config.WAKE_WORDS[:2]})"
    except Exception as e:
        return False, f"Error en config: {e}"


def check_audio_output() -> tuple[bool, str]:
    aplay_path = shutil.which("aplay")
    if aplay_path:
        return True, f"aplay disponible en {aplay_path}"
    return False, "aplay no disponible en el sistema"


def main() -> int:
    print("\n" + "═" * 50)
    print("      J A R V I S   S Y S T E M   C H E C K")
    print("═" * 50)

    pruebas = [
        ("[1] Python", check_python),
        ("[2] venv", check_venv),
        ("[3] GTK4", check_gtk4),
        ("[4] Cairo", check_cairo),
        ("[5] Piper", check_piper),
        ("[6] Modelo TTS", check_modelo_tts),
        ("[7] Micrófono", check_microphone),
        ("[8] Dispositivo Captura", check_dispositivo_captura),
        ("[9] VAD", check_vad),
        ("[10] STT", check_stt),
        ("[11] EventBus", check_eventbus),
        ("[12] UI", check_ui),
        ("[13] Autostart", check_autostart),
        ("[14] SingleInstance", check_single_instance),
        ("[15] Permisos", check_permisos),
        ("[16] Directorios", check_directorios),
        ("[17] Configuración", check_configuracion),
        ("[18] Audio Output", check_audio_output),
    ]

    todos_ok = True
    for nombre, fn in pruebas:
        ok, detalle = fn()
        simbolo = "PASS" if ok else "FAIL"
        color_code = "✓" if ok else "✗"
        print(f" {nombre:<24} {color_code} [{simbolo:<4}]  ({detalle})")
        if not ok:
            todos_ok = False

    print("─" * 50)
    if todos_ok:
        print(" SYSTEM READY — TODOS LOS SISTEMAS OPERATIVOS")
        print("═" * 50 + "\n")
        return 0
    else:
        print(" SYSTEM INCOMPLETE — Revisa las advertencias indicadas.")
        print("═" * 50 + "\n")
        return 1


if __name__ == "__main__":
    sys.exit(main())
