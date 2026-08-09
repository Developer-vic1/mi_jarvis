"""
nucleo/audio/device_manager.py — Gestión y clasificación de dispositivos de audio.

Evolución de GestorSeguridadAudio (audio_security.py):
- La lógica de clasificación/bloqueo se preserva íntegramente.
- Se añade: enumeración única, hot-plug detection, persistencia en DB.
- El GestorSeguridadAudio existente continúa funcionando — este módulo
  lo usa como backend de clasificación durante la migración.

Regla de oro: NUNCA seleccionar un monitor/sink/loopback como fuente.
"""

from __future__ import annotations

import json
import logging
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

logger = logging.getLogger("jarvis.audio.device_manager")


@dataclass
class AudioDevice:
    """Dispositivo de audio con clasificación de seguridad."""
    index: int
    name: str
    max_inputs: int
    max_outputs: int
    is_physical_input: bool
    is_blocked: bool
    block_reason: str = ""
    sample_rates: list[int] = field(default_factory=lambda: [16000, 44100, 48000])
    native_sample_rate: Optional[int] = None
    uid: str = ""  # Identificador estable (para calibration_profiles)

    @property
    def device_type(self) -> str:
        if self.max_inputs <= 0:
            return "OUTPUT_ONLY"
        if self.is_blocked:
            return "SYSTEM_MONITOR_BLOCKED"
        if self.is_physical_input:
            return "INPUT_PHYSICAL"
        return "UNVERIFIED"


