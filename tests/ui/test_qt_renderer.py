
from __future__ import annotations

import importlib
import os
import platform
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

pytest.importorskip("PySide6")

from PySide6.QtCore import QObject, Qt
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtCore import QUrl
from PySide6.QtWidgets import QApplication


@pytest.fixture(scope="session")
def qt_app():
    app = QApplication.instance() or QApplication([])
    return app


def test_pyside6_renderer_modules_are_available():
    assert importlib.import_module("PySide6.QtCore")
    assert importlib.import_module("PySide6.QtQuick")
    assert importlib.import_module("PySide6.QtQuickControls2")
    assert importlib.import_module("PySide6.QtQuick3D")


def test_bridge_widget_modes_auto_expand_and_state(qt_app, tmp_path, monkeypatch):
    from eventos.bus import EventBus
    from nucleo.paths import JarvisPaths
    from nucleo.ui.qt_bridge import UiBridge

    monkeypatch.setenv("JARVIS_DATA_DIR", str(tmp_path))
    bridge = UiBridge(event_bus=EventBus(), paths=JarvisPaths(), demo=False)
    try:
        bridge.setWidgetMode("collapsed")
        assert bridge.widgetMode == "collapsed"
        assert bridge.autoExpand is True
        bridge.simulateWake()
        bridge.refresh()
        assert bridge.state == "wake"
        assert bridge.widgetMode == "compact"
        bridge.setAutoExpand(False)
        bridge.setWidgetMode("collapsed")
        bridge.simulateListening()
        bridge.refresh()
        assert bridge.widgetMode == "collapsed"
    finally:
        bridge.shutdown()


def test_bridge_theme_quality_reduced_motion_and_models(qt_app, tmp_path, monkeypatch):
    from eventos.bus import EventBus
    from nucleo.paths import JarvisPaths
    from nucleo.ui.qt_bridge import UiBridge

    monkeypatch.setenv("JARVIS_DATA_DIR", str(tmp_path))
    bridge = UiBridge(event_bus=EventBus(), paths=JarvisPaths(), demo=False)
    try:
        bridge.setTheme("ICE")
        bridge.setQualityPreset("Performance")
        bridge.setReducedMotion(True)
        bridge.refresh()

        assert bridge.theme["name"] == "ICE"
        assert bridge.qualityPreset["name"] == "Performance"
        assert bridge.reducedMotion is True
        assert bridge.nodeModel.rowCount() > 0
        assert bridge.edgeModel.rowCount() > 0
        role_names = {bytes(v).decode("utf-8") for v in bridge.nodeModel.roleNames().values()}
        assert "node_id" in role_names
        assert "selected" in role_names
    finally:
        bridge.shutdown()


def test_bridge_graph_selection_search_and_event_audio(qt_app, tmp_path, monkeypatch):
    from eventos.bus import EventBus
    from nucleo.paths import JarvisPaths
    from nucleo.ui.qt_bridge import UiBridge

    local_bus = EventBus()
    monkeypatch.setenv("JARVIS_DATA_DIR", str(tmp_path))
    bridge = UiBridge(event_bus=local_bus, paths=JarvisPaths(), demo=False)
    try:
        results = bridge.searchGraph("wake")
        assert results
        bridge.selectNode(results[0]["id"])
        assert bridge.selectedNode == results[0]["id"]

        before = bridge.audioIntensity
        local_bus.emitir("jarvis.audio_level", {"nivel": 0.7})
        bridge._on_bus_event("jarvis.audio_level", {"nivel": 0.7})
        bridge.refresh()
        assert bridge.audioIntensity >= before
    finally:
        bridge.shutdown()


def test_quick3d_disabled_for_offscreen(qt_app, tmp_path, monkeypatch):
    from eventos.bus import EventBus
    from nucleo.paths import JarvisPaths
    from nucleo.ui.qt_bridge import UiBridge

    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("JARVIS_DATA_DIR", str(tmp_path))
    bridge = UiBridge(event_bus=EventBus(), paths=JarvisPaths(), demo=False)
    try:
        assert bridge.quick3dAvailable is False
    finally:
        bridge.shutdown()


