# Neural Core híbrido

## Plan y base

La revisión partió de develop en 01b7f2e, con main local y remoto en f10a455 y el árbol limpio. La línea base de Windows con Python 3.14 y Godot 4.6.3 dio 617 aprobadas, 5 omitidas y cero fallos.

- Reutilizar Main, NeuralField y el cliente TCP de Godot. Conservar el widget opcional, la vista expandida, los shaders y las preferencias.
- Incorporar una superficie principal compacta y una sesión IPC autenticada para voz explícita, texto y decisiones correlacionadas. La sesión delega en el cerebro determinista y conserva su gestor de conversaciones.
- Reutilizar los eventos de micrófono, transcripción, intención, ejecución y TTS. La UI distingue grabación real, espera de confirmación y salud de conexión. Las muestras de demostración nunca llegan a Python.
- Validar los estados de la referencia, el cierre y la liberación de recursos. Documentar los límites de audio, gráficos y verificación.

## Arranque y operación

- `python main.py` abre MI_JARVIS en una ventana nativa. Pulsa **Hablar** para una frase o escribe una petición y pulsa **Enviar**. Una confirmación sensible pide una decisión separada. **Detener** cancela la captura en curso o interrumpe la reproducción cuando el backend la admite.
- `python scripts/run_godot_ui.py --ui-only` permite probar la interfaz y el texto sin voz. `python main.py --demo` ejecuta solo Godot. **Actividad** abre el historial acotado de la sesión y da acceso a la vista ampliada.
- `godot --path interface/godot -- --demo --demo-state SPEAKING --screenshot ejemplo.png` captura el renderer en un estado explícito. `python scripts/run_godot_ui.py --screenshot inicio.png` captura el arranque real y termina.
- `python -m pytest -q tests -rs` ejecuta la regresión. `godot --headless --path interface/godot --script res://tests_or_debug/test_agent_transitions.gd` ejecuta las transiciones del renderer.
- `python scripts/benchmark_neural_agent.py --godot RUTA --seconds 60 --out rendimiento.json` mide espera y escucha de demostración, de forma secuencial, en los tres perfiles.

## Contrato del agente

El lanzador inicia el servidor TCP JSON-lines en loopback y entrega al hijo Godot una credencial efímera por entorno. `agent_attach` vincula una sola conexión. `agent_input`, `agent_listen`, `agent_stop` y `agent_decide` requieren ese vínculo. El servidor aplica la allowlist, límites de trama y tipo de payload. El resto de modos conserva el contrato anterior.

`AgentSession` serializa las entradas y usa el `Cerebro` y el gestor conversacional existentes. El micrófono se abre solo durante una captura solicitada. El adaptador reutiliza AudioEngine, RingBuffer, VAD, monitor y el transcriptor heredado. Cierra el stream antes de transcribir. Una desconexión cancela la captura e invalida la oferta de confirmación. Una decisión incluye el ID del turno vivo y solo puede responder a esa petición. Los botones esperan estado del backend.

`agent_snapshot` incluye secuencia, estado, detalle, respuesta, disponibilidad y estado del micrófono, actividad en curso y el ID de confirmación cuando procede. Los niveles de micrófono y TTS mantienen canales independientes. Godot aplica umbral, ataque, liberación y vencimiento de muestras. `activity_state` modula las rutas de pensamiento y distingue recuperación de aprendizaje. La síntesis sin muestras TTS usa una transición saliente discreta de estado. El histórico de actividad vive en memoria de la ventana y conserva 24 entradas.

Una herramienta heredada sin cancelación sigue en ejecución. El agente bloquea nuevas entradas mientras ese trabajo está en curso y conserva el resultado textual. La marca de éxito requiere un resultado afirmativo explícito del catálogo. La etiqueta de aprendizaje se reserva a la demo hasta contar con un evento de aprendizaje validado.

## Diseño y comparación

