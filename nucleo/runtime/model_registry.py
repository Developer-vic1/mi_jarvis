"""
nucleo/runtime/model_registry.py — Registro, estados y metadatos de modelos de lenguaje soportados.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Dict, List, Optional

from nucleo.runtime.runtime_types import (
    ModelRequirements,
    ModelStatus,
)
from nucleo.paths import paths

logger = logging.getLogger("jarvis.runtime.registry")


class ModelRegistry:
    """
    Catálogo centralizado de modelos LLM, sus requisitos de inferencia,
    ubicación en disco y estados de ciclo de vida.
    """

    def __init__(self) -> None:
        self._models: Dict[str, ModelRequirements] = {}
        self._statuses: Dict[str, ModelStatus] = {}
        self._register_default_models()

    def _register_default_models(self) -> None:
        """Registra los modelos estándar soportados por JARVIS."""
        # 1. Modelo Principal: Qwen3 4B Q4_K_M
        qwen_4b = ModelRequirements(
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
            license="Apache-2.0",
        )
        self.register_model(qwen_4b)

        # 2. Modelo Ligero (Downgrade / LITE): Qwen 1.5B Q4_K_M
        qwen_1_5b = ModelRequirements(
            model_id="qwen-1.5b-q4km",
            family="qwen",
            parameter_size="1.5b",
            quantization="Q4_K_M",
            total_layers=28,
            min_ram_full_cpu_mb=1800.0,
            min_vram_full_gpu_mb=1900.0,
            vram_per_layer_mb=58.0,
            context_length_default=4096,
            context_length_min=2048,
            license="Apache-2.0",
        )
        self.register_model(qwen_1_5b)

    def register_model(self, req: ModelRequirements) -> None:
        """Registra un modelo en el catálogo."""
        self._models[req.model_id] = req
        self._statuses[req.model_id] = ModelStatus.REGISTERED

    def get_requirements(self, model_id: str) -> Optional[ModelRequirements]:
        """Obtiene los requisitos de hardware de un modelo por ID."""
        return self._models.get(model_id)

    def get_status(self, model_id: str) -> ModelStatus:
        """Obtiene el estado de ciclo de vida del modelo."""
        # Comprobar si el archivo físico está presente en disco
        path = self.get_model_path(model_id)
        if path and path.exists():
            current = self._statuses.get(model_id, ModelStatus.REGISTERED)
            if current in {ModelStatus.REGISTERED, ModelStatus.STOPPED}:
                return ModelStatus.INSTALLED
            return current
        return ModelStatus.REGISTERED

    def set_status(self, model_id: str, status: ModelStatus) -> None:
        """Actualiza el estado de un modelo."""
        self._statuses[model_id] = status
        logger.info("Modelo [%s] cambió de estado a: %s", model_id, status.value)

    def get_model_path(self, model_id: str) -> Optional[Path]:
        """Resuelve la ruta física del archivo GGUF para el modelo."""
        filename_map = {
            "qwen3-4b-q4km": "Qwen3-4B-Q4_K_M.gguf",
            "qwen-1.5b-q4km": "qwen-1.5b-q4_k_m.gguf",
        }
        filename = filename_map.get(model_id)
        if not filename:
            return None

        # 1. Buscar en paths.models_dir / "llm" / filename
        p = paths.models_dir / "llm" / filename
        if p.exists():
            return p

        # 2. Buscar en raíz del proyecto / models / llm / filename
        p_project = paths._directorio_proyecto() / "models" / "llm" / filename
        if p_project.exists():
            return p_project

        return p

    def list_models(self) -> List[Dict[str, Any]]:
        """Lista todos los modelos registrados con su estado y metadatos."""
        res: List[Dict[str, Any]] = []
        for mid, req in self._models.items():
            path = self.get_model_path(mid)
            res.append({
                "model_id": mid,
                "family": req.family,
                "parameter_size": req.parameter_size,
                "quantization": req.quantization,
                "status": self.get_status(mid).value,
                "installed": path.exists() if path else False,
                "path": str(path) if path else "",
                "license": req.license,
            })
        return res


model_registry = ModelRegistry()
