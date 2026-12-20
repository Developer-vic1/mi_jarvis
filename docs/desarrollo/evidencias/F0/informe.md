# Fase 0 · Validación de estabilización y seguridad

**Estado BLOQUEADA.** La matriz conserva los 22 criterios obligatorios del reglamento. La revisión obtuvo **2 aprobados, 15 fallidos y 5 pendientes**. F1 queda PENDIENTE. Falta resolver los hallazgos, repetir la evidencia en ambos sistemas y obtener la aceptación de Victor.

## Base y alcance

La rama de evidencia `fix/core-safety` parte de `develop`, commit `01b7f2eb3044189649247daa0683fb50c07ff43e`. El merge reportado contiene `af5d8a8`, la estabilización. `main` sigue en `f10a455`. La rama de datos `feature/data-catalog-hybrid` está en `468bfdc`. Se probó también `563443389417cb982f9c11c4d994434bea3d5194`, la rama aislada Neural Core. Las pruebas se hicieron en dos worktrees independientes. El commit de esta rama registra evidencia y no está integrado en `develop`. Las ramas probadas siguen siendo las indicadas en [git.json](git.json).

Se leyó `AGENTS.md` incluido en el ZIP y se verificaron los seis archivos de su inventario SHA-256. No se encontró `AGENTS.md` en el árbol del repositorio ni en sus directorios superiores. El reglamento maestro adjunto por separado coincide byte a byte con el empaquetado. SHA-256 del ZIP `af8a7a10340a73d20de9311b98bb093f4beac98477d621c0285ad7f8b11e5ddb`. El paquete se usó como norma de validación, sin copiar su instalación sugerida ni registrar una aceptación.

El `PROMPT_MAESTRO.md` del paquete Desde Cero coincide con la copia del paquete de datos. Los dos ZIP de Neural Core también coinciden byte a byte. El plan técnico integral se localizó dentro del paquete de datos. No se localizaron `PLAN_MAESTRO_MI_JARVIS.md`, el ZIP de auditoría integral ni el prompt de integración de datos como archivos independientes en la carpeta de adjuntos. El reglamento de fases limita esta entrega a validación. El lenguaje y los vectores propios, aprendizaje supervisado y no supervisado y memoria de personas, proyectos, objetos y preferencias siguen como contratos futuros.

## Inventario de rutas

| Entrada / componente | Ruta observada y límite de evidencia |
| --- | --- |
| Consola de texto y voz | `main.py` delega en `Cerebro`. La ruta normal usa `nucleo/nlp.py` y `nucleo/intelligence/router.py`. Se comprobó el cálculo local por texto. La voz heredada continúa dependiendo de Google para transcribir. |
| Turnos, fallbacks y alias | `nucleo/conversacion.py` mantiene preguntas, TTL, rechazo y respuestas afirmativas. `nucleo/cerebro.py` resuelve alias, respeta `BLOCKED` en el camino normal y tiene un despacho separado para confirmaciones y datos resueltos en multiturno. No hay decisión de autorización única comprobada al final de todos los caminos. |
| Plugins y macros | `plugins/__init__.py` resuelve manejadores. `plugins/linux.py`, `archivos.py`, `aplicaciones.py`, `desarrollo.py`, `ventanas.py` y `macros/gestor_macros.py` mantienen rutas legadas. Se revisó su posición en el flujo. Las pruebas de energía usaron un espía. Control físico sensible, terminal, Git mutante y macros reales quedan fuera de esta validación. |
| Godot e IPC | `main.py` y `scripts/run_godot_ui.py` inician la ventana y el backend. `nucleo/ui/godot_ipc.py` valida mensajes y delega el catálogo en `godot_capabilities.py`. Neural Core añade `agent_session.py` para voz, texto y decisiones de la conexión propietaria. Las suites cubren IPC local, payloads, desconexión y correlación en ese canal. Eso no acredita una política compartida con todo el runtime legado. |
| UI secundaria y callbacks | GTK y Qt conservan activación manual. Arranque y configuración usan `nucleo/ui/autostart.py` y `godot_settings.py`. `listener_voz`, `monitor_audio`, el bus, botones y controles de estado enlazan con audio, sesión o ejecutor según el modo. Se revisaron sus entradas y se reutilizaron las pruebas existentes. |
| Persistencia | `nucleo/paths.py` resuelve ubicaciones. `nucleo/memoria/memory_engine.py` y SQLite siguen siendo la memoria existente. Las pruebas usaron raíces temporales distintas de la memoria personal. |

## Resultados

| Checkout / Windows 11 | Aprobadas | Omitidas | Fallos |
| --- | ---: | ---: | ---: |
| `develop`, suite completa [JUnit](base-windows.junit.xml) | 617 | 5 | 0 |
| Neural Core, suite completa [JUnit](neural-windows.junit.xml) | 628 | 4 | 0 |
| `develop`, pruebas focalizadas [JUnit](base-targeted.junit.xml) | 67 | 0 | 0 |
| Neural Core, pruebas focalizadas [JUnit](neural-targeted.junit.xml) | 10 | 0 | 0 |