def test_window_geometry_persistence_and_bounds(qt_app, tmp_path):
    from nucleo.ui.qt_bridge import WindowGeometryStore

    store = WindowGeometryStore(path=tmp_path / "geometry.json")
    saved = store.save({"x": -50000, "y": -50000, "width": 9999, "height": 9999, "mode": "expanded"})
    loaded = store.load()

    assert saved.exists()
    assert loaded["width"] >= 240
    assert loaded["height"] >= 120
    assert loaded["x"] >= 0
    assert loaded["y"] >= 0
    assert loaded["mode"] == "expanded"


def test_qml_widget_and_command_center_load_offscreen(qt_app, tmp_path, monkeypatch):
    from eventos.bus import EventBus
    from nucleo.paths import JarvisPaths
    from nucleo.ui.qt_app import QML_DIR
    from nucleo.ui.qt_bridge import UiBridge

    for qml_name in ("Widget.qml", "CommandCenter.qml"):
        monkeypatch.setenv("JARVIS_DATA_DIR", str(tmp_path / qml_name))
        bridge = UiBridge(event_bus=EventBus(), paths=JarvisPaths(), demo=True)
        engine = QQmlApplicationEngine()
        engine.rootContext().setContextProperty("uiBridge", bridge)
        engine.rootContext().setContextProperty("graphNodeModel", bridge.nodeModel)
        engine.rootContext().setContextProperty("graphEdgeModel", bridge.edgeModel)
        engine.rootContext().setContextProperty("activityModel", bridge.activityModel)
        engine.rootContext().setContextProperty("commandModel", bridge.commandModel)
        engine.rootContext().setContextProperty("statusModel", bridge.statusModel)
        engine.setInitialProperties({"bridge": bridge})
        engine.load(QUrl.fromLocalFile(str(QML_DIR / qml_name)))
        try:
            assert engine.rootObjects(), qml_name
            root = engine.rootObjects()[0]
            for obj in [root, *root.findChildren(QObject)]:
                if obj.metaObject().indexOfProperty("bridge") >= 0:
                    obj.setProperty("bridge", bridge)
            assert root.property("bridge") is bridge
        finally:
            bridge.shutdown()


def test_autostart_linux_install_status_remove(tmp_path, monkeypatch):
    from nucleo.ui.autostart import AutostartManager

    monkeypatch.setattr(platform, "system", lambda: "Linux")
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    manager = AutostartManager(project_root=tmp_path / "repo", python_executable=Path("/usr/bin/python3"))

    status = manager.install()
    assert status.supported is True
    assert status.installed is True
    assert status.path and status.path.name == "jarvis-widget.desktop"
    assert "run_jarvis_widget.py" in status.path.read_text(encoding="utf-8")
    assert manager.remove().installed is False


def test_autostart_windows_target(tmp_path, monkeypatch):
    from nucleo.ui.autostart import AutostartManager

    monkeypatch.setattr(platform, "system", lambda: "Windows")
    monkeypatch.setenv("APPDATA", str(tmp_path / "AppData" / "Roaming"))
    manager = AutostartManager(project_root=tmp_path / "repo", python_executable=Path("C:/Python/python.exe"))

    status = manager.install()
    assert status.supported is True
    assert status.installed is True
    assert status.path and status.path.name == "jarvis-widget.cmd"
    assert "run_jarvis_widget.py" in status.path.read_text(encoding="utf-8")


def test_qt_ui_no_second_microphone_or_training_api(qt_app, tmp_path, monkeypatch):
    from eventos.bus import EventBus
    from nucleo.paths import JarvisPaths
    from nucleo.ui.qt_bridge import UiBridge

    monkeypatch.setenv("JARVIS_DATA_DIR", str(tmp_path))
    bridge = UiBridge(event_bus=EventBus(), paths=JarvisPaths(), demo=False)
    try:
        assert not hasattr(bridge, "fit")
        assert not hasattr(bridge, "start_training")
        assert not hasattr(bridge, "promote_model")
        assert not hasattr(bridge, "set_active_model")

        ui_sources = [Path("nucleo/ui/qt_bridge.py"), Path("nucleo/ui/qt_app.py")]
        source = "\n".join(path.read_text(encoding="utf-8") for path in ui_sources)
        forbidden = ["pyaudio", "sounddevice", "sr.Microphone", "speech_recognition.Microphone"]
        assert not any(token in source for token in forbidden)
    finally:
        bridge.shutdown()


