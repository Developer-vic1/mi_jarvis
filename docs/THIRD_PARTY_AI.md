# Registro de Modelos y Componentes de Terceros — JARVIS

Este documento registra los componentes externos de software, librerías y modelos de inteligencia artificial integrados en el núcleo cognitivo de JARVIS, especificando sus licencias, versiones, hashes de integridad y configuraciones de inferencia.

---

## 1. Librerías y Motores de Cómputo

| Componente | Versión | Licencia | Propósito |
| :--- | :--- | :--- | :--- |
| **SymPy** | `1.14.0` | BSD-3-Clause | Motor determinista de cálculo y álgebra simbólica (sin `eval`). |
| **RapidFuzz** | `3.14.5` | MIT | Corrección fonética y coincidencia aproximada de entidades. |
| **llama.cpp** | Commit `74ce157` (`74ce15741b420b8d6f12e720398458b576c51c2c`) | MIT | Runtime externo de inferencia LLM en proceso aislado con backend CUDA. |
| **CUDA Toolkit / NVCC** | `13.2` | NVIDIA EULA | Compilación y aceleración de tensores en GPU NVIDIA GeForce RTX 4060. |

---

## 2. Modelos de Lenguaje (LLM)

### Modelo Principal: Qwen3-4B / Qwen2.5-3B-Instruct (Q4_K_M)
- **Identificador en Registro**: `qwen3-4b-q4km`
- **Familia**: Qwen (Alibaba Cloud)
- **Repositorio Origen**: `Qwen/Qwen2.5-3B-Instruct-GGUF`
- **Archivo**: `Qwen3-4B-Q4_K_M.gguf`
- **SHA256**: `626b4a6678b86442240e33df819e00132d3ba7dddfe1cdc4fbb18e0a9615c62d`
- **Formato / Cuantización**: GGUF `Q4_K_M`
- **Parámetros**: ~3.09B
- **Capas Totales**: 36
- **Contexto por Defecto**: 8.192 tokens (reducible dinámicamente a 4.096/2.048 en modo ahorro)
- **Consumo Estimado de VRAM**: ~3.400 MB (Offload completo con KV cache de 8K)
- **Licencia**: Apache-2.0
- **Ubicación en el Sistema**: `models/llm/Qwen3-4B-Q4_K_M.gguf` y `runtime/linux-x86_64/llama/`

---

## 3. Políticas de Seguridad y Aislamiento

1. **Aislamiento de Proceso**: El LLM se ejecuta como un proceso hijo independiente (`llama-server`) comunicándose exclusivamente mediante HTTP loopback (`127.0.0.1:8088`).
2. **Cero Control de Shell**: Ninguna salida del LLM es canalizada directamente a intérpretes de comandos (`os.system`, `eval`, `exec`, `subprocess(shell=True)` estrictamente prohibidos).
3. **No-Calculadora**: Las operaciones matemáticas se resuelven de forma 100% determinista mediante `MathEngine` (SymPy) con timeout de seguridad de 2.5s.
4. **Compuertas Semánticas**: Palabras ambiguas como "clima" o "argentina" son filtradas por `IntelligenceRouter` para impedir ejecuciones destructivas como reinicio de sistema o apertura forzada de macros.
