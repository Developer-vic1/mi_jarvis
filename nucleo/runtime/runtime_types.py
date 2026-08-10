"""
nucleo/runtime/runtime_types.py — Tipos y estructuras de datos para hardware, recursos e inferencia.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, List, Optional


class ResourceProfile(str, Enum):
    """Perfiles de hardware reconocidos para adaptación de modelos."""
    LITE = "LITE"          # Hardware modesto, CPU o RAM reducida (< 12 GB RAM, sin GPU o VRAM < 4 GB)
    STANDARD = "STANDARD"  # 16 GB RAM, 6-8 GB VRAM (ej. RTX 4060 Laptop)
    HIGH = "HIGH"          # 32+ GB RAM, 10-16+ GB VRAM
    DEEP = "DEEP"          # Ejecución de máxima profundidad bajo demanda


class OffloadStrategy(str, Enum):
    """Estrategia de ejecución del modelo según recursos disponibles."""
    FULL_GPU = "FULL_GPU"                  # Todas las capas en GPU con margen de VRAM
    PARTIAL_GPU = "PARTIAL_GPU"            # División iterativa calculada entre VRAM y CPU/RAM
    CPU_ONLY = "CPU_ONLY"                  # Ejecución pura en CPU con hilos controlados
    MODEL_DOWNGRADE = "MODEL_DOWNGRADE"    # Reemplazo dinámico por un modelo menor disponible
    DENY_TEMPORARILY = "DENY_TEMPORARILY"  # Memoria insuficiente para cargar el modelo de forma segura


class ModelStatus(str, Enum):
    """Ciclo de vida y disponibilidad de un modelo en el sistema."""
    REGISTERED = "REGISTERED"      # Conocido en catálogo, pero no verificado localmente
    INSTALLED = "INSTALLED"        # Archivo de pesos disponible en disco
    COMPATIBLE = "COMPATIBLE"      # Cabe en los presupuestos de hardware actuales
    SELECTED = "SELECTED"          # Elegido para la próxima ejecución
    STARTING = "STARTING"          # Proceso runtime en fase de inicialización
    RUNNING = "RUNNING"            # Runtime externo activo sirviendo este modelo
    STOPPING = "STOPPING"          # Proceso en proceso de apagado
    STOPPED = "STOPPED"            # Detenido limpiamente
    FAILED = "FAILED"              # Error en arranque o ejecución


class SystemStatePhase(str, Enum):
    """Fases de medición de recursos para benchmarking y diagnóstico."""
    SYSTEM_BASELINE = "SYSTEM_BASELINE"      # Sistema operativo en reposo sin JARVIS
    JARVIS_IDLE = "JARVIS_IDLE"              # JARVIS inicializado (AudioEngine + Godot)
    STT_ACTIVE = "STT_ACTIVE"                # STT procesando audio en GPU/CPU
    LLM_ACTIVE = "LLM_ACTIVE"                # LLM generando respuesta
    PIPELINE_TRANSITION = "PIPELINE_TRANSITION"  # Transición completa STT -> LLM -> TTS


class ReasoningMode(str, Enum):
    """Modo de razonamiento para la inferencia."""
    FAST = "FAST"        # Respuestas cortas, menor contexto/temperatura
    NORMAL = "NORMAL"    # Razonamiento estándar equilibrado
    DEEP = "DEEP"        # Análisis extendido, mayor presupuesto de tiempo y contexto


@dataclass(frozen=True)
class ResourceBudget:
    """Presupuestos conservadores de memoria y seguridad de hardware."""
    min_os_ram_mb: float = 3072.0          # Mínimo 3 GB reservados para sistema operativo y escritorio
    jarvis_max_ram_mb: float = 8192.0      # Objetivo de RAM combinada para JARVIS
    min_vram_headroom_mb: float = 1200.0   # Mínimo 1.2 GB libres en VRAM en todo momento
    max_gpu_vram_target_mb: float = 6800.0 # Máxima VRAM que JARVIS planeará ocupar en GPU de 8GB
    max_cpu_threads_headroom: int = 2      # Dejar al menos 2 núcleos libres para AudioEngine/Godot/SO


@dataclass
class ResourceSnapshot:
    """Instantánea de recursos del sistema en un instante de tiempo."""
    ram_total_mb: float = 0.0
    ram_available_mb: float = 0.0
    ram_used_mb: float = 0.0
    swap_total_mb: float = 0.0
    swap_used_mb: float = 0.0
    cpu_count: int = 1
    cpu_load: float = 0.0
    nvidia_available: bool = False
    gpu_name: str = ""
    vram_total_mb: float = 0.0
    vram_used_mb: float = 0.0
    vram_free_mb: float = 0.0
    gpu_utilization: float = 0.0
    gpu_temp_c: Optional[float] = None
    controlled_processes: Dict[str, Any] = field(default_factory=dict)
    timestamp: float = field(default_factory=time.time)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "ram_total_mb": round(self.ram_total_mb, 1),
            "ram_available_mb": round(self.ram_available_mb, 1),
            "ram_used_mb": round(self.ram_used_mb, 1),
            "swap_used_mb": round(self.swap_used_mb, 1),
            "cpu_count": self.cpu_count,
            "cpu_load": round(self.cpu_load, 2),
            "nvidia_available": self.nvidia_available,
            "gpu_name": self.gpu_name,
            "vram_total_mb": round(self.vram_total_mb, 1),
            "vram_used_mb": round(self.vram_used_mb, 1),
            "vram_free_mb": round(self.vram_free_mb, 1),
            "gpu_utilization": round(self.gpu_utilization, 1),
            "gpu_temp_c": round(self.gpu_temp_c, 1) if self.gpu_temp_c is not None else None,
            "timestamp": self.timestamp,
        }


@dataclass
class ModelRequirements:
    """Requisitos estimados de un modelo para planificación de inferencia."""
    model_id: str
    family: str                          # qwen, llama, etc.
    parameter_size: str                  # 4b, 7b, etc.
    quantization: str                    # Q4_K_M, Q8_0, etc.
    total_layers: int = 36               # Capas totales del transformer
    min_ram_full_cpu_mb: float = 4500.0  # RAM requerida si se corre 100% en CPU
    min_vram_full_gpu_mb: float = 4800.0 # VRAM requerida para offload total + KV cache
    vram_per_layer_mb: float = 110.0     # VRAM aproximada por capa
    context_length_default: int = 8192
    context_length_min: int = 2048
    license: str = "Apache-2.0"


@dataclass
class InferencePlan:
    """Plan de ejecución generado por el InferencePlanner."""
    model_id: str
    strategy: OffloadStrategy
    backend: str = "cuda"                # cuda, vulkan, cpu
    gpu_layers: int = 0                  # Número de capas a pasar a GPU (-ngl en llama.cpp)
    context_size: int = 8192
    cpu_threads: int = 4
    estimated_ram_mb: float = 0.0
    estimated_vram_mb: float = 0.0
    reasoning_mode: ReasoningMode = ReasoningMode.NORMAL
    allow_fallback: bool = True
    reason: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "model_id": self.model_id,
            "strategy": self.strategy.value,
            "backend": self.backend,
            "gpu_layers": self.gpu_layers,
            "context_size": self.context_size,
            "cpu_threads": self.cpu_threads,
            "estimated_ram_mb": round(self.estimated_ram_mb, 1),
            "estimated_vram_mb": round(self.estimated_vram_mb, 1),
            "reasoning_mode": self.reasoning_mode.value,
            "allow_fallback": self.allow_fallback,
            "reason": self.reason,
        }
