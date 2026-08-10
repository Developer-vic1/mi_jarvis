"""
tests/runtime/test_model_scheduler.py — Pruebas unitarias para ModelScheduler y arbitraje de GPU.
"""

import time
import pytest

from nucleo.runtime.model_scheduler import ModelScheduler


class TestModelScheduler:
    def test_gpu_budget_grant_and_release(self):
        scheduler = ModelScheduler()
        assert scheduler.get_claimed_vram_mb() == 0.0

        # Tarea STT solicita 1200 MB
        granted_stt = scheduler.request_gpu_budget("stt", 1200.0)
        assert granted_stt is True
        assert scheduler.is_task_active("stt")
        assert scheduler.get_claimed_vram_mb() == 1200.0

        # Tarea LLM solicita 4000 MB
        granted_llm = scheduler.request_gpu_budget("llm", 4000.0)
        assert granted_llm is True
        assert scheduler.get_claimed_vram_mb() == 5200.0

        # Liberar STT
        scheduler.release_gpu_budget("stt")
        assert not scheduler.is_task_active("stt")
        assert scheduler.get_claimed_vram_mb() == 4000.0

        # Liberar LLM
        scheduler.release_gpu_budget("llm")
        assert not scheduler.is_task_active("llm")
        assert scheduler.get_claimed_vram_mb() == 0.0

    def test_idle_unload_ttl(self):
        scheduler = ModelScheduler(idle_unload_ttl_sec=1.0)
        scheduler.touch_llm_activity()
        assert scheduler.should_unload_llm() is False

        time.sleep(1.1)
        assert scheduler.should_unload_llm() is True
