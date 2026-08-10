from __future__ import annotations

import math

import pytest


def test_audio_reactive_controller_attack_release_and_visual_params():
    from nucleo.ui import AudioReactiveController, AudioReactiveParameters

    controller = AudioReactiveController(AudioReactiveParameters(attack_ms=20, release_ms=200, sensitivity=2.0, noise_gate=0.01))
    low = controller.update(rms=0.005, timestamp=0.0)
    high = controller.update(rms=0.4, vad_active=True, timestamp=0.05)
    falling = controller.update(rms=0.0, timestamp=0.10)

    assert low.intensity == pytest.approx(0.0)
    assert high.intensity > 0.0
    assert falling.intensity < high.intensity
    assert falling.intensity > 0.0
    visual = controller.visual_parameters()
    assert 1.0 <= visual["core_scale"] <= 1.18
    assert 0.0 <= visual["particle_energy"] <= 1.0


def test_tts_reactive_input_uses_tts_source():
    from nucleo.ui import AudioReactiveController

    controller = AudioReactiveController()
    snap = controller.update(tts_amplitude=0.5, source="tts", timestamp=1.0)

    assert snap.source == "tts"
    assert snap.intensity > 0.0


def test_core_state_transitions_are_centralized():
    from nucleo.ui import CoreVisualState, StateTransitionController

    now = [0.0]
    controller = StateTransitionController(now=lambda: now[0])
    controller.set_state(CoreVisualState.LISTENING, duration_ms=1000)
    now[0] = 0.5
    snap = controller.snapshot()

    assert snap["state"] == "listening"
    assert 0.0 < snap["progress"] < 1.0
    assert snap["parameters"]["waveform"] > 0.0


def test_graph_model_system_nodes_edges_selection_search_and_filters():
    from nucleo.ui import GraphModel

    graph = GraphModel.system_graph()
    assert "microphone" in graph.nodes
    assert "desktop" in graph.nodes
    selected = graph.select_node("audio_engine")
    assert selected.label == "AudioEngine"
    assert "ring_buffer" in graph.neighborhood("audio_engine")
    assert graph.search("voice") == []
    assert graph.search("wake")[0].id == "wake"

    graph.apply_filters(["audio"])
    snapshot = graph.snapshot()
    assert all(node["cluster"] == "audio" for node in snapshot["nodes"])
    assert all(edge["visible"] for edge in snapshot["edges"])


def test_graph_layout_engine_produces_finite_positions():
    from nucleo.ui import GraphLayoutEngine, GraphModel

    graph = GraphModel.system_graph()
    engine = GraphLayoutEngine()
    for mode in ("system_flow", "radial", "force"):
        engine.layout(graph, mode=mode, width=800, height=600, iterations=5)
        assert all(math.isfinite(node.x) and math.isfinite(node.y) for node in graph.nodes.values())


def test_graph_event_updates_and_edge_pulses():
    from nucleo.ui import GraphNodeState, JarvisGraphController

    controller = JarvisGraphController()
    controller.handle_event("wake.detected", {"score": 0.9})

    assert controller.model.nodes["wake"].state == GraphNodeState.ACTIVE
    assert any(edge.last_pulse > 0.0 for edge in controller.model.edges if edge.source == "wake" or edge.target == "wake")


def test_activity_stream_records_observable_events_only():
    from nucleo.ui import ActivityStream

    stream = ActivityStream(capacity=2)
    stream.from_bus_event("memory.retrieved", {"label": "Preference: Linux"})
    stream.from_bus_event("jarvis.error", {"mensaje": "boom"})

    events = stream.list()
    assert events[0].source == "Memory"
    assert events[1].status == "error"
    assert "thought" not in events[0].label.lower()


