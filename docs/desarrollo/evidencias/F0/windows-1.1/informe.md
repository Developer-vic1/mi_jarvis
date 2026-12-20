# F0-W · Aceptación condicional

Victor aceptó F0-W del commit `99214dc7f81cafd3e3b8f6c9b3d9e77a47b57236` y autorizó iniciar F1-W desde `fix/core-safety`. La aceptación se limita a los resultados comunes y de Windows. Kali sigue pendiente. La decisión no concede merge, publicación ni pruebas reales de apagado o reinicio.

## Validación

La repetición inicial de `ecf1762` reprodujo 670 aprobadas, 4 omitidas y 0 fallos. La prueba nativa de segundo arranque detectó que Windows permitía dos instancias simultáneas. Se corrigió en F0 con reserva exclusiva del puerto y se añadió una regresión que comprueba también su liberación. La nueva prueba nativa conservó una sola ventana y confirmó que el cierre invalidó la solicitud inerte pendiente. [Comportamiento de exclusividad en Winsock](https://learn.microsoft.com/en-us/windows/win32/winsock/using-so-reuseaddr-and-so-exclusiveaddruse)

El candidato final registró **671 aprobadas, 4 omitidas y 0 fallos**, código 0. Los **22 criterios aplicables en común y Windows** pasaron. Windows 11 Home 26H2, build 26300.10251, usuario estándar. Suite con Python 3.14.11 y Godot 4.6.3. Captura física con Python 3.13.18, PyAudio y bloqueo de DNS/sockets remotos de Python. Hubo dos aperturas expresas, dos liberaciones y cero capturas antes de interactuar. Se comprobó salida de procesos propios, puerto libre y cero efectos en la prueba de energía inerte.

| Omisión | Alcance |
| --- | --- |
| Instalación real de OpenWakeWord | Diferida a voz por autorización expresa antes de repetir la suite del candidato. Prueba conservada. |
| Índice `.desktop` | Kali y XDG. |
| Instancia única AF_UNIX | GTK legado en Kali. La instancia Windows de Godot por IPC tiene verificación aparte. |
| Estados GTK/PyGObject | Renderer legado en sesión gráfica Kali. |

Los subresultados Kali pendientes son **F0-02** regresión, **F0-18** arranque, **F0-19** cierre IPC, **F0-20** micrófono, **F0-21** inventario y arranque de texto, y **F0-22** regresión de cierre. No se presume Linux instalado. El archivo v1.1 separado coincidió con el del ZIP y se cotejaron los siete hashes del inventario. Los archivos normativos del paquete se consultaron como insumos. La matriz conserva 54 escenarios y la evidencia histórica queda en la carpeta superior.

La suite se ejecutó con `QT_QPA_PLATFORM=offscreen`, raíz de datos temporal y Godot en PATH. Comandos `godot --headless --path interface/godot --editor --import`, `python -m pytest --collect-only -q tests` y `python -m pytest -q tests -rs --junitxml=windows.junit.xml`. Las pruebas nativas usaron la ventana real y terminaron únicamente procesos de prueba. El inventario de inicio de Windows se hizo en solo lectura.

[Matriz v1.1](matriz.csv) · [Resultados](resultados.json) · [JUnit redactado](windows.junit.xml) · [Preparación F1-W](preparacion-f1w.md)
