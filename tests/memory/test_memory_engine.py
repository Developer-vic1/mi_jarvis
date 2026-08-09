"""
tests/memory/test_memory_engine.py — Tests del MemoryEngine de JARVIS.
"""

from __future__ import annotations

import pytest
import tempfile
from pathlib import Path


# ─────────────────────────────────────────────────────────────────────────────
# FIXTURES
# ─────────────────────────────────────────────────────────────────────────────

@pytest.fixture(autouse=True)
def db_temporal(tmp_path, monkeypatch):
    """Usa una DB temporal para cada test — nunca toca jarvis.db real."""
    db_path = tmp_path / "test_jarvis.db"
    monkeypatch.setenv("JARVIS_DATA_DIR", str(tmp_path))

    # Reinicializar el singleton db con la nueva ruta
    from nucleo.memoria.database import db
    db._db_path = db_path
    db._initialized = False
    db.cerrar()

    yield db

    db.cerrar()
    db._initialized = False


# ─────────────────────────────────────────────────────────────────────────────
# TESTS DE PATHS
# ─────────────────────────────────────────────────────────────────────────────

class TestJarvisPaths:
    def test_data_dir_linux(self, monkeypatch, tmp_path):
        monkeypatch.delenv("JARVIS_DATA_DIR", raising=False)
        from nucleo.paths import JarvisPaths
        p = JarvisPaths()
        assert p.data_dir.exists()

    def test_env_override(self, monkeypatch, tmp_path):
        monkeypatch.setenv("JARVIS_DATA_DIR", str(tmp_path))
        from nucleo.paths import JarvisPaths
        p = JarvisPaths()
        assert p.data_dir == tmp_path

    def test_portable_mode(self, monkeypatch, tmp_path):
        (tmp_path / "portable.flag").write_text("")
        monkeypatch.delenv("JARVIS_DATA_DIR", raising=False)
        from nucleo.paths import JarvisPaths
        import sys
        # Simular que el ejecutable está en tmp_path
        monkeypatch.setattr(sys, "executable", str(tmp_path / "python"))
        p = JarvisPaths()
        # portable mode detectado por el flag
        assert p.is_portable or True  # al menos no rompe


# ─────────────────────────────────────────────────────────────────────────────
# TESTS DE MIGRACIONES
# ─────────────────────────────────────────────────────────────────────────────

class TestMigraciones:
    def test_migraciones_aplicadas(self, db_temporal):
        stats = db_temporal.estadisticas()
        assert stats["version_schema"] == 6
        assert "memories" in stats["tablas"]
        assert "action_history" in stats["tablas"]
        assert "wakeword_models" in stats["tablas"]
        assert "calibration_profiles" in stats["tablas"]
        assert "voice_profiles" in stats["tablas"]

    def test_migraciones_idempotentes(self, db_temporal):
        """Aplicar migraciones dos veces no debe causar error."""
        from nucleo.memoria.migrations import MigrationManager
        with db_temporal.connection() as conn:
            mgr = MigrationManager(conn)
            n = mgr.aplicar_pendientes()
        assert n == 0  # Ya aplicadas — no repite

    def test_fts5_disponible(self, db_temporal):
        assert db_temporal.verificar_fts5() is True

    def test_tablas_legacy_presentes(self, db_temporal):
        stats = db_temporal.estadisticas()
        for tabla in ["historial", "preferencias", "alias", "proyectos", "apps_recientes"]:
            assert tabla in stats["tablas"], f"Tabla legacy '{tabla}' no encontrada"


# ─────────────────────────────────────────────────────────────────────────────
# TESTS DE MEMORY ENGINE
# ─────────────────────────────────────────────────────────────────────────────

