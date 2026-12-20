"""Entradas manuales de escritorio y consola para JARVIS."""

import argparse
import logging
import logging.handlers
import os
import sys
from contextlib import ExitStack

# Asegurar que el directorio raíz del proyecto está en el PATH
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from config import LOG_PATH, LOG_MAX_BYTES, LOG_BACKUP_COUNT, MODO_DEBUG
from nucleo.paths import paths
from nucleo.privacy import PrivateLogFormatter


def configurar_logging() -> None:
    """
    Configura el sistema de logging de Jarvis.

    Escribe en archivo rotativo (jarvis.log) y en consola si está en modo debug.
    """
    log_path = paths.logs_dir / "jarvis.log" if os.getenv("JARVIS_DATA_DIR") else LOG_PATH
    os.makedirs(os.path.dirname(log_path), exist_ok=True)

    nivel = logging.DEBUG if MODO_DEBUG else logging.INFO

    # Handler de archivo rotativo
    file_handler = logging.handlers.RotatingFileHandler(
        log_path,
        maxBytes=LOG_MAX_BYTES,
        backupCount=LOG_BACKUP_COUNT,
        encoding="utf-8",
    )
    file_handler.setLevel(nivel)
    file_handler.setFormatter(PrivateLogFormatter(
        "%(asctime)s | %(levelname)-8s | %(name)-20s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    ))

    # Handler de consola (siempre para advertencias+; debug solo si MODO_DEBUG)
    handlers: list[logging.Handler] = [file_handler]
    console_handler = logging.StreamHandler()
    console_level = logging.DEBUG if MODO_DEBUG else logging.WARNING
    console_handler.setLevel(console_level)
    console_handler.setFormatter(PrivateLogFormatter(
        "%(levelname)-8s | %(name)-20s | %(message)s"
    ))
    handlers.append(console_handler)

    logging.basicConfig(
        level=nivel,
        handlers=handlers,
    )


def _imprimir_banner() -> None:
    """Muestra el banner de inicio en consola."""
    print("\n" + "═" * 60)
    print("  🤖  J A R V I S  —  Asistente Personal")
    print("  Ubuntu Linux · Python 3.12 · Piper TTS")
    print("═" * 60)
    print("  Di 'Jarvis' para activarme.")
    print("  Di 'descansa' para pasar a modo reposo.")
    print("  Di 'apagar sistema' para salir.")
    print("  [Ctrl+C] para interrumpir.")
    print("═" * 60 + "\n")


def iniciar_jarvis_app(modo_demo: bool = False) -> int:
    """Inicializa Jarvis en modo GTK y lanza la aplicación de escritorio."""
    configurar_logging()
    logger = logging.getLogger("jarvis.main")
    logger.info("=" * 50)
    logger.info("Jarvis GTK iniciando...")

    # ── Importaciones diferidas (no cargar GTK en modo --help o --console) ──
    try:
        import gi
        gi.require_version("Gtk", "4.0")
        from gi.repository import GLib
        from interfaz.ventana_principal import AppJarvis
    except Exception as e:
        logger.error("No se pudo cargar GTK: %s", e, exc_info=True)
        print(
            f"Error: No se pudo iniciar la interfaz GTK.\n"
            f"Detalle: {e}\n"
            f"Intenta: ./venv/bin/python main.py --console"
        )
        return 1

    # ── Single Instance ────────────────────────────────────────────────────────
    from nucleo.single_instance import verificar_instancia_unica, liberar_instancia

    # Callback para cuando otra instancia pida que nos mostremos
    # (se llama desde hilo secundario; usamos GLib.idle_add para seguridad GTK)
    _app_ref: list = []  # Referencia mutable a la app

    def _mostrar_ventana() -> None:
        """Trae Jarvis al frente si se intenta abrir otra instancia."""
        logger.info("Señal 'mostrar' recibida de otra instancia.")
        if _app_ref:
            GLib.idle_add(_app_ref[0].mostrar_ventana)

    es_primera_instancia = verificar_instancia_unica(callback_mostrar=_mostrar_ventana)
    if not es_primera_instancia:
        logger.info("Jarvis ya está ejecutándose. Activando instancia existente.")
        print("Jarvis ya está en ejecución. Activando la ventana existente.")
        return 0

    # ── Inicializar núcleo ────────────────────────────────────────────────────

    with ExitStack() as cleanup:
        cleanup.callback(liberar_instancia)
        app = AppJarvis(modo_demo=modo_demo)
        _app_ref.append(app)
        if not modo_demo:
            from scripts.run_godot_ui import start_python_runtime
            try:
                runtime = start_python_runtime()
                cleanup.callback(runtime.stop)
            except RuntimeError as exc:
                logger.warning("Audio no disponible: %s", exc)
        try:
            return app.run([sys.argv[0]])
        except KeyboardInterrupt:
            return 0


def iniciar_jarvis_console() -> None:
    """Mantiene el bucle de consola clásico como modo de fallback."""
    configurar_logging()
    logger = logging.getLogger("jarvis.main")
    logger.info("=" * 50)
    logger.info("Jarvis consola iniciando...")

    _imprimir_banner()

    from nucleo.cerebro import inicializar, procesar_comando, verificar_timeout
    from nucleo.escucha import escuchar_microfono, recalibrar_microfono
    from nucleo.voz import detener_tts, esperar_fin_habla

    inicializar()
    sin_habla = 0
    try:
        while True:
            verificar_timeout()
            texto = escuchar_microfono()
            if texto:
                sin_habla = 0
                procesar_comando(texto)
                esperar_fin_habla(timeout=5)
            else:
                sin_habla += 1
                if sin_habla == 20:
                    recalibrar_microfono()
                    sin_habla = 0
    except KeyboardInterrupt:
        return
    finally:
        detener_tts()


def iniciar_jarvis_texto() -> None:
    """Usa el mismo núcleo con teclado y salida de texto."""
    configurar_logging()
    from nucleo.cerebro import Cerebro

    from nucleo.conversacion import GestorConversacion

    cerebro = Cerebro(salida=lambda texto: None, conversacion=GestorConversacion(), platform_channel="local_text")
    cerebro.inicializar()
    try:
        while True:
            texto = input("Tú> ").strip()
            if texto.casefold() in {"salir", "/salir"}:
                break
            if texto:
                if not cerebro.sesion_activa:
                    cerebro._activar_sesion_silenciosa()
                respuesta = cerebro.procesar(texto)
                if respuesta:
                    print(f"JARVIS> {respuesta}")
    except (EOFError, KeyboardInterrupt):
        return
    finally:
        cerebro.conversacion.limpiar()
        cerebro.conversacion.session.close()


def parsear_argumentos() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Abre JARVIS manualmente.")
    modos = parser.add_mutually_exclusive_group()
    modos.add_argument("--console", action="store_true", help="Consola de voz heredada.")
    modos.add_argument("--text", action="store_true", help="Consola de texto sin micrófono.")
    modos.add_argument("--gtk", action="store_true", help="Interfaz GTK4 heredada en Linux.")
    modos.add_argument("--demo", action="store_true", help="Demostración gráfica sin micrófono.")
    modos.add_argument("--grant-root", nargs=2, metavar=("ID", "DIRECTORIO"), help="Concede lectura de una carpeta local.")
    modos.add_argument("--grant-root-write", nargs=2, metavar=("ID", "DIRECTORIO"),
                        help="Concede lectura y creación sin sobrescribir dentro de una carpeta local.")
    modos.add_argument("--grant-repo", nargs=2, metavar=("ID", "REPOSITORIO"),
                        help="Concede inspección Git local de un repositorio.")
    return parser.parse_args()


if __name__ == "__main__":
    args = parsear_argumentos()
    if selected := args.grant_root or args.grant_root_write or args.grant_repo:
        from nucleo.platform_tools.local import record_grant
        from nucleo.platform_tools.registry import ToolError

        try:
            record_grant("repos" if args.grant_repo else "roots", *selected, write=bool(args.grant_root_write))
        except (OSError, ValueError, ToolError):
            print("No se pudo guardar la concesión local.", file=sys.stderr)
            sys.exit(2)
        print(f"Concesión local registrada: {selected[0]}.")
    elif args.text:
        iniciar_jarvis_texto()
    elif args.console:
        iniciar_jarvis_console()
    elif args.gtk:
        sys.exit(iniciar_jarvis_app(modo_demo=args.demo))
    else:
        from scripts.run_godot_ui import main

        sys.exit(main(["--demo", "--ui-only"] if args.demo else []))
