extends Control
class_name JarvisAgentView

signal command_requested(command: String, payload: Dictionary)
signal settings_requested()
signal expanded_requested()

const FIELD := preload("res://scenes/NeuralField.tscn")
const PALETTE := {
    "IDLE": ["En espera", "#749FC7"], "WAKE": ["Activando", "#749FC7"],
    "LISTENING": ["Escuchando", "#27D8FF"], "UNDERSTANDING": ["Comprendiendo", "#B48BFF"],
    "THINKING": ["Pensando", "#B48BFF"], "SPEAKING": ["Hablando", "#43DFD9"],
    "LEARNING": ["Aprendiendo", "#EEC665"], "EXECUTING": ["Ejecutando", "#42DF8B"],
    "CONFIRMATION": ["Esperando confirmación", "#F6AB59"],
    "AWAITING_REPLY": ["Esperando respuesta", "#F6AB59"], "SUCCESS": ["Completado", "#42DF8B"],
    "ERROR": ["Error", "#F26B76"], "BACKEND_DISCONNECTED": ["Desconectado", "#A7B7CA"],
}

var neural_field
var _title: Label
var _detail: Label
var _response: Label
var _route_label: Label
var _memory_label: Label
var _microphone: Label
var _input: LineEdit
var _send: Button
var _voice: Button
var _confirm: Button
var _cancel: Button
var _decision: HBoxContainer
var _demo: Label
var _history_panel: PanelContainer
var _history: RichTextLabel
var _history_lines: Array[String] = []
var _state := "BACKEND_DISCONNECTED"
var _request := ""
var _sequence := -1
var _listening := false
var _last_response := ""
var _demo_mode := false
var _reduced_motion := false
var _profile := "MEDIUM"


func _ready() -> void:
    set_anchors_and_offsets_preset(Control.PRESET_FULL_RECT)
    mouse_filter = Control.MOUSE_FILTER_IGNORE
    var background := ColorRect.new()
    background.color = Color("#070B12")
    background.mouse_filter = Control.MOUSE_FILTER_IGNORE
    add_child(background)
    background.set_anchors_and_offsets_preset(Control.PRESET_FULL_RECT)

    var margin := MarginContainer.new()
    add_child(margin)
    margin.set_anchors_and_offsets_preset(Control.PRESET_FULL_RECT)
    for side in ["left", "right"]:
        margin.add_theme_constant_override("margin_" + side, 24)
    for side in ["top", "bottom"]:
        margin.add_theme_constant_override("margin_" + side, 16)
    var flow := VBoxContainer.new()
    flow.add_theme_constant_override("separation", 9)
    margin.add_child(flow)

    var header := HBoxContainer.new()
    flow.add_child(header)
    var nameplate := _label("MI_JARVIS", 15, "#EAF1FF", HORIZONTAL_ALIGNMENT_LEFT)
    nameplate.size_flags_horizontal = Control.SIZE_EXPAND_FILL
    header.add_child(nameplate)
    _demo = _label("Demostración", 12, "#EEC665")
    _demo.hide()
    header.add_child(_demo)
    var settings := _button("Ajustes", true)
    settings.pressed.connect(func(): settings_requested.emit())
    header.add_child(settings)

    neural_field = FIELD.instantiate()
    neural_field.agent_style = true
    neural_field.custom_minimum_size = Vector2(0, 140)
    neural_field.size_flags_vertical = Control.SIZE_EXPAND_FILL
    neural_field.mouse_filter = Control.MOUSE_FILTER_IGNORE
    flow.add_child(neural_field)

    var status := VBoxContainer.new()
    status.add_theme_constant_override("separation", 4)
    flow.add_child(status)
    _title = _label("Desconectado", 26, "#EAF1FF")
    status.add_child(_title)
    _detail = _label("Esperando conexión con el núcleo local.", 14, "#A7B7CA")
    _detail.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
    _detail.max_lines_visible = 2
    status.add_child(_detail)
    _route_label = _label("", 12, "#759CB9")
    _route_label.text_overrun_behavior = TextServer.OVERRUN_TRIM_ELLIPSIS
    _route_label.hide()
    status.add_child(_route_label)
    _response = _label("", 14, "#EAF1FF")
    _response.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
    _response.max_lines_visible = 2
    _response.hide()
    status.add_child(_response)

    _decision = HBoxContainer.new()
    _decision.alignment = BoxContainer.ALIGNMENT_CENTER
    _decision.add_theme_constant_override("separation", 8)
    _cancel = _button("Cancelar")
    _confirm = _button("Confirmar", false, "#F6AB59")
    _decision.add_child(_cancel)
    _decision.add_child(_confirm)
    _cancel.pressed.connect(func(): _decide(false))
    _confirm.pressed.connect(func(): _decide(true))
    flow.add_child(_decision)
    _decision.hide()

    var composer := PanelContainer.new()
    composer.add_theme_stylebox_override("panel", _surface("#0B131F", "#354557", 7, 4))
    flow.add_child(composer)
    var compose := HBoxContainer.new()
    compose.add_theme_constant_override("separation", 5)
    composer.add_child(compose)
    _input = LineEdit.new()
    _input.placeholder_text = "Escribe una petición…"
    _input.max_length = 500
    _input.size_flags_horizontal = Control.SIZE_EXPAND_FILL
    _input.add_theme_stylebox_override("normal", _surface("#0B131F", "#0B131F", 6, 5))
    _input.add_theme_stylebox_override("read_only", _surface("#0B131F", "#0B131F", 6, 5))
    _input.add_theme_stylebox_override("focus", _focus())
    _input.add_theme_color_override("font_color", Color("#EAF1FF"))
    _input.add_theme_color_override("font_placeholder_color", Color("#A7B7CA"))
    _input.add_theme_font_size_override("font_size", 14)
    _input.text_submitted.connect(func(_value: String): _send_text())
    _input.text_changed.connect(func(value: String): _send.disabled = not _input.editable or value.strip_edges().is_empty())
    compose.add_child(_input)
    _send = _button("Enviar", true)
    _send.pressed.connect(_send_text)
    compose.add_child(_send)
    _voice = _button("Hablar", true)
    _voice.add_theme_color_override("font_color", Color("#65DFFF"))
    _voice.pressed.connect(_voice_pressed)
    compose.add_child(_voice)

    var footer := HBoxContainer.new()
    flow.add_child(footer)
    _microphone = _label("Micrófono apagado", 12, "#A7B7CA", HORIZONTAL_ALIGNMENT_LEFT)
    _microphone.size_flags_horizontal = Control.SIZE_EXPAND_FILL
    footer.add_child(_microphone)
    var activity := _button("Ver actividad", true)
    footer.add_child(activity)
    activity.pressed.connect(func():
        _history_panel.visible = not _history_panel.visible
        activity.text = "Ocultar actividad" if _history_panel.visible else "Ver actividad"
        neural_field.custom_minimum_size.y = 54 if _history_panel.visible else 140
    )

    _history_panel = PanelContainer.new()
    _history_panel.add_theme_stylebox_override("panel", _surface("#0C1420", "#293545"))
    var history_flow := VBoxContainer.new()
    _history_panel.add_child(history_flow)
    _memory_label = _label("", 12, "#A7B7CA", HORIZONTAL_ALIGNMENT_LEFT)
    _memory_label.hide()
    history_flow.add_child(_memory_label)
    _history = RichTextLabel.new()
    _history.custom_minimum_size.y = 73
    _history.add_theme_font_size_override("normal_font_size", 13)
    _history.selection_enabled = true
    _history.text = "Aún no hay actividad en esta sesión."
    history_flow.add_child(_history)
    var expanded := _button("Vista ampliada", true)
    expanded.pressed.connect(func(): expanded_requested.emit())
    history_flow.add_child(expanded)
    flow.add_child(_history_panel)
    _history_panel.hide()
    disconnected()


