"""Servicio reusable para la futura UI inmersiva JARVIS."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from eventos.bus import EventBus, Eventos, bus as default_bus
from nucleo.ui.activity import ActivityStream
from nucleo.ui.graph import GraphLayoutEngine, GraphModel, JarvisGraphController
from nucleo.ui.reactive import AudioReactiveController, AudioReactiveParameters
from nucleo.ui.themes import ThemeManager
from nucleo.ui.transitions import CoreVisualState, StateTransitionController


@dataclass
class UiRuntimeSnapshot:
    core: dict
    audio: dict
    graph: dict
    activity: list[dict]
    theme: dict
    layout_mode: str
    quality: dict
    reduced_motion: bool


class ImmersiveUiService:
    """Orquesta estado visual observable sin depender de un renderer concreto."""

    def __init__(
        self,
        *,
        event_bus: EventBus = default_bus,
        audio_params: Optional[AudioReactiveParameters] = None,
        reduced_motion: bool = False,
    ) -> None:
        self.bus = event_bus
        self.audio = AudioReactiveController(audio_params)
        self.transitions = StateTransitionController()
        self.graph = JarvisGraphController(GraphModel.system_graph())
        self.layout_engine = GraphLayoutEngine()
        self.activity = ActivityStream()
        self.themes = ThemeManager()
        self.layout_mode = "system_flow"
        self.reduced_motion = reduced_motion
        self._subscribed = False

    def start_event_bridge(self) -> None:
        if self._subscribed:
            return
        self.bus.suscribir("*", self.handle_bus_event)
        self._subscribed = True

    def stop_event_bridge(self) -> None:
        if not self._subscribed:
            return
        self.bus.desuscribir("*", self.handle_bus_event)
        self._subscribed = False

    def handle_bus_event(self, event_name: str, data: Optional[dict] = None) -> None:
        data = data or {}
        self.activity.from_bus_event(event_name, data)
        self.graph.handle_event(event_name, data)
        self._update_core_state(event_name, data)
        self._update_audio_reactivity(event_name, data)

    def set_theme(self, name: str) -> dict:
        theme = self.themes.set_theme(name)
        self.bus.emitir(Eventos.CAMBIO_TEMA, {"nombre_tema": theme.name})
        return theme.__dict__

    def set_quality_preset(self, name: str) -> dict:
        return self.themes.set_preset(name).__dict__

    def set_reduced_motion(self, enabled: bool) -> None:
        self.reduced_motion = bool(enabled)

    def search_graph(self, query: str) -> list[dict]:
        return [node.__dict__ for node in self.graph.model.search(query)]

    def select_graph_node(self, node_id: Optional[str]) -> Optional[dict]:
        node = self.graph.model.select_node(node_id)
        return node.__dict__ if node else None

    def apply_graph_filters(self, filters: list[str]) -> None:
        self.graph.model.apply_filters(filters)

    def snapshot(self, *, zoom: float = 1.0) -> UiRuntimeSnapshot:
        self.layout_engine.layout(self.graph.model, self.layout_mode)
        return UiRuntimeSnapshot(
            core=self.transitions.snapshot(),
            audio={
                "snapshot": self.audio.last_snapshot.__dict__,
                "visual": self.audio.visual_parameters(),
            },
            graph=self.graph.model.snapshot(zoom=zoom),
            activity=[event.__dict__ for event in self.activity.list(limit=80)],
            theme=self.themes.preview(),
            layout_mode=self.layout_mode,
            quality=self.themes.active_preset.__dict__,
            reduced_motion=self.reduced_motion,
        )

    def _update_core_state(self, event_name: str, data: dict) -> None:
        mapping = {
            "wake.detected": CoreVisualState.WAKE,
            "voice.started": CoreVisualState.LISTENING,
            "voice.ended": CoreVisualState.UNDERSTANDING,
            "jarvis.procesando": CoreVisualState.UNDERSTANDING,
            "jarvis.intencion": CoreVisualState.REASONING,
            "jarvis.ejecutando": CoreVisualState.EXECUTING,
            "jarvis.voice.started": CoreVisualState.SPEAKING,
            "jarvis.voice.finished": CoreVisualState.IDLE,
            "jarvis.exito": CoreVisualState.IDLE,
            "jarvis.error": CoreVisualState.ERROR,
        }
        target = mapping.get(event_name)
        if target:
            duration = 80 if self.reduced_motion else 320
            self.transitions.set_state(target, duration_ms=duration)

    def _update_audio_reactivity(self, event_name: str, data: dict) -> None:
        if event_name == Eventos.AUDIO_LEVEL:
            self.audio.update(level=float(data.get("nivel", 0.0) or 0.0), source="microphone")
        elif event_name in {"voice.started", Eventos.VOICE_STARTED}:
            self.audio.update(level=float(data.get("nivel", 0.35) or 0.35), vad_active=True, source="microphone")
        elif event_name == Eventos.VOICE_FINISHED:
            self.audio.update(level=0.0, source="tts")
        elif event_name == "wake.score":
            self.audio.update(wake_score=float(data.get("score", data.get("probability", 0.0)) or 0.0), source="wake")
        elif event_name == "tts.amplitude":
            self.audio.update(tts_amplitude=float(data.get("amplitude", 0.0) or 0.0), source="tts")
