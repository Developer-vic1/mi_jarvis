# F2-E · Primera revisión humana y sesión de enseñanza

Se prepararon **54 filas prioritarias** en cinco hojas locales. Incluyen 5 candidatas de MASSIVE, 10 retrospectivas, 26 relativas de volumen en dos páginas y 13 borradores propios con observaciones. Las 160 semillas y los 272 borradores propios restantes quedan en lotes de hasta 15. Los 13 casos con observaciones forman parte de los 285 borradores propios. En total hay 486 candidatos y 35 hojas. [Huellas y estado real de las hojas](estado-revision.json)

Al cerrar esta entrega había **0 decisiones humanas registradas, 0 aprobaciones semánticas, 0 enseñanzas auténticas registradas y 0 filas habilitadas para entrenamiento**. Las verificaciones con datos ficticios se ejecutaron fuera de las hojas reales. Una aprobación de revisión deja constancia del criterio de una persona y no equivale a un permiso de uso del corpus para entrenamiento. La [matriz de los 19 contratos](../cobertura.csv) distingue referencias en cola, aprobación semántica y habilitación.

## Decisiones por fila

El procedimiento permite leer localmente el texto original, intención propuesta, modo, polaridad, entidades, fuente, licencia, revisión, parámetros faltantes, familia, razón de clasificación y contrato de referencia. Se conservan el origen, la partición y el alcance. Las peticiones relativas solo pueden revisarse en el plano semántico. Las semillas y borradores se muestran con su procedencia sintética.

En una terminal con la venv de F2-E y su catálogo previamente fijado en PYTHONPATH:

```powershell
python -m ml.experiments.f2 review-human-guided --root "<learning>" --queue massive --page 1 --reviewer "<seudonimo>" --reference "<id-unico-de-sesion>"
python -m ml.experiments.f2 human-review-status --root "<learning>"
```

La interfaz permite aprobar, corregir, rechazar o aplazar. Enter omite la fila y finalizar termina el recorrido. Una sesión parcial conserva solo las decisiones explícitas. Para guardarlas, el operador debe escribir REGISTRAR y atestigua así las decisiones al seudónimo y referencia indicados.

Como alternativa, abre una hoja local, guarda una copia CSV UTF-8 delimitada por comas dentro de review/human-decisions-v1 y edita únicamente decision, motivo y correccion_json. Para una corrección se admite un objeto con intencion, entidades, faltantes, familia, modo, polaridad, dominio o motivo_clasificacion. Corregir deja una anotación pendiente. Aprobar con una corrección JSON valida explícitamente esa revisión en lugar de la propuesta original. El motivo es obligatorio para cada decisión. Conserva las otras celdas tal como se generaron.

```powershell
python -m ml.experiments.f2 record-human-review --root "<learning>" --queue massive --page 1 --sheet "<copia.csv>" --reviewer "<seudonimo>" --reference "<id-unico-de-sesion>" --attest-human-review
```

La evidencia guarda el seudónimo declarado, la referencia, la fecha UTC, las huellas de la hoja original y decidida y las huellas por fila. Una modificación de celdas protegidas se rechaza. Los recibos son locales e inmutables por referencia y su huella interior se comprueba al contar. Una nueva sesión puede registrar una decisión posterior para el mismo ID sin borrar la evidencia anterior. La atestación identifica la declaración del operador y el checksum verifica integridad. El procedimiento carece de verificación externa de identidad.

## Enseñanza y evaluación

La [sesión guiada](sesion-ensenanza.md) reutiliza teach-local para registrar frases aportadas por el usuario y su consentimiento, sin acceder a herramientas ni pesos. La [propuesta de evaluación independiente](evaluacion-independiente.md) explica cómo separar autoría, auditar familias y congelar un holdout antes de cualquier ajuste.

Se compararon 486 candidatos con los 76 borradores de evaluación por coincidencia exacta, trigramas, variantes léxicas y familia cuando estaba anotada en ambos lados. El chequeo automático produjo 0 alertas. El conjunto reservado sigue siendo un borrador sintético sin grupos de evaluación humanos congelados. El resultado no certifica ausencia de paráfrasis entre futuras particiones reales. [Resultado de separación](separacion-borradores.json)

No se localizó un extracto oficial de AgentNet que cumpla el límite y la proyección. El [resultado de búsqueda y alternativa](agentnet-metadatos.md) documenta los punteros verificados. No se descargaron archivos del corpus.

**F2-E sigue bloqueada.** El reglamento, las políticas F0, los contratos F1 y los criterios de evaluación siguen vigentes. B1, B2 y B3 no se ajustaron ni se inició F3.

## Regresión de Windows

Con Godot 4.6.3, la regresión aislada dio **818 aprobadas, 0 fallos** y la selección focalizada **26 aprobadas**. Se verificaron los cuatro tipos de decisión, la atestación explícita, el rechazo de una fila alterada, la integridad del recibo, la no captura sin consentimiento y los detectores de solapamiento. Las decisiones de prueba usaron fixtures temporales.

**Omitidas por entorno (4).** OpenWakeWord y tres casos de Linux que requieren aplicaciones .desktop, sockets Unix o GTK/PyGObject.

**Excluidas deliberadamente (2).** test_f2_11_f2_12_f2_14_numerical_smoke_ephemeral y test_f2_17_f2_18_normalization_and_frozen_relevance ajustan B1 o B2 con fixtures. Siguen en el repositorio.

[JUnit focalizado](review.junit.xml) · [JUnit de Windows](windows.junit.xml) · [Resultados por entorno](pruebas.json)