def test_bridge_clean_shutdown_stops_timer(qt_app, tmp_path, monkeypatch):
    from eventos.bus import EventBus
    from nucleo.paths import JarvisPaths
    from nucleo.ui.qt_bridge import UiBridge

    monkeypatch.setenv("JARVIS_DATA_DIR", str(tmp_path))
    bridge = UiBridge(event_bus=EventBus(), paths=JarvisPaths(), demo=False)
    assert bridge._timer.isActive()
    bridge.shutdown()
    assert not bridge._timer.isActive()


def test_voice_controls_emit_runtime_events_and_persist(qt_app, tmp_path, monkeypatch):
    from eventos.bus import EventBus
    from nucleo.paths import JarvisPaths
    from nucleo.ui.qt_bridge import UiBridge
    from nucleo.ui.settings import UiPreferencesStore

    monkeypatch.setenv("JARVIS_DATA_DIR", str(tmp_path))
    local_bus = EventBus()
    events = []
    local_bus.suscribir("*", lambda event, data: events.append((event, data)))
    bridge = UiBridge(event_bus=local_bus, paths=JarvisPaths(), demo=False)
    try:
        bridge.setMicMuted(True)
        bridge.setWakeWordEnabled(False)
        bridge.setVoiceSensitivity(0.73)
        bridge.setResponseVolume(0.44)
        bridge.setEffectsIntensity(0.61)

        names = [event for event, _data in events]
        assert "ui.voice.mic_muted" in names
        assert "ui.voice.wake_word_enabled" in names
        assert "ui.voice.sensitivity" in names
        assert "ui.voice.response_volume" in names
        assert "ui.visual.effects_intensity" in names
    finally:
        bridge.shutdown()

    prefs = UiPreferencesStore(paths=JarvisPaths()).load()
    assert prefs.mic_muted is True
    assert prefs.wake_word_enabled is False
    assert prefs.voice_sensitivity == pytest.approx(0.73)
    assert prefs.response_volume == pytest.approx(0.44)
    assert prefs.effects_intensity == pytest.approx(0.61)


def test_voice_runtime_models_are_exposed(qt_app, tmp_path, monkeypatch):
    from eventos.bus import EventBus
    from nucleo.paths import JarvisPaths
    from nucleo.ui.qt_bridge import UiBridge

    monkeypatch.setenv("JARVIS_DATA_DIR", str(tmp_path))
    bridge = UiBridge(event_bus=EventBus(), paths=JarvisPaths(), demo=False)
    try:
        assert bridge.commandModel.rowCount() >= 3
        assert bridge.statusModel.rowCount() >= 4
        labels = [bridge.commandModel.get(i)["label"] for i in range(bridge.commandModel.rowCount())]
        assert "Wake Jarvis" in labels
        bridge._on_bus_event("wake.model.loaded", {"model_id": "hey_jarvis_v0.1", "backend": "openwakeword", "latency_ms": 42})
        status_values = [bridge.statusModel.get(i)["value"] for i in range(bridge.statusModel.rowCount())]
        assert "hey_jarvis_v0.1" in status_values
        assert "openwakeword" in status_values
    finally:
        bridge.shutdown()


def test_neural_field_replaces_brain_or_chat_first_layout():
    widget = Path("nucleo/ui/qml/Widget.qml").read_text(encoding="utf-8")
    center = Path("nucleo/ui/qml/CommandCenter.qml").read_text(encoding="utf-8")
    field = Path("nucleo/ui/qml/components/NeuralField.qml").read_text(encoding="utf-8")

    assert "NeuralField" in widget
    assert "NeuralField" in center
    assert "Chat" not in center
    assert "brain" not in field.lower()
    assert "openwakeword" not in field.lower()


def test_neural_blue_uses_electric_premium_palette():
    from nucleo.ui.themes import ThemeManager

    theme = ThemeManager().active_theme
    assert theme.background == "#05070B"
    assert theme.surface == "#0A0F17"
    assert theme.primary == "#00B7FF"
    assert theme.accent == "#00E5FF"
    assert theme.core == "#FFB800"
    assert theme.graph == "#8A5CFF"
