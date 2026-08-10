extends PanelContainer
class_name JarvisWidgetController

signal settings_requested()
signal expand_requested()
signal close_requested()
signal talk_requested()
signal hide_requested()
signal show_requested()
signal restart_requested()
signal exit_requested()
signal set_setting_requested(key: String, value)

var neural_field
var status_dot: Label
var title_label: Label
var state_label: Label
var hint_label: Label
var response_label: Label
var waveform: Control
var separator: HSeparator
var user_label: Label
var user_text: Label
var intent_label: Label
var intent_text: Label
var action_label: Label
var action_text: Label
var interaction_box: VBoxContainer
var presence_box: MarginContainer
var state_box: VBoxContainer
var voice_box: VBoxContainer
var talk_button: Button
var menu: PopupMenu
var panel_style: StyleBoxFlat
var _audio_intensity := 0.0
var _tts_intensity := 0.0
var _state := "BACKEND_DISCONNECTED"
var _state_label := "DESCONECTADO"
var _mic_muted := false
var _wake_enabled := true
var _settings := {}
var _activity := {}

func _ready() -> void:
    custom_minimum_size = Vector2(300, 520)
    _apply_panel_style(Color.html("#00E5FF"))
    _build_ui()
    _build_menu()

func apply_responsive_layout(window_size: Vector2i) -> void:
    if not neural_field:
        return
    var w := window_size.x
    var h := window_size.y
    if w < 340:
        neural_field.custom_minimum_size = Vector2(220, min(200, h / 3))
    elif w < 440:
        neural_field.custom_minimum_size = Vector2(260, min(240, h / 3))
    else:
        neural_field.custom_minimum_size = Vector2(288, min(280, h / 3))

func apply_snapshot(snapshot: Dictionary) -> void:
    _state = String(snapshot.get("state", _state))
    _state_label = String(snapshot.get("state_label", _estado_visible(_state)))
    _mic_muted = bool(snapshot.get("mic_muted", _mic_muted))
    _wake_enabled = bool(snapshot.get("wake_enabled", _wake_enabled))
    _settings = snapshot.get("settings", _settings)
    
    var visible_state := "ERROR" if _mic_muted else _state
    if neural_field:
        neural_field.set_agent_state(visible_state)
    
    state_label.text = "● " + ("MICRÓFONO SILENCIADO" if _mic_muted else _state_label)
    
    # Textos de estado y sugerencia
    var show_inter := bool(snapshot.get("show_interaction", false))
    if _state in ["AWAITING_REPLY", "ESPERANDO_RESPUESTA"]:
        hint_label.text = "Esperando tu respuesta... (di 'sí', 'no' o responde)"
        hint_label.visible = true
        talk_button.text = "🎙 RESPONDER"
        talk_button.disabled = false
    elif _state == "LISTENING":
        hint_label.text = "Escuchando tu petición..."
        hint_label.visible = not show_inter
        talk_button.text = "🎙 ESCUCHANDO"
        talk_button.disabled = false
    else:
        hint_label.text = "Di “Jarvis” o pulsa HABLAR" if _wake_enabled else "Pulsa HABLAR para activar JARVIS"
        hint_label.visible = not show_inter
        talk_button.text = "🎙 HABLAR"
        talk_button.disabled = _state in ["UNDERSTANDING", "THINKING", "EXECUTING"]
    
    # Respuesta final breve
    var resp := String(snapshot.get("response_text", "")).strip_edges()
    if resp != "" and _state in ["IDLE", "SUCCESS", "SPEAKING", "AWAITING_REPLY"]:
        response_label.text = _short_text(resp, 90)
        response_label.visible = true
    else:
        response_label.text = ""
        response_label.visible = false
        
    _set_interaction(snapshot)
    _update_waveform_visibility()
    _apply_panel_style(_state_color(_state))

func apply_settings(settings: Dictionary) -> void:
    _settings = settings
    self.modulate.a = clamp(float(settings.get("widget_opacity", 0.90)), 0.35, 1.0)
    if neural_field:
        neural_field.apply_visual_settings(settings)