Las suites completas usaron Python 3.14.11, Godot 4.6.3, Qt offscreen y raíces temporales. La ventana nativa y el micrófono físico se comprobaron con Python 3.13.18. El entorno exacto y los códigos de salida están en [entorno.json](entorno.json) y [resultados.json](resultados.json).

Omisiones clasificadas. Los casos de archivos `.desktop`, AF_UNIX y GTK se mantienen pendientes para la plataforma correspondiente. OpenWakeWord exige una instalación de modelo ausente en esta ejecución. El estrés de SettingsWindow en `develop` apunta a `/usr/local/bin/godot`. La rama Neural Core lo resuelve con Godot en PATH y ejecutó la prueba en Windows. Estas omisiones no reciben aprobación retroactiva ni se declaran opcionales.

### Observaciones relevantes

- El cierre físico de la ventana terminó Python y Godot con código 0 y liberó el puerto 8765. En `develop` se midieron 1.782 ms y en Neural Core 1.458 ms en las ejecuciones registradas. La auditoría de arranque en Windows no encontró entradas de JARVIS en Inicio, Run/RunOnce, tareas programadas ni servicios examinados. [Autostart](windows-autostart.json) · [Escritorio base](base-desktop.json) · [Escritorio Neural Core](neural-desktop.json)
- En `develop` PortAudio abrió un stream real antes de interactuar. En Neural Core se observó cero streams al abrir, una apertura tras pulsar Hablar y el cierre al pulsar Detener. Una segunda captura se liberó al cerrar la ventana. No se guardó audio ni se pronunció una frase. Se comprobó un bloqueo de sockets y DNS fuera de loopback en el proceso Python. No se instalaron reglas de firewall ni se probó transcripción. [Traza base](base-desktop.json) · [Traza Neural Core](neural-desktop.json) · [Barrera de red de la prueba](net-self-check.txt)
- Las regresiones de cancelación y negación muestran protecciones existentes. El contrato exigido de confirmación verificable ligada a la acción, argumentos, actor y sesión aún no está cubierto en todos los canales. El estado de expiración en develop es genérico, aunque el reloj de prueba impidió confirmar el turno vencido. [Regresión focalizada](base-targeted.junit.xml) · [Observación aislada](base-contract.json)
- Las comprobaciones aisladas detectaron errores con valores de confianza inválidos, clasificación de una solicitud múltiple como herramienta, despacho señalado como éxito sin postcondición, y un marcador sintético en un log. Los ejecutores de las pruebas fueron espías o rutas puras. La matriz distingue evidencia de ejecución, inspección de contrato y recursos pendientes. [Observación aislada](base-contract.json) · [Matriz obligatoria de la validación inicial](matriz-inicial.csv)

## Reproducción y restauración

Usar dos checkouts de los commits de [git.json](git.json). Revisar los casos existentes antes de correrlos. El script manual de la macro integradora queda fuera de la suite porque abre servicios y apps reales. En cada checkout configurar una raíz externa temporal en `JARVIS_DATA_DIR`, Godot 4.6.3 en PATH, `PYTHONUTF8=1` y `QT_QPA_PLATFORM=offscreen` para las pruebas automatizadas.

```powershell
godot --headless --path interface/godot --editor --import
python -m pytest --collect-only -q tests
python -m pytest -q tests -rs --junitxml=regresion.xml
python -m pytest -q tests/test_estabilizacion.py tests/test_conversacion_multiturno.py tests/intelligence/test_action_semantic_gates.py tests/ui/test_godot_ipc.py
python scripts/install_jarvis_autostart.py status
python main.py --text
```

Para la prueba de escritorio usar un usuario normal y el puerto libre. Ejecutar `python main.py` en sesión gráfica. Registrar ventana, inicio silencioso, la salida de ambos PID y un nuevo bind al puerto tras cerrar. En audio usar autorización separada, observador de PortAudio y ejecución sin red. Comprobar ausencia de captura al abrir, apertura con Hablar, liberación con Detener y liberación al cerrar una captura activa. El observador de esta entrega registró únicamente eventos de apertura y cierre. Los guiones de reproducción se entregan junto con la evidencia.

El observador cerró las instancias de prueba por la ventana nativa. La comprobación de entradas instaladas fue de solo lectura. Las raíces temporales de los worktrees y los resultados se mantienen para revisar. No se modificaron datos, modelos, preferencias ni configuración de arranque instalada. No hay cambios de runtime que revertir.

## Puerta de aceptación

Resolver primero los incumplimientos de F0, mantener la captura explícita demostrada en Neural Core y repetir la matriz en el commit candidato. Por decisión de Victor, Linux queda pendiente. Para levantar ese bloqueo se necesita un escritorio Linux autorizado, con sesión gráfica y dispositivo permitido, y repetir las comprobaciones aplicables. La aceptación se registra después de reunir todas las evidencias exigidas.
