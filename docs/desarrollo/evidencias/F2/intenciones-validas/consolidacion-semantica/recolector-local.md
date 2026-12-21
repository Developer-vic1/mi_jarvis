# Recolector local de enseñanzas F2-E

La entrada teach-local acepta una enseñanza explícita en JSON UTF-8 por entrada estándar. Valida 32 KiB máximos, longitud de campos, spans de entidades, relaciones, consentimiento explícito y pertenencia al registro F1 si se señala un contrato. El filtro local retiene patrones comunes de secretos y datos identificativos, pero requiere que el operador retire información privada antes de entregar texto. El contexto es un resumen manual. No existe captura de audio, pantalla o historial.

Cada alta se guarda en review/teachings-v1 dentro de un workspace fuera de Git, con identificador nuevo, fecha UTC y procedencia declarada por el operador. Una corrección escribe otro evento ligado al identificador original y conserva la captura anterior. El consentimiento se limita a revisión privada local. Las respuestas del CLI devuelven ID y estado, sin repetir el texto. Las notas, entidades y relaciones permanecen locales. Las pruebas usaron fixtures temporales.

## Formato de entrada

```json
{
  "original_text": "Lee nota.txt de carpeta solar",
  "locale": "es-BO",
  "expected_intent": "file.read_text",
  "domain": "in_domain",
  "mode": "request",
  "polarity": "positive",
  "f1_reference": "files.read",
  "entities": [
    {"type": "file_mention", "start": 4, "end": 12, "literal": "nota.txt"},
    {"type": "root_mention", "start": 16, "end": 29, "literal": "carpeta solar"}
  ],
  "relations": [{"kind": "located_in", "from": 0, "to": 1}],
  "missing_parameters": ["root_id"],
  "clarification": ["identify_granted_root"],
  "context": {"summary": "Raíz ficticia por resolver.", "platform": "Windows"},
  "consent": {"scope": "private_local_review", "acknowledged": true, "version": 1}
}
```

Las relaciones apuntan a índices de entidades dentro de la fila. Para corregir se reemplaza original_text en la entrada por correction_note y se envía la anotación corregida completa con --correction-of ID. El texto original se toma del evento guardado. No se aceptan decision, permisos, IDs de sesión, aprobación de entrenamiento ni confirmaciones en la entrada. El evento nuevo queda pendiente de revisión.

En PowerShell 7, usando la venv F2-E y el catálogo local fijado en PYTHONPATH:

```powershell
$OutputEncoding = [Text.UTF8Encoding]::new($false)
Get-Content -Raw -Encoding UTF8 .\ejemplo.json | python -m ml.experiments.f2 teach-local --root "<learning>"
Get-Content -Raw -Encoding UTF8 .\correccion.json | python -m ml.experiments.f2 teach-local --root "<learning>" --correction-of "<id>"
python -m ml.experiments.f2 consolidate-semantic --root "<learning>"
```

En Linux, la misma entrada admite redirección desde un archivo JSON UTF-8. La escritura y la regresión de esta entrega solo se comprobaron en Windows.

## Prioridades de captura

1. **Aplicaciones y ventanas.** Alternar expresiones naturales de abrir, buscar, listar y traer al frente. Separar el alias de aplicación de la ventana de sesión y conservar los casos ambiguos.
2. **Archivos y Git.** Cubrir leer, listar, crear y copiar con referencias ficticias al alcance. Variar raíz omitida, extensión y límites. Separar estado, historial y diferencias locales.
3. **Audio y sistema.** Separar consulta, nivel absoluto, cambio relativo, silenciar y reactivar. Recoger preguntas específicas de CPU, RAM, disco, sistema y procesos.
4. **Energía.** Solicitar frases para disponibilidad, apagado y reinicio, con negaciones, cancelación, contexto y ambigüedad. Toda enseñanza permanece bloqueada en el piloto.

La [matriz individual](../cobertura.csv) detalla los 19 contratos. Se recogen expresiones originales en español latinoamericano, con locale explícito y contexto ficticio o depurado. Los borradores existentes sirven para orientar preguntas, sin rellenar la cuota humana. Antes de futuras asignaciones, un revisor deberá decidir por ID, comprobar familias y mantener separadas las fuentes de evaluación. Este recolector no actualiza pesos ni produce artefactos de entrenamiento.