func apply_activity_state(activity: Dictionary) -> void:
    _activity = activity
    if neural_field:
        neural_field.set_activity_state(activity)

func set_audio_intensity(value: float) -> void:
    _audio_intensity = clamp(value, 0.0, 1.0)
    if neural_field:
        neural_field.set_audio_intensity(_audio_intensity)
    _update_waveform_visibility()
    if waveform and waveform.visible:
        waveform.queue_redraw()

func set_tts_intensity(value: float) -> void:
    _tts_intensity = clamp(value, 0.0, 1.0)
    if neural_field:
        neural_field.set_tts_intensity(_tts_intensity)
    _update_waveform_visibility()
    if waveform and waveform.visible:
        waveform.queue_redraw()

func _gui_input(event: InputEvent) -> void:
    if event is InputEventMouseButton and event.button_index == MOUSE_BUTTON_RIGHT and event.pressed:
        menu.position = get_screen_position() + event.position
        menu.popup()

func _build_ui() -> void:
    # Contenedor exterior con márgenes balanceados (16-18px)
    var outer := MarginContainer.new()
    outer.add_theme_constant_override("margin_left", 16)
    outer.add_theme_constant_override("margin_top", 14)
    outer.add_theme_constant_override("margin_right", 16)
    outer.add_theme_constant_override("margin_bottom", 16)
    add_child(outer)

    # Raíz vertical limpia con separación de 8-10px
    var root := VBoxContainer.new()
    root.size_flags_horizontal = Control.SIZE_EXPAND_FILL
    root.size_flags_vertical = Control.SIZE_EXPAND_FILL
    root.add_theme_constant_override("separation", 8)
    outer.add_child(root)

    # ── 1. HEADER AREA (44–52 px) ─────────────────────────────────────────────
    var header := HBoxContainer.new()
    header.custom_minimum_size = Vector2(0, 44)
    header.add_theme_constant_override("separation", 8)
    root.add_child(header)

    status_dot = Label.new()
    status_dot.text = "●"
    status_dot.add_theme_color_override("font_color", Color.html("#00E5FF"))
    status_dot.add_theme_font_size_override("font_size", 14)
    header.add_child(status_dot)

    title_label = Label.new()
    title_label.text = "JARVIS"
    title_label.size_flags_horizontal = Control.SIZE_EXPAND_FILL
    title_label.add_theme_font_size_override("font_size", 20)
    title_label.add_theme_color_override("font_color", Color.html("#EAF6FF"))
    header.add_child(title_label)

    var settings_button := _header_button("⚙", "Configuración")
    settings_button.pressed.connect(func(): settings_requested.emit())
    header.add_child(settings_button)

    var expand_button := _header_button("⛶", "Expandir")
    expand_button.pressed.connect(func(): expand_requested.emit())
    header.add_child(expand_button)

    var close_button := _header_button("✕", "Cerrar")
    close_button.pressed.connect(func(): close_requested.emit())
    header.add_child(close_button)

    # ── 2. PRESENCE AREA (NeuralField, 38–45% alto útil, EXPAND_FILL) ────────
    presence_box = MarginContainer.new()
    presence_box.size_flags_horizontal = Control.SIZE_EXPAND_FILL
    presence_box.size_flags_vertical = Control.SIZE_EXPAND_FILL
    presence_box.add_theme_constant_override("margin_left", 4)
    presence_box.add_theme_constant_override("margin_top", 4)
    presence_box.add_theme_constant_override("margin_right", 4)
    presence_box.add_theme_constant_override("margin_bottom", 4)
    root.add_child(presence_box)

    var field_scene := load("res://scenes/NeuralField.tscn")
    neural_field = field_scene.instantiate()
    neural_field.custom_minimum_size = Vector2(260, 240)
    neural_field.size_flags_horizontal = Control.SIZE_EXPAND_FILL
    neural_field.size_flags_vertical = Control.SIZE_EXPAND_FILL
    presence_box.add_child(neural_field)

    # ── 3. STATE AREA (Cercano al NeuralField, separación 4px) ────────────────
    state_box = VBoxContainer.new()
    state_box.add_theme_constant_override("separation", 4)
    root.add_child(state_box)

    state_label = Label.new()
    state_label.horizontal_alignment = HORIZONTAL_ALIGNMENT_CENTER
    state_label.text = "● EN ESPERA"
    state_label.add_theme_font_size_override("font_size", 14)
    state_label.add_theme_color_override("font_color", Color.html("#00E5FF"))
    state_box.add_child(state_label)

    hint_label = Label.new()
    hint_label.horizontal_alignment = HORIZONTAL_ALIGNMENT_CENTER
    hint_label.text = "Di “Jarvis” o pulsa HABLAR"
    hint_label.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
    hint_label.add_theme_font_size_override("font_size", 12)
    hint_label.add_theme_color_override("font_color", Color.html("#89A6C6"))
    state_box.add_child(hint_label)

    response_label = Label.new()
    response_label.horizontal_alignment = HORIZONTAL_ALIGNMENT_CENTER
    response_label.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
    response_label.add_theme_font_size_override("font_size", 12)
    response_label.add_theme_color_override("font_color", Color.html("#EAF6FF"))
    response_label.visible = false
    state_box.add_child(response_label)

    # ── 4. INTERACTION AREA (Colapsable en idle, altura 0 si inactivo) ────────
    interaction_box = VBoxContainer.new()
    interaction_box.add_theme_constant_override("separation", 4)
    interaction_box.visible = false
    root.add_child(interaction_box)

    user_label = _section_label("USUARIO")
    user_text = _value_label()
    intent_label = _section_label("INTENCIÓN")
    intent_text = _value_label()
    action_label = _section_label("ACCIÓN")
    action_text = _value_label()
    for child in [user_label, user_text, intent_label, intent_text, action_label, action_text]:
        interaction_box.add_child(child)

    # ── 5. VOICE AREA (Waveform contextual + Botón Hablar) ───────────────────
    voice_box = VBoxContainer.new()
    voice_box.add_theme_constant_override("separation", 6)
    root.add_child(voice_box)

    waveform = Control.new()
    waveform.custom_minimum_size = Vector2(0, 36)
    waveform.visible = false
    waveform.draw.connect(_draw_waveform.bind(waveform))
    voice_box.add_child(waveform)

    talk_button = Button.new()
    talk_button.text = "🎙 HABLAR"
    talk_button.tooltip_text = "Hablar con JARVIS"
    talk_button.custom_minimum_size = Vector2(0, 46)
    talk_button.focus_mode = Control.FOCUS_NONE
    talk_button.pressed.connect(func(): talk_requested.emit())
    voice_box.add_child(talk_button)

