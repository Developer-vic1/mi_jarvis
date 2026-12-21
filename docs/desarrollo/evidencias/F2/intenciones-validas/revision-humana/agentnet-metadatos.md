# Verificación de extracto oficial de AgentNet

No se encontró un extracto oficial de hasta **100 filas y 512 KiB** con metadatos de aplicaciones y ventanas prefiltrados conforme a la propuesta. Se consultaron el árbol API completo de la revisión fijada y de main, la ficha de AgentNet y el enlace de metadatos que publica OpenCUA. Ambos árboles de Hugging Face listaron 46 entradas y main coincidió con la revisión d76ee50a63fad81cfdbe576416757d7c2091ed50. [Árbol fijado](https://huggingface.co/datasets/xlangai/AgentNet/tree/d76ee50a63fad81cfdbe576416757d7c2091ed50) · [Referencia oficial OpenCUA](https://github.com/xlang-ai/OpenCUA#-updates)

| Candidato oficial | Tamaño publicado | Motivo |
| --- | ---: | --- |
| meta_data_merged.jsonl | 18.840.344 bytes | Supera el máximo y no acredita la proyección por columnas. |
| agentnet_ubuntu_5k.jsonl | 282.313.437 bytes | Archivo de trayectorias, excede tamaño y alcance. |
| agentnet_win_mac_18k.jsonl | 1.400.605.632 bytes | Archivo de trayectorias, excede tamaño y alcance. |

El archivo anunciado por OpenCUA tiene licencia declarada MIT, revisión d76ee50a63fad81cfdbe576416757d7c2091ed50 y SHA-256 publicado en su puntero Xet/LFS. La huella es 9bb101e8373cd8cd1316f29d53c938b378f96aae1f09776a32bcc27454a0184d. Se consultó el puntero, no se verificaron bytes locales de ese archivo porque no se descargó. Atribución a XLang NLP Lab y Wang et al. [Puntero y tamaño](https://huggingface.co/datasets/xlangai/AgentNet/blob/d76ee50a63fad81cfdbe576416757d7c2091ed50/meta_data_merged.jsonl) · [Licencia](https://huggingface.co/datasets/xlangai/AgentNet/blob/d76ee50a63fad81cfdbe576416757d7c2091ed50/LICENSE.txt)

**Alternativa sin descarga.** Usar la ficha oficial como referencia taxonómica y cubrir aplicaciones, ventanas y escritorio con enseñanzas propias del usuario. Si se necesita el lote externo, solicitar al editor un JSONL preproyectado con ID opaco, familia de sistema, categoría de aplicación y categoría de tarea, excluyendo textos libres, media y trazas. Una vez disponible, fijar URL, revisión, licencia, tamaño máximo, número de filas y SHA-256 verificable antes de presentar la solicitud de adquisición. Un rango del archivo completo, el visor de trayectorias o una descarga parcial no satisfacen el alcance acordado. [Propuesta original](../consolidacion-semantica/propuesta-agentnet.json)
