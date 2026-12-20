# F2-E · Núcleo de lenguaje propio

La [revisión de A1](evidencias/F2/revision-a1/informe.md) actualiza el preflight de este documento. Incluye la adquisición aprobada, la instalación de PyArrow en una venv propia y los criterios que Victor confirmó.

El laboratorio vive en `ml/experiments/f2` y se lanza de forma explícita. El proceso normal de JARVIS conserva su cerebro determinista, Godot Neural Core y los permisos de F0/F1. F1-W permanece bloqueada por F1-27, F1-28 y F1-32. El entorno Kali sigue pendiente.

## Base y límites

La rama `feature/nlu-own-model` parte de `081a05577fcf7367316df44106a38140116d82de`. Su padre de código validado es `8b33be3979562a6eafe2a8b809e688de4ca4244d`. La diferencia entre ambos commits agrega solamente cinco archivos de evidencia. Los 14 archivos de F0-W y F1-W se conservaron con sus hashes en el workspace persistente de F2-E. Se verificaron también los blobs Git de la copia anterior en Temp.

- **Ruta experimental.** Reusa el análisis de texto puro de `nucleo/nlp.py`, las compuertas de negación y ambigüedad existentes, y las firmas de F1. El laboratorio consulta únicamente alias ficticios. Sus propuestas declarativas contienen un ID de herramienta, argumentos tipados, riesgo, requisito de confirmación y correlación. Energía queda denegada, incluso en modo simulado. La predicción carece de permisos y de sesión aportados por el modelo.
- **Corpus.** Reusa validadores, catálogo y workspace del commit `468bfdc2080a3d96abea14e7d6856d288c961bab` de la rama de datos. Conserva el contrato v1 dentro del registro v2 y añade procedencia de slots, modo, polaridad, disposición, huella y revisión. Los offsets siguen apuntando al texto original. La auditoría comprueba colisiones exactas, grupo y casi duplicados por trigramas de caracteres entre splits. Las paráfrasis semánticas requieren agrupación y revisión humana.
- **Baselines.** B0 usa la parte de NLP que opera sobre cadenas. B1 combina TF-IDF de palabras y caracteres con regresión logística, calibración por temperatura y decisiones de abstención sobre validación. B2 prepara TF-IDF, SVD y agrupamiento sin asignar etiquetas. Las comprobaciones numéricas con datos diminutos de prueba se ejecutan solo en memoria. No se consideran candidatos de entrenamiento ni métricas de producto.
- **Pendiente.** B3 desde pesos propios, modelo candidato serializado, prueba independiente, comparación híbrida y mediciones de rendimiento quedan sujetos a lotes aprobados y a los 28 escenarios. El lab no reutiliza adaptadores de escritorio, IPC ni memoria personal.

El workspace de datos usa `raw`, `review`, `processed`, `quarantine`, `train`, `validation`, `test`, `models` y `manifests` del importador existente. Las evidencias pequeñas y redactadas se versionan en `docs/desarrollo/evidencias/F2`. Los bytes de corpus, checkpoints, logs originales y entornos quedan fuera de Git.

## Datos y autorización

El ZIP de datos aporta 55 referencias, 200 especificaciones de tareas y 653 ocurrencias de campos. El piloto comprobó 160 semillas para revisión en 80 grupos, todas `unassigned`, con 0 filas aptas para entrenamiento. El objetivo de 1.250 comandos locales todavía no existe como corpus anotado.