La escena mantiene la composición y paleta del ZIP. Un núcleo luminoso ocupa el centro sobre obsidiana, con el estado y el compositor debajo. La estética parte de un volumen proyectado con ocho raíces asimétricas, cientos de nodos, ramas finas y órbitas discretas. Los filamentos se dibujan en lotes y los destellos combinan texturas radiales procedurales con mezcla aditiva. El puntero inclina la proyección de forma sutil. El movimiento reducido suprime esa inclinación. La malla se genera una vez y permanece estable al cambiar de estado. Así se conserva OpenGL Compatibility y se evita un nodo por partícula o una escena 3D adicional.

La energía entra desde la periferia durante la escucha. Durante la síntesis sale del núcleo. El pensamiento concentra los pulsos en un grupo activo, la confirmación reduce movimiento y el error se concentra en un sector rojo. Las capturas presentan los estados simulados marcados como **Demostración**, además de una captura del arranque normal. El encabezado usa **MI_JARVIS** y los nombres internos de los servicios siguen usando JARVIS.

El perfil Ahorro limita a 20 FPS y dibuja menos conexiones. Normal limita a 30 FPS y Alto a 60 FPS. Movimiento reducido congela orbitación y ondas, con cambios de brillo y texto. Minimizar pausa el dibujo del núcleo.


## Datos y rutas verificables

La capa turquesa de puntos pequeños usa el total de recuerdos vigentes del servicio de memoria existente. Un recuerdo nuevo añade un punto animado hasta el límite visual de 96. El total real se conserva en Actividad. Los filamentos de esta capa conectan puntos con la estructura visual y sus posiciones no expresan relaciones semánticas entre los recuerdos. El agente transmite solo el recuento y se actualiza al conectar y al completar una solicitud. La demo usa sus propios recuentos simulados.

