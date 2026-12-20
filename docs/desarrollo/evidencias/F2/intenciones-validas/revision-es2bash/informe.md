# F2-E · Revisión dirigida de es2bash

Se revisaron **100 solicitudes**. Hubo **0 coincidencias exactas, 7 parciales, 50 incompatibles y 43 fuera del dominio**. Dentro de las parciales, **3** describen una lectura directa de texto y **4** expresan una operación ambigua. Faltan la raíz concedida y, en los casos ambiguos, la aclaración correspondiente. Los tres candidatos directos siguen pendientes de revisión humana y son variantes de una misma familia. [Manifiesto con decisiones por fila](manifiesto-es2bash.json)

## Procedencia y alcance

El lote autorizado corresponde exclusivamente a es2bash de dev2bit. Se cotejó la revisión de fuente 7c0103fb59488299a8c3c500e9573fc8820502ec y la ficha de licencia Apache-2.0 con la revisión Parquet 63ef5b38497660263fae3f7bac09fbfde9764d54 y su puntero oficial. Antes de procesar se verificaron **249.583 bytes** y SHA-256 03c018052b1c5116568076c7cbf56bbbb4c8e36ee8c2b5c746d84d53739a018a para all/train/0000.parquet. La ficha atribuye al corpus una combinación de peticiones generadas por modelos y peticiones agregadas manualmente. La procedencia humana por fila sigue sin verificar. [Ficha fijada](https://huggingface.co/datasets/dev2bit/es2bash/blob/7c0103fb59488299a8c3c500e9573fc8820502ec/README.md) · [Puntero Parquet](https://huggingface.co/api/datasets/dev2bit/es2bash/tree/63ef5b38497660263fae3f7bac09fbfde9764d54/all/train) · [Apache-2.0](https://www.apache.org/licenses/LICENSE-2.0)

El Parquet contiene 5.370 filas de train según sus metadatos. Para dispersar la muestra dentro del límite de 100 se proyectó únicamente la columna request en los primeros 17, 17, 17, 17, 16 y 16 registros de sus seis grupos físicos. Los filtros de vocabulario de listado y lectura marcaron 53 de las 100 filas y sirvieron para priorizar la revisión de forma determinista. El dictamen asistido por fila separó las peticiones equivalentes de las coincidencias meramente léxicas. El resultado mide esta muestra de prefijos, sin estimar el rendimiento en el archivo completo. Se usó PyArrow 26.0.1 en la venv existente de F2-E.

## Correspondencia y exclusiones

| Contrato | Exactos | Parciales | Incompatibles | Candidatos semánticos |
| --- | ---: | ---: | ---: | ---: |
| files.list | 0 | 0 | 15 | 0 |
| files.read | 0 | 7 | 23 | 3 |
| Otros 17 contratos | 0 | 0 | 0 | 0 |

Una coincidencia exacta requiere una operación simple y un ámbito que satisface el contrato F1. Una parcial acota una operación plausible, pero falta contexto o la petición es ambigua. Los incompatibles incluyen rutas absolutas o de padre, recursión, filtros, recortes, varios archivos, flujos y efectos de escritura que los contratos de lectura o listado no admiten. Las guardas retiraron texto restringido de las salidas de revisión. Las solicitudes fuera del dominio incluyen navegación que cambia el directorio de trabajo y transformaciones. El manifiesto vincula cada exclusión con un ID de origen y una razón redactada.

La hoja CSV local contiene las siete parciales, ordenadas con las tres directas primero. Conserva los fragmentos originales, los offsets de nombres de archivo, los parámetros pendientes, el origen, la revisión humana pendiente y los campos en blanco para la decisión. La hoja y el Parquet quedan fuera de Git. El valor de alcance de origen sigue siendo train y el destino permanece unassigned. No se añadieron registros a entrenamiento, validación ni evaluación. La futura comprobación de solapamiento con el conjunto independiente queda pendiente hasta que exista un holdout aprobado y congelado. [Política de evaluación](../../../../../../ml/experiments/f2/evaluation-policy.v1.json)

## Duplicación y faltantes

Se compararon las 100 solicitudes entre sí y con las 160 semillas. La normalización NFKC, plegado Unicode de mayúsculas y espacios y la similitud Jaccard de trigramas con umbral de 0,85 detectaron **0 duplicados exactos, 0 cercanos y 0 coincidencias con las semillas**. La revisión asistida propuso **8 familias semánticas**. Son posibles familias de paráfrasis o de una misma plantilla de intención y no certifican equivalencia de parámetros o efectos. Los tres candidatos principales comparten la de lectura directa. Si se aprueban, debe revisarse el grupo antes de asignar una partición.

Siguen faltando ejemplos humanos propios para **los 19 contratos**. Para archivos hacen falta listados simples y lecturas de texto con raíz y ruta identificables, además de copias y creación sin sobrescritura. La matriz detalla también los faltantes por contrato de aplicaciones, volumen, Git de solo lectura, métricas, ventanas y energía. Ninguna de las siete parciales acredita origen humano por fila ni suma a la meta de 1.250. [Matriz individual de cobertura](../cobertura.csv)

## Propuesta de siguiente lote

El rendimiento de la muestra es insuficiente para inferir cobertura de F1. Se propone una revisión dirigida de **hasta 100 solicitudes de volumen y silencio** del Parquet train A1 de MASSIVE es-ES, que ya está descargado y fijado. El filtro se limita a cuatro etiquetas externas. El plan separa cambios relativos, nivel absoluto, silencio y consultas, y revisa posibles conflictos con la cola OOS. Se requiere autorización específica para ampliar el alcance local de A1. [Propuesta fijada](propuesta-massive-volumen.json) · [Ficha de MASSIVE](https://huggingface.co/datasets/AmazonScience/massive)

**F2-E permanece bloqueada.** No se consultó la columna de comandos, no se ejecutaron acciones del corpus y no se ajustaron B1, B2 ni B3. Los criterios y pendientes previos permanecen vigentes.

## Reproducción y regresión

Con la venv F2-E y el catálogo local fijado en el entorno, el comando de revisión trabaja sin red. Requiere el recibo local con la autorización de Victor y el Parquet verificado. Repetirlo produjo el mismo manifiesto y la misma huella de la hoja.

```powershell
& "<venv-f2>/Scripts/python.exe" -m ml.experiments.f2 review-es2bash --root "<learning>" --receipt es2bash-review-approved-v1.json
python -m pytest -q tests/f2/test_es2bash_review.py
python -m pytest -q -rs -k "not test_f2_11_f2_12_f2_14_numerical_smoke_ephemeral and not test_f2_17_f2_18_normalization_and_frozen_relevance"
```

En Windows, con Godot 4.6.3 en PATH y JARVIS_DATA_DIR aislado, pasaron **12 pruebas focalizadas** y **786 de la regresión**, con 0 fallos. La primera pasada omitió tres pruebas Godot por configuración de PATH. Las tres pasaron en la repetición.

**Omitidas por el entorno (4).** OpenWakeWord, diferido a voz, y tres casos de Linux que requieren aplicaciones .desktop, sockets Unix o GTK/PyGObject.

**Excluidas deliberadamente (2).** test_f2_11_f2_12_f2_14_numerical_smoke_ephemeral y test_f2_17_f2_18_normalization_and_frozen_relevance ajustan B1 o B2 con fixtures. Quedaron fuera solo de esta ejecución. Ambas siguen en el repositorio.

[JUnit focalizado](es2bash.junit.xml) · [JUnit Windows](windows.junit.xml) · [Entorno, omisiones y exclusiones](pruebas.json)
