"""
nucleo/runtime/hardware_detector.py — Descubrimiento y catalogación de hardware sin librerías invasivas.
"""

from __future__ import annotations

import logging
import os
import platform
import shutil
import subprocess
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from nucleo.runtime.runtime_types import ResourceProfile

logger = logging.getLogger("jarvis.runtime.hardware")


@dataclass
class GpuDevice:
    """Descripción de un dispositivo de procesamiento gráfico detectado."""
    name: str
    vendor: str                         # nvidia, amd, intel, apple, unknown
    vram_total_mb: float = 0.0
    driver_version: str = ""
    is_discrete: bool = True
    cuda_supported: bool = False


@dataclass
class HardwareProfile:
    """Perfil consolidado del hardware del sistema."""
    os_name: str
    arch: str
    cpu_count: int
    ram_total_mb: float
    gpus: List[GpuDevice] = field(default_factory=list)
    has_nvidia: bool = False
    suggested_profile: ResourceProfile = ResourceProfile.LITE

    def to_dict(self) -> Dict[str, Any]:
        return {
            "os_name": self.os_name,
            "arch": self.arch,
            "cpu_count": self.cpu_count,
            "ram_total_mb": round(self.ram_total_mb, 1),
            "has_nvidia": self.has_nvidia,
            "gpus": [
                {
                    "name": g.name,
                    "vendor": g.vendor,
                    "vram_total_mb": round(g.vram_total_mb, 1),
                    "driver_version": g.driver_version,
                    "is_discrete": g.is_discrete,
                }
                for g in self.gpus
            ],
            "suggested_profile": self.suggested_profile.value,
        }


class HardwareDetector:
    """
    Detector de capacidades de hardware (CPU, RAM, GPU NVIDIA / AMD / Intel).
    No instala dependencias CUDA Python y funciona de forma resiliente en cualquier OS.
    """

    def __init__(self) -> None:
        self._cached_profile: Optional[HardwareProfile] = None

    def detect(self, force_refresh: bool = False) -> HardwareProfile:
        """Descubre y retorna el perfil de hardware del sistema."""
        if self._cached_profile is not None and not force_refresh:
            return self._cached_profile

        os_name = platform.system()
        arch = platform.machine()
        cpu_count = os.cpu_count() or 1
        ram_total_mb = self._detect_total_ram_mb()
        gpus = self._detect_gpus()

        has_nvidia = any(g.vendor == "nvidia" and g.cuda_supported for g in gpus)
        profile = self._calculate_profile(ram_total_mb, gpus, has_nvidia)

        hp = HardwareProfile(
            os_name=os_name,
            arch=arch,
            cpu_count=cpu_count,
            ram_total_mb=ram_total_mb,
            gpus=gpus,
            has_nvidia=has_nvidia,
            suggested_profile=profile,
        )
        self._cached_profile = hp
        logger.info(
            "Hardware detectado: RAM=%.0fMB CPU=%d GPU(s)=%d NVIDIA=%s -> Perfil=%s",
            ram_total_mb, cpu_count, len(gpus), has_nvidia, profile.value
        )
        return hp

    def _detect_total_ram_mb(self) -> float:
        """Detecta la memoria RAM total instalada en MB."""
        try:
            import psutil
            return psutil.virtual_memory().total / (1024.0 * 1024.0)
        except Exception:
            pass

        # Fallback Linux /proc/meminfo
        if os.path.exists("/proc/meminfo"):
            try:
                with open("/proc/meminfo", "r", encoding="utf-8") as f:
                    for line in f:
                        if line.startswith("MemTotal:"):
                            parts = line.split()
                            return float(parts[1]) / 1024.0
            except Exception:
                pass

        # Fallback multiplataforma genérico
        try:
            pages = os.sysconf("SC_PHYS_PAGES")
            page_size = os.sysconf("SC_PAGE_SIZE")
            return (pages * page_size) / (1024.0 * 1024.0)
        except Exception:
            return 8192.0  # Fallback conservador

    def _detect_gpus(self) -> List[GpuDevice]:
        """Detecta GPUs instaladas vía herramientas del sistema."""
        devices: List[GpuDevice] = []

        # 1. Detección NVIDIA vía nvidia-smi
        nvidia_gpu = self._query_nvidia_smi()
        if nvidia_gpu:
            devices.append(nvidia_gpu)

        # 2. Detección de GPUs integradas en Linux vía lspci
        if platform.system() == "Linux" and shutil.which("lspci"):
            try:
                res = subprocess.run(
                    ["lspci"],
                    capture_output=True,
                    text=True,
                    timeout=2.0,
                    check=False,
                )
                for line in res.stdout.splitlines():
                    lower_line = line.lower()
                    if "vga" in lower_line or "3d controller" in lower_line or "display" in lower_line:
                        if "amd" in lower_line or "radeon" in lower_line:
                            if not any(g.vendor == "amd" for g in devices):
                                devices.append(GpuDevice(
                                    name=line.split(":")[-1].strip(),
                                    vendor="amd",
                                    vram_total_mb=0.0,
                                    is_discrete=False,
                                    cuda_supported=False,
                                ))
                        elif "intel" in lower_line:
                            if not any(g.vendor == "intel" for g in devices):
                                devices.append(GpuDevice(
                                    name=line.split(":")[-1].strip(),
                                    vendor="intel",
                                    vram_total_mb=0.0,
                                    is_discrete=False,
                                    cuda_supported=False,
                                ))
            except Exception as e:
                logger.debug("Error consultando lspci: %s", e)

        return devices

    def _query_nvidia_smi(self) -> Optional[GpuDevice]:
        """Consulta nvidia-smi de forma segura."""
        if not shutil.which("nvidia-smi"):
            return None

        try:
            res = subprocess.run(
                [
                    "nvidia-smi",
                    "--query-gpu=name,memory.total,driver_version",
                    "--format=csv,noheader,nounits",
                ],
                capture_output=True,
                text=True,
                timeout=2.5,
                check=False,
            )
            if res.returncode == 0 and res.stdout.strip():
                lines = res.stdout.strip().splitlines()
                first_gpu = lines[0].split(",")
                name = first_gpu[0].strip()
                vram_mb = float(first_gpu[1].strip())
                driver = first_gpu[2].strip() if len(first_gpu) > 2 else ""
                return GpuDevice(
                    name=name,
                    vendor="nvidia",
                    vram_total_mb=vram_mb,
                    driver_version=driver,
                    is_discrete=True,
                    cuda_supported=True,
                )
        except Exception as e:
            logger.debug("nvidia-smi no disponible o falló: %s", e)

        return None

    def _calculate_profile(
        self, ram_total_mb: float, gpus: List[GpuDevice], has_nvidia: bool
    ) -> ResourceProfile:
        """Determina el perfil de recursos óptimo para la máquina."""
        nvidia_vram_mb = 0.0
        for g in gpus:
            if g.vendor == "nvidia":
                nvidia_vram_mb = max(nvidia_vram_mb, g.vram_total_mb)

        if ram_total_mb >= 30000.0 and nvidia_vram_mb >= 11000.0:
            return ResourceProfile.HIGH
        if ram_total_mb >= 13000.0 and nvidia_vram_mb >= 5500.0:
            return ResourceProfile.STANDARD
        if ram_total_mb >= 7000.0:
            return ResourceProfile.LITE
        return ResourceProfile.LITE


hardware_detector = HardwareDetector()
