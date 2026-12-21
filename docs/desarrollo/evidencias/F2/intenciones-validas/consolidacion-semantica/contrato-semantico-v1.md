# Contrato semántico v1 para revisión F2-E

El módulo [semantic_contract.py](../../../../../../ml/experiments/f2/semantic_contract.py) valida el sobre de anotación versión 1 para las hojas externas y el recolector de enseñanzas. Todos los campos son explícitos y el validador rechaza los campos adicionales. Los IDs usan el formato de identificadores del laboratorio. El texto privado y la procedencia se registran en el sobre de origen, fuera del contrato operativo.

| Eje | Campos y validación |
| --- | --- |
| Intención y alcance | semantic_intent e in_domain, out_of_domain o undetermined en domain. Undetermined usa una intención nula. Una intención fuera de la taxonomía objetivo puede conservar su descripción etiquetada. |
| Expresión | mode y polarity usan los valores del contrato F2. Una negación puede coexistir con una intención reconocida. |
| Entidades | entities conserva tipo, offsets de caracteres [inicio, fin) y literal original. kind y normalized son opcionales juntos. Un valor propuesto se registra como anotación, sin resolución de un recurso real. |
| Parámetros | parameter_status distingue unassessed, complete_by_shape, incomplete, ambiguous, invalid y not_applicable. Los missing_parameters, si existen, deben pertenecer al contrato referenciado. |
| Aclaración | clarification enumera motivos de revisión. Puede haber parámetros completos y una duda sobre si se solicita una consulta o un cambio. |
| Compatibilidad | f1_contract_reference identifica el contrato de comparación. contract_fit distingue sin evaluar, compatible por forma, argumentos faltantes, aclaración, variante no soportada, parámetro inválido, plataforma incompatible o sin comparación aplicable. |
| Plataforma | reference_platforms refleja el registro F1. platform conserva runtime_unverified, incompatible_requested_platform o not_applicable. |
| Política | required_grant, reference_requires_confirmation y reference_risk se derivan del registro estático. permission_status permanece not_evaluated. Estos valores informan sobre requisitos y no cumplen ninguno. |
| Ejecución y estado humano | execution_status es blocked_review_only, action_authorized y training_approved son false y review_status es pending_human_review. Ninguna anotación puede cambiar esos valores. |
| Agrupación | semantic_family_candidate enlaza posibles variantes para revisión de fugas. Las hojas y el recolector mantienen destination_split unassigned fuera del sobre. |

Una lectura sin raíz tiene intención reconocida y argumentos incompletos. Un cambio relativo de volumen puede quedar reconocido sin una variante F1 compatible. Una solicitud de apagar con polaridad negativa conserva el significado y se queda en la ruta de revisión. Una coincidencia por forma exige petición o consulta positiva, sin aclaraciones ni parámetros faltantes, con la plataforma efectiva aún sin comprobar.

El sobre carece de identidad de sesión, token de confirmación, argumentos de ejecución y acceso al despachador. Los metadatos de grants no se aceptan desde la entrada manual. Solo se derivan al construir la anotación. F1 rechaza el sobre si se le entrega como argumentos. El operador aporta intención y contexto al recolector por entrada estándar. El recolector registra el estado como unassessed y no intenta evaluar disponibilidad ni permisos.

Esta formalización aplica a la **revisión**. La incorporación de datos a entrenamiento, el uso de un holdout y cualquier cambio a los criterios de aceptación conservan sus puertas vigentes. [Propuesta anterior](../revision-massive-volumen/contrato-revision-semantica.md)