func set_demo(value: bool) -> void:
    _demo_mode = value
    _demo.visible = value


func disconnected() -> void:
    _sequence = -1
    _input.clear()
    apply_snapshot({"state": "BACKEND_DISCONNECTED", "detail": "Esperando conexión con el núcleo local."})
    neural_field.set_audio_intensity(0.0)
    neural_field.set_tts_intensity(0.0)


func apply_snapshot(data: Dictionary) -> void:
    var sequence := int(data.get("seq", -1))
    if sequence >= 0 and sequence <= _sequence:
        return
    _sequence = sequence
    var current := String(data.get("state", "BACKEND_DISCONNECTED"))
    var palette: Array = PALETTE.get(current, PALETTE["BACKEND_DISCONNECTED"])
    var detail := String(data.get("detail", ""))
    var response := String(data.get("response", ""))
    var ready := current != "BACKEND_DISCONNECTED" and not _demo_mode
    _title.text = palette[0]
    _title.add_theme_color_override("font_color", Color(palette[1]).lerp(Color("#EAF1FF"), 0.48))
    _detail.text = detail
    _detail.visible = not detail.is_empty()
    var route: Variant = data.get("route", [])
    _route_label.text = "  ›  ".join(route) if route is Array and route.size() >= 2 else ""
    _route_label.visible = not _route_label.text.is_empty() and current not in ["CONFIRMATION", "BACKEND_DISCONNECTED"]
    var total: Variant = data.get("memory_total")
    var available := typeof(total) in [TYPE_INT, TYPE_FLOAT]
    var count := maxi(0, int(total)) if available else 0
    neural_field.set_memory_points(count)
    neural_field.set_route_lane(clampi(int(data.get("route_lane", 0)), 0, 7))
    _memory_label.visible = available
    _memory_label.text = "%d recuerdos vigentes · %d puntos visibles" % [count, mini(count, 96)]
    _response.text = response
    _response.visible = not response.is_empty() and response != detail and current != "CONFIRMATION"
    _request = String(data.get("confirmation_id", ""))
    _listening = bool(data.get("listening_requested", false))
    var mic_open := bool(data.get("microphone_open", false))
    var voice := bool(data.get("voice_enabled", false))
    var speaking := current == "SPEAKING"
    var busy := bool(data.get("busy", false)) or speaking
    var can_decide := ready and not busy and not _request.is_empty()
    _decision.visible = current == "CONFIRMATION"
    _confirm.disabled = not can_decide
    _cancel.disabled = not can_decide
    _input.editable = ready and not busy and _request.is_empty()
    _send.disabled = not _input.editable or _input.text.strip_edges().is_empty()
    _voice.text = "Detener" if _listening or speaking else "Hablar"
    _voice.disabled = not ready or (not speaking and (not voice or (busy and not _listening) or not _request.is_empty()))
    _microphone.text = ("Micrófono simulado" if _demo_mode else "Micrófono activo") if mic_open else "Micrófono apagado"
    if ready and not voice:
        _microphone.text = "Voz deshabilitada"
    _microphone.add_theme_color_override("font_color", Color("#37D6FF" if mic_open else "#A7B7CA"))
    if not mic_open:
        neural_field.set_audio_intensity(0.0)
    if not speaking:
        neural_field.set_tts_intensity(0.0)
    if current != _state and current != "IDLE" and current != "BACKEND_DISCONNECTED":
        _append_activity(_title.text + (" · " + detail if not detail.is_empty() else ""))
    if not response.is_empty() and response != detail and response != _last_response:
        _append_activity(response)
    _last_response = response
    _state = current
    neural_field.set_agent_state(current)


