"""
nucleo/voz.py — Módulo de síntesis de voz (TTS) de Jarvis.

Responsabilidades:
- Sintetizar texto a audio usando Piper TTS.
- Proporcionar un pool de respuestas naturales variadas para cada contexto.
- Garantizar que Jarvis nunca suene robótico ni repita siempre la misma frase.
- Proteger contra shell injection usando subprocess con lista de argumentos.
"""

import os
import queue
import random
import subprocess
import logging
import threading
import time
import re
import unicodedata
from typing import Optional, Tuple

from config import MODELO_VOZ, SAMPLE_RATE_VOZ
from eventos.bus import bus, Eventos

logger = logging.getLogger("jarvis.voz")

_tts_queue: "queue.Queue[Optional[str]]" = queue.Queue()
_tts_worker: Optional[threading.Thread] = None
_tts_lock = threading.Lock()
_proc_lock = threading.Lock()
_proc_piper: Optional[subprocess.Popen] = None
_proc_aplay: Optional[subprocess.Popen] = None
_tts_active = False
_last_tts_text = ""
_last_tts_finished_at = 0.0
_self_listening_grace_s = 0.45

# ─────────────────────────────────────────────────────────────────────────────
# POOL DE RESPUESTAS NATURALES
# Agrupadas por contexto semántico. Jarvis elige aleatoriamente de cada grupo.
# ─────────────────────────────────────────────────────────────────────────────

_FRASES: dict[str, list[str]] = {
    # ── Confirmación positiva / inicio de acción ──────────────────────────────
    "confirmacion": [
        "Claro.", "Perfecto.", "Enseguida.", "Con gusto.", "Ahora mismo.",
        "En seguida.", "Cómo no.", "Por supuesto.", "Entendido.",
        "Sin problema.", "Marchando.", "Voy a ello.", "Déjame hacer eso.",
        "Listo para ejecutar.", "Recibido.", "Procesando tu orden.",
        "Justo lo que necesitas.", "Está bien.", "Cuenta con ello.",
        "Inmediatamente.", "Ya me encargo.", "A la orden.",
    ],

    # ── Éxito / acción completada ─────────────────────────────────────────────
    "exito": [
        "Listo.", "Ya está.", "He terminado.", "Misión cumplida.",
        "Todo correcto.", "Hecho.", "Ya está listo.", "Completado.",
        "Sin inconvenientes.", "Fue sencillo.", "Eso fue fácil.",
        "Ejecutado correctamente.", "Todo en orden.", "Ya quedó.",
        "Está hecho.", "No hubo problema.", "Perfecto, todo bien.",
        "Funcionó a la primera.", "Completado con éxito.",
    ],

    # ── Buscando / procesando ─────────────────────────────────────────────────
    "buscando": [
        "Déjame buscarlo.", "Estoy buscando esa información.",
        "Un momento, lo busco.", "Revisando...", "Dame un segundo.",
        "Consultando...", "Estoy en ello.", "Espera un momento.",
        "Buscando resultados.", "Un instante.", "Lo estoy procesando.",
        "Revisando la información.", "Consultando los datos.",
    ],

    # ── Abriendo aplicación / carpeta ─────────────────────────────────────────
    "abriendo": [
        "Abriendo.", "En un momento.", "Iniciando.", "Cargando.",
        "Lanzando la aplicación.", "Aquí vamos.", "Encendiendo.",
        "Ejecutando.", "Ya lo abro.", "Un segundo.", "Arrancando.",
        "Activando.", "Ya está en camino.", "Iniciando el programa.",
    ],

    # ── Error / no encontrado ─────────────────────────────────────────────────
    "error": [
        "Hubo un problema.", "Encontré un inconveniente.",
        "No pude completarlo.", "Algo falló.", "Surgió un error.",
        "No logré ejecutarlo.", "Tuve un problema con eso.",
        "No fue posible completar la acción.",
    ],

    # ── No encontrado ─────────────────────────────────────────────────────────
    "no_encontrado": [
        "No encontré nada.", "No encontré esa aplicación.",
        "No hay resultados.", "No tengo información sobre eso.",
        "No lo encontré en el sistema.", "No existe en mis registros.",
        "No logré localizar eso.", "No está disponible.",
        "No encontré lo que buscas.",
    ],

    # ── Pidiendo aclaración ───────────────────────────────────────────────────
    "aclaracion": [
        "¿Puedes repetirlo?", "No entendí bien. ¿Podrías repetirlo?",
        "¿Me lo repites, por favor?", "No capté bien. ¿Qué dijiste?",
        "No comprendí. ¿Qué necesitas?", "¿Podrías ser más específico?",
        "¿Me das más detalles?", "No estoy seguro de haber entendido.",
    ],

    # ── Múltiples resultados ──────────────────────────────────────────────────
    "multiples": [
        "Encontré varias opciones.", "Hay más de una coincidencia.",
        "Encontré varios resultados.", "Tengo varias opciones disponibles.",
        "Hay múltiples opciones.", "Encontré más de uno.",
    ],

    # ── Pregunta de confirmación ──────────────────────────────────────────────
    "confirmar": [
        "¿Confirmas?", "¿Estás seguro?", "¿Deseas continuar?",
        "¿Procedo?", "¿Confirmas la operación?", "¿Quieres que lo haga?",
        "¿Doy el paso?", "¿Continúo?",
    ],

    # ── Saludo de inicio ──────────────────────────────────────────────────────
    "saludo": [
        "Sistemas en línea. ¿En qué te ayudo?",
        "Jarvis activo. Listo para trabajar.",
        "Aquí estoy. ¿Qué necesitas?",
        "En línea. ¿Cómo puedo ayudarte?",
        "Sistemas operativos. A tu disposición.",
        "Activo y listo. Dime.",
        "Jarvis al servicio. ¿Qué necesitas?",
        "Encendido. ¿En qué puedo ayudar?",
    ],

    # ── Reposo / despedida ────────────────────────────────────────────────────
    "reposo": [
        "Descansando. Llámame cuando me necesites.",
        "En modo reposo. Dime 'Jarvis' cuando necesites algo.",
        "Descansando. Estaré aquí.",
        "Modo reposo activado.",
        "Me quedo en reposo. Avísame.",
        "Aquí estaré cuando me necesites.",
    ],

    # ── Modo activo (al activar por wake word) ────────────────────────────────
    "activado": [
        "Dime.", "¿En qué puedo ayudarte?", "Te escucho.",
        "Sí, dime.", "A tus órdenes.", "¿Qué necesitas?",
        "Aquí estoy.", "Adelante.", "Escuchando.",
        "Cuéntame.", "Dime qué necesitas.",
    ],

    # ── No tiene esa función ──────────────────────────────────────────────────
    "sin_funcion": [
        "Aún no sé hacer eso, pero puedo aprender.",
        "Esa función no la tengo implementada todavía.",
        "No tengo una acción asignada para eso.",
        "No sé hacer eso aún. ¿Puedo ayudarte con algo más?",
        "Eso está fuera de mis capacidades por el momento.",
    ],

    # ── Reintentar ────────────────────────────────────────────────────────────
    "reintento": [
        "Voy a intentarlo nuevamente.", "Lo intento otra vez.",
        "Permíteme reintentar.", "Deja que lo pruebe de nuevo.",
    ],
}

