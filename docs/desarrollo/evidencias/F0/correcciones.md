# Correcciones F0 · Confirmación, permisos y ciclo de escritorio

La rama `fix/core-safety` conserva la estabilización de `develop`. Reutiliza el commit de Neural Core `5634433` en esta rama, de forma que el candidato conserve la ventana, las animaciones y la captura explícita ya existentes. La rama original de Neural Core y la rama de datos quedan aisladas.

## Operación

- `python main.py` abre Neural Core. Hablar abre la captura y Detener o cerrar libera PortAudio. Las vistas legadas iniciadas por el lanzador comparten el mismo control explícito de micrófono. La consola de texto usa `python main.py --text`.
- Las acciones sensibles pasan por una solicitud. En el escritorio Godot la decisión se realiza en los botones de la solicitud vigente. La consola de texto permite responder explícitamente dentro de su sesión local. Una orden nueva reemplaza la solicitud anterior. La voz heredada puede plantear la solicitud y no autoriza por voz la operación sensible.
- El lanzador entrega la credencial efímera al renderer hijo. Las consultas de estado local siguen disponibles. Los cambios de configuración, herramientas y controles de ventana requieren el renderer vinculado. Los clientes externos de línea de comandos reciben una denegación para cambios sin sesión.
- Python conserva autoridad sobre el micrófono y los efectos. El STT heredado aún usa Google cuando se transcribe una frase. La prueba física Windows captura silencio bajo un bloqueo de DNS y conexiones remotas de Python, con permiso de Victor. No es una prueba de STT offline.

## Contratos aplicados

| Área | Cambio |
| --- | --- |
| Confirmación | El gestor existente emite un ID de solicitud y un token de un solo uso. La sesión, el actor local, la herramienta, la huella canónica de argumentos y el destino aplicable quedan vinculados. Al decidir se comprueban identidad y vencimiento. El ejecutor consume el permiso una sola vez al admitir el efecto. Cancelar, cambiar la orden, expirar, cerrar o desconectar revoca o invalida la solicitud pendiente. |
| Rutas | Una única comprobación de ejecución gobierna plugins y capacidades del renderer. Los turnos de datos terminados vuelven al router al completar la instrucción. El alias recuperado de memoria puede aportar contexto. Para despachar una herramienta se requiere la instrucción directa del usuario. |
| Alcance de herramientas | Se mantienen los plugins deterministas y el código legado. Se rechaza desde el runtime la ejecución libre de scripts, las mutaciones remotas de Git y las macros de desarrollo que dependen de ejecución del proyecto sin concesiones verificadas. El adaptador de energía heredado no intenta ejecutar comandos Linux en Windows. La integración nativa de energía de Windows queda fuera de F0. |
| Interpretación | NLP v1 declara porcentajes. Se valida el origen y el rango antes de convertir a 0–1. Las negaciones y las acciones múltiples, ambiguas o hipotéticas se evalúan antes de despachar. La confianza del clasificador no da permisos. |
| Resultados | Una herramienta puede quedar aceptada, verificada, denegada, fallida, vencida o con timeout. Una salida textual heredada se muestra como resultado informado. La UI solo marca éxito cuando se comprueba una postcondición o el adaptador devuelve un resultado local verificado. |
| Privacidad | Los eventos visuales públicos se limitan a estados y señales. El renderer vinculado recibe respuestas redactadas. Las excepciones técnicas y las transcripciones ya no se incluyen en los registros operativos correspondientes. El cribado de valores sensibles evita guardarlos como nueva interacción y los artefactos privados se ignoran en Git. La memoria histórica no se modifica. |

Una herramienta admitida que ya empezó puede terminar aunque se cierre la sesión. Las confirmaciones pendientes quedan revocadas al cerrar. F0 comprueba energía únicamente con ejecutores espía y datos ficticios. No se instalaron dependencias, modelos ni entradas de inicio.

## Reproducción

Ejecutar con un venv de pruebas, Godot en PATH y `JARVIS_DATA_DIR` en una raíz temporal. Configurar `QT_QPA_PLATFORM=offscreen` para la regresión automatizada.

```powershell
godot --headless --path interface/godot --editor --import
python -m pytest -q tests/test_f0_safety.py tests/ui/test_neural_agent.py tests/ui/test_godot_ipc.py
python -m pytest -q tests -rs --junitxml=windows.junit.xml
python scripts/install_jarvis_autostart.py status
```

Para el escritorio ejecutar el observador de Windows entregado con la evidencia, bajo el bloqueo Python de red usado en la validación inicial. Se comprueban ventana, estado previo a la interacción, apertura y cierre físico de audio, salida de procesos y liberación del puerto. Linux permanece pendiente por decisión de Victor. La matriz exige todas las comprobaciones en los entornos correspondientes y aceptación antes de abrir F1.
