"""
tests/runtime/test_inference_planner.py — Pruebas unitarias para InferencePlanner y estrategias de offload.
"""

import pytest

from nucleo.runtime.runtime_types import (
    ModelRequirements,
    OffloadStrategy,
    ReasoningMode,
    ResourceBudget,
    ResourceSnapshot,
)
from nucleo.runtime.inference_planner import InferencePlanner


@pytest.fixture
def qwen_reqs() -> ModelRequirements:
    return ModelRequirements(
        model_id="qwen3-4b-q4km",
        family="qwen",
        parameter_size="4b",
        quantization="Q4_K_M",
        total_layers=36,
        min_ram_full_cpu_mb=3200.0,
        min_vram_full_gpu_mb=3400.0,
        vram_per_layer_mb=75.0,
        context_length_default=8192,
        context_length_min=2048,
    )


@pytest.fixture
def planner() -> InferencePlanner:
    budget = ResourceBudget(
        min_os_ram_mb=3000.0,
        min_vram_headroom_mb=1200.0,
        max_gpu_vram_target_mb=6800.0,
    )
    return InferencePlanner(budget=budget)


class TestInferencePlannerCases:
    def test_case_a_full_gpu_when_ample_vram(self, planner, qwen_reqs):
        # 16 GB RAM (8000 MB libre) + 8 GB RTX (7000 MB libre)
        snap = ResourceSnapshot(
            ram_total_mb=16384.0,
            ram_available_mb=8000.0,
            nvidia_available=True,
            vram_total_mb=8192.0,
            vram_free_mb=7000.0,
            cpu_count=16,
        )
        plan = planner.create_plan(snap, qwen_reqs)
        assert plan.strategy == OffloadStrategy.FULL_GPU
        assert plan.backend == "cuda"
        assert plan.gpu_layers >= qwen_reqs.total_layers
        assert plan.context_size == 8192

    def test_case_b_partial_gpu_when_vram_limited(self, planner, qwen_reqs):
        # 16 GB RAM + 4000 MB VRAM libre (usables = 4000 - 1200 = 2800 MB)
        snap = ResourceSnapshot(
            ram_total_mb=16384.0,
            ram_available_mb=8000.0,
            nvidia_available=True,
            vram_total_mb=8192.0,
            vram_free_mb=4000.0,
            cpu_count=16,
        )
        plan = planner.create_plan(snap, qwen_reqs)
        assert plan.strategy == OffloadStrategy.PARTIAL_GPU
        assert plan.backend == "cuda"
        assert 0 < plan.gpu_layers < qwen_reqs.total_layers
        assert plan.context_size <= 4096  # Contexto reducido para ahorrar KV cache

    def test_case_c_cpu_fallback_when_no_gpu(self, planner, qwen_reqs):
        # 16 GB RAM (8000 MB libre) sin NVIDIA
        snap = ResourceSnapshot(
            ram_total_mb=16384.0,
            ram_available_mb=8000.0,
            nvidia_available=False,
            cpu_count=8,
        )
        plan = planner.create_plan(snap, qwen_reqs)
        assert plan.strategy == OffloadStrategy.CPU_ONLY
        assert plan.backend == "cpu"
        assert plan.gpu_layers == 0

    def test_case_d_deny_temporarily_when_ram_critical(self, planner, qwen_reqs):
        # RAM libre 2000 MB (< min_os_ram_mb 3000 MB)
        snap = ResourceSnapshot(
            ram_total_mb=16384.0,
            ram_available_mb=2000.0,
            nvidia_available=True,
            vram_total_mb=8192.0,
            vram_free_mb=6000.0,
        )
        plan = planner.create_plan(snap, qwen_reqs)
        assert plan.strategy == OffloadStrategy.DENY_TEMPORARILY

    def test_case_e_reasoning_mode_fast_reduces_context(self, planner, qwen_reqs):
        snap = ResourceSnapshot(
            ram_total_mb=16384.0,
            ram_available_mb=8000.0,
            nvidia_available=True,
            vram_total_mb=8192.0,
            vram_free_mb=7000.0,
            cpu_count=16,
        )
        plan = planner.create_plan(snap, qwen_reqs, reasoning_mode=ReasoningMode.FAST)
        assert plan.context_size == 4096
