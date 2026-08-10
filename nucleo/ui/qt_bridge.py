"""PySide6 bridge for the JARVIS immersive renderer."""

from __future__ import annotations

import json
import os
import platform
import sys
from pathlib import Path
from typing import Any, Optional

from PySide6.QtCore import (
    QAbstractListModel,
    QByteArray,
    QModelIndex,
    QObject,
    Property,
    QTimer,
    Qt,
    Signal,
    Slot,
)
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QSystemTrayIcon

from eventos.bus import EventBus, bus as default_bus
from nucleo.paths import JarvisPaths
from nucleo.ui import ImmersiveUiService
from nucleo.ui.settings import UiPreferences, UiPreferencesStore


class DictListModel(QAbstractListModel):
    """Small role-based model for QML Repeaters/ListViews."""

    def __init__(self, roles: list[str], parent: Optional[QObject] = None) -> None:
        super().__init__(parent)
        self._roles = roles
        self._items: list[dict] = []
        self._role_map = {Qt.UserRole + index + 1: QByteArray(role.encode("utf-8")) for index, role in enumerate(roles)}

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:  # noqa: N802 - Qt API
        return 0 if parent.isValid() else len(self._items)

    def data(self, index: QModelIndex, role: int = Qt.DisplayRole) -> Any:  # noqa: N802 - Qt API
        if not index.isValid() or index.row() < 0 or index.row() >= len(self._items):
            return None
        name = bytes(self._role_map.get(role, QByteArray())).decode("utf-8")
        return self._items[index.row()].get(name)

    def roleNames(self) -> dict:  # noqa: N802 - Qt API
        return self._role_map

    def set_items(self, items: list[dict]) -> None:
        self.beginResetModel()
        self._items = [dict(item) for item in items]
        self.endResetModel()

    def get(self, row: int) -> dict:
        if 0 <= row < len(self._items):
            return dict(self._items[row])
        return {}


