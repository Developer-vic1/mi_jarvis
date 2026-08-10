"""
nucleo/runtime/resource_manager.py — Observabilidad de recursos de hardware en tiempo real.
"""

from __future__ import annotations

import logging
import os
import shutil
import subprocess
import time
from typing import Any, Dict, Optional

from nucleo.runtime.runtime_types import (
    ResourceBudget,
    ResourceSnapshot,
    SystemStatePhase,
)
from nucleo.runtime.hardware_detector import hardware_detector

logger = logging.getLogger("jarvis.runtime.resources")


class ResourceManager:
    """
    Observa y mide en tiempo real los recursos disponibles (RAM, VRAM, CPU, Swap).
    Mantiene un historial de mediciones por fases de ejecución.
    """

    def __init__(self, budget: Optional[ResourceBudget] = None) -> None:
        self._budget = budget or ResourceBudget()
        self._phase_snapshots: Dict[SystemStatePhase, ResourceSnapshot] = {}
        self._last_snapshot: Optional[ResourceSnapshot] = None
        self._last_snapshot_time = 0.0
        self._cache_ttl_sec = 0.5  # Cache breve para evitar llamadas excesivas a nvidia-smi

    @property
    def budget(self) -> ResourceBudget:
        return self._budget

    def take_snapshot(self, force_fresh: bool = False) -> ResourceSnapshot:
        """Toma una instantánea ligera del uso de recursos del sistema."""
        now = time.time()
        if not force_fresh and self._last_snapshot is not None:
            if (now - self._last_snapshot_time) < self._cache_ttl_sec:
                return self._last_snapshot

        # 1. RAM y Swap
        ram_total_mb = 0.0
        ram_avail_mb = 0.0
        ram_used_mb = 0.0
        swap_total_mb = 0.0
        swap_used_mb = 0.0
        cpu_load = 0.0
        cpu_count = os.cpu_count() or 1

        try:
            import psutil
            vmem = psutil.virtual_memory()
            smem = psutil.swap_memory()
            ram_total_mb = vmem.total / (1024.0 * 1024.0)
            ram_avail_mb = vmem.available / (1024.0 * 1024.0)
            ram_used_mb = vmem.used / (1024.0 * 1024.0)
            swap_total_mb = smem.total / (1024.0 * 1024.0)
            swap_used_mb = smem.used / (1024.0 * 1024.0)
            cpu_load = psutil.cpu_percent(interval=None) / 100.0
        except Exception:
            # Fallback Linux /proc
            ram_total_mb, ram_avail_mb, ram_used_mb = self._read_proc_meminfo()

        # 2. GPU NVIDIA
        nvidia_available = False
        gpu_name = ""
        vram_total_mb = 0.0
        vram_used_mb = 0.0
        vram_free_mb = 0.0
        gpu_util = 0.0
        gpu_temp: Optional[float] = None

        if shutil.which("nvidia-smi"):
            try:
                res = subprocess.run(
                    [
                        "nvidia-smi",
                        "--query-gpu=name,memory.total,memory.used,memory.free,utilization.gpu,temperature.gpu",
                        "--format=csv,noheader,nounits",
                    ],
                    capture_output=True,
                    text=True,
                    timeout=1.5,
                    check=False,
                )
                if res.returncode == 0 and res.stdout.strip():
                    parts = res.stdout.strip().splitlines()[0].split(",")
                    gpu_name = parts[0].strip()
                    vram_total_mb = float(parts[1].strip())
                    vram_used_mb = float(parts[2].strip())
                    vram_free_mb = float(parts[3].strip())
                    gpu_util = float(parts[4].strip()) if len(parts) > 4 else 0.0
                    gpu_temp = float(parts[5].strip()) if len(parts) > 5 else None
                    nvidia_available = True
            except Exception as e:
                logger.debug("Fallo al consultar métricas NVIDIA: %s", e)

        snapshot = ResourceSnapshot(
            ram_total_mb=ram_total_mb,
            ram_available_mb=ram_avail_mb,
            ram_used_mb=ram_used_mb,
            swap_total_mb=swap_total_mb,
            swap_used_mb=swap_used_mb,
            cpu_count=cpu_count,
            cpu_load=cpu_load,
            nvidia_available=nvidia_available,
            gpu_name=gpu_name,
            vram_total_mb=vram_total_mb,
            vram_used_mb=vram_used_mb,
            vram_free_mb=vram_free_mb,
            gpu_utilization=gpu_util,
            gpu_temp_c=gpu_temp,
            timestamp=now,
        )

        self._last_snapshot = snapshot
        self._last_snapshot_time = now
        return snapshot

    def record_phase(self, phase: SystemStatePhase) -> ResourceSnapshot:
        """Registra y guarda una instantánea para una fase de ejecución específica."""
        snap = self.take_snapshot(force_fresh=True)
        self._phase_snapshots[phase] = snap
        logger.info(
            "Fase [%s] registrada: RAM_avail=%.0fMB VRAM_free=%.0fMB GPU_util=%.1f%%",
            phase.value, snap.ram_available_mb, snap.vram_free_mb, snap.gpu_utilization
        )
        return snap

    def get_phase_snapshot(self, phase: SystemStatePhase) -> Optional[ResourceSnapshot]:
        """Obtiene la instantánea registrada para una fase dada."""
        return self._phase_snapshots.get(phase)

    def is_memory_safe_for_inference(
        self, estimated_ram_mb: float, estimated_vram_mb: float
    ) -> bool:
        """
        Verifica si ejecutar un modelo con los requisitos dados respeta los presupuestos
        mínimos de seguridad del sistema operativo y de la GPU.
        """
        snap = self.take_snapshot()

        # Comprobar margen de RAM
        remaining_ram = snap.ram_available_mb - estimated_ram_mb
        if remaining_ram < self._budget.min_os_ram_mb:
            logger.warning(
                "Inferencia insegura por RAM: disponible=%.0fMB estimada=%.0fMB reserva_minima=%.0fMB",
                snap.ram_available_mb, estimated_ram_mb, self._budget.min_os_ram_mb
            )
            return False

        # Comprobar margen de VRAM si se planea usar GPU
        if estimated_vram_mb > 0.0:
            if not snap.nvidia_available:
                return False
            remaining_vram = snap.vram_free_mb - estimated_vram_mb
            if remaining_vram < self._budget.min_vram_headroom_mb:
                logger.warning(
                    "Inferencia insegura por VRAM: libre=%.0fMB estimada=%.0fMB reserva_minima=%.0fMB",
                    snap.vram_free_mb, estimated_vram_mb, self._budget.min_vram_headroom_mb
                )
                return False

        return True

    def _read_proc_meminfo(self) -> tuple[float, float, float]:
        """Fallback para leer /proc/meminfo en Linux."""
        total = 8192.0
        avail = 4096.0
        if os.path.exists("/proc/meminfo"):
            try:
                mem: Dict[str, float] = {}
                with open("/proc/meminfo", "r", encoding="utf-8") as f:
                    for line in f:
                        parts = line.split(":")
                        if len(parts) == 2:
                            val = parts[1].strip().split()[0]
                            mem[parts[0].strip()] = float(val) / 1024.0
                total = mem.get("MemTotal", total)
                avail = mem.get("MemAvailable", mem.get("MemFree", avail))
            except Exception:
                pass
        used = max(0.0, total - avail)
        return total, avail, used


resource_manager = ResourceManager()
