# MI_JARVIS

Asistente personal de escritorio en Python con núcleo determinista, memoria SQLite, plugins, macros e interfaz Godot. El arranque es manual y silencioso. La ventana Neural Core abre el micrófono al pulsar Hablar y comparte el cerebro determinista con el modo de texto.

## Instalar y abrir

En Windows usa Python 3.13 para el entorno de voz. En Linux, PyAudio requiere PortAudio y la salida Piper heredada usa `aplay`. Godot debe estar en `PATH` para abrir la interfaz normal.

```bash
python -m venv venv
```

Activa el entorno con `venv\Scripts\Activate.ps1` en Windows o `source venv/bin/activate` en Linux.

```bash
python -m pip install -r requerimientos.txt
python main.py
```

- `python main.py --text` abre la consola de texto sin micrófono. Escribe `salir` para cerrar.
- `python main.py --demo` abre una demostración Godot sin audio.
- `python main.py --gtk` abre la interfaz GTK4 heredada en Linux con PyGObject.
- `python main.py --console` abre la consola de voz heredada.
- `python scripts/install_jarvis_app.py` crea un acceso manual en el menú de aplicaciones de Linux.
- `python scripts/run_godot_ui.py --mode COMPACT` abre el widget Godot explícitamente. El widget Qt requiere `requirements-ui.txt` y `python scripts/run_jarvis_widget.py --widget`.

## Arquitectura y validación

El cerebro usa `nucleo/intelligence`, `nucleo/nlp.py` y `nucleo/conversacion.py` para resolver solicitudes y despachar herramientas. Audio, memoria e interfaz publican eventos mediante `eventos/bus.py`. La transcripción de voz heredada usa Google Speech Recognition. Las consultas deterministas de texto funcionan localmente.

Consulta la [guía Neural Core](docs/desarrollo/neural-core.md), el [flujo Git](docs/desarrollo/flujo-git.md), las [operaciones repetibles](docs/desarrollo/operaciones.md) y el [informe de estabilización](docs/desarrollo/estabilizacion.md).