class UiBridge(QObject):
    """QObject surface for QML. It never opens audio devices or trains models."""

    stateChanged = Signal()
    statusTextChanged = Signal()
    audioIntensityChanged = Signal()
    themeChanged = Signal()
    widgetModeChanged = Signal()
    responseTextChanged = Signal()
    selectedNodeChanged = Signal()
    reducedMotionChanged = Signal()
    qualityPresetChanged = Signal()
    graphChanged = Signal()
    activityChanged = Signal()
    commandCenterRequested = Signal()
    voiceSettingsChanged = Signal()
    runtimeStatusChanged = Signal()
    _busEvent = Signal(str, object)

    def __init__(
        self,
        *,
        event_bus: EventBus = default_bus,
        paths: Optional[JarvisPaths] = None,
        demo: bool = False,
        parent: Optional[QObject] = None,
    ) -> None:
        super().__init__(parent)
        self.event_bus = event_bus
        self.paths = paths or JarvisPaths()
        self.preferences_store = UiPreferencesStore(paths=self.paths)
        self.preferences = self.preferences_store.load()
        self.service = ImmersiveUiService(event_bus=event_bus, reduced_motion=self.preferences.reduced_motion)
        self._state = "idle"
        self._status_text = "READY"
        self._audio_intensity = 0.0
        self._theme = self.service.themes.active_theme.__dict__
        self._quality = self.service.themes.active_preset.__dict__
        self._widget_mode = "compact" if not self.preferences.voice_mode else "expanded"
        self._response_text = "JARVIS listo."
        self._selected_node = ""
        self._auto_expand = True
        self._mic_muted = bool(self.preferences.mic_muted)
        self._wake_word_enabled = bool(self.preferences.wake_word_enabled)
        self._push_to_talk = bool(self.preferences.push_to_talk)
        self._voice_sensitivity = float(self.preferences.voice_sensitivity)
        self._auto_stop_silence_ms = int(self.preferences.auto_stop_silence_ms)
        self._response_volume = float(self.preferences.response_volume)
        self._voice_speed = float(self.preferences.voice_speed)
        self._voice_tone = float(self.preferences.voice_tone)
        self._effects_intensity = float(self.preferences.effects_intensity)
        self._input_device_name = "AudioEngine default"
        self._voice_profile = "owner"
        self._active_model = "hey_jarvis_v0.1"
        self._inference_provider = "local runtime"
        self._runtime_latency_ms = 0.0
        self._connection_status = "local"
        self._demo = bool(demo)
        self._tick = 0
        self._quick3d_available = _quick3d_available()
        self.nodeModel = DictListModel(["node_id", "label", "kind", "cluster", "state", "x", "y", "show_label", "selected"])
        self.edgeModel = DictListModel(["source", "target", "label", "kind", "state", "source_x", "source_y", "target_x", "target_y", "active"])
        self.activityModel = DictListModel(["type", "source", "target", "status", "label", "timestamp", "importance"])
        self.commandModel = DictListModel(["label", "phrase", "category", "enabled", "last_used"])
        self.statusModel = DictListModel(["label", "value", "state"])
        self._refresh_static_models()
        self._busEvent.connect(self._on_bus_event)
        event_bus.suscribir("*", self._emit_bus_event)
        self._timer = QTimer(self)
        self._timer.setInterval(66)
        self._timer.timeout.connect(self.refresh)
        self._timer.start()
        if self.preferences.theme:
            try:
                self.setTheme(self.preferences.theme)
            except Exception:
                pass
        if self.preferences.quality:
            try:
                self.setQualityPreset(self.preferences.quality)
            except Exception:
                pass
        self.refresh()

    @Property(str, notify=stateChanged)
    def state(self) -> str:
        return self._state

    @Property(str, notify=statusTextChanged)
    def statusText(self) -> str:
        return self._status_text

    @Property(float, notify=audioIntensityChanged)
    def audioIntensity(self) -> float:
        return self._audio_intensity

    @Property('QVariantMap', notify=themeChanged)
    def theme(self) -> dict:
        return dict(self._theme)

    @Property('QVariantMap', notify=qualityPresetChanged)
    def qualityPreset(self) -> dict:
        return dict(self._quality)

    @Property(str, notify=widgetModeChanged)
    def widgetMode(self) -> str:
        return self._widget_mode

    @Property(str, notify=responseTextChanged)
    def responseText(self) -> str:
        return self._response_text

    @Property(str, notify=selectedNodeChanged)
    def selectedNode(self) -> str:
        return self._selected_node

    @Property(bool, notify=reducedMotionChanged)
    def reducedMotion(self) -> bool:
        return self.service.reduced_motion

    @Property(bool, constant=True)
    def quick3dAvailable(self) -> bool:
        return self._quick3d_available

    @Property(bool, notify=widgetModeChanged)
    def autoExpand(self) -> bool:
        return self._auto_expand

    @Property(bool, notify=voiceSettingsChanged)
    def micMuted(self) -> bool:
        return self._mic_muted

    @Property(bool, notify=voiceSettingsChanged)
    def wakeWordEnabled(self) -> bool:
        return self._wake_word_enabled

    @Property(bool, notify=voiceSettingsChanged)
    def pushToTalk(self) -> bool:
        return self._push_to_talk

    @Property(float, notify=voiceSettingsChanged)
    def voiceSensitivity(self) -> float:
        return self._voice_sensitivity

    @Property(int, notify=voiceSettingsChanged)
    def autoStopSilenceMs(self) -> int:
        return self._auto_stop_silence_ms

    @Property(float, notify=voiceSettingsChanged)
    def responseVolume(self) -> float:
        return self._response_volume

    @Property(float, notify=voiceSettingsChanged)
    def voiceSpeed(self) -> float:
        return self._voice_speed

    @Property(float, notify=voiceSettingsChanged)
    def voiceTone(self) -> float:
        return self._voice_tone

    @Property(float, notify=voiceSettingsChanged)
    def effectsIntensity(self) -> float:
        return self._effects_intensity

    @Property(str, notify=runtimeStatusChanged)
    def inputDeviceName(self) -> str:
        return self._input_device_name

    @Property(str, notify=runtimeStatusChanged)
    def voiceProfile(self) -> str:
        return self._voice_profile

    @Property(str, notify=runtimeStatusChanged)
    def activeModel(self) -> str:
        return self._active_model

    @Property(str, notify=runtimeStatusChanged)
    def inferenceProvider(self) -> str:
        return self._inference_provider

    @Property(float, notify=runtimeStatusChanged)
    def runtimeLatencyMs(self) -> float:
        return self._runtime_latency_ms

    @Property(str, notify=runtimeStatusChanged)
    def connectionStatus(self) -> str:
        return self._connection_status


    @Slot(bool)
    def setMicMuted(self, enabled: bool) -> None:
        value = bool(enabled)
        if value == self._mic_muted:
            return
        self._mic_muted = value
        self.preferences.mic_muted = value
        self._save_preferences()
        self.voiceSettingsChanged.emit()
        self._emit_control_event("ui.voice.mic_muted", {"enabled": value})

    @Slot()
    def toggleMicMuted(self) -> None:
        self.setMicMuted(not self._mic_muted)

    @Slot(bool)
    def setWakeWordEnabled(self, enabled: bool) -> None:
        value = bool(enabled)
        if value == self._wake_word_enabled:
            return
        self._wake_word_enabled = value
        self.preferences.wake_word_enabled = value
        self._save_preferences()
        self.voiceSettingsChanged.emit()
        self._emit_control_event("ui.voice.wake_word_enabled", {"enabled": value})

    @Slot(bool)
    def setPushToTalk(self, enabled: bool) -> None:
        value = bool(enabled)
        if value == self._push_to_talk:
            return
        self._push_to_talk = value
        self.preferences.push_to_talk = value
        self._save_preferences()
        self.voiceSettingsChanged.emit()
        self._emit_control_event("ui.voice.push_to_talk", {"enabled": value})

    @Slot(float)
    def setVoiceSensitivity(self, value: float) -> None:
        self._voice_sensitivity = _clamp(float(value), 0.1, 1.0)
        self.preferences.voice_sensitivity = self._voice_sensitivity
        self._save_preferences()
        self.voiceSettingsChanged.emit()
        self._emit_control_event("ui.voice.sensitivity", {"value": self._voice_sensitivity})

    @Slot(int)
    def setAutoStopSilenceMs(self, value: int) -> None:
        self._auto_stop_silence_ms = int(_clamp(float(value), 250, 3000))
        self.preferences.auto_stop_silence_ms = self._auto_stop_silence_ms
        self._save_preferences()
        self.voiceSettingsChanged.emit()
        self._emit_control_event("ui.voice.auto_stop_silence_ms", {"value": self._auto_stop_silence_ms})

    @Slot(float)
    def setResponseVolume(self, value: float) -> None:
        self._response_volume = _clamp(float(value), 0.0, 1.0)
        self.preferences.response_volume = self._response_volume
        self._save_preferences()
        self.voiceSettingsChanged.emit()
        self._emit_control_event("ui.voice.response_volume", {"value": self._response_volume})

    @Slot(float)
    def setVoiceSpeed(self, value: float) -> None:
        self._voice_speed = _clamp(float(value), 0.6, 1.4)
        self.preferences.voice_speed = self._voice_speed
        self._save_preferences()
        self.voiceSettingsChanged.emit()
        self._emit_control_event("ui.voice.speed", {"value": self._voice_speed})

    @Slot(float)
    def setVoiceTone(self, value: float) -> None:
        self._voice_tone = _clamp(float(value), -1.0, 1.0)
        self.preferences.voice_tone = self._voice_tone
        self._save_preferences()
        self.voiceSettingsChanged.emit()
        self._emit_control_event("ui.voice.tone", {"value": self._voice_tone})

    @Slot(float)
    def setEffectsIntensity(self, value: float) -> None:
        self._effects_intensity = _clamp(float(value), 0.0, 1.0)
        self.preferences.effects_intensity = self._effects_intensity
        self._save_preferences()
        self.voiceSettingsChanged.emit()
        self._emit_control_event("ui.visual.effects_intensity", {"value": self._effects_intensity})

    @Slot(str)
    def setWidgetMode(self, mode: str) -> None:
        mode = str(mode).lower()
        if mode not in {"collapsed", "compact", "expanded"}:
            return
        if mode != self._widget_mode:
            self._widget_mode = mode
            self.preferences.voice_mode = mode == "expanded"
            self._save_preferences()
            self.widgetModeChanged.emit()

    @Slot(bool)
    def setAutoExpand(self, enabled: bool) -> None:
        self._auto_expand = bool(enabled)
        self.widgetModeChanged.emit()

    @Slot(str)
    def setTheme(self, name: str) -> None:
        theme = self.service.themes.set_theme(name)
        self.preferences.theme = theme.name
        self._theme = theme.__dict__
        self._save_preferences()
        self.themeChanged.emit()

    @Slot(str)
    def setQualityPreset(self, name: str) -> None:
        if name == "Auto":
            name = "Balanced"
        preset = self.service.themes.set_preset(name)
        self.preferences.quality = preset.name
        self._quality = preset.__dict__
        self._save_preferences()
        self.qualityPresetChanged.emit()

    @Slot(bool)
    def setReducedMotion(self, enabled: bool) -> None:
        self.service.set_reduced_motion(enabled)
        self.preferences.reduced_motion = bool(enabled)
        self._save_preferences()
        self.reducedMotionChanged.emit()

    @Slot(str)
    def selectNode(self, node_id: str) -> None:
        selected = self.service.select_graph_node(node_id)
        self._selected_node = selected.get("id", "") if selected else ""
        self.selectedNodeChanged.emit()
        self.refresh()

    @Slot(str, result='QVariantList')
    def searchGraph(self, query: str) -> list[dict]:
        return self.service.search_graph(query)

    @Slot(str)
    def applyGraphFilter(self, filter_name: str) -> None:
        filters = [] if filter_name in {"", "all"} else [filter_name]
        self.service.apply_graph_filters(filters)
        self.refresh()

    @Slot()
    def openCommandCenter(self) -> None:
        self.commandCenterRequested.emit()

    @Slot()
    def simulateWake(self) -> None:
        self._on_bus_event("wake.detected", {"probability": 0.82})

    @Slot()
    def simulateListening(self) -> None:
        self._on_bus_event("voice.started", {"nivel": 0.55})

    @Slot()
    def simulateThinking(self) -> None:
        self._on_bus_event("jarvis.intencion", {"label": "voice_command"})

    @Slot()
    def simulateSpeaking(self) -> None:
        self._response_text = "Voice response active."
        self.responseTextChanged.emit()
        self._on_bus_event("jarvis.voice.started", {"nivel": 0.65})

    @Slot()
    def refresh(self) -> None:
        self._tick += 1
        if self._demo:
            self._demo_tick()
        snap = self.service.snapshot(zoom=1.0)
        core_state = snap.core.get("state", "idle")
        if core_state != self._state:
            self._state = core_state
            self._status_text = _status_text(core_state)
            if self._auto_expand and core_state in {"wake", "listening", "speaking"} and self._widget_mode == "collapsed":
                self._widget_mode = "compact"
                self.widgetModeChanged.emit()
            self.stateChanged.emit()
            self.statusTextChanged.emit()
        intensity = float(snap.audio["snapshot"].get("intensity", 0.0))
        if abs(intensity - self._audio_intensity) > 0.002:
            self._audio_intensity = intensity
            self.audioIntensityChanged.emit()
        nodes = []
        positions: dict[str, tuple[float, float]] = {}
        for node in snap.graph["nodes"]:
            item = dict(node)
            item["node_id"] = item.get("id", "")
            item["selected"] = item.get("id") == self._selected_node
            item["x"] = float(item.get("x", 0.0))
            item["y"] = float(item.get("y", 0.0))
            positions[item["id"]] = (item["x"], item["y"])
            nodes.append(item)
        edges = []
        for edge in snap.graph["edges"]:
            sx, sy = positions.get(edge.get("source"), (0.0, 0.0))
            tx, ty = positions.get(edge.get("target"), (0.0, 0.0))
            edges.append({**edge, "source_x": sx, "source_y": sy, "target_x": tx, "target_y": ty, "active": edge.get("state") == "active"})
        self.nodeModel.set_items(nodes)
        self.edgeModel.set_items(edges)
        self.activityModel.set_items(snap.activity[-40:])
        self._refresh_static_models()
        self.graphChanged.emit()
        self.activityChanged.emit()

    def shutdown(self) -> None:
        self._timer.stop()
        try:
            self.event_bus.desuscribir("*", self._emit_bus_event)
        except Exception:
            pass
        self._save_preferences()

    def _emit_bus_event(self, event_name: str, data: dict) -> None:
        self._busEvent.emit(event_name, data or {})

    def _on_bus_event(self, event_name: str, data: object) -> None:
        payload = dict(data or {}) if isinstance(data, dict) else {}
        self.service.handle_bus_event(event_name, payload)
        self._update_runtime_from_event(event_name, payload)
        if event_name in {"jarvis.exito", "jarvis.error", "jarvis.voice.started"}:
            text = str(payload.get("resultado") or payload.get("mensaje") or payload.get("texto") or self._response_text)
            if text != self._response_text:
                self._response_text = text
                self.responseTextChanged.emit()
        self.refresh()


    def _emit_control_event(self, event_name: str, payload: dict) -> None:
        self.event_bus.emitir(event_name, {**payload, "source": "ui", "profile": self._voice_profile})
        self.service.activity.from_bus_event(event_name, payload)
        self.refresh()

    def _update_runtime_from_event(self, event_name: str, payload: dict) -> None:
        changed = False
        if event_name in {"audio.engine.started", "audio.preflight.completed", "audio.device.selected"}:
            self._input_device_name = str(payload.get("device_name") or payload.get("name") or payload.get("microphone_uid") or self._input_device_name)
            self._connection_status = "local"
            changed = True
        elif event_name in {"wake.model.loaded", "wake.model.changed"}:
            self._active_model = str(payload.get("model_id") or payload.get("name") or self._active_model)
            self._inference_provider = str(payload.get("backend") or payload.get("provider") or self._inference_provider)
            changed = True
        elif event_name in {"wake.detected", "wake.score"}:
            if "latency_ms" in payload:
                self._runtime_latency_ms = float(payload.get("latency_ms") or 0.0)
                changed = True
        elif event_name == "jarvis.error":
            self._connection_status = "attention"
            changed = True
        if changed:
            self.runtimeStatusChanged.emit()

    def _refresh_static_models(self) -> None:
        self.commandModel.set_items([
            {"label": "Wake Jarvis", "phrase": "Jarvis", "category": "wake", "enabled": self._wake_word_enabled, "last_used": "runtime"},
            {"label": "Quick voice check", "phrase": "Comprueba si me reconoces bien", "category": "diagnostic", "enabled": True, "last_used": "available"},
            {"label": "Improve recognition", "phrase": "Quiero mejorar tu reconocimiento", "category": "calibration", "enabled": True, "last_used": "prepared"},
            {"label": "Show memory", "phrase": "Que recuerdas de esto", "category": "memory", "enabled": True, "last_used": "available"},
        ])
        self.statusModel.set_items([
            {"label": "Microphone", "value": "muted" if self._mic_muted else "ready", "state": "warning" if self._mic_muted else "ok"},
            {"label": "Wake word", "value": "enabled" if self._wake_word_enabled else "disabled", "state": "ok" if self._wake_word_enabled else "warning"},
            {"label": "Model", "value": self._active_model, "state": "ok"},
            {"label": "Provider", "value": self._inference_provider, "state": "ok"},
            {"label": "Latency", "value": f"{self._runtime_latency_ms:.0f} ms", "state": "ok" if self._runtime_latency_ms < 250 else "warning"},
            {"label": "Runtime", "value": self._connection_status, "state": "ok" if self._connection_status == "local" else "warning"},
        ])

    def _demo_tick(self) -> None:
        phase = (self._tick // 38) % 6
        event_map = [
            ("jarvis.audio_level", {"nivel": 0.08}),
            ("wake.detected", {"probability": 0.86}),
            ("voice.started", {"nivel": 0.58}),
            ("jarvis.intencion", {"label": "Intent: open_command_center"}),
            ("jarvis.voice.started", {"texto": "Command Center listo.", "nivel": 0.64}),
            ("jarvis.voice.finished", {}),
        ]
        if self._tick % 38 == 0:
            event_name, payload = event_map[phase]
            self.service.handle_bus_event(event_name, payload)

    def _save_preferences(self) -> None:
        try:
            self.preferences_store.save(self.preferences)
        except Exception:
            pass


class WindowGeometryStore:
    """Persists widget geometry and keeps it inside visible screens."""

    def __init__(self, path: Optional[Path] = None, paths: Optional[JarvisPaths] = None) -> None:
        self.paths = paths or JarvisPaths()
        self.path = path or (self.paths.config_dir / "ui_window_geometry.json")

    def load(self, default_width: int = 420, default_height: int = 260) -> dict:
        data = {}
        if self.path.exists():
            try:
                data = json.loads(self.path.read_text(encoding="utf-8"))
            except Exception:
                data = {}
        geometry = {
            "x": int(data.get("x", 80)),
            "y": int(data.get("y", 80)),
            "width": int(data.get("width", default_width)),
            "height": int(data.get("height", default_height)),
            "mode": str(data.get("mode", "compact")),
            "screen": str(data.get("screen", "")),
        }
        return self.constrain_to_screen(geometry)

    def save(self, geometry: dict) -> Path:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(self.constrain_to_screen(geometry), ensure_ascii=False, indent=2), encoding="utf-8")
        return self.path

    def constrain_to_screen(self, geometry: dict) -> dict:
        app = QGuiApplication.instance()
        screen = app.primaryScreen() if app else None
        if not screen:
            return dict(geometry)
        avail = screen.availableGeometry()
        width = max(240, int(geometry.get("width", 420)))
        height = max(120, int(geometry.get("height", 260)))
        max_x = max(avail.x(), avail.x() + avail.width() - width)
        max_y = max(avail.y(), avail.y() + avail.height() - height)
        return {
            **geometry,
            "width": width,
            "height": height,
            "x": min(max(avail.x(), int(geometry.get("x", avail.x()))), max_x),
            "y": min(max(avail.y(), int(geometry.get("y", avail.y()))), max_y),
            "screen": screen.name(),
        }


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def _quick3d_available() -> bool:
    if os.environ.get("QT_QPA_PLATFORM", "").lower() in {"offscreen", "minimal"}:
        return False
    try:
        import PySide6.QtQuick3D  # noqa: F401
        return True
    except Exception:
        return False


def _status_text(state: str) -> str:
    return {
        "idle": "READY",
        "wake": "WAKE",
        "listening": "LISTENING",
        "understanding": "PROCESSING",
        "reasoning": "REASONING",
        "executing": "EXECUTING",
        "speaking": "SPEAKING",
        "error": "ERROR",
    }.get(state, state.upper())