class DeviceManager:
    """
    Gestor centralizado de dispositivos de audio.

    Encapsula la lógica de clasificación de audio_security.py y añade:
    - Enumeración cacheada (evita múltiples inits de PyAudio)
    - Selección persistente de micrófono por UID
    - Hot-plug check (detecta cuando el dispositivo desaparece/reaparece)
    - Interfaz usable por AudioEngine sin acoplarse a audio_security directamente
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._selected_index: Optional[int] = None
        self._cache_devices: list[AudioDevice] = []
        self._cache_time: float = 0.0
        self._cache_ttl: float = 5.0  # Segundos antes de re-enumerar

    # ─────────────────────────────────────────────────────────────────────────
    # ENUMERACIÓN
    # ─────────────────────────────────────────────────────────────────────────

    def enumerate(self, force: bool = False) -> list[AudioDevice]:
        """
        Enumera dispositivos de audio y los clasifica.

        Usa cache para evitar inits repetidos de PyAudio (costosos).
        """
        now = time.monotonic()
        with self._lock:
            if not force and self._cache_devices and (now - self._cache_time) < self._cache_ttl:
                return list(self._cache_devices)

        devices = self._enumerate_pyaudio()

        with self._lock:
            self._cache_devices = devices
            self._cache_time = time.monotonic()

        return devices

    def _enumerate_pyaudio(self) -> list[AudioDevice]:
        """Llama a PyAudio y clasifica cada dispositivo."""
        # Reutilizar la lógica de clasificación de audio_security.py
        try:
            from nucleo.audio_security import gestor_audio_security, GestorSeguridadAudio
            security = gestor_audio_security
        except Exception:
            security = None

        devices: list[AudioDevice] = []
        try:
            import pyaudio
            pa = pyaudio.PyAudio()
            count = pa.get_device_count()
            for i in range(count):
                try:
                    info = pa.get_device_info_by_index(i)
                    name = info.get("name", f"Device {i}")
                    max_in = int(info.get("maxInputChannels", 0))
                    max_out = int(info.get("maxOutputChannels", 0))
                    native_rate = self._coerce_sample_rate(info.get("defaultSampleRate"))

                    if security:
                        classified = security.clasificar_dispositivo(i, name, max_in, max_out)
                        is_physical = classified.tipo == "INPUT_PHYSICAL"
                        is_blocked = classified.tipo == "SYSTEM_MONITOR_BLOCKED"
                        block_reason = classified.razon_bloqueo
                    else:
                        # Clasificación mínima si audio_security no está disponible
                        is_blocked = any(p in name.lower() for p in ["monitor", "sink", "loopback"])
                        is_physical = max_in > 0 and not is_blocked
                        block_reason = "monitor/sink" if is_blocked else ""

                    uid = self._build_uid(i, name)
                    sample_rates = self._candidate_sample_rates(native_rate)
                    devices.append(AudioDevice(
                        index=i,
                        name=name,
                        max_inputs=max_in,
                        max_outputs=max_out,
                        is_physical_input=is_physical,
                        is_blocked=is_blocked,
                        block_reason=block_reason,
                        sample_rates=sample_rates,
                        native_sample_rate=native_rate,
                        uid=uid,
                    ))
                except Exception as e:
                    logger.debug("Error leyendo dispositivo %d: %s", i, e)
            pa.terminate()
        except Exception as e:
            logger.error("Error enumerando dispositivos PyAudio: %s", e)

        return devices

    def default_input_sample_rate(self, index: Optional[int] = None) -> Optional[int]:
        """Devuelve la frecuencia nativa/default que informa PyAudio para el input."""
        try:
            import pyaudio

            pa = pyaudio.PyAudio()
            try:
                info = pa.get_device_info_by_index(index) if index is not None else pa.get_default_input_device_info()
                return self._coerce_sample_rate(info.get("defaultSampleRate"))
            finally:
                pa.terminate()
        except Exception as exc:
            logger.debug("No se pudo consultar sample rate nativo: %s", exc)
            return None

    def supported_input_sample_rates(
        self,
        index: Optional[int],
        preferred_rate: int = 16000,
        channels: int = 1,
        candidates: Optional[list[int]] = None,
    ) -> list[int]:
        """
        Calcula frecuencias candidatas soportadas por el dispositivo.

        PyAudio no expone una lista exhaustiva portable, así que partimos de la
        preferida, la nativa informada por el dispositivo y frecuencias comunes,
        verificando con is_format_supported cuando está disponible.
        """
        native = self.default_input_sample_rate(index)
        candidate_rates = candidates or self._candidate_sample_rates(native, preferred_rate)
        supported: list[int] = []
        for rate in candidate_rates:
            if rate <= 0 or rate in supported:
                continue
            if self.is_input_sample_rate_supported(index, rate, channels=channels):
                supported.append(rate)
        if not supported and native:
            supported.append(native)
        if not supported and preferred_rate:
            supported.append(preferred_rate)
        return supported

    def negotiate_input_sample_rate(
        self,
        index: Optional[int],
        preferred_rate: int = 16000,
        channels: int = 1,
    ) -> tuple[int, dict]:
        """Selecciona una frecuencia robusta para AudioEngine."""
        native = self.default_input_sample_rate(index)
        supported = self.supported_input_sample_rates(index, preferred_rate, channels)
        selected = supported[0] if supported else preferred_rate
        source = "preferred" if selected == preferred_rate else ("native" if native and selected == native else "fallback")
        return selected, {
            "preferred_sample_rate": preferred_rate,
            "native_sample_rate": native,
            "supported_sample_rates": supported,
            "selection_source": source,
        }

    def is_input_sample_rate_supported(
        self,
        index: Optional[int],
        rate: int,
        channels: int = 1,
    ) -> bool:
        """Verifica si PyAudio acepta una frecuencia para captura mono/int16."""
        try:
            import pyaudio

            pa = pyaudio.PyAudio()
            try:
                kwargs = {
                    "rate": rate,
                    "input_channels": channels,
                    "input_format": pyaudio.paInt16,
                }
                if index is not None:
                    kwargs["input_device"] = index
                return bool(pa.is_format_supported(**kwargs))
            finally:
                pa.terminate()
        except (ValueError, OSError) as exc:
            logger.debug("Sample rate no soportado (%s Hz, device=%s): %s", rate, index, exc)
            return False
        except Exception as exc:
            logger.debug("No se pudo verificar sample rate %s Hz: %s", rate, exc)
            return False

    def _build_uid(self, index: int, name: str) -> str:
        """UID estable para un dispositivo (usado en calibration_profiles)."""
        import hashlib
        return hashlib.sha256(f"{name}".encode()).hexdigest()[:12]


    @staticmethod
    def _coerce_sample_rate(value) -> Optional[int]:
        try:
            rate = int(round(float(value)))
            return rate if rate > 0 else None
        except (TypeError, ValueError):
            return None

    @staticmethod
    def _candidate_sample_rates(native: Optional[int], preferred_rate: int = 16000) -> list[int]:
        ordered = [preferred_rate]
        if native:
            ordered.append(native)
        ordered.extend([48000, 44100, 32000, 22050, 16000, 8000])
        result: list[int] = []
        for rate in ordered:
            if rate and rate not in result:
                result.append(rate)
        return result

    # ─────────────────────────────────────────────────────────────────────────
    # SELECCIÓN DE MICRÓFONO
    # ─────────────────────────────────────────────────────────────────────────

    def physical_inputs(self) -> list[AudioDevice]:
        """Devuelve solo micrófonos físicos autorizados."""
        return [d for d in self.enumerate() if d.is_physical_input and d.max_inputs > 0]

    def resolve_microphone(self) -> tuple[Optional[int], Optional[str]]:
        """
        Resuelve el índice del micrófono físico a usar.

        Prioridad:
        1. MICROPHONE_DEVICE en config.py
        2. Selección persistida por el usuario
        3. Primer micrófono físico con preferencia por hw:/ALC/Analog
        4. None si no hay ninguno disponible

        NUNCA devuelve un monitor o audio del sistema.
        """
        physical = self.physical_inputs()
        if not physical:
            logger.error("[DeviceManager] No se encontró ningún micrófono físico.")
            return None, None

        # 1. Config explícita
        try:
            from config import MICROPHONE_DEVICE
            if MICROPHONE_DEVICE:
                target = str(MICROPHONE_DEVICE).strip().lower()
                for d in physical:
                    if target == str(d.index) or target in d.name.lower():
                        logger.info("[DeviceManager] Mic por MICROPHONE_DEVICE: '%s' (%d)", d.name, d.index)
                        return d.index, d.name
        except Exception:
            pass

        # 2. Selección persistida
        with self._lock:
            sel_idx = self._selected_index
        if sel_idx is not None:
            for d in physical:
                if d.index == sel_idx:
                    logger.info("[DeviceManager] Mic por preferencia guardada: '%s' (%d)", d.name, d.index)
                    return d.index, d.name

        # 3. Auto-selección: preferir hw:, ALC, Analog
        selected = physical[0]
        for d in physical:
            nl = d.name.lower()
            if "hw:" in nl or "analog" in nl or "alc" in nl or "headset" in nl:
                selected = d
                break

        logger.info("[DeviceManager] Mic auto-seleccionado: '%s' (%d)", selected.name, selected.index)
        return selected.index, selected.name

    def set_preferred(self, index: int) -> bool:
        """
        Establece el micrófono preferido por el usuario.

        Returns:
            True si el dispositivo existe y es físico.
        """
        devs = self.enumerate(force=True)
        for d in devs:
            if d.index == index:
                if d.is_blocked:
                    logger.warning("[DeviceManager] Rechazado: '%s' es un monitor.", d.name)
                    return False
                if d.max_inputs > 0:
                    with self._lock:
                        self._selected_index = index
                    logger.info("[DeviceManager] Preferencia guardada: '%s' (%d)", d.name, index)
                    return True
        return False

    def is_available(self, index: int) -> bool:
        """Verifica si un dispositivo sigue disponible (hot-plug check)."""
        devs = self.enumerate(force=True)
        return any(d.index == index and d.is_physical_input for d in devs)

    def log_summary(self) -> None:
        """Registra un resumen de todos los dispositivos (para diagnóstico)."""
        devs = self.enumerate()
        logger.info("[DeviceManager] Dispositivos de audio (%d total):", len(devs))
        for d in devs:
            status = "✓ FÍSICO" if d.is_physical_input else f"✗ {d.device_type}"
            logger.info("  [%d] '%s' → %s", d.index, d.name, status)


# Singleton global
device_manager = DeviceManager()
