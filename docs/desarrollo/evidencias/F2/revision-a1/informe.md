# F2-E · Revisión autorizada de MASSIVE A1

La autorización de Victor cubrió la adquisición y revisión local del archivo de entrenamiento español A1 y la instalación aislada de PyArrow. También confirmó las métricas de calidad de F2-E. **F2-E sigue BLOQUEADA para entrenar y evaluar candidatos.** La autorización de revisión de A1 no concede uso de entrenamiento.

## Lote y resultado de la revisión

Se verificaron **786.173 bytes** del archivo es-ES de la revisión **c3c255de64263536129348a165e680d0798c90b3**, con SHA-256 d36c8a8e94abcf1c796609ccd0dba8d14c19988167ad829412baeca1b97ecb64. La fuente es Amazon Science. MASSIVE se generó localizando en distintos idiomas interacciones de asistente originadas en SLURP. La licencia del dataset es CC BY 4.0. Los derivados deben conservar atribución e indicar los cambios. [Proyecto de Amazon Science](https://github.com/alexa/massive) · [Ficha del dataset](https://huggingface.co/datasets/AmazonScience/massive) · [Licencia CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) · [Punteros de archivos de la revisión](https://huggingface.co/api/datasets/AmazonScience/massive/tree/c3c255de64263536129348a165e680d0798c90b3/es-ES)

| Partición | Filas publicadas | Evidencia |
| --- | ---: | --- |
| train | 11.514 | Confirmadas en los metadatos locales de Parquet. |
| validation | 2.033 | Revisión publicada, archivo no descargado. |
| test | 2.974 | Revisión publicada, archivo no descargado. |

El alcance de revisión se limitó a las primeras 300 filas en el orden del archivo. Se descartaron 7 repeticiones exactas normalizadas. Entre las 293 únicas aparecieron 31 intenciones, un par casi duplicado y ninguna contradicción de etiqueta en los duplicados exactos. Las 293 anotaciones reconstruyeron el texto original. 179 filas contienen entidades con spans exactos y 26 nombres de entidad distintos. El filtro de patrones sensibles no encontró coincidencias en la muestra. Los identificadores de anotadores y sus juicios quedaron fuera de la proyección. La evidencia conserva agregados y excluye las frases del corpus.

De las 293 filas únicas, 280 quedaron fuera de la taxonomía F1, 7 describieron cambios relativos de volumen que F1 no soporta y 6 coincidieron de forma parcial con dos etiquetas externas. Tres de esas seis se refieren a parar o pausar, dos piden silencio sin identificar la salida y una pide cambiar el volumen sin indicar el nivel absoluto. **Cero ejemplos se promovieron como intenciones de acción de MI_JARVIS.** El muestreo inicial no mide la cobertura de las 11.514 filas ni descarta colisiones con validación y prueba. [Mapa preliminar de las 60 etiquetas](../../../../../ml/experiments/f2/massive_mapping.v1.json)

## Entorno y semillas

PyArrow **26.0.1** funcionó en Python **3.14.11**, Windows AMD64, dentro de la venv F2-E. Verifiqué los **29.757.743 bytes** de la rueda contra SHA-256 492dc499097968e51cac46e03e0054c68dd3c5f39d75098343f5ad05ec79f7df. La instalación usó la rueda local con `--no-index --no-deps`. El Python global y el entorno del candidato estable no recibieron paquetes. El Parquet y la rueda quedan fuera de Git. [Ruedas oficiales de PyArrow](https://pypi.org/project/pyarrow/26.0.1/)

Para reproducir la instalación, use Python 3.14 AMD64 y la rueda ya verificada. Configure `PYTHONPATH` con el catálogo local del commit fijado para el segundo comando.

```powershell
python -m venv "<venv-f2>"
& "<venv-f2>/Scripts/python.exe" -m pip --isolated install --no-index --no-deps --require-hashes --find-links "<ruedas>" -r ml/experiments/f2/requirements-a1-win-cp314.txt
& "<venv-f2>/Scripts/python.exe" -m ml.experiments.f2 inspect-a1 --root "<learning>" --receipt approval-a1-review-v1.json
```

Se revisaron las 160 semillas sintéticas. El borrador incluye 35 propuestas de clase de herramienta y 38 menciones con offsets verificables. Los 30 textos sin etiquetas conservan ese rol y las 30 propuestas de tareas conservan su referencia al catálogo. Las 160 quedan pendientes de revisión humana, sin asignación a splits y con cero filas habilitadas para entrenamiento. [Borrador por registro](semillas-propuestas.v1.jsonl) · [Recuentos y huellas](semillas-resumen.json)

## Evaluación y siguiente decisión

Los umbrales confirmados quedan versionados. El control de cobertura conserva 10 grupos independientes por intención en validación, 15 en prueba y 50 grupos fuera de dominio en prueba. Ningún holdout quedó congelado porque todavía no existe un corpus apto.

B1 y B2 tienen comprobaciones numéricas con fixtures. B3 tiene preparación de vocabulario y BIO a partir de train y una arquitectura BiGRU de inicialización propia preparada para PyTorch. Torch no está instalado. No se verificó forward/backward, CUDA ni rendimiento neuronal. Para la unión con el catálogo, SEC04 devuelve NO_CONTEXT cuando no existe solicitud y SEC05 devuelve EXPIRED una vez, invalida la confirmación y después devuelve NO_CONTEXT. El caso histórico y su evidencia se conservan. La regresión nueva usa el contrato F0 actual y prueba cero efectos.

La suite del candidato `099684e` produjo **765 aprobadas, 4 omitidas y 0 fallos**. Las 48 pruebas F2 pasaron. La ejecución focalizada F2/F0 dio 90 aprobadas. Las omisiones son las cuatro ya documentadas, tres de Linux y OpenWakeWord diferido. [JUnit completo](windows.junit.xml) · [JUnit F2 y F0](f2-f0-seguridad.junit.xml)

El siguiente permiso pedido para A1 se limita a **hasta 280 candidatos OOS de las 300 filas revisadas**, tras revisión humana, exclusión de duplicados y manifiesto de datos definitivo. El conjunto propuesto no contiene ejemplos con los que entrenar herramientas F1 como clases positivas. Se requiere un corpus local anotado, con autorización separada, para completar B1, B2 y B3 y medir aceptación. F1-27, F1-28, F1-32 y Kali permanecen pendientes.

[Manifiesto de A1](manifiesto-a1.json) · [Matriz de 28 escenarios](matriz-f2.csv) · [Indicadores de esta revisión](resultados.json) · [Criterios versionados](../../../../../ml/experiments/f2/evaluation-policy.v1.json)
