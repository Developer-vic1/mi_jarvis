# Primera etapa de MI_JARVIS

## Alcance

La revisión partió de `f10a455`. `main` era la única rama local y remota. Se revisaron los siete commits, los arranques Python, GTK, Godot y Qt, los instaladores, la cadena de audio, el enrutador, los plugins, las macros, SQLite y las suites asociadas. Los componentes deterministas, los recursos de Godot y los datos de usuario siguen disponibles.

La rama `feature/estabilizacion-arranque-seguro` parte de `develop`. El flujo de integración y las verificaciones repetibles están en [flujo Git](flujo-git.md) y [operaciones](operaciones.md).

## Cambios y archivos

| Área | Archivos |
| --- | --- |
| Arranque manual y auditoría de entradas heredadas | `main.py`, `jarvis_launcher.sh`, `scripts/{install_jarvis_app,install_jarvis_autostart,run_godot_ui,run_jarvis_widget}.py`, `nucleo/ui/autostart.py`, `interfaz/configuracion_window.py`, `diagnostico.py`, `test_completo.sh`. Retirado `jarvis.desktop` heredado. |
| Ventana expandida y cierre | `interface/godot/scripts/{main,expanded_assistant,settings_window}.gd`, `nucleo/ui/{godot_ipc,godot_settings,qt_app}.py`. Las preferencias antiguas de permanencia quedan deshabilitadas. |
| Ciclo de audio | `nucleo/{voz,escucha,listener_voz}.py`, `nucleo/audio/stt/ringbuffer_source.py`, `nucleo/audio/wake_word/personalization.py`. Cancelación de la captura, las colas y los procesos de voz. Importación diferida de scikit-learn. |
| Acciones y respuestas locales | `nucleo/{cerebro,conversacion}.py`, `nucleo/intelligence/{router,response_composer,self_model,types}.py`, `plugins/{archivos,linux,desarrollo,definiciones}.py`. El gestor de conversación consume la confirmación y la negación bloquea el despacho. |
| Retirada del proveedor generativo | `nucleo/llm/`, `nucleo/runtime/{model_registry,portable_runtime}.py`, `runtime/linux-x86_64/llama/`, scripts y pruebas exclusivos del proveedor. Se conservó el planificador genérico. |
| Pruebas, entorno y documentación | `tests/test_estabilizacion.py`, suites de integración, audio, interfaz, NLP y diálogos, `config.py`, `requerimientos.txt`, `.gitignore`, `README.md` y `docs/`. |

El inventario exacto de la fase se obtiene con `git diff --name-status main...develop`.

## Validación

- Windows 11, Python 3.14.11. Suite completa con 617 pruebas aprobadas, 5 omitidas y cero fallos. Las omisiones corresponden a requisitos de plataforma, interfaz o modelo de voz opcional.
- Windows 11, Python 3.13.18 y Godot 4.6.3. Ventana expandida de 780 × 700 con y sin audio. La prueba con audio verificó un stream activo, cierre silencioso, terminación de Python y Godot y liberación del puerto IPC. Se verificó también el arranque headless desde una copia sin caché de Godot.
- Subproceso de consola de texto. Arranque manual y salida limpia con un cálculo determinista. Pruebas de regresión de entradas de arranque, widget optativo, ausencia de solicitudes al proveedor de lenguaje, cancelaciones, negaciones, liberación de IPC y parada de TTS.
- En Windows no se encontraron entradas de JARVIS en Inicio, Run, RunOnce, tareas programadas ni servicios inspeccionados. No se modificó la configuración instalada. La retirada de entradas de Windows y Linux se comprobó con archivos temporales y contenido verificado.

## Límites y siguiente fase

Quedan pendientes el cierre y la captura en un escritorio Linux real, el inicio de sesión real en ambos sistemas y las pruebas físicas de TTS y wake word entrenada. La voz heredada aún usa Google Speech Recognition y la salida Piper con `aplay` sigue orientada a Linux. La detección de hardware en Godot confirmó la RTX 5060 y el controlador 592.19. La compatibilidad del entrenamiento CUDA se deja para la etapa correspondiente.

La siguiente rama recomendada es `feature/politica-ejecucion`, desde `develop`. Unificará las comprobaciones de permisos de los plugins y del catálogo Godot, conectará los controles de micrófono con el motor y distinguirá resultados fallidos de éxitos. Después se podrá iniciar la fase de lenguaje propio con TF-IDF, ejemplos corregidos y pruebas congeladas.
