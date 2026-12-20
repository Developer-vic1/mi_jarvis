# F1-W · Herramientas de Windows

**Estado BLOQUEADA.** La implementación y la regresión de Windows están en `feature/platform-tools`. Los casos **F1-27** y **F1-28** siguen pendientes de una VM Windows 11 descartable y de una autorización específica para cada prueba. **F1-32** pasa el recorrido técnico de texto a resultado, pero su aceptación depende de todos los casos previos. F0-W conserva la aceptación condicional otorgada por Victor. Kali permanece pendiente.

## Git y alcance

| Hito | Commit |
| --- | --- |
| Candidato que Victor aceptó para F0-W | `99214dc7f81cafd3e3b8f6c9b3d9e77a47b57236` |
| Base F0-W con aceptación y evidencia | `85652b44e59e77eeb82287c3199e46d300a04a0d` |
| Registro y adaptador F1-W | `74ccf5b` |
| Icono oficial de esta rama | `29f4ad9` |
| Despacho común para respuestas de varios turnos y disponibilidad nativa | `6a9b1f6` |
| Candidato reproducido en Windows | `8b33be3979562a6eafe2a8b809e688de4ca4244d` |

`feature/platform-tools` desciende de `fix/core-safety`, conforme a la autorización. Se mantuvieron intactas las ramas `main`, `develop`, datos y diseño. La entrega permanece local. Consulte `git diff --stat 85652b4..feature/platform-tools` para el inventario de archivos.

## Implementación

- `nucleo/platform_tools/registry.py` centraliza 19 especificaciones. Valida argumentos y resultados, vincula sesión y actor, aplica el permiso o la confirmación de F0, limita la espera y evita reintentos de efectos inciertos. Distingue `accepted` de `succeeded`. Los eventos públicos identifican operación, estado y correlación. La salida destinada al usuario viaja por el canal autenticado.
- `Cerebro`, NLP y el gestor de conversación siguen siendo la ruta de entrada. La política se aplica también cuando se completa un argumento en otro turno y al abrir una aplicación desde el catálogo de Godot. Los plugins deterministas no migrados conservan la política F0. Los efectos de plataforma migrados pasan por los contratos tipados.
- `local.py`, `windows.py`, `filesystem.py`, `git_read.py` y `windows_audio.py` conservan las rutas por usuario y separan las implementaciones del núcleo. Godot Neural Core conserva su renderer, los controles de voz y la presentación de eventos. La versión existente de STT con Google permanece en el flujo heredado.

| Herramientas | Windows | Kali Purple |
| --- | --- | --- |
| `apps.list/open`, `system.info` | Inventario confiable de Windows, inicio por ID y métricas reales. | Pendiente GIO/XDG y métricas. |
| `files.list/read/create/copy` | Raíz concedida, apertura por handles, rechazo de junctions y escrituras sin sobrescribir. | Pendiente permisos, enlaces y validación concurrente. |
| `git.status/log/diff` | Git local de lectura con argumentos fijos y salidas acotadas. | Pendiente Git CLI local. |
| `audio.get/set_volume/set_mute` | Core Audio para la salida predeterminada y lectura posterior. | Pendiente detección de PipeWire/WirePlumber o PulseAudio. |
| `windows.list/active/focus` | Ventanas visibles, identificadores por sesión y foco comprobado mediante Win32. | Pendiente sesión Xfce/X11 y contrato de no disponibilidad en Wayland si corresponde. |
| `power.probe/request_shutdown/request_restart` | Consulta real. Solicitudes sensibles deshabilitadas por defecto. Ejecución validada únicamente con un espía. | Pendiente logind, polkit e inhibidores. |

