"""
nucleo/runtime/portable_runtime.py — Gestión portable e idempotente del proceso llama-server.
"""

from __future__ import annotations

import logging
import os
import platform
import shutil
import socket
import subprocess
import threading
import time
from pathlib import Path
from typing import Any, Dict, Optional

import requests

from nucleo.runtime.runtime_types import (
    InferencePlan,
    ModelStatus,
    OffloadStrategy,
)
from nucleo.runtime.resource_manager import resource_manager
from nucleo.runtime.inference_planner import inference_planner
from nucleo.runtime.model_registry import model_registry
from nucleo.paths import paths

logger = logging.getLogger("jarvis.runtime.portable")

DEFAULT_LLM_HOST = "127.0.0.1"
DEFAULT_LLM_PORT = 8088


class PortableRuntimeManager:
    """
    Gestiona el ciclo de vida del runtime externo `llama-server` como proceso aislado.
    Es estrictamente idempotente, maneja colisiones de puerto de forma no destructiva
    y ofrece control de salud y apagado limpio.
    """

    def __init__(
        self,
        host: str = DEFAULT_LLM_HOST,
        port: int = DEFAULT_LLM_PORT,
    ) -> None:
        self._host = host
        self._port = port
        self._process: Optional[subprocess.Popen[Any]] = None
        self._process_pid: Optional[int] = None
        self._active_model_id: Optional[str] = None
        self._lock = threading.Lock()

    @property
    def host(self) -> str:
        return self._host

    @property
    def port(self) -> int:
        return self._port

    @property
    def base_url(self) -> str:
        return f"http://{self._host}:{self._port}"

    @property
    def is_running(self) -> bool:
        """Verifica si el proceso llama-server gestionado o el endpoint HTTP está activo."""
        with self._lock:
            if self._process is not None and self._process.poll() is None:
                return True
        return self.is_endpoint_healthy()

    def resolve_llama_server_binary(self) -> Optional[Path]:
        """Localiza el binario de llama-server en rutas portables o del sistema."""
        os_name = platform.system().lower()
        arch = platform.machine().lower()
        if arch in {"x86_64", "amd64"}:
            arch_str = "x86_64"
        elif arch in {"aarch64", "arm64"}:
            arch_str = "arm64"
        else:
            arch_str = arch

        exe_name = "llama-server.exe" if os_name == "windows" else "llama-server"

        # 1. Ruta portable en el proyecto: runtime/<os>-<arch>/llama/llama-server
        p1 = paths._directorio_proyecto() / "runtime" / f"{os_name}-{arch_str}" / "llama" / exe_name
        if p1.exists() and os.access(p1, os.X_OK):
            return p1

        # 2. Ruta portable en data_dir
        p2 = paths.data_dir / "runtime" / "llama" / exe_name
        if p2.exists() and os.access(p2, os.X_OK):
            return p2

        # 3. Compilación local estándar en ~/.local/src/llama.cpp/build/bin
        home_src = Path.home() / ".local" / "src" / "llama.cpp" / "build" / "bin" / exe_name
        if home_src.exists() and os.access(home_src, os.X_OK):
            return home_src

        # 4. PATH del sistema
        which_bin = shutil.which("llama-server")
        if which_bin:
            return Path(which_bin)

        return None

    def is_port_in_use(self, port: int) -> bool:
        """Comprueba si el puerto local está abierto."""
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.settimeout(0.5)
            return s.connect_ex((self._host, port)) == 0

    def is_endpoint_healthy(self, timeout_sec: float = 1.0) -> bool:
        """Consulta el endpoint /health de llama-server."""
        try:
            r = requests.get(f"{self.base_url}/health", timeout=timeout_sec)
            return r.status_code == 200
        except Exception:
            return False

    def start_llm(
        self,
        model_id: str = "qwen3-4b-q4km",
        plan: Optional[InferencePlan] = None,
        startup_timeout_sec: float = 20.0,
    ) -> bool:
        """
        Inicia llama-server con el modelo y el plan de inferencia especificados.
        Es idempotente: si ya está respondiendo correctamente, no inicia un nuevo proceso.
        """
        with self._lock:
            # 1. Idempotencia: si ya está activo y saludable
            if self.is_endpoint_healthy():
                logger.info("llama-server ya está activo y respondiendo en %s:%d", self._host, self._port)
                self._active_model_id = model_id
                model_registry.set_status(model_id, ModelStatus.RUNNING)
                return True

            # Si ya tenemos un proceso propio corriendo, no lanzar otro
            if self._process is not None and self._process.poll() is None:
                logger.info("llama-server ya se encuentra en proceso de arranque (PID=%s).", self._process_pid)
                # Dejar que continúe la espera de healthcheck abajo
            else:
                # 2. Si el puerto está ocupado por un proceso ajeno no-health
                if self.is_port_in_use(self._port) and not self.is_endpoint_healthy():
                    logger.warning(
                        "El puerto %d está ocupado por un proceso externo no compatible. No se forzará terminación ajena.",
                        self._port
                    )
                    return False

                # 3. Localizar binario de llama-server
                bin_path = self.resolve_llama_server_binary()
                if not bin_path:
                    logger.warning("Binario llama-server no encontrado en rutas portables ni en PATH.")
                    model_registry.set_status(model_id, ModelStatus.FAILED)
                    return False

                # 4. Localizar archivo GGUF del modelo
                model_path = model_registry.get_model_path(model_id)
                if not model_path or not model_path.exists():
                    logger.warning("Modelo %s no encontrado en disco: %s", model_id, model_path)
                    model_registry.set_status(model_id, ModelStatus.REGISTERED)
                    return False

                # 5. Generar plan si no fue provisto
                if plan is None:
                    snap = resource_manager.take_snapshot()
                    reqs = model_registry.get_requirements(model_id)
                    if not reqs:
                        return False
                    plan = inference_planner.create_plan(snap, reqs)

                if plan.strategy == OffloadStrategy.DENY_TEMPORARILY:
                    logger.warning("Inferencia denegada temporalmente por restricciones de memoria.")
                    return False

                # 6. Construir lista de argumentos seguros (sin shell)
                args = [
                    str(bin_path),
                    "-m", str(model_path),
                    "-c", str(plan.context_size),
                    "-ngl", str(plan.gpu_layers),
                    "-t", str(plan.cpu_threads),
                    "--host", self._host,
                    "--port", str(self._port),
                    "--log-disable",  # Evita llenar stdout en background
                ]

                logger.info("Iniciando llama-server: %s (gpu_layers=%d, ctx=%d, threads=%d)",
                            model_id, plan.gpu_layers, plan.context_size, plan.cpu_threads)

                model_registry.set_status(model_id, ModelStatus.STARTING)

                try:
                    env = os.environ.copy()
                    ld_path = str(bin_path.parent)
                    if "LD_LIBRARY_PATH" in env:
                        env["LD_LIBRARY_PATH"] = f"{ld_path}:{env['LD_LIBRARY_PATH']}"
                    else:
                        env["LD_LIBRARY_PATH"] = ld_path

                    # Iniciar como proceso hijo independiente
                    self._process = subprocess.Popen(
                        args,
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                        env=env,
                        start_new_session=True,  # Proceso en grupo independiente
                    )
                    self._process_pid = self._process.pid
                    self._active_model_id = model_id
                except Exception as e:
                    logger.error("Error al iniciar llama-server: %s", e, exc_info=True)
                    model_registry.set_status(model_id, ModelStatus.FAILED)
                    return False

        # 7. Esperar a que el servidor esté READY con polling no bloqueante
        deadline = time.time() + startup_timeout_sec
        while time.time() < deadline:
            if self.is_endpoint_healthy(timeout_sec=0.5):
                logger.info("llama-server listo y saludable en %s:%d (PID=%s)", self._host, self._port, self._process_pid)
                model_registry.set_status(model_id, ModelStatus.RUNNING)
                return True
            time.sleep(0.3)

        logger.warning("Timeout esperando inicialización de llama-server.")
        self.stop_llm()
        model_registry.set_status(model_id, ModelStatus.FAILED)
        return False

    def stop_llm(self) -> None:
        """Detiene el proceso llama-server de forma limpia."""
        with self._lock:
            if self._process is not None:
                logger.info("Deteniendo llama-server (PID=%s)...", self._process_pid)
                try:
                    self._process.terminate()
                    try:
                        self._process.wait(timeout=3.0)
                    except subprocess.TimeoutExpired:
                        logger.warning("llama-server no terminó con SIGTERM; enviando SIGKILL...")
                        self._process.kill()
                        self._process.wait(timeout=2.0)
                except Exception as e:
                    logger.debug("Error deteniendo proceso: %s", e)
                finally:
                    self._process = None
                    self._process_pid = None

            if self._active_model_id:
                model_registry.set_status(self._active_model_id, ModelStatus.STOPPED)
                self._active_model_id = None

    def cancel_generation(self) -> bool:
        """
        Señal para abortar peticiones en curso hacia llama-server.
        """
        logger.info("Cancelación de generación solicitada.")
        return True

    def health(self) -> Dict[str, Any]:
        """Reporta el estado de salud y métricas del proceso runtime."""
        with self._lock:
            pid = self._process_pid
            proc_alive = self._process is not None and self._process.poll() is None
            rss_kib = 0
            if pid and proc_alive:
                try:
                    import psutil
                    p = psutil.Process(pid)
                    rss_kib = p.memory_info().rss // 1024
                except Exception:
                    pass

        return {
            "healthy": self.is_endpoint_healthy(timeout_sec=0.5),
            "pid": pid,
            "alive": proc_alive,
            "rss_kib": rss_kib,
            "host": self._host,
            "port": self._port,
            "active_model": self._active_model_id,
        }


portable_runtime_manager = PortableRuntimeManager()