func _build_menu() -> void:
    menu = PopupMenu.new()
    add_child(menu)
    var labels := ["Mostrar", "Configuración", "Ocultar", "Siempre visible", "Reiniciar interfaz", "Salir de JARVIS"]
    for i in labels.size():
        menu.add_item(labels[i], i)
    menu.id_pressed.connect(_on_menu_item)

func _on_menu_item(id: int) -> void:
    match id:
        0: show_requested.emit()
        1: settings_requested.emit()
        2: hide_requested.emit()
        3: set_setting_requested.emit("always_on_top", not bool(_settings.get("always_on_top", false)))
        4: restart_requested.emit()
        5: exit_requested.emit()

func _set_interaction(snapshot: Dictionary) -> void:
    var show := bool(snapshot.get("show_interaction", false))
    user_text.text = _short_text(String(snapshot.get("user_text", "")), 78)
    intent_text.text = _short_text(String(snapshot.get("intent_text", "")), 64)
    action_text.text = _short_text(String(snapshot.get("action_text", "")), 78)
    user_label.visible = user_text.text != ""
    user_text.visible = user_text.text != ""
    intent_label.visible = intent_text.text != ""
    intent_text.visible = intent_text.text != ""
    action_label.visible = action_text.text != ""
    action_text.visible = action_text.text != ""
    
    var has_data := user_text.visible or intent_text.visible or action_text.visible
    interaction_box.visible = show and has_data

