# Fase 0 · Revalidación del candidato en Windows

**F0 sigue BLOQUEADA.** Quedan **16 criterios aprobados y 6 pendientes**, con **0 criterios fallidos en el alcance verificado**. Los catorce incumplimientos de verificación aislada quedaron aprobados. F0-20 se corrigió y se verificó en Windows. Su resultado global sigue pendiente por la prueba física de Linux. Linux queda pendiente por indicación de Victor.

## Identificación

- Rama `fix/core-safety`. Código probado `de1f7fd87f76cd014bb36e53d69c2a5f69ea7b92`, sobre `develop` `01b7f2e`.
- Neural Core se conserva mediante la incorporación local del commit `5634433`, registrado en `ec12db0`. `develop`, `main` y las ramas de interfaz y datos conservan sus referencias. La evidencia se registra en un commit aparte del código probado.
- Antes del cambio, la matriz registró 2 aprobados, 15 fallidos y 5 pendientes. [Matriz inicial](matriz-inicial.csv) · [Validación inicial](informe.md) · [Cambios de código](correcciones.md)

## Evidencias Windows

| Verificación | Resultado |
| --- | --- |
| Regresión en Windows 11 Home 26H2, build 26300.10251 | 670 aprobadas, 4 omitidas, 0 fallos. Pytest terminó con código 0. Python 3.14.11, Godot 4.6.3 y Qt offscreen. |
| Pruebas específicas de los criterios F0 | 42 casos de la suite nueva aprobados. Incluyen confirmaciones, sesiones, expiración, concurrencia, argumentos, negaciones, estados y privacidad. Se utilizaron ejecutores espía y datos ficticios para acciones sensibles. |
| Arranque nativo | Una sola ventana Neural Core de 560 × 680. Sin saludo observado, sin entradas de arranque en las ubicaciones examinadas, sin micrófono activo antes de interactuar. |
| Cierre y captura real | Dos aperturas y dos cierres de PortAudio. Detener liberó la primera captura. Cerrar la ventana liberó la segunda y el puerto 8765. Python y Godot terminaron con código 0. Cierre observado en 1.400 ms. |
| Proveedor cognitivo y almacenamiento | Consola local silenciosa con cálculo correcto. Cero imports o requisitos activos de proveedores generalistas en el inventario. Reglas de Git verificadas con archivos señuelo. |

Las cuatro omisiones corresponden a OpenWakeWord no instalado, entradas `.desktop`, sockets Unix y GTK/PyGObject. No se reclasificaron como opcionales. Se mantiene la advertencia previa de `aifc` de SpeechRecognition. El comando ejecutado fue `python -m pytest -q tests -rs --junitxml=windows.junit.xml`, con directorio temporal de datos, Godot en PATH y bloqueo de DNS y sockets remotos de Python. Para el escritorio se usó Python 3.13.18 y PyAudio 0.2.14. La captura silenciosa se ejecutó según la autorización ya otorgada y no probó la transcripción.

[Matriz actualizada](matriz.csv) · [Resultados de máquina](candidato-resultados.json) · [JUnit Windows](candidato-windows.junit.xml) · [Escritorio y micrófono](candidato-windows-escritorio.json) · [Inventario de inicio](candidato-windows-autostart.json) · [Auditoría de dependencias y almacenamiento](candidato-windows-auditoria.json)

## Pendientes de aceptación

F0-02, F0-18, F0-19, F0-20, F0-21 y F0-22 requieren evidencia Linux conforme a sus criterios. La regresión y los tests focalizados tampoco reemplazan la aceptación del candidato integrado. F1 permanece PENDIENTE hasta completar toda la matriz y obtener autorización.

La restauración de la prueba consistió en cerrar la ventana de prueba y verificar que sus procesos y puerto se liberaran. Las bases temporales quedaron aisladas. No se modificó el inicio instalado ni se descargaron datos o modelos. La rama permite revisar o revertir el candidato sin tocar las otras referencias.
