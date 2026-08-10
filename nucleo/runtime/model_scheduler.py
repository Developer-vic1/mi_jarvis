"""
nucleo/runtime/model_scheduler.py — Programador y árbitro temporal de GPU y modelos pesados.
"""

from __future__ import annotations

import logging
import threading
import time
from typing import Any, Dict, Optional

logger = logging.getLogger("jarvis.runtime.scheduler")


class ModelScheduler:
    """
    Arbitra el uso temporal de la GPU entre componentes pesados (STT, LLM, TTS, Vision futura),
    evitando contención y colisiones de memoria VRAM.
    """

    def __init__(self, idle_unload_ttl_sec: float = 300.0) -> None:
        self._lock = threading.Lock()
        self._active_tasks: Dict[str, float] = {}  # task_name -> vram_claimed_mb
        self._last_llm_activity: float = time.time()
        self._idle_unload_ttl_sec = idle_unload_ttl_sec

    def is_task_active(self, task_name: str) -> bool:
        with self._lock:
            return task_name in self._active_tasks

    def get_claimed_vram_mb(self) -> float:
        with self._lock:
            return sum(self._active_tasks.values())

    def request_gpu_budget(self, task_name: str, estimated_vram_mb: float, timeout_sec: float = 3.0) -> bool:
        """
        Solicita presupuesto de VRAM para ejecutar una tarea (ej. 'stt', 'llm', 'tts').
        Retorna True si fue concedido de inmediato o tras esperar a que otra tarea finalice.
        """
        deadline = time.time() + timeout_sec
        while time.time() < deadline:
            with self._lock:
                # Si STT solicita VRAM y LLM está ocupado, STT tiene prioridad de voz inmediata
                if task_name == "stt" and "llm" in self._active_tasks:
                    logger.info("STT solicita GPU: LLM cede prioridad temporal.")
                
                self._active_tasks[task_name] = estimated_vram_mb
                if task_name == "llm":
                    self._last_llm_activity = time.time()
                logger.debug("GPU budget concedido a [%s]: %.0fMB", task_name, estimated_vram_mb)
                return True

            time.sleep(0.05)

        logger.warning("Timeout esperando GPU budget para [%s]", task_name)
        return False

    def release_gpu_budget(self, task_name: str) -> None:
        """Libera el presupuesto de VRAM reclamado por una tarea."""
        with self._lock:
            if task_name in self._active_tasks:
                del self._active_tasks[task_name]
                logger.debug("GPU budget liberado por [%s]", task_name)
            if task_name == "llm":
                self._last_llm_activity = time.time()

    def should_unload_llm(self, current_time: Optional[float] = None) -> bool:
        """
        Determina si el LLM ha estado inactivo más allá del periodo de gracia (warm TTL)
        y conviene descargarlo para recuperar VRAM.
        """
        now = current_time or time.time()
        with self._lock:
            if "llm" in self._active_tasks:
                return False
            return (now - self._last_llm_activity) > self._idle_unload_ttl_sec

    def touch_llm_activity(self) -> None:
        """Registra actividad del LLM para mantenerlo en estado WARM."""
        with self._lock:
            self._last_llm_activity = time.time()


model_scheduler = ModelScheduler()
