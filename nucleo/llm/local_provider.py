"""
nucleo/llm/local_provider.py — Proveedor de inferencia local HTTP hacia llama-server.
"""

from __future__ import annotations

import concurrent.futures
import logging
import time
from typing import Any, Dict, List, Optional

import requests

from nucleo.llm.base import LLMProvider, LLMResponse
from nucleo.llm.identity import build_system_messages
from nucleo.runtime.runtime_types import ReasoningMode
from nucleo.runtime.portable_runtime import portable_runtime_manager

logger = logging.getLogger("jarvis.llm.local")


class LocalLLMProvider(LLMProvider):
    """
    Cliente de inferencia para llama-server local (API compatible OpenAI v1).
    Se ejecuta de forma asíncrona / no bloqueante y ofrece fallback inmediato
    si el runtime local no está disponible.
    """

    def __init__(
        self,
        base_url: Optional[str] = None,
        default_timeout_sec: float = 18.0,
    ) -> None:
        self._base_url = base_url or portable_runtime_manager.base_url
        self._timeout_sec = default_timeout_sec
        self._executor = concurrent.futures.ThreadPoolExecutor(
            max_workers=2, thread_name_prefix="jarvis_llm_worker"
        )
        self._current_session: Optional[requests.Session] = None

    def is_available(self) -> bool:
        """Comprueba si el servidor local está activo."""
        return portable_runtime_manager.is_endpoint_healthy(timeout_sec=0.5)

    def generate(
        self,
        messages: List[Dict[str, str]],
        reasoning_mode: ReasoningMode = ReasoningMode.NORMAL,
        temperature: float = 0.7,
        max_tokens: int = 512,
        timeout_sec: Optional[float] = None,
    ) -> LLMResponse:
        """
        Ejecuta la llamada de inferencia fuera del hilo crítico de audio con timeout controlado.
        """
        timeout = timeout_sec or self._timeout_sec

        # Ajuste de parámetros según el modo de razonamiento
        if reasoning_mode == ReasoningMode.FAST:
            temperature = min(temperature, 0.4)
            max_tokens = min(max_tokens, 256)
        elif reasoning_mode == ReasoningMode.DEEP:
            max_tokens = max(max_tokens, 768)

        future = self._executor.submit(
            self._generate_internal,
            messages=messages,
            temperature=temperature,
            max_tokens=max_tokens,
            timeout=timeout,
        )

        try:
            return future.result(timeout=timeout + 1.0)
        except concurrent.futures.TimeoutError:
            logger.warning("Timeout de generación LLM tras %.1fs", timeout)
            return LLMResponse(
                content="El tiempo de respuesta del modelo local ha excedido el límite, señor.",
                success=False,
                error="Timeout de generación LLM",
                latency_sec=timeout,
            )
        except Exception as e:
            logger.error("Error inesperado en LocalLLMProvider: %s", e, exc_info=True)
            return LLMResponse(
                content="Ocurrió una anomalía durante la generación de la respuesta, señor.",
                success=False,
                error=str(e),
            )

    def _generate_internal(
        self,
        messages: List[Dict[str, str]],
        temperature: float,
        max_tokens: int,
        timeout: float,
    ) -> LLMResponse:
        """Llamada HTTP a /v1/chat/completions."""
        # Asegurar mensaje de sistema si no está presente
        if not any(m.get("role") == "system" for m in messages):
            full_messages = build_system_messages() + messages
        else:
            full_messages = messages

        url = f"{self._base_url}/v1/chat/completions"
        payload = {
            "messages": full_messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
            "stream": False,
        }

        start_time = time.time()
        try:
            session = requests.Session()
            self._current_session = session
            response = session.post(url, json=payload, timeout=timeout)
            latency = time.time() - start_time

            if response.status_code == 200:
                data = response.json()
                choice = data.get("choices", [{}])[0]
                content = choice.get("message", {}).get("content", "").strip()
                usage = data.get("usage", {})
                completion_tokens = usage.get("completion_tokens", len(content.split()))
                tps = completion_tokens / max(0.01, latency)

                return LLMResponse(
                    content=content,
                    model=data.get("model", "qwen3-4b"),
                    usage=usage,
                    latency_sec=latency,
                    tokens_per_second=tps,
                    finish_reason=choice.get("finish_reason", "stop"),
                    success=True,
                )
            else:
                logger.warning("Error HTTP de llama-server: %d %s", response.status_code, response.text)
                return LLMResponse(
                    content="El servicio local de lenguaje devolvió un código de error inesperado, señor.",
                    success=False,
                    error=f"HTTP {response.status_code}: {response.text}",
                    latency_sec=latency,
                )

        except requests.exceptions.ConnectionError:
            logger.info("llama-server no está disponible en %s", self._base_url)
            return LLMResponse(
                content="El modelo de lenguaje local no se encuentra activo en este momento, señor.",
                success=False,
                error="Servidor LLM no disponible",
                latency_sec=time.time() - start_time,
            )
        except requests.exceptions.Timeout:
            return LLMResponse(
                content="La consulta tardó más de lo previsto en completarse, señor.",
                success=False,
                error="HTTP Timeout",
                latency_sec=time.time() - start_time,
            )
        finally:
            self._current_session = None

    def cancel_current_generation(self) -> bool:
        """Cancela la sesión HTTP activa."""
        if self._current_session is not None:
            try:
                self._current_session.close()
                logger.info("Sesión HTTP de inferencia cancelada.")
                return True
            except Exception:
                pass
        return False


local_llm_provider = LocalLLMProvider()
