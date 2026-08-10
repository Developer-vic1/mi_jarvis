"""
scripts/benchmark_intelligence.py — Benchmark exhaustivo de 20 prompts con telemetría de hardware.
"""

import json
import os
import sys
import time
from typing import Any, Dict, List

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from nucleo.intelligence import intelligence_router, RouteType
from nucleo.runtime import portable_runtime_manager, resource_manager, model_registry
from nucleo.llm import local_llm_provider


BENCHMARK_PROMPTS = [
    # Aritmética y Álgebra (MathEngine)
    ("Math 1", "cuánto es 128 por 4"),
    ("Math 2", "15 por ciento de 1200"),
    ("Math 3", "raíz cuadrada de 256"),
    ("Math 4", "resuelve 3*x + 9 = 24"),
    ("Math 5", "cuánto es (45 + 55) * 2 / 10"),
    # Hechos Offline (BasicFacts)
    ("Facts 1", "cuál es la capital de Francia"),
    ("Facts 2", "cuál es la capital de España"),
    ("Facts 3", "cuántos metros tiene un kilómetro"),
    ("Facts 4", "cuál es la capital de Italia"),
    ("Facts 5", "cuántos segundos tiene un minuto"),
    # Social y Auto-Modelo
    ("Social 1", "¿estás despierto?"),
    ("Social 2", "muchas gracias jarvis"),
    ("Self 1", "qué puedes hacer"),
    ("Self 2", "cuánta memoria RAM tienes disponible"),
    # Razonamiento y Conversación (Local LLM)
    ("LLM 1", "explícame qué es una función pura"),
    ("LLM 2", "diferencia entre concurrencia y paralelismo"),
    ("LLM 3", "cómo optimizar consultas SQL lentas"),
    ("LLM 4", "qué es el principio de responsabilidad única"),
    ("LLM 5", "explícame el patrón observer en arquitectura de software"),
    ("LLM 6", "por qué es importante la inmutabilidad en programación funcional"),
]


def main():
    print("=" * 75)
    print("⚡ JARVIS INTELLIGENCE CORE V1 — BENCHMARK DE 20 PROMPTS")
    print("=" * 75)

    # 1. Asegurar runtime LLM activo
    model_id = "qwen3-4b-q4km"
    model_path = model_registry.get_model_path(model_id)
    if model_path and model_path.exists():
        portable_runtime_manager.start_llm(model_id=model_id, startup_timeout_sec=15.0)

    results: List[Dict[str, Any]] = []

    print(f"\n{'ID':<10} | {'TIPO':<15} | {'LATENCIA':<10} | {'TOK/S':<8} | {'VRAM LIBRE':<10} | {'ESTADO'}")
    print("-" * 75)

    for name, query in BENCHMARK_PROMPTS:
        t0 = time.time()
        res = intelligence_router.route(query)
        route_latency = (time.time() - t0) * 1000.0

        tps = 0.0
        success = True

        if res.route_type == RouteType.CONVERSATION:
            t_llm = time.time()
            llm_res = local_llm_provider.generate([{"role": "user", "content": query}], timeout_sec=25.0)
            total_latency = (time.time() - t0) * 1000.0
            tps = llm_res.tokens_per_second
            success = llm_res.success
        else:
            total_latency = route_latency

        snap = resource_manager.take_snapshot()
        vram_str = f"{snap.vram_free_mb:.0f} MB" if snap.nvidia_available else "N/A"
        status_str = "OK" if success else "FAIL"

        print(f"{name:<10} | {res.route_type.value:<15} | {total_latency:>8.1f}ms | {tps:>6.1f} | {vram_str:>10} | {status_str}")

        results.append({
            "name": name,
            "query": query,
            "route_type": res.route_type.value,
            "latency_ms": round(total_latency, 1),
            "tokens_per_second": round(tps, 1),
            "success": success,
        })

    # Resumen
    avg_math = [r["latency_ms"] for r in results if r["route_type"] == "MATH"]
    avg_facts = [r["latency_ms"] for r in results if r["route_type"] == "LOCAL_KNOWLEDGE"]
    avg_llm = [r["latency_ms"] for r in results if r["route_type"] == "CONVERSATION"]
    tps_llm = [r["tokens_per_second"] for r in results if r["route_type"] == "CONVERSATION" and r["tokens_per_second"] > 0]

    print("=" * 75)
    print("📈 RESUMEN DEL BENCHMARK:")
    if avg_math:
        print(f"  • Latencia promedio MathEngine:       {sum(avg_math)/len(avg_math):.2f} ms")
    if avg_facts:
        print(f"  • Latencia promedio Hechos Locales:   {sum(avg_facts)/len(avg_facts):.2f} ms")
    if avg_llm:
        print(f"  • Latencia promedio Local LLM:        {sum(avg_llm)/len(avg_llm)/1000.0:.2f} s")
    if tps_llm:
        print(f"  • Rendimiento promedio LLM:           {sum(tps_llm)/len(tps_llm):.1f} tokens/segundo")

    snap = resource_manager.take_snapshot()
    print(f"  • VRAM final libre:                   {snap.vram_free_mb:.0f} MB / {snap.vram_total_mb:.0f} MB")
    print(f"  • RAM final disponible:               {snap.ram_available_mb:.0f} MB / {snap.ram_total_mb:.0f} MB")
    print("=" * 75)

    portable_runtime_manager.stop_llm()


if __name__ == "__main__":
    main()