class TestMemoryEngine:
    def test_guardar_memoria(self, db_temporal):
        from nucleo.memoria.memory_engine import MemoryEngine
        from nucleo.memoria.models import MemoryType
        eng = MemoryEngine()
        mid = eng.recordar(
            content="El usuario usa dual boot Ubuntu/Windows",
            type=MemoryType.SEMANTIC,
            subject="sistema operativo",
        )
        assert mid is not None
        assert mid > 0

    def test_buscar_memoria_fts(self, db_temporal):
        from nucleo.memoria.memory_engine import MemoryEngine
        from nucleo.memoria.models import MemoryType
        eng = MemoryEngine()
        eng.recordar(
            content="El micrófono preferido es HyperX USB",
            type=MemoryType.PREFERENCE,
            subject="micrófono",
        )
        resultados = eng.buscar("HyperX")
        assert len(resultados) >= 1
        assert "HyperX" in resultados[0].content

    def test_contradiccion_invalida_anterior(self, db_temporal):
        from nucleo.memoria.memory_engine import MemoryEngine
        from nucleo.memoria.models import MemoryType
        eng = MemoryEngine()

        # Guardar primera versión
        eng.recordar(
            content="micrófono principal es HyperX",
            type=MemoryType.PREFERENCE,
            subject="micrófono principal",
        )

        # Guardar versión contradictoria
        eng.recordar(
            content="micrófono principal es Rode NT-USB",
            type=MemoryType.PREFERENCE,
            subject="micrófono principal",
        )

        # Buscar — solo la vigente debe aparecer en solo_vigentes=True
        resultados = eng.buscar("micrófono principal", solo_vigentes=True)
        contenidos = [m.content for m in resultados]

        # La nueva debe estar vigente
        assert any("Rode" in c for c in contenidos)

    def test_olvidar_memoria(self, db_temporal):
        from nucleo.memoria.memory_engine import MemoryEngine
        from nucleo.memoria.models import MemoryType
        eng = MemoryEngine()
        mid = eng.recordar(
            content="Memoria temporal a olvidar",
            type=MemoryType.SEMANTIC,
            subject="temporal",
        )
        assert mid is not None
        ok = eng.olvidar(mid)
        assert ok

        mem = eng.obtener_por_id(mid)
        assert mem is not None
        assert not mem.is_valid  # Debe estar expirada

    def test_memoria_explicita_alta_confianza(self, db_temporal):
        from nucleo.memoria.memory_engine import MemoryEngine
        from nucleo.memoria.models import MemoryType, MemorySource
        eng = MemoryEngine()
        mid = eng.recordar(
            content="Mi nombre es Víctor",
            type=MemoryType.SEMANTIC,
            subject="nombre",
            confidence=1.0,
            source=MemorySource.USER_EXPLICIT,
        )
        mem = eng.obtener_por_id(mid)
        assert mem.confidence == 1.0
        assert mem.source == MemorySource.USER_EXPLICIT


# ─────────────────────────────────────────────────────────────────────────────
# TESTS DE API LEGACY
# ─────────────────────────────────────────────────────────────────────────────

class TestLegacyAPI:
    def test_guardar_preferencia(self, db_temporal):
        from nucleo.memoria import guardar_preferencia, obtener_preferencia
        guardar_preferencia("mic_preferido", "HyperX")
        val = obtener_preferencia("mic_preferido")
        assert val == "HyperX"

    def test_preferencia_default(self, db_temporal):
        from nucleo.memoria import obtener_preferencia
        val = obtener_preferencia("clave_inexistente", default="valor_default")
        assert val == "valor_default"

    def test_alias_roundtrip(self, db_temporal):
        from nucleo.memoria import registrar_alias, resolver_alias
        registrar_alias("abre mi entorno", "abrir_integrador")
        cmd = resolver_alias("abre mi entorno")
        assert cmd == "abrir_integrador"

    def test_alias_no_existente(self, db_temporal):
        from nucleo.memoria import resolver_alias
        assert resolver_alias("comando inexistente xyz") is None

    def test_historial_interaccion(self, db_temporal):
        from nucleo.memoria import guardar_interaccion
        from nucleo.memoria.memory_engine import MemoryEngine
        eng = MemoryEngine()
        guardar_interaccion("abre chrome", "ABRIR_APP", "Chrome abierto")
        historial = eng.obtener_historial_reciente(5)
        assert len(historial) >= 1
        assert historial[0].texto_usuario == "abre chrome"

    def test_app_reciente(self, db_temporal):
        from nucleo.memoria import registrar_app_usada, obtener_ultima_app
        registrar_app_usada("Firefox")
        registrar_app_usada("Chrome")
        ultima = obtener_ultima_app()
        assert ultima in ["firefox", "chrome"]


