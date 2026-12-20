"""
nucleo/runtime/__init__.py — Capa de hardware, recursos e inferencia de JARVIS.
"""

from __future__ import annotations

from nucleo.runtime.runtime_types import (
    ResourceSnapshot,
    ResourceBudget,
    ResourceProfile,
    InferencePlan,
    OffloadStrategy,
    ModelStatus,
    ModelRequirements,
    SystemStatePhase,
    ReasoningMode,
)
from nucleo.runtime.hardware_detector import HardwareDetector, hardware_detector
from nucleo.runtime.resource_manager import ResourceManager, resource_manager
from nucleo.runtime.inference_planner import InferencePlanner, inference_planner
from nucleo.runtime.model_scheduler import ModelScheduler, model_scheduler

__all__ = [
    "ResourceSnapshot",
    "ResourceBudget",
    "ResourceProfile",
    "InferencePlan",
    "OffloadStrategy",
    "ModelStatus",
    "ModelRequirements",
    "SystemStatePhase",
    "ReasoningMode",
    "HardwareDetector",
    "hardware_detector",
    "ResourceManager",
    "resource_manager",
    "InferencePlanner",
    "inference_planner",
    "ModelScheduler",
    "model_scheduler",
]
