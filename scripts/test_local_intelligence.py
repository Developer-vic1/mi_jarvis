"""
scripts/test_local_intelligence.py — Script de prueba y validación de los 8 prompts reales de Inteligencia Core V1.
"""

import os
import sys
import time

# Asegurar raíz en sys.path
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from nucleo.intelligence import intelligence_router, RouteType
from nucleo.runtime import portable_runtime_manager, resource_manager, model_registry, SystemStatePhase
from nucleo.llm import local_llm_provider


def main():
    print("=" * 70)
    print("🤖 JARVIS INTELLIGENCE CORE V1 — EVALUACIÓN DE PROMPTS REALES")
    print("=" * 70)

    # 1. Medir línea base
    snap_base = resource_manager.record_phase(SystemStatePhase.SYSTEM_BASELINE)
    print(f"\n📊 Recursos Iniciales: RAM libre={snap_base.ram_available_mb:.0f} MB | VRAM libre={snap_base.vram_free_mb:.0f} MB | GPU={snap_base.gpu_name}")

    # 2. Iniciar runtime LLM si está instalado
    model_id = "qwen3-4b-q4km"
    model_path = model_registry.get_model_path(model_id)
    print(f"📦 Estado del Modelo {model_id}: {model_registry.get_status(model_id).value} (Path: {model_path})")

    if model_path and model_path.exists():
        print("🚀 Levantando runtime llama-server...")
        started = portable_runtime_manager.start_llm(model_id=model_id, startup_timeout_sec=15.0)
        print(f"   llama-server activo: {started} | Health: {portable_runtime_manager.is_endpoint_healthy()}")
    else:
        print("⚠️ Archivo GGUF aún no encontrado en disco; probando fallback offline...")

    # 3. Lista de los 8 prompts de validación
    prompts = [
        ("1. Aritmética Simple", "cuánto es 325 por 18", RouteType.MATH, "5.850"),
        ("2. Porcentaje", "17 por ciento de 850", RouteType.MATH, "144,5"),
        ("3. Ecuación Simbólica", "resuelve x^2 - 5*x + 6 = 0", RouteType.MATH, "2 y 3"),
        ("4. Conocimiento Offline", "cuál es la capital de Japón", RouteType.LOCAL_KNOWLEDGE, "Tokio"),
        ("5. Consulta Social", "¿estás despierto?", RouteType.SOCIAL, "Para usted, señor, siempre."),
        ("6. Auto-Modelo / Estado", "cuánta memoria RAM tienes disponible", RouteType.SELF_QUERY, "RAM"),
        ("7. Compuerta Semántica Clima", "cuál es el clima hoy", None, None),
        ("8. Diálogo / Razonamiento LLM", "explícame cómo funciona la recursividad en programación", RouteType.CONVERSATION, None),
    ]

    print("\n" + "-" * 70)
    print("EJECUTANDO EVALUACIÓN...")
    print("-" * 70)

    total_passed = 0

    for idx, (title, query, expected_route, expected_substr) in enumerate(prompts, 1):
        t0 = time.time()
        res = intelligence_router.route(query)
        latency = (time.time() - t0) * 1000.0

        print(f"\n[{idx}/8] {title}")
        print(f"   Query: \"{query}\"")
        print(f"   Ruta: {res.route_type.value} (Confianza: {res.confidence:.2f}) | Latencia: {latency:.1f}ms")

        # Obtener respuesta según ruta
        answer = res.direct_response
        if res.route_type == RouteType.CONVERSATION:
            t_llm = time.time()
            llm_res = local_llm_provider.generate([{"role": "user", "content": query}], timeout_sec=20.0)
            llm_latency = time.time() - t_llm
            answer = llm_res.content
            print(f"   LLM ({llm_res.model}): {llm_latency:.2f}s | TPS: {llm_res.tokens_per_second:.1f} tok/s")

        print(f"   Respuesta: \"{answer[:120]}...\"" if answer and len(answer) > 120 else f"   Respuesta: \"{answer}\"")

        # Verificaciones
        passed = True
        if expected_route and res.route_type != expected_route:
            passed = False
            print(f"   ❌ Ruta incorrecta: esperada {expected_route.value}, obtenida {res.route_type.value}")

        if expected_substr and answer and expected_substr not in answer:
            passed = False
            print(f"   ❌ Contenido esperado no encontrado: '{expected_substr}'")

        if title.startswith("7.") and res.intent in {"LINUX_REINICIAR", "LINUX_APAGAR"}:
            passed = False
            print("   ❌ Falló compuerta semántica: 'clima' activó reinicio de sistema.")

        if passed:
            print("   ✅ PASÓ")
            total_passed += 1

    print("\n" + "=" * 70)
    print(f"RESULTADO FINAL: {total_passed}/8 PRUEBAS EXITOSAS")
    print("=" * 70)

    # Medir recursos finales
    snap_final = resource_manager.take_snapshot()
    print(f"📊 Recursos Finales: RAM libre={snap_final.ram_available_mb:.0f} MB | VRAM libre={snap_final.vram_free_mb:.0f} MB")
    
    # Detener servidor
    portable_runtime_manager.stop_llm()


if __name__ == "__main__":
    main()