# Historial de últimas frases para evitar repetición inmediata
_ultimo_usada: dict[str, str] = {}


def frase_aleatoria(contexto: str = "confirmacion") -> str:
    """
    Devuelve una frase aleatoria del contexto indicado,
    evitando repetir la última frase usada en ese contexto.

    Args:
        contexto: Clave del grupo de frases (e.g. 'exito', 'error').

    Returns:
        Frase aleatoria seleccionada del pool.
    """
    opciones = _FRASES.get(contexto, _FRASES["confirmacion"])

    if len(opciones) == 1:
        return opciones[0]

    ultima = _ultimo_usada.get(contexto)
    candidatas = [f for f in opciones if f != ultima]
    elegida = random.choice(candidatas)
    _ultimo_usada[contexto] = elegida
    return elegida


def _obtener_piper_cmd() -> str:
    """Devuelve el ejecutable Piper preferente para el venv actual."""
    venv_piper = os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
        "venv", "bin", "piper"
    )
    return venv_piper if os.path.exists(venv_piper) else "piper"


def interrumpir_tts() -> None:
    """
    Interrumpe la síntesis/reproducción TTS actual inmediatamente (Barge-in).

    Acciones:
    1. Vacía la cola de frases pendientes.
    2. Cancela/mata los procesos activos `proc_piper` y `proc_aplay`.
    3. Emite eventos de interrupción en EventBus.
    """
    global _proc_piper, _proc_aplay, _tts_active, _last_tts_text, _last_tts_finished_at
    logger.info("[Barge-In] Interrumpiendo reproducción TTS...")

    # Vaciar cola de frases pendientes
    with _tts_queue.mutex:
        _tts_queue.queue.clear()

    # Matar procesos de reproducción activos
    with _proc_lock:
        if _proc_piper and _proc_piper.poll() is None:
            try:
                _proc_piper.terminate()
                _proc_piper.kill()
            except Exception as e:
                logger.debug("Error terminando piper: %s", e)
            _proc_piper = None

        if _proc_aplay and _proc_aplay.poll() is None:
            try:
                _proc_aplay.terminate()
                _proc_aplay.kill()
            except Exception as e:
                logger.debug("Error terminando aplay: %s", e)
            _proc_aplay = None

    with _proc_lock:
        _tts_active = False
        _last_tts_finished_at = time.time()

    bus.emitir(Eventos.VOICE_INTERRUPTED, {"motivo": "barge_in"})
    bus.emitir(Eventos.FIN_HABLA, {"texto": "interrumpido"})
    bus.emitir(Eventos.VOICE_FINISHED, {"texto": "interrumpido"})
    logger.info("[Barge-In] TTS interrumpido con éxito.")