**A1 MASSIVE es-ES.** Revisión `c3c255de64263536129348a165e680d0798c90b3`, archivo `es-ES/train-00000-of-00001.parquet`, 786.173 bytes, SHA-256 `d36c8a8e94abcf1c796609ccd0dba8d14c19988167ad829412baeca1b97ecb64`. Se propone revisar un máximo de 300 filas de entrenamiento en local. La ficha declara CC BY 4.0 y requiere atribuir a Amazon Science y al trabajo de FitzGerald et al. El análisis proyecta solo las columnas previstas y excluye `worker_id`. El texto libre requiere revisión humana adicional antes de autorizar entrenamiento. [Ficha de MASSIVE](https://huggingface.co/datasets/AmazonScience/massive) · [Metadatos de la revisión](https://huggingface.co/api/datasets/AmazonScience/massive/tree/c3c255de64263536129348a165e680d0798c90b3/es-ES) · [Licencia CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)

El mapa en `massive_mapping.v1.json` fija los 60 nombres publicados. Dos intenciones de volumen requieren revisión de valor o alcance antes de mapear. Los cambios relativos de volumen quedan rechazados porque F1 exige un destino absoluto. El mapa aún está pendiente de revisión humana y el validador solo permite usarlo tras confirmar su estado y su huella. [Taxonomía publicada en la revisión](https://huggingface.co/datasets/AmazonScience/massive/blob/c3c255de64263536129348a165e680d0798c90b3/README.md)

La lectura de Parquet usa PyArrow si se instala en un entorno aislado tras autorización. Se propuso la rueda Windows x64 para Python 3.14 de PyArrow 26.0.1, 29.757.743 bytes y SHA-256 `492dc499097968e51cac46e03e0054c68dd3c5f39d75098343f5ad05ec79f7df`. El laboratorio requiere tanto el archivo exacto como un recibo de revisión antes de abrirlo. [Distribución de PyArrow](https://pypi.org/project/pyarrow/26.0.1/) · [API de lectura de Parquet](https://arrow.apache.org/docs/python/generated/pyarrow.parquet.ParquetFile.html)

## Reproducir el preflight

El comando de simulación funciona con las dependencias actuales del proyecto. Las pruebas del corpus requieren que `PYTHONPATH` incluya la exportación local del commit de datos. Puede obtenerse con `git archive <commit> cognitive_core tests/datos_nucleo` seguido de la extracción en el workspace experimental. No hace falta fusionar ramas.

```powershell
python -m ml.experiments.f2 simulate "No apagues el sistema"
python -m ml.experiments.f2 simulate "Sí"
python -m ml.experiments.f2 audit-splits --root "<learning>" --manifest "<nombre.json>" --manifest-sha256 "<sha256>"
python -m pytest -q tests/f2
```

CPU disponible Intel Core i7-14650HX, Windows 11 Home, 32.397 MiB de RAM visible, 20.148 MiB libres y 732,8 GiB libres en el SSD en el preflight. NVIDIA RTX 5060 Laptop, 8.151 MiB de VRAM total, 6.623 MiB libres en la lectura de `nvidia-smi`, controlador 592.19. Python 3.14.11, NumPy 2.5.5, SciPy 1.18.1 y scikit-learn 1.10.0 ya disponibles. Torch y PyArrow no estaban instalados. La compatibilidad CUDA para entrenamiento sigue pendiente.

## Criterios presentados antes de entrenar

Se propusieron los 19 IDs F1 como referencia canónica, más OOS. La tarea de etiquetar debe separar intención de disposición. La evidencia de validación requiere 10 grupos por clase, la de prueba 15 por clase y 50 grupos OOS. Metas propuestas de macro-F1 de intención y F1 exacto de slots de 0,85, recall OOS de 0,90, rechazo válido máximo de 0,10 y Recall@5 de 0,80. La latencia warm p95 propuesta es 300 ms para texto de hasta 240 caracteres en batch 1. El piloto empieza en CPU con tope propuesto de RAM 8 GB, VRAM 4 GB si se aprueba GPU y tiempo de 30–60 min. Se conservarán las metas y el hash del holdout antes de medir.

PAWS-X, Tatoeba CC0 ES y otros lotes quedan condicionados a revisar los archivos exactos y a su propia autorización. La memoria, voces, archivos, historial y preferencias de personas reales quedan fuera de este experimento.