El evento interno `agent.route` refleja el resultado real del enrutador determinista. El camino visible conserva entrada, interpretación, módulo local y respuesta. Cálculo, conocimiento local, estado y herramientas activan sectores distintos. La composición y los colores siguen el ZIP. Los pulsos direccionales se inspiran en grafos animados y el resplandor usa la mezcla aditiva de Godot. [3D Force Graph](https://vasturiano.github.io/3d-force-graph/) · [CanvasItemMaterial](https://docs.godotengine.org/en/stable/classes/class_canvasitemmaterial.html)

## Checklist del paquete

| Criterios | Resultado observado |
| --- | --- |
| V01–V03 y V12 | Ventana nativa normal desde `python main.py`, 560 × 680, inicio silencioso y micrófono cerrado hasta pulsar Hablar. Núcleo procedural, compositor integrado y vistas secundarias. |
| V04–V07 | Apertura física del micrófono verificada en Windows. Nivel, silencio, decaimiento y apagado verificados con señales controladas. Habla saliente en demo, sin mezclar entrada de voz. Aprendizaje dorado solo en demo. El número de nodos de memoria crece con el agregado real. |
| V08–V11 y V17 | Pruebas de ejecución y confirmación a través del IPC con las acciones de energía simuladas. La autorización es de un turno y una conexión. Se probaron token inválido, payload inválido, cancelación, reemplazo, desconexión y reconexión. El marcador de éxito exige un resultado afirmativo del backend. |
| V13–V15 | Capturas en Windows a 560 × 680 y 380 × 480. Foco, etiquetas, movimiento reducido y transiciones probados. Cierre de la ventana con audio activo, terminación de los dos procesos y puerto liberado. DPI 125/150 % y escritorio Linux pendientes. |
| V16, V19 y V22 | Regresión de arranque manual, widget optativo y cancelación. Entrada de texto conectada al cerebro determinista. Demostración aislada sin servidor. |
| V18 | 60 s por perfil y escenario de espera/voz de prueba en Godot Compatibility. Se midieron CPU, memoria residente, memoria de video reportada por Godot y latencia IPC local. |
| V20 y V23 | Linux pendiente. Entrega en feature/neural-core-agent-ui desde develop. main permanece en f10a455 y develop en 01b7f2e. |

Windows 11 y RTX 5060 Laptop con controlador 592.19. Godot 4.6.3 para el renderer, Python 3.13.18 para la prueba física y Python 3.14.11 para regresión. En el transporte local se midieron 0,652 ms p50 y 0,813 ms p95 para 100 consultas de estado. La publicación TCP de una amplitud de prueba dio 0,486 ms p50 y 0,684 ms p95 para 100 muestras. La transcripción, la reproducción y la latencia hasta el último píxel quedan fuera de esas medidas.

## Pendientes y reproducción

- En Windows sigue pendiente una frase real de extremo a extremo. Pulsa Hablar, deja unos segundos de silencio, pregunta «¿Qué puedes hacer?» y comprueba que la captura se apaga antes de la respuesta. Repite con Detener y con el cierre de ventana.
- En Linux con X11 y Wayland, ejecuta la misma secuencia con un micrófono autorizado y repite en 100/125/150 % de escala cuando el compositor lo permita. Comprueba ventana, procesos y puerto tras el cierre.
- Para TTS físico, usa una instalación con Piper, modelo local y `aplay`. Envía un cálculo por texto y comprueba el inicio y fin de reproducción con el micrófono apagado. El proveedor actual comunica inicio y fin. El nivel PCM de salida queda pendiente en esa ruta.
- El reconocimiento heredado conserva Google Speech Recognition. El botón Hablar lo usa tras capturar una frase; el compositor de texto funciona localmente. El modo de voz anterior sigue disponible explícitamente con las superficies COMPACT o EXPANDED.

El inventario exacto queda en `git diff --name-status develop...feature/neural-core-agent-ui`. Los PNG, la grabación y el JSON de medición se entregan aparte del código.


## Resultados finales

**628 aprobadas, 4 omitidas y cero fallos.** La fase añadió diez casos de prueba y habilitó el estrés de ajustes en Windows mediante Godot en PATH. La prueba Godot del agente comprueba 15 transiciones y condiciones de entrada. La advertencia restante corresponde a la dependencia aifc de SpeechRecognition. Las omisiones corresponden a OpenWakeWord opcional, aplicaciones .desktop, sockets Unix y GTK.

La ventana separada con 64 recuerdos usa una base SQLite temporal creada mediante la API de memoria. Las capturas de espera y de escucha demuestran la diferencia entre actividad física y visualización de prueba. La grabación es una simulación de Godot de 9,33 s a 560 × 680 y 30 FPS.

| Perfil | Escenario de demo | FPS mediana | p95 de frame muestreado (ms) | CPU (% de un núcleo) | RAM pico (MiB) | Video reportado por Godot (MiB) |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| Ahorro | Espera | 20 | 50.00 | 47.53 | 223.7 | 17.9 |
| Ahorro | Escucha | 20 | 50.00 | 48.78 | 224.1 | 18.2 |
| Normal | Espera | 30 | 33.33 | 75.49 | 231.3 | 24.0 |
| Normal | Escucha | 30 | 33.33 | 84.95 | 234.8 | 24.5 |
| Alto | Espera | 44 | 24.24 | 99.83 | 231.4 | 24.0 |
| Alto | Escucha | 37 | 29.17 | 99.34 | 234.2 | 24.5 |

Normal mantuvo la mediana objetivo en ambos escenarios. Alto alcanzó 44 FPS en espera y 37 FPS en escucha; el límite configurado de 60 FPS queda por encima de lo medido. Se usó el escritorio de Windows con la carga habitual de la sesión. Los resultados no cuantifican impacto durante un entrenamiento de GPU.

## Siguiente fase

Centralizar la declaración de cancelabilidad y los resultados estructurados de las herramientas. Esto permitirá mostrar progreso y cancelación confirmados por el backend en más operaciones.
