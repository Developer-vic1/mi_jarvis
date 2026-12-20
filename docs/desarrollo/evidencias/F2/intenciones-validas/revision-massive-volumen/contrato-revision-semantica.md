# Propuesta de contrato de revisión semántica v1

**Estado propuesto.** Este contrato describe anotaciones auxiliares de F2-E. El piloto lo usa para revisar las filas, con destino unassigned. Su adopción como criterio de adquisición o entrenamiento requiere autorización de Victor. No cambia el mapeo de entrenamiento, los umbrales de evaluación ni las políticas de F0/F1.

| Eje | Campos | Semántica |
| --- | --- | --- |
| Procedencia | source_id, source_revision, source_record_id, original_intent, original_split, artifact_sha256, license | Conserva el texto y los IDs en local. Una etiqueta upstream propone qué mirar, sin adjudicar la intención. |
| Comprensión | semantic_intent, domain, mode, polarity | Separa lo pedido del modo de diálogo y del alcance de la negación. El dominio admite in_domain, out_of_domain y undetermined. Una variante de audio sin implementación puede ser in_domain. |
| Entidades | entities | Tipo y offsets [inicio, fin) sobre el original. Una mención puede conservarse aunque no resuelva un parámetro. El valor normalizado requiere evidencia explícita. |
| Argumentos | parameter_status, missing_parameters | Distingue complete_by_shape, incomplete, ambiguous, invalid y not_applicable. Un identificador de raíz ausente afecta argumentos, no el dominio. |
| Ajuste al contrato | f1_contract_reference, contract_fit | shape_compatible, missing_parameters, needs_clarification, unsupported_variant, invalid_parameter, platform_incompatible o not_applicable. Una referencia indica el contrato comparado y puede ser solo el más cercano. |
| Plataforma | reference_platforms, platform | Plataformas declaradas en el registro y compatibilidad con lo solicitado. runtime_unverified evita inferir disponibilidad de dispositivo o adaptador a partir del texto. |
| Política | required_grant, reference_requires_confirmation, reference_risk, permission_status | Metadatos declarados por F1. permission_status es not_evaluated en revisión. La frase, la procedencia y la presencia de entidades carecen de autoridad para conceder permisos. |
| Ejecución | execution_status, action_authorized | blocked_review_only y false. El contrato no es ToolRequest ni se envía al despachador. La decisión de ejecución sigue en F0/F1 con una sesión y política reales. |
| Aclaración | clarification | Razones separadas de los argumentos y de la plataforma, como identificar la raíz o decidir si «silencio» pide silenciar la salida o parar la voz. Un campo completo puede coexistir con una duda sobre el acto de habla. |
| Curación | semantic_family_candidate, review_status, destination_split, training_approved | La familia es un vínculo para revisar fugas. Se conserva pending_human_review, unassigned y false hasta decisiones explícitas y gates posteriores. |

## Casos de referencia

- «Lee notas-de-prueba.md». Lectura reconocida y nombre de archivo identificado. Falta root_id. Se propone aclarar la raíz. El permiso file_read queda sin evaluar y la ejecución bloqueada.
- «Sube un poco el volumen». Ajuste relativo reconocido dentro del ámbito de audio. audio.set_volume solo recibe un nivel absoluto de 0 a 100. Se conserva la variante sin inventar un destino.
- «No silencies la salida». Intención de silencio reconocida con polaridad negativa. Se conserva como caso de no actuación. El marcador «no» solo aporta evidencia de superficie. Su alcance depende del contexto.
- Una petición que cambia el volumen «al 30 %» puede coincidir por forma con F1. Todavía debe resolverse la salida local en una sesión válida y pasar la política. Un destino remoto o incompatible exige una decisión diferente.

## Cambio de criterio que se propone para revisión

Mantener una cola de evidencia semántica de intención y extracción de entidades para registros reconocibles con argumentos incompletos, negación, incompatibilidad o aclaración. Los registros elegibles para una eventual prueba de ejecución seguirían un flujo distinto con contratos y precondiciones comprobables. Mantener en cuarentena las variantes sin contrato como contrastes para aclaración o abstención, sin convertirlas automáticamente en OOS ni en positivos de herramienta.

Si Victor aprueba el criterio, versionar el rol y sus reglas de adjudicación, exigir revisión humana y mantener separados los artefactos de comprensión y ejecución. Una fila de intención sola no completaría métricas de slots conjuntos, grupos de evaluación ni los mínimos del reglamento. Los splits congelados y los límites vigentes continuarían aplicándose. La propuesta queda pendiente y no se incorporó al cargador de entrenamiento ni a su taxonomía.
