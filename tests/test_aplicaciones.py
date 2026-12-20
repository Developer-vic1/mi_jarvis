"""
tests/test_aplicaciones.py — Tests del plugin de aplicaciones.

Nota: usa el índice real de apps instaladas en el sistema.
Los tests de fuzzy matching solo verifican que la búsqueda no crashea.
"""

import sys
import os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

# pyrefly: ignore [missing-import]
import pytest
from plugins.aplicaciones import GestorApps, construir_indice, AppEntry, _limpiar_exec


class TestIndiceApps:
    @pytest.mark.skipif(sys.platform != "linux", reason="Requiere aplicaciones .desktop de Linux")
    def test_construir_indice_no_vacio(self):
        apps = construir_indice()
        assert len(apps) > 0, "El índice de apps no debe estar vacío"

    def test_apps_tienen_nombre_y_exec(self):
        apps = construir_indice()
        for app in apps:
            assert app.nombre, f"App sin nombre: {app}"
            assert app.exec_cmd, f"App sin exec_cmd: {app.nombre}"

    def test_apps_tienen_aliases(self):
        apps = construir_indice()
        for app in apps:
            assert len(app.aliases) >= 1, f"App sin aliases: {app.nombre}"

    def test_serialization(self):
        apps = construir_indice()
        if apps:
            d = apps[0].to_dict()
            app2 = AppEntry.from_dict(d)
            assert app2.nombre == apps[0].nombre


class TestBusquedaFuzzy:
    @pytest.fixture
    def gestor(self):
        return GestorApps()

    @pytest.mark.parametrize("nombre", [
        "chrome", "google chrome", "tilix", "terminal",
        "docker", "pgadmin", "calculadora",
    ])
    def test_busqueda_no_crashea(self, gestor, nombre):
        # Solo verificar que no lanza excepción
        resultado = gestor.buscar(nombre, umbral=50)
        # El resultado puede ser None si la app no está instalada

    def test_busqueda_vacia(self, gestor):
        resultado = gestor.buscar("")
        assert resultado is None

    def test_busqueda_google_chrome(self, gestor):
        resultado = gestor.buscar("google chrome")
        # Si Google Chrome está instalado, debe encontrarlo
        apps_sistema = [a.nombre.lower() for a in construir_indice()]
        if any("google chrome" in a for a in apps_sistema):
            assert resultado is not None
            assert "Chrome" in resultado.nombre or "chrome" in resultado.nombre.lower()


class TestLimpiarExec:
    def test_elimina_placeholders(self):
        args = _limpiar_exec("/usr/bin/chrome %U")
        assert "%U" not in " ".join(args)
        assert "/usr/bin/chrome" in args

    def test_exec_con_comillas(self):
        args = _limpiar_exec('"/usr/bin/app" --flag %F')
        assert "/usr/bin/app" in args

    def test_exec_vacio(self):
        args = _limpiar_exec("")
        assert args == []


class TestRoutingSemanticoApps:
    def test_whatsapp_conserva_objetivo_aunque_host_sea_chrome(self, monkeypatch):
        import nucleo.memoria as memoria
        import modulos.gestor_aplicaciones as gestor_mod
        from plugins.aplicaciones import PluginAplicaciones, AppEntry
        from modulos.gestor_aplicaciones import VentanaInfo

        usados = []
        monkeypatch.setattr(memoria, "registrar_app_usada", lambda nombre: usados.append(nombre))

        class FakeIndice:
            def buscar(self, nombre):
                return AppEntry(
                    nombre="WhatsApp Web",
                    exec_cmd="google-chrome --app=https://web.whatsapp.com",
                    aliases=["whatsapp", "whatsapp web", "wsp"],
                    host_app="Google Chrome",
                )

        class FakeSistema:
            def __init__(self):
                self.enfocadas = []
            def buscar_ventana(self, nombre):
                if nombre == "whatsapp":
                    return VentanaInfo("0x777", 0, 7, "google-chrome", "host", "WhatsApp - Google Chrome")
                return None
            def enfocar_ventana(self, window_id):
                self.enfocadas.append(window_id)
                return True
            def abrir_aplicacion(self, *args, **kwargs):
                raise AssertionError("no debe abrir si ya existe ventana objetivo")

        fake_sistema = FakeSistema()
        monkeypatch.setattr(gestor_mod, "gestor_apps_sistema", fake_sistema)
        plugin = PluginAplicaciones()
        plugin._gestor = FakeIndice()

        respuesta = plugin.manejar("ABRIR_APP", {"app": "whatsapp"}, {})

        assert respuesta == "Cambiando a WhatsApp."
        assert "Chrome" not in respuesta
        assert fake_sistema.enfocadas == ["0x777"]
        assert usados == ["WhatsApp"]
