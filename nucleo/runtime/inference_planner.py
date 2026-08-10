"""
nucleo/runtime/inference_planner.py — Planificador de inferencia y asignación dinámica de hardware.
"""

from __future__ import annotations

import json
import logging
import math
import os
from pathlib import Path
from typing import Any, Dict, Optional

from nucleo.runtime.runtime_types import (
    InferencePlan,
    ModelRequirements,
    OffloadStrategy,
    ReasoningMode,
    ResourceBudget,
    ResourceSnapshot,
)
from nucleo.paths import paths

logger = logging.getLogger("jarvis.runtime.planner")


class InferencePlanner:
    """
    Decide cómo ejecutar cada modelo según el estado del hardware, memoria libre,
    perfiles de seguridad y benchmarks empíricos previos.
    """

    def __init__(self, budget: Optional[ResourceBudget] = None) -> None:
        self._budget = budget or ResourceBudget()
        self._benchmark_cache_file = paths.config_dir / "inference_benchmark.json"
        self._calibrated_layer_cache: Dict[str, int] = self._load_calibrated_cache()

    def create_plan(
        self,
        snapshot: ResourceSnapshot,
        requirements: ModelRequirements,
        reasoning_mode: ReasoningMode = ReasoningMode.NORMAL,
    ) -> InferencePlan:
        """
        Genera un plan de inferencia determinista y seguro para el modelo solicitado.
        """
        # 1. Validación de seguridad de RAM mínima del sistema operativo
        effective_ram_avail = snapshot.ram_available_mb
        if effective_ram_avail < self._budget.min_os_ram_mb + 400.0:
            return InferencePlan(
                model_id=requirements.model_id,
                strategy=OffloadStrategy.DENY_TEMPORARILY,
                backend="none",
                gpu_layers=0,
                context_size=requirements.context_length_min,
                cpu_threads=2,
                estimated_ram_mb=0.0,
                estimated_vram_mb=0.0,
                reasoning_mode=reasoning_mode,
                allow_fallback=True,
                reason="Memoria RAM crítica por debajo de la reserva mínima del sistema.",
            )

        # 2. Asignación de hilos CPU conservadora (deja margen para AudioEngine y Godot)
        cpu_threads = max(2, min(snapshot.cpu_count - self._budget.max_cpu_threads_headroom, 6))

        # 3. Contexto base según modo de razonamiento
        context_size = requirements.context_length_default
        if reasoning_mode == ReasoningMode.FAST:
            context_size = min(4096, requirements.context_length_default)
        elif reasoning_mode == ReasoningMode.DEEP:
            context_size = requirements.context_length_default

        # 4. Evaluación de GPU NVIDIA
        if snapshot.nvidia_available and snapshot.vram_total_mb > 0.0:
            usable_vram_mb = max(0.0, snapshot.vram_free_mb - self._budget.min_vram_headroom_mb)
            usable_vram_mb = min(usable_vram_mb, self._budget.max_gpu_vram_target_mb)

            # Caso A: FULL_GPU (VRAM holgada para modelo completo + KV cache)
            kv_cache_estimate_mb = (context_size / 2048.0) * 450.0
            total_needed_gpu_mb = requirements.min_vram_full_gpu_mb + kv_cache_estimate_mb

            if usable_vram_mb >= total_needed_gpu_mb:
                return InferencePlan(
                    model_id=requirements.model_id,
                    strategy=OffloadStrategy.FULL_GPU,
                    backend="cuda",
                    gpu_layers=requirements.total_layers + 1,  # +1 asegura todas las capas
                    context_size=context_size,
                    cpu_threads=cpu_threads,
                    estimated_ram_mb=800.0,  # Proceso host y buffers mínimos
                    estimated_vram_mb=total_needed_gpu_mb,
                    reasoning_mode=reasoning_mode,
                    allow_fallback=True,
                    reason="VRAM suficiente para offload total con margen de seguridad.",
                )

            # Caso B: PARTIAL_GPU (Offload parcial iterativo y seguro)
            min_layers_vram = requirements.vram_per_layer_mb * 6 + 300.0
            if usable_vram_mb >= min_layers_vram:
                # Reducir contexto a 4096 para ahorrar KV cache
                adjusted_ctx = min(4096, context_size)
                kv_reduced_mb = (adjusted_ctx / 2048.0) * 350.0
                vram_for_layers = max(0.0, usable_vram_mb - kv_reduced_mb - 200.0)
                
                calculated_layers = int(vram_for_layers / max(1.0, requirements.vram_per_layer_mb))
                calculated_layers = max(1, min(calculated_layers, requirements.total_layers - 1))

                # Usar capas calibradas si existen en caché persistente
                cache_key = f"{requirements.model_id}_{int(snapshot.vram_total_mb)}"
                if cache_key in self._calibrated_layer_cache:
                    calculated_layers = min(calculated_layers, self._calibrated_layer_cache[cache_key])

                est_vram = calculated_layers * requirements.vram_per_layer_mb + kv_reduced_mb
                remaining_layers = max(0, requirements.total_layers - calculated_layers)
                est_ram = (remaining_layers / float(requirements.total_layers)) * requirements.min_ram_full_cpu_mb + 600.0

                return InferencePlan(
                    model_id=requirements.model_id,
                    strategy=OffloadStrategy.PARTIAL_GPU,
                    backend="cuda",
                    gpu_layers=calculated_layers,
                    context_size=adjusted_ctx,
                    cpu_threads=cpu_threads,
                    estimated_ram_mb=est_ram,
                    estimated_vram_mb=est_vram,
                    reasoning_mode=reasoning_mode,
                    allow_fallback=True,
                    reason=f"Offload parcial: {calculated_layers}/{requirements.total_layers} capas en GPU, resto en RAM/CPU.",
                )

        # 5. Caso E/D: CPU_ONLY o MODEL_DOWNGRADE
        if effective_ram_avail >= (requirements.min_ram_full_cpu_mb + self._budget.min_os_ram_mb):
            return InferencePlan(
                model_id=requirements.model_id,
                strategy=OffloadStrategy.CPU_ONLY,
                backend="cpu",
                gpu_layers=0,
                context_size=min(4096, context_size),
                cpu_threads=cpu_threads,
                estimated_ram_mb=requirements.min_ram_full_cpu_mb + 500.0,
                estimated_vram_mb=0.0,
                reasoning_mode=reasoning_mode,
                allow_fallback=True,
                reason="GPU no disponible o sin VRAM suficiente; ejecutando en CPU.",
            )

        # 6. Caso C: MODEL_DOWNGRADE
        return InferencePlan(
            model_id=requirements.model_id,
            strategy=OffloadStrategy.MODEL_DOWNGRADE,
            backend="cpu",
            gpu_layers=0,
            context_size=requirements.context_length_min,
            cpu_threads=2,
            estimated_ram_mb=2000.0,
            estimated_vram_mb=0.0,
            reasoning_mode=reasoning_mode,
            allow_fallback=True,
            reason="Recursos insuficientes para el modelo principal; solicitando modelo menor.",
        )

    def record_calibrated_benchmark(self, model_id: str, vram_total_mb: float, safe_layers: int) -> None:
        """Guarda en disco la calibración empírica validada de capas para un modelo."""
        key = f"{model_id}_{int(vram_total_mb)}"
        self._calibrated_layer_cache[key] = safe_layers
        try:
            self._benchmark_cache_file.parent.mkdir(parents=True, exist_ok=True)
            with open(self._benchmark_cache_file, "w", encoding="utf-8") as f:
                json.dump(self._calibrated_layer_cache, f, indent=2)
            logger.info("Calibración persistida para %s: %d capas seguras.", key, safe_layers)
        except Exception as e:
            logger.warning("No se pudo guardar la calibración de inferencia: %s", e)

    def _load_calibrated_cache(self) -> Dict[str, int]:
        """Carga el historial de benchmarks de inferencia persistido."""
        if self._benchmark_cache_file.exists():
            try:
                with open(self._benchmark_cache_file, "r", encoding="utf-8") as f:
                    return json.load(f)
            except Exception:
                pass
        return {}


inference_planner = InferencePlanner()