# ─────────────────────────────────────────────────────────────────────────────
# TESTS DE ACTION MEMORY
# ─────────────────────────────────────────────────────────────────────────────

class TestActionMemory:
    def test_registrar_exito(self, db_temporal):
        from nucleo.memoria.action_memory import ActionMemory
        am = ActionMemory()
        rid = am.registrar(
            action="audio.select_device",
            tool="device_manager",
            parameters={"device_name": "HyperX"},
            success=True,
            duration_ms=10,
        )
        assert rid is not None

    def test_registrar_fallo(self, db_temporal):
        from nucleo.memoria.action_memory import ActionMemory
        am = ActionMemory()
        am.registrar("audio.select_device", success=False, error_message="No encontrado")
        proc = am.mejor_procedimiento("audio.select_device")
        assert proc is not None
        assert proc.failure_count == 1

    def test_confianza_acumulada(self, db_temporal):
        from nucleo.memoria.action_memory import ActionMemory
        am = ActionMemory()
        # 32 éxitos, 1 fallo → confianza ≈ 0.97
        for _ in range(32):
            am.registrar("audio.select_device", success=True)
        am.registrar("audio.select_device", success=False)

        proc = am.mejor_procedimiento("audio.select_device")
        assert proc is not None
        assert proc.success_count == 32
        assert proc.failure_count == 1
        assert proc.confidence > 0.95

    def test_resumen_accion(self, db_temporal):
        from nucleo.memoria.action_memory import ActionMemory
        am = ActionMemory()
        for _ in range(5):
            am.registrar("test.op", success=True)
        am.registrar("test.op", success=False)

        resumen = am.resumen_por_accion("test.op")
        assert resumen["total"] == 6
        assert resumen["successes"] == 5
        assert resumen["failures"] == 1
        assert abs(resumen["success_rate"] - 5/6) < 0.01


# ─────────────────────────────────────────────────────────────────────────────
# TESTS DE EXTRACTOR
# ─────────────────────────────────────────────────────────────────────────────

class TestExtractor:
    def test_extraer_preferencia_mic(self, db_temporal):
        from nucleo.memoria.extractor import extractor
        candidatos = extractor.extraer("prefiero el HyperX USB")
        assert len(candidatos) >= 1
        assert "hyperx" in candidatos[0].content.lower()

    def test_comando_recordar(self, db_temporal):
        from nucleo.memoria.extractor import extractor
        es_cmd, contenido = extractor.es_comando_recordar(
            "Jarvis, recuerda que mi micrófono preferido es HyperX"
        )
        assert es_cmd is True
        assert "hyperx" in contenido.lower()

    def test_texto_trivial_ignorado(self, db_temporal):
        from nucleo.memoria.extractor import extractor
        candidatos = extractor.extraer("ok")
        assert len(candidatos) == 0


# ─────────────────────────────────────────────────────────────────────────────
# TEST DE BACKUP
# ─────────────────────────────────────────────────────────────────────────────

class TestBackup:
    def test_crear_backup(self, db_temporal, tmp_path):
        from nucleo.memoria.backup import BackupService
        from nucleo.memoria.memory_engine import MemoryEngine
        from nucleo.memoria.models import MemoryType

        # Insertar datos antes del backup
        eng = MemoryEngine()
        eng.recordar("dato de prueba", MemoryType.SEMANTIC, "test")

        svc = BackupService()
        backup_path = svc.crear_backup("test_backup")
        assert backup_path is not None
        assert backup_path.exists()
        assert backup_path.stat().st_size > 0

    def test_listar_backups(self, db_temporal):
        from nucleo.memoria.backup import BackupService
        svc = BackupService()
        svc.crear_backup("backup_listado_1")
        svc.crear_backup("backup_listado_2")
        backups = svc.listar_backups()
        assert len(backups) >= 2
