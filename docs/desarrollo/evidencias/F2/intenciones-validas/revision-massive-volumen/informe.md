# F2-E · MASSIVE es-ES, volumen y silencio

**93 solicitudes revisadas.** Cinco son candidatos compatibles por forma con F1, tres para audio.set_volume y dos para audio.set_mute. No hay aprobaciones humanas, filas de entrenamiento ni cambios al conjunto de evaluación. La revisión de contratos es estática. La disponibilidad de un endpoint y los permisos siguen pendientes de una sesión real. [Manifiesto redactado](manifiesto-volumen.json)

## Alcance y selección

Se reutilizó el Parquet train es-ES ya disponible, revisión c3c255de64263536129348a165e680d0798c90b3, con **786.173 bytes** y SHA-256 d36c8a8e94abcf1c796609ccd0dba8d14c19988167ad829412baeca1b97ecb64 verificados antes de procesar. La atribución de MASSIVE se conserva a Amazon Science y FitzGerald et al., CC BY 4.0. No hubo descargas. [Procedencia del A1](../../revision-a1/manifiesto-a1.json) · [Propuesta autorizada del lote](../revision-es2bash/propuesta-massive-volumen.json)

Se examinaron las columnas de identificación, etiqueta, idioma y partición de las 11.514 filas de train para seleccionar IDs. Por etiqueta se eligieron hasta 25 IDs en orden numérico. Solo se devolvieron al revisor el ID y texto de las 93 posiciones elegidas. No se proyectaron anotaciones, IDs de anotadores, validación ni test. Los recuentos indican cobertura del muestreo y no estiman precisión del modelo.

| Etiqueta upstream | Disponibles en train | Textos revisados |
| --- | ---: | ---: |
| audio_volume_up | 110 | 25 |
| audio_volume_down | 52 | 25 |
| audio_volume_mute | 110 | 25 |
| audio_volume_other | 18 | 18 |
| **Total** | **290** | **93** |

## Comprensión y requisitos F1

- **72** filas caen en el ámbito semántico de audio, **13** quedan indeterminadas y **8** corresponden a acciones ajenas a la taxonomía objetivo F1, como repetir una respuesta o encender la radio.
- **26** describen cambios relativos. Veintiuna se refieren a subir o bajar volumen y cinco al volumen de medios. F1 recibe un valor final entero de 0 a 100. Las frases relativas conservan su intención y no se les inventó un valor.
- **6** describen un nivel absoluto. Tres expresan un destino compatible por forma, dos carecen de unidad o escala inequívoca y una indica un ajuste negativo incompatible. El nivel máximo explícito se normaliza a 100. Los porcentajes explícitos se conservan como enteros.
- **2** peticiones de silencio de altavoces coinciden por forma con audio.set_mute. Un pedido dirigido a otro asistente, los fragmentos «silencio», las solicitudes de parar, los estados descriptivos y los silencios temporizados quedan diferenciados. La posible consulta de nivel necesita aclarar si el usuario pregunta o quiere cambiar el valor. No se detectó un candidato directo de reactivación.
- Hubo **48** filas con entidades o marcadores literales y **38** con razones explícitas de aclaración. Una negación de hablar se marcó como negativa. Un «no» inicial ligado a una corrección quedó ambiguo. Las condiciones temporales no se confundieron con negaciones del volumen.

Por ajuste al contrato hubo **5** coincidencias por forma, **45** variantes no soportadas, **34** casos cuya categoría principal fue aclaración, **1** parámetro inválido y **8** fuera del dominio de F1. Puede existir una razón de aclaración en una variante no soportada. Los cinco positivos de forma pasan la comprobación estática de parámetros de F1, usando la semántica contractual de salida predeterminada. La captura no evalúa ni resuelve el permiso local_session ni el endpoint efectivo.

Se detectaron **6 repeticiones exactas**, retenidas aparte sin doble crédito, y **0 coincidencias cercanas** con Jaccard de trigramas de 0,85. Tampoco hubo coincidencias exactas o cercanas con las 160 semillas o con las 279 filas de la cola A1 OOS, ni IDs compartidos con esa cola. Se propusieron **18 familias semánticas** para revisar agrupación y fugas. La familia puede vincular reformulaciones de una misma intención con valores distintos. Los positivos de forma representan **dos familias**. Aún falta comprobar solapamientos frente a un holdout independiente cuando esté disponible.

## Reevaluación de MangoNLTBash y es2bash

| Fuente | Relectura | Estado operativo |
| --- | --- | --- |
| MangoNLTBash | Una apertura de aplicación y dos lecturas con recorte, las tres reconocibles por su intención | Flatpak es incompatible con el contrato Windows y falta app_id. Las lecturas requieren raíz y ruta, y F1 no admite recortes. |
| es2bash | Tres lecturas directas de texto y cuatro peticiones compatibles con alguna interpretación de lectura, impresión, verificación o vista previa | La raíz falta en las siete. Las tres directas conservan intención de lectura. Las otras cuatro requieren aclarar la operación. |

Las diez filas conservaron su partición original train y su destino unassigned. Se produjo una segunda hoja local con el nuevo desglose, sin sobrescribir las decisiones originales. La [matriz individual](../cobertura.csv) conserva los 19 contratos, los recuentos históricos y las nuevas columnas de referencias, compatibilidad y aclaración. Siguen haciendo falta ejemplos humanos propios para los 19, en particular consultas claras de volumen, reactivar salida, listados sencillos y lecturas con raíz identificable. Los recuentos de la matriz son de referencias semánticas y no acreditan criterios de aceptación.

[Propuesta de contrato de datos y criterio de adquisición](contrato-revision-semantica.md). **F2-E continúa bloqueada.** Las dos hojas requieren revisión humana. No se cambió F0, los contratos F1, el cargador de entrenamiento ni la evaluación. No se ejecutaron herramientas ni se entrenaron B1, B2 o B3.

## Reproducción y regresión

La venv F2-E reutiliza PyArrow 26.0.1 y el catálogo de datos fijado. La revisión requiere el recibo local y las referencias de las hojas previas verificadas por SHA-256. La repetición produjo los mismos resultados y las mismas huellas de ambas hojas.

```powershell
& "<venv-f2>/Scripts/python.exe" -m ml.experiments.f2 review-massive-volume --root "<learning>" --receipt massive-volume-review-3bdb10c.json
python -m pytest -q tests/f2/test_semantic_dataset_review.py
python -m pytest -q -rs -k "not test_f2_11_f2_12_f2_14_numerical_smoke_ephemeral and not test_f2_17_f2_18_normalization_and_frozen_relevance"
```

Con Godot 4.6.3 y datos de regresión aislados, Windows registró **6 pruebas focalizadas aprobadas** y **792 aprobadas en la regresión, sin fallos**.

**Omitidas por el entorno (4).** OpenWakeWord diferido a voz y tres casos Linux que requieren aplicaciones .desktop, sockets Unix o GTK/PyGObject.

**Excluidas deliberadamente (2).** Las dos pruebas numéricas enumeradas en el comando ajustan B1 o B2 con fixtures. Siguen en el repositorio y se excluyeron de esta ejecución bajo el alcance autorizado.

[JUnit de revisión](volume.junit.xml) · [JUnit Windows](windows.junit.xml) · [Resultado y omisiones por prueba](pruebas.json)
