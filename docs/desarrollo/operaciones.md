# Operaciones repetibles

## Abrir y cerrar

1. Ejecuta `python main.py` con Godot en PATH y comprueba que abre la ventana expandida.
2. Cierra desde la ventana. Verifica que salen Python y Godot y que el puerto IPC se libera.
3. Ejecuta `python main.py --text`, escribe `2 + 2` y luego `salir` para aislar el núcleo.
4. Ejecuta `python scripts/run_godot_ui.py --ui-only` para probar el renderer sin voz.

## Revisar arranque heredado

1. Ejecuta `python scripts/install_jarvis_autostart.py status`.
2. Verifica que las rutas correspondan al checkout. `python scripts/install_jarvis_autostart.py remove` retira las entradas cuyo destino coincide con esa instalación de JARVIS.
3. Inspecciona las entradas sin verificar antes de intervenir. Registros, tareas y servicios agregados por otro medio requieren inspección en su propio sistema.

## Probar

`python -m pytest -q tests` ejecuta la suite. Usa un directorio temporal en `JARVIS_DATA_DIR` para aislar los datos. Usa `QT_QPA_PLATFORM=offscreen` para las pruebas Qt automatizadas.

Simula las operaciones sensibles. Verifica que una solicitud vuelve a preguntar tras cancelar o expirar la anterior. Incluye negaciones con y sin wake word.