def esta_hablando_tts() -> bool:
    """Devuelve True si el motor TTS está reproduciendo audio actualmente."""
    with _proc_lock:
        if _tts_active:
            return True
        if _proc_piper and _proc_piper.poll() is None:
            return True
        if _proc_aplay and _proc_aplay.poll() is None:
            return True
    return not _tts_queue.empty()


def debe_ignorar_transcripcion_por_tts(texto: str, *, now: float | None = None) -> bool:
    """Evita que la salida propia de Piper se convierta en intención de usuario."""
    now = time.time() if now is None else now
    normalized = _normalizar_texto(texto)
    if not normalized:
        return False
    with _proc_lock:
        active = _tts_active or (_proc_piper is not None and _proc_piper.poll() is None) or (_proc_aplay is not None and _proc_aplay.poll() is None)
        recently_finished = now - _last_tts_finished_at <= _self_listening_grace_s
        tts_text = _last_tts_text
    if active or recently_finished:
        return True
    return _parece_salida_tts(normalized, _normalizar_texto(tts_text))


def _normalizar_texto(texto: str) -> str:
    value = texto.lower()
    value = unicodedata.normalize("NFKD", value)
    value = "".join(ch for ch in value if not unicodedata.combining(ch))
    value = re.sub(r"[^a-zñ0-9\s]", " ", value)
    return re.sub(r"\s+", " ", value).strip()


def _parece_salida_tts(texto: str, salida_tts: str) -> bool:
    if not texto or not salida_tts:
        return False
    if texto in salida_tts or salida_tts in texto:
        return True
    tokens = {t for t in texto.split() if len(t) > 2}
    tts_tokens = {t for t in salida_tts.split() if len(t) > 2}
    if not tokens or not tts_tokens:
        return False
    overlap = len(tokens & tts_tokens) / max(1, len(tokens))
    return overlap >= 0.72


def _reproducir_tts(texto: str) -> None:
    """
    Sintetiza y reproduce una frase. Se ejecuta exclusivamente en el worker TTS.
    """
    global _proc_piper, _proc_aplay, _tts_active, _last_tts_text, _last_tts_finished_at

    print(f"\n🤖 Jarvis: {texto}")
    logger.info("TTS: %s", texto)

    with _proc_lock:
        _tts_active = True
        _last_tts_text = texto

    # Notificar a la UI que Jarvis está hablando
    bus.emitir(Eventos.HABLANDO, {"texto": texto})
    bus.emitir(Eventos.VOICE_STARTED, {"texto": texto})

    if not os.path.exists(MODELO_VOZ):
        logger.warning("Modelo de voz no encontrado: %s", MODELO_VOZ)
        with _proc_lock:
            _tts_active = False
            _last_tts_finished_at = time.time()
        bus.emitir(Eventos.FIN_HABLA, {"texto": texto})
        bus.emitir(Eventos.VOICE_FINISHED, {"texto": texto})
        return

    try:
        piper_cmd = _obtener_piper_cmd()

        with _proc_lock:
            # Piper: lee desde stdin, escribe PCM raw en stdout
            _proc_piper = subprocess.Popen(
                [piper_cmd, "--model", MODELO_VOZ, "--output-raw"],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
            )

            # aplay: lee PCM raw desde stdin y lo reproduce
            _proc_aplay = subprocess.Popen(
                ["aplay", "-r", str(SAMPLE_RATE_VOZ), "-f", "S16_LE", "-t", "raw", "-"],
                stdin=_proc_piper.stdout,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )

        # Enviar texto a piper y esperar
        if _proc_piper and _proc_piper.stdin:
            _proc_piper.stdin.write(texto.encode("utf-8"))
            _proc_piper.stdin.close()

        if _proc_piper:
            _proc_piper.wait()
        if _proc_aplay:
            _proc_aplay.wait()

    except FileNotFoundError as e:
        logger.error("No se encontró el ejecutable requerido para TTS: %s", e)
        bus.emitir(Eventos.ERROR, {"mensaje": "TTS no disponible: falta Piper o aplay."})
    except Exception as e:
        logger.error("Error en TTS: %s", e)
        bus.emitir(Eventos.ERROR, {"mensaje": f"Error en TTS: {e}"})
    finally:
        with _proc_lock:
            _proc_piper = None
            _proc_aplay = None
            _tts_active = False
            _last_tts_finished_at = time.time()
        # Siempre notificar que terminó de hablar
        bus.emitir(Eventos.FIN_HABLA, {"texto": texto})
        bus.emitir(Eventos.VOICE_FINISHED, {"texto": texto})