def test_theme_live_change_custom_contrast_and_presets():
    from nucleo.ui import ThemeManager

    manager = ThemeManager()
    assert "NEURAL BLUE" in manager.list_themes()
    assert manager.set_theme("ice").name == "ICE"
    assert manager.set_preset("Performance").target_fps == 30
    custom = manager.set_custom_theme(primary="#00B8D4", accent="#7C3AED", core="#06B6D4", background="#020617", graph="#2563EB")
    assert custom.name == "CUSTOM"
    assert manager.preview()["contrast_ok"] is True


def test_settings_search_and_ui_persistence(tmp_path):
    from nucleo.ui.settings import SettingsSearchIndex, UiPreferences, UiPreferencesStore

    index = SettingsSearchIndex()
    assert index.search("micrófono")[0].key == "audio_sensitivity"
    assert index.search("GPU")

    store = UiPreferencesStore(path=tmp_path / "ui.json")
    saved_path = store.save(UiPreferences(theme="ICE", quality="Minimal", reduced_motion=True, graph_filters=["audio"]))
    loaded = store.load()

    assert saved_path.exists()
    assert loaded.theme == "ICE"
    assert loaded.quality == "Minimal"
    assert loaded.reduced_motion is True
    assert loaded.graph_filters == ["audio"]


def test_immersive_ui_service_eventbus_bridge_updates_all_models():
    from eventos.bus import EventBus
    from nucleo.ui import ImmersiveUiService

    local_bus = EventBus()
    service = ImmersiveUiService(event_bus=local_bus)
    service.start_event_bridge()
    local_bus.emitir("wake.detected", {"probability": 0.8})
    local_bus.emitir("jarvis.voice.started", {"nivel": 0.4})

    snap = service.snapshot()
    assert snap.core["state"] == "speaking"
    assert snap.graph["nodes"]
    assert any(event["type"] == "wake.detected" for event in snap.activity)
    assert snap.audio["visual"]["halo_intensity"] > 0.15

    service.stop_event_bridge()


def test_reduced_motion_shortens_transitions_and_no_audio_or_cuda_startup(monkeypatch):
    import sys
    from eventos.bus import EventBus
    from nucleo.ui import ImmersiveUiService

    imported_before = set(sys.modules)
    service = ImmersiveUiService(event_bus=EventBus(), reduced_motion=True)
    service.handle_bus_event("wake.detected", {})
    snap = service.snapshot()

    imported_after = set(sys.modules)
    assert snap.reduced_motion is True
    assert "nucleo.audio.engine" not in (imported_after - imported_before)
    assert "onnxruntime" not in (imported_after - imported_before)


def test_no_second_microphone_or_training_side_effects(monkeypatch):
    from eventos.bus import EventBus
    from nucleo.ui import ImmersiveUiService

    local_bus = EventBus()
    service = ImmersiveUiService(event_bus=local_bus)
    service.handle_bus_event("jarvis.audio_level", {"nivel": 0.2})
    service.handle_bus_event("tts.amplitude", {"amplitude": 0.3})

    snapshot = service.snapshot()
    assert snapshot.audio["snapshot"]["source"] == "tts"
    assert snapshot.theme["preset"]["name"] == "Balanced"
    # This service is UI-only: no dataset/training/model promotion APIs exist here.
    assert not hasattr(service, "fit")
    assert not hasattr(service, "promote_model")
    assert not hasattr(service, "set_active_model")


def test_memory_graph_uses_only_supplied_real_relations():
    from nucleo.ui import GraphModel

    graph = GraphModel.memory_graph([
        {"source": "Victor", "relation": "project", "target": "JARVIS", "source_kind": "person", "target_kind": "project"}
    ])

    assert len(graph.nodes) == 2
    assert len(graph.edges) == 1
    assert graph.edges[0].label == "project"
    assert not graph.search("Linux")


def test_context_graph_is_small_and_observable():
    from nucleo.ui import GraphModel

    graph = GraphModel.context_graph({
        "current_task": "JARVIS UI",
        "active_application": "Terminal",
        "current_intent": "improve_ui",
        "memory": ["project:JARVIS"],
    })

    assert "context:current_task" in graph.nodes
    assert graph.search("Terminal")
    assert len(graph.nodes) == 4
