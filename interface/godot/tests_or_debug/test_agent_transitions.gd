extends SceneTree

const AgentScene := preload("res://scenes/AgentView.tscn")
const Reactive := preload("res://scripts/audio_reactive.gd")

func _initialize() -> void:
    run.call_deferred()

func run() -> void:
    var view = AgentScene.instantiate()
    root.add_child(view)
    var envelope := Reactive.new()
    root.add_child(envelope)
    var checks := [
        view._voice.disabled and not view._input.editable,
        view._state == "BACKEND_DISCONNECTED",
    ]
    view.apply_snapshot({"seq": 1, "state": "LISTENING", "microphone_open": true,
        "listening_requested": true, "busy": true, "voice_enabled": true})
    checks.append(view._microphone.text == "Micrófono activo" and view._voice.text == "Detener")
    view.apply_snapshot({"seq": 3, "state": "CONFIRMATION", "confirmation_id": "turn-1"})
    view.apply_snapshot({"seq": 2, "state": "EXECUTING"})
    checks.append(view._decision.visible and not view._confirm.disabled and not view._input.editable)
    var decisions := []
    view.command_requested.connect(func(command, payload): decisions.append([command, payload]))
    view._decide(false)
    view._decide(true)
    checks.append(decisions.size() == 1 and decisions[0] == ["agent_decide", {"id": "turn-1", "confirmed": false}])
    view.disconnected()
    checks.append(not view._decision.visible and view._request.is_empty() and view._voice.disabled)
    view.apply_snapshot({"seq": 4, "state": "IDLE", "voice_enabled": true})
    checks.append(view._input.editable and not view._voice.disabled)
    view.apply_snapshot({"seq": 5, "state": "LISTENING", "microphone_open": true, "memory_total": 120})
    view.neural_field.set_audio_intensity(0.85)
    checks.append(view.neural_field._memory_points == 96)
    view.apply_snapshot({"seq": 6, "state": "SPEAKING", "memory_total": 4,
        "route": ["Texto", "Cálculo local"], "route_lane": 2})
    view.neural_field.set_tts_intensity(0.60)
    checks.append(view.neural_field.audio_intensity == 0.0 and view.neural_field.tts_intensity == 0.60)
    checks.append(view.neural_field._memory_points == 4 and view._route_label.visible)
    view.apply_settings({"neural_density": "HIGH", "reduced_motion": true})
    checks.append(view.neural_field.reduced_motion and view.frame_budget() == 20)

    envelope.set_level(0.009)
    envelope._process(0.04)
    checks.append(envelope.intensity == 0.0)
    envelope.set_level(2.0)
    envelope._process(0.05)
    checks.append(envelope.intensity > 0.0 and envelope.intensity <= 1.0)
    envelope._process(0.19)
    checks.append(envelope.target_intensity == 0.0)
    envelope.reset()
    checks.append(envelope.intensity == 0.0)
    if checks.has(false):
        push_error("Neural Core transition checks failed: " + str(checks))
        quit(1)
        return
    print("NEURAL_AGENT_TRANSITIONS_OK=" + str(checks.size()))
    quit()