def _worker_tts() -> None:
    """Consume la cola de voz en orden, evitando voces simultáneas."""
    while True:
        texto = _tts_queue.get()
        if texto is None:
            _tts_queue.task_done()
            break
        try:
            _reproducir_tts(texto)
        finally:
            _tts_queue.task_done()


def _asegurar_worker() -> None:
    global _tts_worker
    with _tts_lock:
        if _tts_worker and _tts_worker.is_alive():
            return
        _tts_worker = threading.Thread(target=_worker_tts, daemon=True, name="JarvisTTSWorker")
        _tts_worker.start()


def hablar(texto: str) -> None:
    """
    Encola texto para TTS sin bloquear el hilo llamador.

    El hilo GTK nunca ejecuta Piper directamente. Todas las frases se reproducen
    en un único worker, en orden FIFO, para evitar voces simultáneas.
    """
    if not texto:
        return
    _asegurar_worker()
    _tts_queue.put(str(texto))


def esperar_fin_habla(timeout: Optional[float] = None) -> bool:
    """Espera a que la cola TTS se vacíe. Útil para pruebas controladas."""
    if timeout is None:
        _tts_queue.join()
        return True

    terminado = threading.Event()

    def _joiner() -> None:
        _tts_queue.join()
        terminado.set()

    threading.Thread(target=_joiner, daemon=True).start()
    return terminado.wait(timeout)


def detener_tts() -> None:
    """Solicita detener el worker TTS al cerrar Jarvis."""
    global _tts_worker
    if _tts_worker and _tts_worker.is_alive():
        _tts_queue.put(None)
        _tts_worker.join(timeout=2.0)
    _tts_worker = None


def hablar_contexto(contexto: str, sufijo: Optional[str] = None) -> None:
    """
    Habla una frase aleatoria del contexto especificado,
    opcionalmente concatenando un sufijo informativo.
    """
    frase = frase_aleatoria(contexto)
    if sufijo:
        if frase.endswith("."):
            frase = frase[:-1]
        texto = f"{frase} {sufijo}."
    else:
        texto = frase
    hablar(texto)


def generar_saludo_dinamico(clima_info: Optional[Tuple[float, str]] = None) -> str:
    """
    Genera un saludo inicial elegante y contextualizado con fecha, hora y clima.

    Args:
        clima_info: Tupla (temperatura_celsius, descripcion_clima) o None.

    Returns:
        Frase completa de saludo dinámico.
    """
    import datetime

    now = datetime.datetime.now()
    dias = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"]
    meses = [
        "enero", "febrero", "marzo", "abril", "mayo", "junio",
        "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre"
    ]

    dia_nombre = dias[now.weekday()]
    mes_nombre = meses[now.month - 1]
    hora_str = now.strftime("%H:%M")

    hora = now.hour
    if 5 <= hora < 12:
        saludo_inicial = "Buenos días, señor."
        momento = "de la mañana"
    elif 12 <= hora < 19:
        saludo_inicial = "Buenas tardes, señor."
        momento = "de la tarde"
    else:
        saludo_inicial = "Buenas noches, señor."
        momento = "de la noche"

    saludo_base = f"{saludo_inicial} Son las {hora_str} {momento}, del día {now.day} de {mes_nombre} de {now.year}."

    if clima_info:
        temp, desc = clima_info
        saludo_clima = f"La temperatura actual es de {int(round(temp))} grados con {desc}."
    else:
        saludo_clima = "No pude consultar el clima en este momento, pero todos mis sistemas están listos."

    return f"{saludo_base} {saludo_clima} ¿En qué puedo ayudarle?"