Windows limita el foco en función de la interacción con el escritorio. El primer intento sin foco concedido devolvió denegación. Se repitió con dos ventanas propias de prueba, seleccionando interactivamente la de origen, y se observó el cambio de foco a la otra ventana. El adaptador respeta la decisión de Windows. [Restricciones de SetForegroundWindow](https://learn.microsoft.com/en-us/windows/win32/api/winuser/nf-winuser-setforegroundwindow)

La concesión se gestiona desde la terminal del operador y se guarda en `platform_grants.json` bajo el directorio de configuración del perfil. Si cambia el archivo durante la sesión, las operaciones que dependen de esas concesiones requieren reabrir JARVIS.

```powershell
python main.py
python main.py --text
python main.py --grant-root documentos "<carpeta de prueba>"
python main.py --grant-root-write intercambio "<carpeta de prueba>"
python main.py --grant-repo proyecto "<repositorio de prueba>"
```

En el campo de Godot o en modo texto se puede escribir `recursos del sistema`, `herramienta apps.list {}` o `herramienta git.status {"repo_id":"proyecto"}`. Las concesiones se preparan sobre carpetas y repositorios locales elegidos expresamente.

## Evidencia reproducida

Windows 11 Home 26H2 build 26300.10251, usuario estándar, Godot 4.6.3, Git para Windows 2.56.1 y Python 3.14.11 en la suite. La captura nativa utilizó Python 3.13.18 con PyAudio. Se usaron perfiles temporales, repositorios y archivos sintéticos, ventanas de prueba y bloqueo de conexiones remotas de Python. No se habló durante la captura ni se guardaron muestras de audio.

```powershell
godot --headless --path interface/godot --editor --import
godot --headless --path interface/godot --script tests_or_debug/test_agent_transitions.gd
python -m pytest -q tests -rs --junitxml=windows.junit.xml
python -m tests.platform.windows_desktop_probe --test-output-audio --evidence windows-nativo.json
```

La suite produjo **717 aprobadas, 4 omitidas y 0 fallos**, 46 aprobadas más que la línea base de F0-W. El script headless de Godot verificó 15 transiciones. De los 32 escenarios F1 aplicables al trabajo común y a Windows, 29 tienen evidencia de aprobación y 3 quedan pendientes de validación. Los cuatro casos omitidos de la suite se mantienen.

| Caso omitido | Motivo |
| --- | --- |
| Instalación real de OpenWakeWord | El paquete y el modelo no estaban disponibles. Victor difirió este caso a la fase de voz. |
| Descubrimiento `.desktop` | Inventario XDG propio de Linux. |
| Instancia única AF_UNIX | Ruta GTK legada. La instancia única del TCP local Windows se verificó aparte. |
| Estados GTK/PyGObject | Dependencia y sesión gráfica Linux no disponibles. |

La ventana nativa recibió texto, ejecutó `system.info` y publicó un resultado correlacionado y verificado. La prueba IPC automatizada recibió el resultado en el canal autenticado. Se confirmó el inicio silencioso, un solo proceso de render, datos de arranque del equipo sin coincidencias de JARVIS, dos aperturas expresas del micrófono, dos liberaciones y cierre limpio del puerto. Se invalidó una confirmación viva con backend inerte y cero efectos. Se probó el ajuste de volumen y de silencio, comprobando y restaurando ambos valores nativos. Persisten los avisos históricos de `speech_recognition` por `aifc` y de la intención legada duplicada `CAMBIAR_VENTANA`.

Para repetir la prueba interactiva, ejecute `python main.py` en una sesión de escritorio con un perfil temporal y salida de red bloqueada. Escriba `herramienta system.info {"sections":["memory"]}`, compruebe la respuesta verificada y el indicador de micrófono apagado. Pulse **Hablar**, permanezca en silencio, pulse **Detener** y vuelva a abrir la escucha. Cierre la ventana y compruebe el fin de la captura y que el puerto local 8765 se puede volver a enlazar. La verificación host de una confirmación pendiente se hace únicamente con un backend espía.

## Icono

La imagen suministrada se adaptó con fondo transparente y conservó el cristal cian, el metal y los acentos del emblema. Se incluyeron un PNG de 512 px y un ICO de nueve tamaños entre 16 y 256 px. Windows devolvió el icono configurado por Godot, con coincidencia de píxeles a 16 y 32 px. El lanzador XDG usará el mismo PNG cuando se verifique Kali. [Configuración del icono nativo de Godot](https://docs.godotengine.org/en/stable/classes/class_projectsettings.html#class-projectsettings-property-application-config-windows-native-icon)

## Deuda de validación

| ID | Reproducción pendiente |
| --- | --- |
| F1-27 Windows | Previa autorización separada, preparar una VM Windows descartable sin datos, tomar snapshot, comprobar permiso y confirmar el apagado en el invitado. Observar el apagado desde el host y restaurar el snapshot. |
| F1-28 Windows | Repetir la preparación en una VM descartable, confirmar el reinicio, comprobar desde el host un nuevo arranque y restaurar el snapshot. |
| F1-32 Windows | Con ambas pruebas físicas disponibles, repetir la integración, ausencia de backend y regresión sobre un único candidato con 32/32 criterios aplicables. |
| F0-K y F1-K | Cuando haya una VM Linux gráfica autorizada, documentar compositor y backend, preparar fixtures, repetir F0-K y validar después los adaptadores y la regresión de Windows. No se hicieron pruebas Kali ni se instalaron virtualizadores. |

Los IDs Kali pendientes se enumeran en el resumen estructurado y conservan sus columnas en la matriz. El subresultado F1-24 queda reservado para la validación real de ventanas en Kali si se incluye en el alcance de esa plataforma. Se preservó el reglamento original y no se cambió su JSON de aceptación.

[Matriz de las fases](matriz.csv) · [Resumen estructurado](resultados.json) · [JUnit redactado](windows.junit.xml) · [Pruebas nativas](windows-nativo.json)
