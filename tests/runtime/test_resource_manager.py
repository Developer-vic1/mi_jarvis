"""
tests/runtime/test_resource_manager.py — Pruebas unitarias para ResourceManager y HardwareDetector.
"""

from unittest.mock import MagicMock, patch
import pytest

from nucleo.runtime.runtime_types import (
    ResourceBudget,
    ResourceProfile,
    ResourceSnapshot,
    SystemStatePhase,
)
from nucleo.runtime.hardware_detector import HardwareDetector, GpuDevice
from nucleo.runtime.resource_manager import ResourceManager


class TestHardwareDetector:
    def test_detector_standard_profile(self):
        detector = HardwareDetector()
        # Mock 16 GB RAM + RTX 4060 8 GB
        with patch.object(detector, "_detect_total_ram_mb", return_value=16384.0):
            with patch.object(
                detector,
                "_detect_gpus",
                return_value=[
                    GpuDevice(
                        name="NVIDIA GeForce RTX 4060 Laptop GPU",
                        vendor="nvidia",
                        vram_total_mb=8192.0,
                        cuda_supported=True,
                    )
                ],
            ):
                profile = detector.detect(force_refresh=True)
                assert profile.suggested_profile == ResourceProfile.STANDARD
                assert profile.has_nvidia is True
                assert profile.ram_total_mb == 16384.0

    def test_detector_lite_profile_cpu_only(self):
        detector = HardwareDetector()
        # Mock 8 GB RAM sin GPU dedicada
        with patch.object(detector, "_detect_total_ram_mb", return_value=8192.0):
            with patch.object(detector, "_detect_gpus", return_value=[]):
                profile = detector.detect(force_refresh=True)
                assert profile.suggested_profile == ResourceProfile.LITE
                assert profile.has_nvidia is False

    def test_detector_high_profile(self):
        detector = HardwareDetector()
        # Mock 32 GB RAM + RTX 4080 16 GB
        with patch.object(detector, "_detect_total_ram_mb", return_value=32768.0):
            with patch.object(
                detector,
                "_detect_gpus",
                return_value=[
                    GpuDevice(
                        name="NVIDIA GeForce RTX 4080",
                        vendor="nvidia",
                        vram_total_mb=16384.0,
                        cuda_supported=True,
                    )
                ],
            ):
                profile = detector.detect(force_refresh=True)
                assert profile.suggested_profile == ResourceProfile.HIGH


class TestResourceManager:
    def test_snapshot_creation(self):
        manager = ResourceManager()
        snap = manager.take_snapshot(force_fresh=True)
        assert isinstance(snap, ResourceSnapshot)
        assert snap.ram_total_mb > 0.0
        assert snap.cpu_count >= 1

    def test_phase_recording(self):
        manager = ResourceManager()
        snap_idle = manager.record_phase(SystemStatePhase.JARVIS_IDLE)
        assert snap_idle is not None
        assert manager.get_phase_snapshot(SystemStatePhase.JARVIS_IDLE) == snap_idle

    def test_is_memory_safe_evaluations(self):
        budget = ResourceBudget(min_os_ram_mb=3000.0, min_vram_headroom_mb=1000.0)
        manager = ResourceManager(budget=budget)

        # Mock snapshot con 6000MB RAM libre y 5000MB VRAM libre
        fake_snap = ResourceSnapshot(
            ram_total_mb=16000.0,
            ram_available_mb=6000.0,
            nvidia_available=True,
            vram_total_mb=8000.0,
            vram_free_mb=5000.0,
        )

        with patch.object(manager, "take_snapshot", return_value=fake_snap):
            # Caso 1: Cabe con margen (RAM 1000MB, VRAM 3000MB) -> Safe
            assert manager.is_memory_safe_for_inference(1000.0, 3000.0) is True

            # Caso 2: Pide demasiada RAM (RAM 4000MB deja solo 2000MB < 3000MB) -> Unsafe
            assert manager.is_memory_safe_for_inference(4000.0, 1000.0) is False

            # Caso 3: Pide demasiada VRAM (VRAM 4500MB deja solo 500MB < 1000MB) -> Unsafe
            assert manager.is_memory_safe_for_inference(1000.0, 4500.0) is False
