"""
nucleo/audio/processing/silero_onnx.py — Wrapper ONNX Runtime para Silero VAD.

Soporta arquitecturas Silero VAD v4 y v5 detectando automáticamente
los nombres de entradas/salidas y tensores de estado oculto (h, c, state).
"""

from __future__ import annotations

import logging
import time
from pathlib import Path
from typing import Any, Optional
import numpy as np

logger = logging.getLogger("jarvis.audio.vad.silero")


class SileroONNXModel:
    """
    Motor de inferencia de Silero VAD sobre ONNX Runtime.
    """

    def __init__(self, model_path: Optional[Path | str] = None) -> None:
        self.model_path = self._resolve_model_path(model_path)
        self._session: Any = None
        self._is_v5: bool = False
        self._is_v4: bool = False
        self._is_generic: bool = False
        self._h: Optional[np.ndarray] = None
        self._c: Optional[np.ndarray] = None
        self._state: Optional[np.ndarray] = None
        self._input_name: str = "input"
        self._sr_name: Optional[str] = None
        self._is_available: bool = False

        self._initialize_session()

    @property
    def is_available(self) -> bool:
        return self._is_available

    def _resolve_model_path(self, custom_path: Optional[Path | str]) -> Optional[Path]:
        """Busca el archivo ONNX de Silero en ubicaciones estándar."""
        if custom_path is not None:
            p = Path(custom_path)
            if p.is_file():
                return p

        # 1. Rutas desde JarvisPaths
        try:
            from nucleo.paths import paths
            candidates = [
                paths.vad_models_dir / "silero_vad.onnx",
                paths.models_dir / "silero_vad.onnx",
                paths.models_dir / "vad" / "silero_vad.onnx",
                paths._directorio_proyecto() / "models" / "vad" / "silero_vad.onnx",
                paths._directorio_proyecto() / "modelos" / "silero_vad.onnx",
            ]
            for candidate in candidates:
                if candidate.is_file():
                    return candidate
        except Exception:
            pass

        # 2. Rutas relativas directas
        for candidate_str in [
            "models/vad/silero_vad.onnx",
            "modelos/silero_vad.onnx",
            "data/models/vad/silero_vad.onnx",
        ]:
            p = Path(candidate_str)
            if p.is_file():
                return p.resolve()

        return None

    def _initialize_session(self) -> bool:
        """Carga la sesión de ONNX Runtime si está disponible y existe el modelo."""
        if not self.model_path or not self.model_path.exists():
            logger.info("Modelo Silero VAD ONNX no encontrado en rutas locales. Usando fallback energético.")
            self._is_available = False
            return False

        try:
            import onnxruntime as ort  # type: ignore[import]

            # Configuración de sesión optimizada para baja latencia
            opts = ort.SessionOptions()
            opts.inter_op_num_threads = 1
            opts.intra_op_num_threads = 1
            opts.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL

            self._session = ort.InferenceSession(
                str(self.model_path),
                sess_options=opts,
                providers=["CPUExecutionProvider"],
            )

            input_names = [inp.name for inp in self._session.get_inputs()]
            logger.info("Silero VAD ONNX cargado: %s | Entradas: %s", self.model_path.name, input_names)

            # Detectar versión del modelo
            if "state" in input_names:
                self._is_v5 = True
                self._state = np.zeros((2, 1, 128), dtype=np.float32)
            elif "h" in input_names and "c" in input_names:
                self._is_v4 = True
                self._h = np.zeros((2, 1, 64), dtype=np.float32)
                self._c = np.zeros((2, 1, 64), dtype=np.float32)
            else:
                self._is_generic = True

            self._input_name = input_names[0]
            self._sr_name = "sr" if "sr" in input_names else None
            self._is_available = True
            return True

        except Exception as e:
            logger.warning("No se pudo inicializar sesión ONNX para Silero VAD: %s", e)
            self._session = None
            self._is_available = False
            return False

    def reset_states(self) -> None:
        """Reinicia los estados recurrentes (h, c o state) a ceros."""
        if self._is_v5:
            self._state = np.zeros((2, 1, 128), dtype=np.float32)
        elif self._is_v4:
            self._h = np.zeros((2, 1, 64), dtype=np.float32)
            self._c = np.zeros((2, 1, 64), dtype=np.float32)

    def predict(self, audio_chunk: np.ndarray, sample_rate: int = 16000) -> tuple[float, float]:
        """
        Ejecuta inferencia VAD sobre un chunk de audio float32 normalizado [-1.0, 1.0].

        Args:
            audio_chunk: Array float32 1D (ej. 512 muestras).
            sample_rate: Frecuencia de muestreo (16000 o 8000).

        Returns:
            (probabilidad_voz: float [0.0, 1.0], latencia_inferencia_ms: float)
        """
        if not self._is_available or self._session is None:
            return 0.0, 0.0

        t_start = time.perf_counter()

        # Asegurar tensor 2D: [1, num_samples]
        if audio_chunk.ndim == 1:
            tensor_in = np.expand_dims(audio_chunk, axis=0).astype(np.float32)
        else:
            tensor_in = audio_chunk.astype(np.float32)

        inputs_dict: dict[str, Any] = {self._input_name: tensor_in}

        if self._sr_name:
            inputs_dict[self._sr_name] = np.array(sample_rate, dtype=np.int64)

        if self._is_v5 and self._state is not None:
            inputs_dict["state"] = self._state
        elif self._is_v4 and self._h is not None and self._c is not None:
            inputs_dict["h"] = self._h
            inputs_dict["c"] = self._c

        try:
            outputs = self._session.run(None, inputs_dict)

            # Extraer probabilidad
            out_prob = outputs[0]
            if isinstance(out_prob, np.ndarray):
                prob = float(out_prob.squeeze())
            else:
                prob = float(out_prob)

            prob = max(0.0, min(1.0, prob))

            # Actualizar estados recurrentes
            if self._is_v5 and len(outputs) > 1:
                self._state = outputs[1]
            elif self._is_v4 and len(outputs) > 2:
                self._h = outputs[1]
                self._c = outputs[2]

            latency_ms = (time.perf_counter() - t_start) * 1000.0
            return prob, latency_ms

        except Exception as e:
            logger.error("Error durante inferencia Silero VAD ONNX: %s", e)
            return 0.0, (time.perf_counter() - t_start) * 1000.0
