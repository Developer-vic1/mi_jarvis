"""Application runners for the PySide6 immersive UI."""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path
from typing import Optional

from PySide6.QtCore import QObject, QTimer, QUrl
from PySide6.QtGui import QAction, QGuiApplication, QIcon
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtWidgets import QApplication, QMenu, QSystemTrayIcon

from nucleo.ui.qt_bridge import UiBridge, WindowGeometryStore

QML_DIR = Path(__file__).resolve().parent / "qml"


class JarvisQtApplication:
    def __init__(self, surface: str = "command_center", *, demo: bool = False, screenshot: Optional[Path] = None, duration_ms: Optional[int] = None) -> None:
        self.surface = surface
        self.demo = demo
        self.screenshot = screenshot
        self.duration_ms = duration_ms
        self.app = QApplication.instance() or QApplication(sys.argv)
        self.app.setApplicationName("JARVIS")
        self.app.setQuitOnLastWindowClosed(True)
        self.bridge = UiBridge(demo=demo)
        self.bridge.commandCenterRequested.connect(self._open_command_center)
        self.engine = QQmlApplicationEngine()
        self.tray: Optional[QSystemTrayIcon] = None
        self.geometry = WindowGeometryStore()

    def run(self) -> int:
        self.engine.rootContext().setContextProperty("uiBridge", self.bridge)
        self.engine.rootContext().setContextProperty("graphNodeModel", self.bridge.nodeModel)
        self.engine.rootContext().setContextProperty("graphEdgeModel", self.bridge.edgeModel)
        self.engine.rootContext().setContextProperty("activityModel", self.bridge.activityModel)
        self.engine.rootContext().setContextProperty("commandModel", self.bridge.commandModel)
        self.engine.rootContext().setContextProperty("statusModel", self.bridge.statusModel)
        qml = QML_DIR / ("Widget.qml" if self.surface == "widget" else "CommandCenter.qml")
        self.engine.setInitialProperties({"bridge": self.bridge})
        self.engine.load(QUrl.fromLocalFile(str(qml)))
        if not self.engine.rootObjects():
            self.bridge.shutdown()
            return 2
        window = self.engine.rootObjects()[0]
        self._bind_bridge(window)
        self._restore_widget_geometry(window)
        if self.surface == "widget":
            self._setup_tray(window)
        if self.screenshot:
            QTimer.singleShot(900, lambda: self._capture(window, self.screenshot))
        if self.duration_ms:
            QTimer.singleShot(max(50, self.duration_ms), self.app.quit)
        try:
            return int(self.app.exec())
        finally:
            self._save_widget_geometry(window)
            if self.tray:
                self.tray.hide()
            self.bridge.shutdown()


    def _bind_bridge(self, root: QObject) -> None:
        for obj in [root, *root.findChildren(QObject)]:
            if obj.metaObject().indexOfProperty("bridge") >= 0:
                obj.setProperty("bridge", self.bridge)

    def _setup_tray(self, window) -> None:
        if not QSystemTrayIcon.isSystemTrayAvailable():
            return
        self.tray = QSystemTrayIcon(QIcon.fromTheme("audio-input-microphone"), self.app)
        menu = QMenu()
        show_action = QAction("Show widget", menu)
        show_action.triggered.connect(lambda: (window.show(), window.raise_()))
        center_action = QAction("Open Command Center", menu)
        center_action.triggered.connect(lambda: self._open_command_center())
        pause_action = QAction("Pause listening", menu)
        mute_action = QAction("Mute voice", menu)
        settings_action = QAction("Settings", menu)
        quit_action = QAction("Quit", menu)
        quit_action.triggered.connect(self.app.quit)
        for action in (show_action, center_action, pause_action, mute_action, settings_action, quit_action):
            menu.addAction(action)
        self.tray.setContextMenu(menu)
        self.tray.setToolTip("JARVIS")
        self.tray.show()

    def _open_command_center(self) -> None:
        engine = QQmlApplicationEngine()
        engine.rootContext().setContextProperty("uiBridge", self.bridge)
        engine.rootContext().setContextProperty("graphNodeModel", self.bridge.nodeModel)
        engine.rootContext().setContextProperty("graphEdgeModel", self.bridge.edgeModel)
        engine.rootContext().setContextProperty("activityModel", self.bridge.activityModel)
        engine.rootContext().setContextProperty("commandModel", self.bridge.commandModel)
        engine.rootContext().setContextProperty("statusModel", self.bridge.statusModel)
        engine.setInitialProperties({"bridge": self.bridge})
        engine.load(QUrl.fromLocalFile(str(QML_DIR / "CommandCenter.qml")))
        for root in engine.rootObjects():
            self._bind_bridge(root)
        # Keep engine alive by attaching it to the app object.
        engines = getattr(self.app, "_jarvis_extra_engines", [])
        engines.append(engine)
        setattr(self.app, "_jarvis_extra_engines", engines)

    def _restore_widget_geometry(self, window) -> None:
        if self.surface != "widget":
            return
        geo = self.geometry.load()
        try:
            window.setX(int(geo["x"]))
            window.setY(int(geo["y"]))
            window.setWidth(int(geo["width"]))
            window.setHeight(int(geo["height"]))
            self.bridge.setWidgetMode(str(geo.get("mode", "compact")))
        except Exception:
            pass

    def _save_widget_geometry(self, window) -> None:
        if self.surface != "widget":
            return
        try:
            self.geometry.save({"x": int(window.x()), "y": int(window.y()), "width": int(window.width()), "height": int(window.height()), "mode": self.bridge.widgetMode})
        except Exception:
            pass

    def _capture(self, window, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        image = window.grabWindow() if hasattr(window, "grabWindow") else QGuiApplication.primaryScreen().grabWindow(0)
        image.save(str(path))
        self.app.quit()


def run_widget(*, demo: bool = False, screenshot: Optional[Path] = None, duration_ms: Optional[int] = None) -> int:
    return JarvisQtApplication("widget", demo=demo, screenshot=screenshot, duration_ms=duration_ms).run()


def run_command_center(*, demo: bool = False, screenshot: Optional[Path] = None, duration_ms: Optional[int] = None) -> int:
    return JarvisQtApplication("command_center", demo=demo, screenshot=screenshot, duration_ms=duration_ms).run()
