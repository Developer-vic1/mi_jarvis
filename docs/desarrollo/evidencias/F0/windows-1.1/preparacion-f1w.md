# F1-W · Preparación del contrato

La base propuesta es el commit validado de `fix/core-safety` con su evidencia. La autorización de F0-W es la condición para crear `feature/platform-tools` e incorporar código de F1-W. Los 32 escenarios del reglamento v1.1 conservan sus criterios y plataformas.

## Reutilización

- `Cerebro`, NLP y el router determinista proponen intención y argumentos. La política y el gestor de conversación de F0 conservan sesiones, vencimiento y confirmaciones de un solo uso.
- Godot mantiene la conexión propietaria y la captura de voz explícita. Su inventario alimentará el registro común. Los plugins delegarán en el adaptador autorizado para el sistema detectado.
- `JarvisPaths` conserva las rutas por usuario. La memoria existente aporta contexto. Los permisos de raíces y repositorios residen en una decisión explícita del runtime.

## Contratos propuestos

- `ToolSpec` fija ID, versión, esquemas estrictos de entrada y salida, capacidades, riesgo, grants, confirmación, timeout y postcondición.
- `ToolRequest` usa IDs de solicitud y correlación, canal, argumentos tipados, actor, sesión, creación y alcance. El runtime vincula identidad, operación, argumentos, vencimiento y nonce. Los campos desconocidos se rechazan.
- `ToolResult` registra estado, backend, tiempo, código seguro, salida acotada y verificación. Un despacho aceptado espera postcondición. Un timeout mutante incierto queda sin reintento automático.

| Área | Criterio para la futura migración Windows |
| --- | --- |
| Aplicaciones y recursos | ID permitido del inventario, proceso o ventana si se observa, CPU con intervalo y RAM/disco en bytes. [ShellExecuteExW](https://learn.microsoft.com/en-us/windows/win32/api/shellapi/nf-shellapi-shellexecuteexw) |
| Archivos y Git | Raíces y repositorios concedidos. Paths relativos, rechazo de escapes y sobrescritura, protección ante cambio concurrente. Git local de lectura, argumentos fijos y salida acotada. |
| Volumen y ventanas | Comprobar el valor de salida y restaurarlo tras la prueba. Ventanas con IDs efímeros y foco observado cuando Win32 lo permite. [Core Audio](https://learn.microsoft.com/en-us/windows/win32/api/endpointvolume/nf-endpointvolume-iaudioendpointvolume-setmastervolumelevelscalar) · [Foco Win32](https://learn.microsoft.com/en-us/windows/win32/api/winuser/nf-winuser-setforegroundwindow) |
| Energía | Política y ejecutor espía. F1-27 y F1-28 requieren VM Windows descartable y permiso separado. |

Kali conservará los mismos contratos. En una sesión gráfica autorizada se verificará primero F0-K y después el adaptador de F1-K, incluidos GIO/XDG, permisos y enlaces, Git, PipeWire o PulseAudio, ventanas y logind. Un backend ausente informa `not_available` o `unsupported` y su causa.
