# Arquitectura Cognitiva — JARVIS Intelligence Core V1.1

## 1. Visión y Principios de Diseño

JARVIS Intelligence Core V1.1 es el subsistema cognitivo local de JARVIS, diseñado bajo los principios de:
- **Local-First y Offline**: Autonomía total sin depender de APIs de terceros ni conexión externa para tareas fundamentales.
- **Hardware-Aware**: Distribución dinámica de cargas entre la GPU discreta (NVIDIA RTX 4060 con 8 GB VRAM), la GPU integrada (AMD Radeon 780M para interfaz Godot), la CPU y la memoria RAM del sistema.
- **Determinismo y Eficiencia**: Las tareas matemáticas y factuales se resuelven mediante motores deterministas (`MathEngine` con SymPy, `BasicFacts`) en menos de 5 ms, reservando el LLM exclusivamente para diálogo y razonamiento complejo.
- **Seguridad e Inmunidad de Shell**: Aislamiento estricto del LLM en un proceso hijo independiente (`llama-server`) sin acceso a ejecución directa de comandos de terminal ni pipes inseguros.
- **Principio Content != Style**: El contenido factual (números, entidades, hechos) es inmutable; la variación estilística y de personalidad se aplica en capas superiores sin alterar los datos.

---

## 2. Diagrama de Flujo de Enrutamiento y Composición

```
                 [ Entrada del Usuario (Voz / Texto) ]
                                   │
                                   ▼
                        [ IntelligenceRouter ]
                                   │
        ┌──────────────────┬───────┴────────┬────────────────┬─────────────────┐
        │                  │                │                │                 │
        ▼                  ▼                ▼                ▼                 ▼
 [PendingContext]    [MathEngine]    [LocalKnowledge]   [SelfModel]     [SocialEngine]
   (Multi-turno)     (SymPy / AST)     (Offline DB)   (Estado Real)      (Plantillas)
        │                  │                │                │                 │
        └──────────────────┴───────┬────────┴────────────────┴─────────────────┘
                                   │
                                   ▼ (Two-Phase Action Semantic Gate)
                           [ Analizador NLP ]
                                   │
                     ┌─────────────┴─────────────┐
                     │                           │
                     ▼                           ▼
             [ Macro / Plugin ]          [ LocalLLMProvider ]
             (Tool Execution)            (HTTP 127.0.0.1:8088)
                                                 │
                                                 ▼
                                     [ llama-server (CUDA) ]
                                   (Qwen3-4B-Q4_K_M en RTX 4060)
                                                 │
                                                 ▼
                                    [ ResponseComposer ]
                               (Content != Style + Limpieza TTS)
```

---

## 3. Jerarquía Estricta de Decisión

1. **`PENDING_CONTEXT`**: Si existe una pregunta o confirmación abierta en `gestor_conversacion`, se prioriza la resolución del turno.
2. **`MATH`**: Si la consulta contiene expresiones matemáticas completas o fragmentos incompletos (`needs_more_input`), se evalúa mediante `MathEngine` usando SymPy (cero `eval`, timeout 2.5s, límites de complejidad, máximo 2 continuaciones).
3. **`LOCAL_KNOWLEDGE`**: Consultas factuales comunes (capitales, unidades métricas) son respondidas al instante desde la base local offline.
4. **`SELF_QUERY`**: Preguntas sobre el estado, memoria, modelos o capacidades de JARVIS se responden con métricas reales de `SelfModel` (cero alucinación).
5. **`SOCIAL`**: Saludos, agradecimientos y consultas de identidad (*"¿estás despierto?"* $\rightarrow$ *"Para usted, señor, siempre."*) son normalizados y respondidos por `SocialResponseEngine`.
6. **`TOOL`**: Acciones y comandos de sistema identificados por NLP que superan el **Two-Phase Action Semantic Gate** (Verbo de acción + Dominio/entidad compatible). Consultas como *"pon un ejemplo"* o *"busca información de Japón"* se re-enrutan a conversación/conocimiento, no a herramientas de archivos.
7. **`CONVERSATION`**: Razonamiento, explicaciones conceptuales y consultas abiertas son enviadas a `LocalLLMProvider` respaldado por `llama-server`.
8. **`UNKNOWN`**: Fallback cortés sin fallas ni bloqueos.

---

## 4. Presupuestos y Protección de Recursos

| Recurso | Umbral de Seguridad | Acción al Superar Umbral |
| :--- | :--- | :--- |
| **Memoria RAM** | Mínimo 3.072 MB (3 GB) libres para SO | `DENY_TEMPORARILY` o reducción de contexto |
| **Memoria VRAM** | Mínimo 1.200 MB libres en RTX 4060 | `PARTIAL_GPU` o reducción de capas offload |
| **Hilos CPU** | Mínimo 2 núcleos libres para Audio/Godot | Asignación conservadora en llama-server (4-6 hilos) |
| **Tiempo LLM** | Timeout de 18.0s por respuesta | Cancelación limpia de sesión HTTP |
| **Tiempo Math** | Timeout de 2.5s por cálculo | Cancelación del worker de SymPy |
