# F2-E · Primer lote MangoNLTBash

**Resultado de la muestra autorizada.** Revisé las primeras 100 instrucciones, en el orden publicado de `train`. Quedaron 55 filas en una hoja de revisión local y 45 excluidas por contenido restringido o incompatible con el alcance de F1. De las 55, 52 quedan fuera del catálogo y 3 se aproximan a una herramienta sin cumplir su contrato. **Coincidencias exactas con F1 y filas aprobadas para entrenamiento: 0.** El resultado describe el prefijo, no las 2.450 filas del Parquet.

## Procedencia e integridad

El archivo es la conversión Parquet de `jrodriiguezg/MangoNLTBash`. Se verificaron el origen declarado de pares en español, la revisión de fuente `d803e380a73c0d0187f6ecbf17190eb18277c380`, la licencia Apache-2.0 declarada, la revisión Parquet `2a813cb1ed55c9e5b0e6c41232885454e2a964a3`, **116.640 bytes** y SHA-256 `b4d6949a35f309ced9d2772618c489d20273bf82561720b2e60baaa3db42bf55`. La ficha no acredita la autoría ni la procedencia individual de las peticiones. [Ficha de la fuente fijada](https://huggingface.co/datasets/jrodriiguezg/MangoNLTBash/raw/d803e380a73c0d0187f6ecbf17190eb18277c380/README.md) · [Metadatos de la conversión fijada](https://huggingface.co/api/datasets/jrodriiguezg/MangoNLTBash/tree/2a813cb1ed55c9e5b0e6c41232885454e2a964a3/default/train) · [Apache-2.0](https://www.apache.org/licenses/LICENSE-2.0)

La lectura se hizo en la venv de PyArrow del laboratorio con proyección exclusiva de `instruction`. El Parquet, las instrucciones y la hoja quedaron fuera de Git. Las 100 filas tienen una disposición identificable por posición de origen. Se omitió el texto de las filas restringidas en la hoja. Ninguna revisión concedió permisos ni cambió de partición los datos originales.

## Correspondencia con F1

| Contrato cercano | Filas | Hallazgo |
| --- | ---: | --- |
| `apps.open` | 1 | Apertura en una plataforma ajena al adaptador validado y sin un `app_id` concedido. |
| `files.read` | 2 | Piden recortes de líneas. El contrato no admite esa selección y faltan raíz y ruta relativa. |
| Otros 17 contratos | 0 | El prefijo no aportó candidatos directos. Aparecieron búsquedas amplias o por contenido, cálculos sobre archivos, operaciones de red, descargas, administración o transformaciones sin contrato F1. |

La hoja registra menciones y spans en 29 filas, posibles negaciones o restricciones en 6 y contexto faltante en 29. Los parámetros detectados son menciones sin resolver. Las restricciones lingüísticas se conservan y no convierten una frase en una propuesta ejecutable. En el lote se detectaron 0 duplicados exactos o cercanos con normalización y trigramas de caracteres de umbral 0,85. La comparación con las 160 semillas produjo 0 coincidencias bajo el mismo método. Las paráfrasis semánticas aún requieren revisión humana.

Siguen faltando positivos dentro del dominio para los 19 IDs. Las carencias más cercanas son aperturas por inventario, listados sobre raíces concedidas y lecturas sobre rutas relativas. Tampoco hay evidencia positiva de consultas de estado/historial/diff Git, secciones nativas de sistema, volumen, ventanas ni energía. [Matriz de cobertura actualizada](../cobertura.csv) · [Resultado por fila redactado](manifiesto-mango.json)

## Siguiente candidato

Se localizó `all/train/0000.parquet` de **es2bash** en la revisión de conversión `63ef5b38497660263fae3f7bac09fbfde9764d54`. Tiene **249.583 bytes** y SHA-256 `03c018052b1c5116568076c7cbf56bbbb4c8e36ee8c2b5c746d84d53739a018a`. Se propone inspeccionar hasta 100 peticiones de la columna `request` tras autorización. Su foco declarado en archivos permite buscar listados y lecturas simples. El autor declara una mezcla de peticiones manuales y generadas por modelos. Sin evidencia de origen humano por fila, no se pueden contar como ejemplos genuinos de la meta de 1.250. [Ficha fuente fijada](https://huggingface.co/datasets/dev2bit/es2bash/raw/7c0103fb59488299a8c3c500e9573fc8820502ec/README.md) · [Puntero Parquet fijado](https://huggingface.co/api/datasets/dev2bit/es2bash/tree/63ef5b38497660263fae3f7bac09fbfde9764d54/all/train) · [Propuesta de adquisición](siguiente-lote-es2bash.json)

**F2-E sigue bloqueada.** No se entrenó B1, B2 ni B3. La revisión y sus evidencias no cierran pruebas pendientes de F0, F1 o F2.

## Regresión en Windows

En el candidato `02aa99d`, las ocho pruebas de revisión del lote pasaron. La regresión registró **774 aprobadas, 4 omitidas y 0 fallos**. Las omisiones corresponden a OpenWakeWord diferido y tres casos específicos de Linux. Se excluyeron de esta ejecución dos pruebas numéricas que ajustan B1 o B2 con fixtures. La selección y los motivos constan en la evidencia, y las pruebas siguen en el repositorio. [JUnit del lote](mango.junit.xml) · [JUnit de la regresión](windows.junit.xml) · [Resumen de pruebas](pruebas.json)
