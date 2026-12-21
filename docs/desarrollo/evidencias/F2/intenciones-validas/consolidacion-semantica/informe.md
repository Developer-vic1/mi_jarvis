# F2-E · Consolidación semántica y enseñanzas locales

La revisión conserva **5 candidatas prioritarias de MASSIVE**, **10 coincidencias retrospectivas de MangoNLTBash y es2bash** y **26 peticiones relativas de volumen** en hojas locales distintas. Los cambios relativos conservan su intención en el ámbito de audio y quedan marcados como variantes que F1 no implementa. La revisión sigue pendiente de decisión humana por fila. [Consolidación e IDs de revisión](consolidacion.json)

## Resultado sobre los borradores propios

| Lote | Filas | Resultado |
| --- | ---: | --- |
| Semillas iniciales | 160 | 100 de NLU, 30 de rutas de tareas y 30 sin etiqueta. Hay 35 referencias análogas a 7 contratos F1 y 65 propuestas heredadas sin referencia directa. Se preservaron 80 grupos de origen y se validaron los offsets de las 38 menciones del borrador anterior. |
| Borradores sintéticos propios | 285 | 15 propuestas por cada uno de los 19 contratos. Se agruparon en 20 marcos conservadores. Trece filas presentan una observación que requiere revisión. |
| Borradores de evaluación | 76 | El archivo conserva su SHA-256 original y su rol exclusivo de evaluación. Se compararon localmente para detectar fugas. Ninguna fila se incorporó a las hojas de curación ni se congeló como prueba válida. |

La comparación de los **445** candidatos, tras plegado Unicode y revisión exacta o cercana mediante trigramas con umbral 0,85, registró **0 pares exactos, 0 pares próximos, 0 contradicciones de etiqueta para textos enlazados y 0 solapamientos con los 76 borradores de evaluación** bajo ese método. No descarta fugas por paráfrasis. Los 20 marcos propios son propuestas de agrupación conservadoras, sin crédito como grupos independientes. Se retuvieron aparte las seis repeticiones exactas ya documentadas en la muestra de MASSIVE.

Las **13 observaciones** abarcan cuatro niveles de volumen sin unidad, tres confusiones plausibles entre arrancar y reiniciar, tres dudas entre apagado diferido, confirmación o cierre de sesión, una duda entre silencio y apagado, una entre catálogo permitido y programas instalados y otra entre disponibilidad de energía y confirmación viva. Estas observaciones no cambian etiquetas automáticamente. Las 65 propuestas heredadas sin referencia directa mantienen sus roles de origen y su etiqueta candidata.

La [matriz de 19 contratos](../cobertura.csv) mantiene los recuentos por procedencia y deja en cero las enseñanzas aprobadas. La ubicación local de las hojas es review en el workspace F2-E. Sus nombres y huellas se encuentran en el manifiesto. El repositorio solo contiene los recuentos, los IDs y los motivos de revisión.

## Contrato y recolector

El [contrato semántico formal](contrato-semantico-v1.md) valida los ejes de comprensión, parámetros, plataforma, política y ejecución por separado. La información de permisos se obtiene como referencia estática de F1. El esquema rechaza los intentos de presentar una aprobación, grant concedido o confirmación en la anotación. El registro sigue bloqueado para ejecutar. La regresión verifica que pasar la anotación como argumentos F1 produce rechazo.

El [recolector manual](recolector-local.md) guarda una enseñanza o corrección explícita e inmutable fuera de Git, con consentimiento para revisión privada. Las comprobaciones usaron datos de prueba. No se capturaron enseñanzas reales de Victor ni se conectó el recolector a la aplicación.

## AgentNet

La [propuesta limitada](propuesta-agentnet.json) contempla hasta 100 filas y 512 KiB de metadatos prefiltrados por el editor para inventario y apertura de aplicaciones, listado, foco y ventana activa. Se verificó únicamente la ficha pública fijada. MIT es la licencia declarada, con atribución a XLang NLP Lab y Wang et al., OpenCUA. El corpus está en inglés y la proyección propuesta solo orientaría la taxonomía. El archivo oficial completo de metadatos supera 16 MiB. La propuesta depende de encontrar un extracto oficial con esquema, revisión y SHA-256 fijados, y de una autorización específica. No se descargó ningún archivo del corpus. [Ficha fijada de AgentNet](https://huggingface.co/datasets/xlangai/AgentNet/blob/d76ee50a63fad81cfdbe576416757d7c2091ed50/README.md) · [OpenCUA](https://arxiv.org/abs/2508.09123)

**F2-E permanece bloqueada.** No se modificaron las políticas F0, los contratos F1, la taxonomía de entrenamiento, los pesos ni los criterios de aceptación. No se aprobaron filas ni se asignaron nuevos splits.

## Regresión Windows

Con Python 3.14.11 y Godot 4.6.3 se registraron **806 pruebas aprobadas, 0 fallos**, y **20 aprobadas** en la ejecución focalizada. Esta última incluyó el CLI con una entrada ficticia, la corrección de un evento inmutable y el rechazo de una anotación semántica al usarla como argumentos F1. Se usó un directorio de regresión aislado.

**Omitidas por el entorno (4).** OpenWakeWord diferido y tres casos Linux sobre aplicaciones .desktop, sockets Unix y GTK/PyGObject.

**Excluidas deliberadamente (2).** test_f2_11_f2_12_f2_14_numerical_smoke_ephemeral y test_f2_17_f2_18_normalization_and_frozen_relevance ajustan B1 o B2 con fixtures. Quedaron fuera solo de esta regresión.

```powershell
python -m pytest -q tests/f2/test_teachings.py tests/f2/test_semantic_dataset_review.py
python -m pytest -q -rs -k "not test_f2_11_f2_12_f2_14_numerical_smoke_ephemeral and not test_f2_17_f2_18_normalization_and_frozen_relevance"
```

[JUnit focalizado](semantic.junit.xml) · [JUnit Windows](windows.junit.xml) · [Resultados y omisiones](pruebas.json)
