"""
tests/test_portability.py — Validación de portabilidad dual, ausencia de rutas absolutas y aislamiento.
"""

import os
import shutil
import tempfile
from pathlib import Path
import pytest

from nucleo.paths import JarvisPaths


class TestJarvisPortability:
    def test_no_hardcoded_user_paths_in_nucleo_runtime(self):
        """Verifica que ningún archivo en nucleo/runtime/ contenga rutas absolutas de desarrollo."""
        runtime_dir = Path(__file__).resolve().parent.parent / "nucleo" / "runtime"
        assert runtime_dir.exists()

        forbidden_patterns = ["/home/victor", "C:\\Users\\victor"]
        for py_file in runtime_dir.glob("*.py"):
            content = py_file.read_text(encoding="utf-8")
            for pattern in forbidden_patterns:
                assert pattern not in content, f"Ruta absoluta encontrada en {py_file}: {pattern}"

    def test_no_hardcoded_user_paths_in_nucleo_knowledge(self):
        """Verifica que ningún archivo en nucleo/knowledge/ contenga rutas absolutas de desarrollo."""
        knowledge_dir = Path(__file__).resolve().parent.parent / "nucleo" / "knowledge"
        assert knowledge_dir.exists()

        forbidden_patterns = ["/home/victor", "C:\\Users\\victor"]
        for py_file in knowledge_dir.glob("*.py"):
            content = py_file.read_text(encoding="utf-8")
            for pattern in forbidden_patterns:
                assert pattern not in content, f"Ruta absoluta encontrada en {py_file}: {pattern}"

    def test_no_hardcoded_user_paths_in_nucleo_intelligence(self):
        """Verifica que ningún archivo en nucleo/intelligence/ contenga rutas absolutas de desarrollo."""
        intel_dir = Path(__file__).resolve().parent.parent / "nucleo" / "intelligence"
        assert intel_dir.exists()

        forbidden_patterns = ["/home/victor", "C:\\Users\\victor"]
        for py_file in intel_dir.glob("*.py"):
            content = py_file.read_text(encoding="utf-8")
            for pattern in forbidden_patterns:
                assert pattern not in content, f"Ruta absoluta encontrada en {py_file}: {pattern}"

    def test_paths_resolution_with_external_data_dir(self):
        """Valida que JarvisPaths respete JARVIS_DATA_DIR externo."""
        temp_dir = Path(tempfile.mkdtemp(prefix="jarvis_external_data_"))
        try:
            os.environ["JARVIS_DATA_DIR"] = str(temp_dir)
            p = JarvisPaths()
            assert p.data_dir == temp_dir
            assert str(temp_dir) in str(p.models_dir)
            assert str(temp_dir) in str(p.logs_dir)
            assert str(temp_dir) in str(p.db_path)
        finally:
            os.environ.pop("JARVIS_DATA_DIR", None)
            shutil.rmtree(temp_dir, ignore_errors=True)

    def test_paths_resolution_portable_mode(self):
        """Valida que JarvisPaths active modo portable si existe portable.flag."""
        temp_proj = Path(tempfile.mkdtemp(prefix="jarvis_portable_proj_"))
        flag_file = temp_proj / "portable.flag"
        flag_file.touch()

        try:
            os.environ.pop("JARVIS_DATA_DIR", None)
            with pytest.MonkeyPatch.context() as mp:
                mp.setattr(JarvisPaths, "_directorio_proyecto", lambda self: temp_proj)
                p = JarvisPaths()
                assert p.is_portable is True
                assert p.data_dir == temp_proj / "data"
        finally:
            shutil.rmtree(temp_proj, ignore_errors=True)