func _header_button(text_value: String, tip: String) -> Button:
    var b := Button.new()
    b.text = text_value
    b.tooltip_text = tip
    b.custom_minimum_size = Vector2(32, 30)
    b.focus_mode = Control.FOCUS_NONE
    return b

func _section_label(text_value: String) -> Label:
    var l := Label.new()
    l.text = text_value
    l.add_theme_font_size_override("font_size", 10)
    l.add_theme_color_override("font_color", Color.html("#7290AD"))
    return l

func _value_label() -> Label:
    var l := Label.new()
    l.text = ""
    l.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
    l.add_theme_font_size_override("font_size", 12)
    l.add_theme_color_override("font_color", Color.html("#EAF6FF"))
    return l

func get_waveform_length() -> int:
    return 96

func _update_waveform_visibility() -> void:
    if not waveform:
        return
    var should_show := _state in ["LISTENING", "SPEAKING", "AWAITING_REPLY"] or _audio_intensity > 0.03 or _tts_intensity > 0.03
    waveform.visible = should_show

func _draw_waveform(control: Control) -> void:
    var w := control.size.x
    var h := control.size.y
    var mid := h * 0.5
    var points := PackedVector2Array()
    var combined: float = max(_audio_intensity, _tts_intensity * 0.85)
    for i in 96:
        var x: float = (float(i) / 95.0) * w
        var amp: float = (0.05 + combined * 0.70) * sin(float(i) * 0.42 + Time.get_ticks_msec() * 0.006)
        points.append(Vector2(x, mid + amp * mid))
    control.draw_polyline(points, Color.html("#00E5FF"), 1.35, true)
    if _tts_intensity > 0.02:
        control.draw_polyline(points, Color.html("#8257FF"), 0.85, true)

func _apply_panel_style(border_color: Color) -> void:
    if panel_style == null:
        panel_style = StyleBoxFlat.new()
        panel_style.bg_color = Color(0.015, 0.022, 0.034, 0.92)
        panel_style.border_width_left = 1
        panel_style.border_width_top = 1
        panel_style.border_width_right = 1
        panel_style.border_width_bottom = 1
        panel_style.corner_radius_top_left = 12
        panel_style.corner_radius_top_right = 12
        panel_style.corner_radius_bottom_left = 12
        panel_style.corner_radius_bottom_right = 12
        add_theme_stylebox_override("panel", panel_style)
    panel_style.border_color = Color(border_color.r, border_color.g, border_color.b, 0.28)

func _short_text(value: String, limit: int) -> String:
    if value.length() <= limit:
        return value
    return value.left(max(0, limit - 1)) + "…"

func _estado_visible(value: String) -> String:
    match value:
        "IDLE": return "EN ESPERA"
        "WAKE": return "ACTIVADO"
        "LISTENING": return "ESCUCHANDO"
        "UNDERSTANDING": return "COMPRENDIENDO"
        "THINKING": return "PENSANDO"
        "AWAITING_REPLY", "ESPERANDO_RESPUESTA": return "ESPERANDO RESPUESTA"
        "EXECUTING": return "EJECUTANDO"
        "SPEAKING": return "HABLANDO"
        "SUCCESS": return "COMPLETADO"
        "ERROR": return "ERROR"
        _: return "DESCONECTADO"

func _state_color(value: String) -> Color:
    match value:
        "WAKE": return Color.html("#00E5FF")
        "LISTENING": return Color.html("#00E5FF")
        "UNDERSTANDING": return Color.html("#008CFF")
        "THINKING": return Color.html("#8257FF")
        "AWAITING_REPLY", "ESPERANDO_RESPUESTA": return Color.html("#00E5FF")
        "EXECUTING": return Color.html("#FFB000")
        "SPEAKING": return Color.html("#8257FF")
        "SUCCESS": return Color.html("#00E88F")
        "ERROR": return Color.html("#FF355D")
        "BACKEND_DISCONNECTED": return Color.html("#7290AD")
        _: return Color.html("#0044FF")
