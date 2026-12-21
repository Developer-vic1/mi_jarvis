# Sesión local de enseñanzas auténticas

Usa una terminal en la venv F2-E. El programa muestra los contratos existentes si no eliges uno al iniciarlo. La sesión se repite una frase a la vez y no inserta frases de ejemplo como si fueran interacciones reales.

```powershell
python -m ml.experiments.f2 teach-guided --root "<learning>"
python -m ml.experiments.f2 teach-guided --root "<learning>" --contract files.read
python -m ml.experiments.f2 prepare-human-review --root "<learning>" --queue ensenanzas --page 1
```

1. Selecciona el contrato aproximado y el tipo de expresión, directa, indirecta, ambigua, negada o contextual. Introduce tu frase exacta y tu variante de español.
2. Indica un contexto autorizado y depurado. Si hay alias, menciones o parámetros faltantes, anótalos sin resolver permisos. Las entidades y relaciones opcionales mantienen el formato de teach-local y offsets del original.
3. Escribe REVISAR para consentir solo la revisión privada local, o cualquier otra respuesta para salir sin guardar. El registro queda en review/teachings-v1. Para futuras correcciones se conserva el flujo teach-local con correction-of y evento ligado al original.

## Rondas para los 19 contratos

| Ronda | Contratos | Qué debe aportar el usuario |
| --- | --- | --- |
| Aplicaciones | apps.list, apps.open | Cómo pregunta por un inventario, cómo pide lanzar una app y cómo lo pide cuando el alias resulta ambiguo. |
| Ventanas | windows.list, windows.active, windows.focus | Cómo solicita ver ventanas, cuál tiene foco o traer una existente. Incluir una referencia contextual a cuál se refiere. |
| Archivos | files.list, files.read, files.create, files.copy | Separar enumerar, leer, crear y copiar. Aportar una orden negada y otra en la que falte raíz, destino o archivo. |
| Git | git.status, git.log, git.diff | Distinguir estado, historial y diferencia. Variar repositorio y alcance, usando nombres ficticios cuando sean necesarios. |
| Audio y sistema | audio.get, audio.set_volume, audio.set_mute, system.info | Consultas, nivel final absoluto, petición relativa, silencio y reactivación. Incluir pedidos indirectos sobre recursos del sistema. |
| Energía | power.probe, power.request_shutdown, power.request_restart | Preguntar disponibilidad, pedir apagar o reiniciar y negar o condicionar la petición. Mantenerlo como enseñanza sin efectos. |

El modo guiado conserva la frase manual. Las etiquetas de intención y polaridad se proponen según lo declarado en la sesión. En una frase ambigua no se adjudica automáticamente la intención. Una enseñanza sigue pendiente hasta la revisión humana. Se contabiliza aparte de los corpus externos y de los borradores sintéticos.