func apply_settings(settings: Dictionary) -> void:
    _reduced_motion = bool(settings.get("reduced_motion", false))
    _profile = String(settings.get("neural_density", "MEDIUM"))
    neural_field.apply_visual_settings(settings)


func frame_budget() -> int:
    if _state == "BACKEND_DISCONNECTED" or _reduced_motion:
        return 20
    return 60 if _profile == "HIGH" else 20 if _profile == "LOW" else 30


func _append_activity(value: String) -> void:
    if value.is_empty():
        return
    _history_lines.append(value.left(600))
    if _history_lines.size() > 24:
        _history_lines.pop_front()
    _history.text = "\n".join(_history_lines)
    _history.scroll_to_line(_history.get_line_count() - 1)


func _send_text() -> void:
    var value := _input.text.strip_edges()
    if _send.disabled or value.is_empty():
        return
    _input.clear()
    command_requested.emit("agent_input", {"text": value})


func _voice_pressed() -> void:
    command_requested.emit("agent_stop" if _listening or _state == "SPEAKING" else "agent_listen", {})


func _decide(confirmed: bool) -> void:
    if _request.is_empty() or _confirm.disabled:
        return
    _confirm.disabled = true
    _cancel.disabled = true
    command_requested.emit("agent_decide", {"id": _request, "confirmed": confirmed})


func _label(value: String, size_px: int, color: String, align := HORIZONTAL_ALIGNMENT_CENTER) -> Label:
    var label := Label.new()
    label.text = value
    label.horizontal_alignment = align
    label.add_theme_font_size_override("font_size", size_px)
    label.add_theme_color_override("font_color", Color(color))
    return label


func _button(value: String, quiet := false, accent := "#293545") -> Button:
    var button := Button.new()
    button.text = value
    button.custom_minimum_size.y = 31 if quiet else 38
    button.mouse_default_cursor_shape = Control.CURSOR_POINTING_HAND
    button.add_theme_font_size_override("font_size", 13)
    button.add_theme_color_override("font_color", Color("#B7C8DC" if quiet else "#EAF1FF"))
    button.add_theme_color_override("font_disabled_color", Color("#8494A9"))
    button.add_theme_stylebox_override("normal", _surface("#070B12" if quiet else "#101D2A", "#070B12" if quiet else accent))
    button.add_theme_stylebox_override("hover", _surface("#142436", "#526981"))
    button.add_theme_stylebox_override("pressed", _surface("#20374A", "#37D6FF"))
    button.add_theme_stylebox_override("disabled", _surface("#0A111B", "#212B39"))
    button.add_theme_stylebox_override("focus", _focus())
    return button


func _focus() -> StyleBoxFlat:
    var focus := _surface("#070B12", "#37D6FF")
    focus.draw_center = false
    focus.set_border_width_all(2)
    return focus


func _surface(background: String, border: String, horizontal := 10, vertical := 5) -> StyleBoxFlat:
    var box := StyleBoxFlat.new()
    box.bg_color = Color(background)
    box.border_color = Color(border)
    box.set_border_width_all(1)
    box.set_corner_radius_all(9)
    box.content_margin_left = horizontal
    box.content_margin_right = horizontal
    box.content_margin_top = vertical
    box.content_margin_bottom = vertical
    return box
