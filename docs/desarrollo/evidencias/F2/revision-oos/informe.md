# F2-E · Preparación de revisión humana y prueba de hardware

**F2-E sigue BLOQUEADA para entrenamiento.** La autorización condicional de Victor cubre hasta 280 ejemplos A1 fuera de alcance que pasen revisión humana, deduplicación y control de origen. Victor eligió revisar las filas. El registro de decisiones todavía está vacío y hay **0 ejemplos autorizados para fit**.

## A1 y borradores locales

De las primeras 300 filas de train de la revisión ya fijada, 279 entraron a la hoja: 254 sugeridas como solicitudes no soportadas, 7 como ambiguas y 18 como no accionables. Se excluyeron 7 duplicados exactos, 1 casi duplicado, 7 etiquetas de cambio relativo de volumen y 6 coincidencias parciales sin el contrato requerido. Las salidas locales conservan los identificadores, huellas, partición y etiqueta de origen. El archivo original sigue sin cambios.

En la hoja, revise el texto y complete `decision`, `category`, `mode` y `polarity` por fila. Los valores de decisión son `approve`, `reject` y `hold`. Para solicitudes no soportadas, use `unsupported_request` con modo `request` o `query`. Para frases no accionables, use `non_actionable` con modo `conversation` o `query`. Use `hold` con `ambiguous_request` si la frase podría referirse a una capacidad válida. La polaridad aprobada puede ser `positive`, `negative` o `mixed`. No cambie los identificadores, el texto ni las huellas en la hoja. Los comentarios se escriben en `note`.

Recuperar decisiones exige una atestación humana, coincidencia de cada fila con su texto de origen y el recibo de adquisición. El registro conserva los resultados por fila. Las aprobaciones solo pueden producir etiquetas fuera de alcance con disposición de abstención o no-acción. La ruta de ingestión exige el registro con huella y el manifiesto de corpus antes de permitir A1 en train. La herramienta nunca interpreta esas etiquetas como permisos. La prueba contra la hoja vacía devolvió código 2 y no produjo un registro aprobado.

Se prepararon hojas locales para las 160 semillas, 285 borradores sintéticos de intenciones válidas y 76 borradores de evaluación OOS. Los 285 se reparten en 15 por cada uno de los 19 IDs F1 y **no cuentan para la meta de 1.250 ejemplos reales** de la subfase de datos dentro del dominio. Son candidatos de revisión y apoyo de QA. Para evaluación, 56 borradores son solicitudes no soportadas y 20 cubren ambigüedad y no-acción. Se comprobó que esas 76 frases no coinciden de forma exacta ni por Jaccard de trigramas ≥0,85 con las semillas, los candidatos A1 o los borradores válidos. Todavía falta la revisión independiente y el congelado del holdout. El texto de evaluación queda fuera de Git.

## Compatibilidad PyTorch/CUDA

En la venv dedicada a F2-E se instaló PyTorch 2.11.0+cu128 para Python 3.14.11 con sus dependencias obligatorias verificadas por hash. La rueda de Torch pesó 2.770.971.557 bytes. El conjunto de ruedas pesó 2.781.353.547 bytes y la suma de las ruedas más la expansión estimada fue 7.195.840.576 bytes. La instalación se hizo offline desde el wheelhouse verificado. `pip check` pasó. El controlador NVIDIA 592.19 y la arquitectura RTX 5060 Laptop `sm_120` se comprobaron en el equipo. [Instalación oficial de PyTorch](https://pytorch.org/get-started/locally/) · [Ruedas CUDA 12.8](https://download.pytorch.org/whl/cu128/torch/)

En una GRU pequeña, CPU y GPU completaron el cálculo directo y la retropropagación con tensores sintéticos, gradientes finitos y parámetros intactos. Con cuDNN, la salida difirió hasta 0,000248 en modo IEEE y no pasó el umbral estricto preestablecido. La ruta CUDA nativa sin cuDNN, en modo IEEE, pasó el mismo umbral. Su diferencia máxima de salida fue 1,04 × 10⁻⁷ y la de gradiente 3,49 × 10⁻¹⁰. Este resultado corresponde al probe y no a entrenamiento B3 ni a un benchmark de rendimiento. La venv emitió un aviso por NumPy ausente, sin impedir la prueba con tensores PyTorch.

```powershell
& "<venv-f2-torch>/Scripts/python.exe" -I ml/experiments/f2/torch_probe.py --ieee --aten
python -m ml.experiments.f2 prepare-a1-oos --root "<learning>" --receipt approval-a1-review-v1.json
python -m pytest -q tests/f2 tests/test_f0_safety.py
```

F1-27, F1-28, F1-32 y Kali siguen pendientes. F3 no se inicia. B1 y B2 conservan las comprobaciones con fixtures. El siguiente gate es recibir la revisión humana de datos y confirmar la cobertura de órdenes válidas y evaluación independiente antes de entrenar candidatos.

[Resultados](resultados.json) · [Matriz F2](matriz-f2.csv) · [JUnit](windows.junit.xml) · [Evidencia CPU/GPU](torch-probe.json)
