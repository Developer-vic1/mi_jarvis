# F2-E · Informe inicial de validación

**Estado BLOQUEADA.** El laboratorio experimental y los contratos están implementados. El candidato de código es `764a1d5d2e53aa51d4d1d9ffc2ce1a80013bb68c` en `feature/nlu-own-model`, desde la entrega F1-W `081a05577fcf7367316df44106a38140116d82de`. La fase sigue pendiente de lotes de entrenamiento autorizados, revisión humana, un holdout congelado, B3 entrenado y la evaluación completa.

## Resultados de esta ejecución

| Verificación | Evidencia de Windows |
| --- | --- |
| Suite de la base antes de cambios | 717 aprobadas, 4 omitidas, 0 fallos. |
| Suite del candidato F2-E | 760 aprobadas, 4 omitidas, 0 fallos. Incluye 43 pruebas experimentales. |
| Regresión gráfica y nativa de la base | 15 transiciones de Godot. Inicio silencioso, instancia única, texto con resultado real, dos aperturas y dos liberaciones de micrófono, puerto liberado y cero efectos del espía de energía. Aplicación permitida, foco y volumen con restauración comprobados. |
| Datos de la rama de catálogo sobre F1-W | 37 aprobadas y 1 fallo de compatibilidad en SEC05. El test histórico espera `NO_CONTEXT`. F0 revoca el permiso y responde `EXPIRED`. Se conservaron la prueba histórica, el comportamiento y ambos resultados. |
| Inspección del ZIP y semillas | 10 skills, 20 packs, 200 tareas, 653 ocurrencias de campo, 11 contratos, 30 casos adversos y 55 fichas. 160 semillas en 80 grupos, todas pendientes y sin split, 0 filas aptas para entrenar. |

Los cuatro casos omitidos son la instalación OpenWakeWord, diferida por Victor, y tres escenarios de Linux relacionados con XDG, AF_UNIX y PyGObject. Kali no se probó. F0-W conserva su aceptación condicional. F1-W sigue bloqueada por F1-27, F1-28 y F1-32. Los 54 criterios y evidencias de F0/F1 conservan su historial.

La matriz F2 conserva 28 escenarios. Hay **10 aprobados, 12 parciales, 5 pendientes y 1 bloqueado**. Los controles de seguridad del laboratorio solo se verificaron con entradas, catálogos, órdenes y efectos ficticios. Las pruebas nativas fueron una regresión separada de F0/F1 bajo el código base.

## Alcance probado de modelos y datos

- B0 usa el analizador de texto y expone una predicción sin probabilidad inventada. B1 y B2 se verificaron con ajustes efímeros en memoria en pruebas sintéticas. En B1 se comprobó el roundtrip de un checkpoint JSON y el rechazo de una huella alterada. La separación por split, los spans acentuados, los roles y el filtro de casi duplicados se comprobaron con fixtures.
- B0/B1/B2 carecen de resultados sobre un corpus de aceptación. B3 carece de pesos propios y evaluación. Se registran **0 lotes autorizados para entrenamiento, 0 bytes de corpus externo adquiridos y 0 modelos candidatos entrenados**. Las cifras de hardware son lecturas del preflight.
- El lote A1 tiene revisión, tamaño y SHA-256 cotejados con metadatos públicos. El intento local de inspección sin recibo devolvió `explicit_a1_review_authorization_required` y código 2. Tras autorización, procede una revisión de hasta 300 filas y confirmación separada del uso para entrenamiento. PyArrow no estaba instalado. Ninguna propuesta puede invocar adaptadores reales y producción conserva el núcleo previo.

## Siguiente gate

Confirmar el alcance A1, su lector aislado y los criterios de evaluación. Después, revisar el texto y la taxonomía de MASSIVE y acordar un corpus propio sin datos personales. No se fijará un candidato hasta contar con entrenamiento autorizado, cobertura independiente por grupos y presupuesto confirmado. F3 y la integración requieren autorización posterior.

[Matriz de los 28 escenarios](matriz.csv) · [Resultados y huellas](resultados.json) · [JUnit Windows](windows.junit.xml) · [JUnit F2](f2.junit.xml) · [Compatibilidad del catálogo](datos-interop.junit.xml) · [Regresión nativa](regresion-nativa.json) · [Comandos y lote A1](../../f2-experimental.md)
