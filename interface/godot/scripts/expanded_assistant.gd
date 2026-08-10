extends PanelContainer
class_name JarvisExpandedAssistant

signal collapse_requested()
signal command_requested(command: String, payload: Dictionary)

var state_label: Label
var current_section_label: Label
var status_grid: GridContainer
var status_labels: Array[Label] = []
var activity_list: VBoxContainer
var content_area: VBoxContainer
var columns: HBoxContainer
var sidebar: VBoxContainer
var right_panel: VBoxContainer
var scroll_area: ScrollContainer
var neural_field
var _snapshot := {}
var _settings := {}
var _catalog: Array = []
var _activity := {}
var _section := "Voz"
var _section_dirty := true      # re-renderizar sólo cuando cambió algo relevante
var panel_style: StyleBoxFlat

func _ready() -> void:
    visible = false
    custom_minimum_size = Vector2(560, 520)
    _apply_style()
    _build_ui()

func mostrar_seccion(section: String) -> void:
    var normalized := section.capitalize()
    if ["Voz", "Comandos", "Memoria", "Apariencia", "General"].has(normalized):
        _set_section(normalized)

func apply_snapshot(snapshot: Dictionary) -> void:
    _snapshot = snapshot
    if state_label:
        state_label.text = String(snapshot.get("state_label", "DESCONECTADO"))
    if neural_field:
        neural_field.set_agent_state(String(snapshot.get("state", "BACKEND_DISCONNECTED")))
    _refresh_status()

func apply_settings(settings: Dictionary) -> void:
    var changed := (settings != _settings)
    _settings = settings
    if neural_field:
        neural_field.apply_visual_settings(settings)
    if changed:
        _section_dirty = true
        _render_section()

func apply_activity_state(activity: Dictionary) -> void:
    _activity = activity
    if neural_field:
        neural_field.set_activity_state(activity)
    _refresh_status()

func apply_command_catalog(catalog: Array) -> void:
    if catalog != _catalog:
        _catalog = catalog
        _section_dirty = true
        _render_section()

func set_audio_intensity(value: float) -> void:
    if neural_field:
        neural_field.set_audio_intensity(value)

func set_tts_intensity(value: float) -> void:
    if neural_field:
        neural_field.set_tts_intensity(value)

func add_activity(event: String, payload: Dictionary) -> void:
    if not activity_list:
        return
    var row := Label.new()
    row.text = _evento_visible(event) + "  " + _payload_visible(payload)
    row.add_theme_font_size_override("font_size", 12)
    row.add_theme_color_override("font_color", Color.html("#7290AD"))
    activity_list.add_child(row)
    while activity_list.get_child_count() > 12:
        activity_list.get_child(0).queue_free()

# Implementa 4 breakpoints reales de responsive layout.
# NO reconstruye nodos — sólo ajusta visibilidad, tamaños y distribución.
func apply_responsive_layout(window_size: Vector2i) -> void:
    if not columns:
        return
    var w := window_size.x
    var h := window_size.y

    # Breakpoint 1: < 440 — muy estrecho, vertical
    if w < 440:
        sidebar.visible = false
        right_panel.visible = false
        if content_area:
            content_area.custom_minimum_size = Vector2(w - 36, 0)
        if neural_field:
            neural_field.custom_minimum_size = Vector2(0, min(180, h / 4))

    # Breakpoint 2: 440–699 — vertical amplio, sidebar oculto
    elif w < 700:
        sidebar.visible = false
        right_panel.visible = false
        if content_area:
            content_area.custom_minimum_size = Vector2(max(320, w - 36), 0)
        if neural_field:
            neural_field.custom_minimum_size = Vector2(0, min(220, h / 3))

    # Breakpoint 3: 700–999 — dos columnas
    elif w < 1000:
        sidebar.visible = true
        sidebar.custom_minimum_size = Vector2(160, 0)
        right_panel.visible = true
        right_panel.custom_minimum_size = Vector2(230, 0)
        if content_area:
            content_area.custom_minimum_size = Vector2(280, 0)
        if neural_field:
            neural_field.custom_minimum_size = Vector2(220, 220)

    # Breakpoint 4: >= 1000 — dos columnas amplias
    else:
        sidebar.visible = true
        sidebar.custom_minimum_size = Vector2(200, 0)
        right_panel.visible = true
        right_panel.custom_minimum_size = Vector2(290, 0)
        if content_area:
            content_area.custom_minimum_size = Vector2(360, 0)
        if neural_field:
            neural_field.custom_minimum_size = Vector2(270, 260)

func _build_ui() -> void:
    var margin := MarginContainer.new()
    margin.add_theme_constant_override("margin_left", 18)
    margin.add_theme_constant_override("margin_top", 18)
    margin.add_theme_constant_override("margin_right", 18)
    margin.add_theme_constant_override("margin_bottom", 18)
    add_child(margin)

    var root := VBoxContainer.new()
    root.size_flags_horizontal = Control.SIZE_EXPAND_FILL
    root.size_flags_vertical = Control.SIZE_EXPAND_FILL
    root.add_theme_constant_override("separation", 14)
    margin.add_child(root)

    var header := HBoxContainer.new()
    header.add_theme_constant_override("separation", 8)
    root.add_child(header)

    var dot := Label.new()
    dot.text = "●"
    dot.add_theme_color_override("font_color", Color.html("#00E5FF"))
    dot.add_theme_font_size_override("font_size", 15)
    header.add_child(dot)

    var title := Label.new()
    title.text = "JARVIS"
    title.size_flags_horizontal = Control.SIZE_EXPAND_FILL
    title.add_theme_font_size_override("font_size", 22)
    title.add_theme_color_override("font_color", Color.html("#EAF6FF"))
    header.add_child(title)

    state_label = Label.new()
    state_label.text = "DESCONECTADO"
    state_label.add_theme_font_size_override("font_size", 13)
    state_label.add_theme_color_override("font_color", Color.html("#00E5FF"))
    header.add_child(state_label)

    var compact := Button.new()
    compact.text = "⛶"
    compact.tooltip_text = "Volver a compacto"
    compact.focus_mode = Control.FOCUS_NONE
    compact.custom_minimum_size = Vector2(34, 30)
    compact.pressed.connect(func(): collapse_requested.emit())
    header.add_child(compact)

    var close := Button.new()
    close.text = "✕"
    close.tooltip_text = "Cerrar JARVIS"
    close.focus_mode = Control.FOCUS_NONE
    close.custom_minimum_size = Vector2(34, 30)
    close.pressed.connect(func(): command_requested.emit("hide_widget", {}))
    header.add_child(close)

    columns = HBoxContainer.new()
    columns.size_flags_horizontal = Control.SIZE_EXPAND_FILL
    columns.size_flags_vertical = Control.SIZE_EXPAND_FILL
    columns.add_theme_constant_override("separation", 16)
    root.add_child(columns)

    sidebar = VBoxContainer.new()
    sidebar.custom_minimum_size = Vector2(190, 0)
    sidebar.add_theme_constant_override("separation", 9)
    columns.add_child(sidebar)

    var nav_title := Label.new()
    nav_title.text = "Configuración"
    nav_title.add_theme_font_size_override("font_size", 16)
    nav_title.add_theme_color_override("font_color", Color.html("#EAF6FF"))
    sidebar.add_child(nav_title)

    for section in ["Voz", "Comandos", "Memoria", "Apariencia", "General"]:
        var section_name: String = String(section)
        var b := Button.new()
        b.text = section_name
        b.tooltip_text = "Abrir " + section_name
        b.focus_mode = Control.FOCUS_NONE
        b.custom_minimum_size = Vector2(160, 38)
        b.size_flags_horizontal = Control.SIZE_EXPAND_FILL
        b.pressed.connect(func(): _set_section(section_name))
        sidebar.add_child(b)

    var spacer := Control.new()
    spacer.size_flags_vertical = Control.SIZE_EXPAND_FILL
    sidebar.add_child(spacer)

    var collapse := Button.new()
    collapse.text = "Volver a compacto"
    collapse.tooltip_text = "Volver a la interfaz compacta"
    collapse.focus_mode = Control.FOCUS_NONE
    collapse.custom_minimum_size = Vector2(160, 38)
    collapse.size_flags_horizontal = Control.SIZE_EXPAND_FILL
    collapse.pressed.connect(func(): collapse_requested.emit())
    sidebar.add_child(collapse)

    var center := VBoxContainer.new()
    center.size_flags_horizontal = Control.SIZE_EXPAND_FILL
    center.size_flags_vertical = Control.SIZE_EXPAND_FILL
    center.add_theme_constant_override("separation", 12)
    columns.add_child(center)

    current_section_label = Label.new()
    current_section_label.text = _section
    current_section_label.add_theme_font_size_override("font_size", 21)
    current_section_label.add_theme_color_override("font_color", Color.html("#EAF6FF"))
    center.add_child(current_section_label)

    scroll_area = ScrollContainer.new()
    scroll_area.size_flags_horizontal = Control.SIZE_EXPAND_FILL
    scroll_area.size_flags_vertical = Control.SIZE_EXPAND_FILL
    scroll_area.horizontal_scroll_mode = ScrollContainer.SCROLL_MODE_DISABLED
    center.add_child(scroll_area)

    content_area = VBoxContainer.new()
    content_area.size_flags_horizontal = Control.SIZE_EXPAND_FILL
    content_area.add_theme_constant_override("separation", 12)
    scroll_area.add_child(content_area)

    right_panel = VBoxContainer.new()
    right_panel.custom_minimum_size = Vector2(250, 0)
    right_panel.add_theme_constant_override("separation", 12)
    columns.add_child(right_panel)

    var field_scene := load("res://scenes/NeuralField.tscn")
    neural_field = field_scene.instantiate()
    neural_field.custom_minimum_size = Vector2(300, 260)
    neural_field.size_flags_horizontal = Control.SIZE_EXPAND_FILL
    right_panel.add_child(neural_field)

    var status_title := Label.new()
    status_title.text = "Estado"
    status_title.add_theme_color_override("font_color", Color.html("#EAF6FF"))
    status_title.add_theme_font_size_override("font_size", 18)
    right_panel.add_child(status_title)

    status_grid = GridContainer.new()
    status_grid.columns = 1
    status_grid.size_flags_horizontal = Control.SIZE_EXPAND_FILL
    right_panel.add_child(status_grid)

    var activity_title := Label.new()
    activity_title.text = "Actividad reciente"
    activity_title.add_theme_color_override("font_color", Color.html("#EAF6FF"))
    activity_title.add_theme_font_size_override("font_size", 18)
    right_panel.add_child(activity_title)

    activity_list = VBoxContainer.new()
    activity_list.size_flags_vertical = Control.SIZE_EXPAND_FILL
    right_panel.add_child(activity_list)
    _render_section()
    _refresh_status()
    apply_responsive_layout(Vector2i(size.x, size.y))

func _set_section(section: String) -> void:
    if section == _section:
        return  # sin cambio real — no re-renderizar
    _section = section
    _section_dirty = true
    _render_section()

func _render_section() -> void:
    if not content_area:
        return
    if not _section_dirty:
        return  # sin cambio relevante — skip
    _section_dirty = false
    for child in content_area.get_children():
        child.queue_free()
    if current_section_label:
        current_section_label.text = _section
    match _section:
        "Voz": _render_voice()
        "Comandos": _render_commands()
        "Memoria": _render_memory()
        "Apariencia": _render_appearance()
        _: _render_general()

func _render_voice() -> void:
    _add_group("ESCUCHA")
    _add_info("Palabra de activación", "Jarvis        " + ("Activa" if bool(_settings.get("wake_enabled", true)) else "Pausada"))
    _add_action("Cambiar palabra de activación", "toggle_wake", {})
    _add_toggle("Micrófono silenciado", "mic_muted", bool(_settings.get("mic_muted", false)))
    _add_slider("Sensibilidad", "sensitivity", float(_settings.get("sensitivity", 0.5)), 0.0, 1.0)
    _add_toggle("Interrumpir mientras JARVIS habla", "barge_in_enabled", bool(_settings.get("barge_in_enabled", false)))
    _add_info("Activación manual con botón HABLAR", "Activa")
    _add_action("🎙 HABLAR", "activar_escucha", {"source": "configuracion"})
    _add_group("CONVERSACIÓN")
    _add_toggle("Silencio automático", "push_to_talk", bool(_settings.get("push_to_talk", false)))
    _add_slider("Tiempo de espera", "silence_timeout_ms", float(_settings.get("silence_timeout_ms", 1200)), 250.0, 10000.0)
    _add_toggle("Mostrar transcripción", "show_transcription", bool(_settings.get("show_transcription", false)))
    _add_info("Modo de respuesta", String(_settings.get("response_style", "natural")))
    _add_group("VOZ DE JARVIS")
    _add_info("Perfil", String(_settings.get("voice_profile", "owner")))
    _add_slider("Volumen", "voice_volume", float(_settings.get("voice_volume", 0.85)), 0.0, 1.0)
    _add_slider("Velocidad", "voice_speed", float(_settings.get("voice_speed", 1.0)), 0.5, 1.8)
    _add_slider("Tono", "voice_tone", float(_settings.get("voice_tone", 0.0)), -1.0, 1.0)

func _render_commands() -> void:
    _add_group("COMANDOS")
    _add_info("Buscar comando", "Preparado para filtro visual")
    _add_group("Favoritos")
    var favs: Array = _settings.get("favorite_capabilities", [])
    for fav in favs:
        var item := _find_capability(String(fav))
        if item.size() > 0:
            _add_capability_button(item)
    _add_group("Aplicaciones")
    _render_capability_category("apps", 8)
    _add_group("Archivos")
    _render_capability_category("files", 6)
    _add_group("Multimedia")
    _render_capability_category("multimedia", 6)
    _add_group("JARVIS")
    _render_capability_category("jarvis", 6)
    _add_group("Desarrollo")
    _render_capability_category("development", 6)

func _render_memory() -> void:
    _add_group("MEMORIA")
    _add_info("Recuerdos recientes", "Disponible desde el núcleo")
    _add_info("Preferencias", "Persistencia activa")
    _add_info("Proyectos", "Sin edición destructiva")
    _add_info("Objetivos", "Trazabilidad preparada")
    _add_info("Hábitos", "Sólo datos reales")
    _add_action("Copia de seguridad", "invoke_capability", {"capability_id": "VOICE_QUICK_CHECK"}, true)

func _render_appearance() -> void:
    _add_group("APARIENCIA")
    _add_info("Tema", _tema_visible(String(_settings.get("theme", "OBSIDIAN ELECTRIC"))))
    for theme in ["OBSIDIAN ELECTRIC", "AZUL REACTOR", "VIOLETA PROFUNDO", "NUCLEO DORADO", "TITANIO", "ESMERALDA"]:
        _add_action(_tema_visible(theme), "set_setting", {"key": "theme", "value": theme})
    _add_group("Tipo de apariencia")
    for style in ["SINAPTICA", "CONSTELACION", "MINIMALISTA", "HOLOGRAFICA"]:
        _add_action(_apariencia_visible(style), "set_setting", {"key": "appearance_style", "value": style})
    _add_group("Detalle visual")
    _add_action("Densidad neuronal baja", "set_setting", {"key": "neural_density", "value": "LOW"})
    _add_action("Densidad neuronal media", "set_setting", {"key": "neural_density", "value": "MEDIUM"})
    _add_action("Densidad neuronal alta", "set_setting", {"key": "neural_density", "value": "HIGH"})
    _add_slider("Brillo", "effect_intensity", float(_settings.get("effect_intensity", 0.86)), 0.0, 1.0)
    _add_toggle("Partículas", "particles_enabled", bool(_settings.get("particles_enabled", true)))
    _add_group("Velocidad visual")
    _add_action("Lenta", "set_setting", {"key": "visual_speed", "value": "LENTA"})
    _add_action("Normal", "set_setting", {"key": "visual_speed", "value": "NORMAL"})
    _add_action("Rápida", "set_setting", {"key": "visual_speed", "value": "RAPIDA"})
    _add_slider("Opacidad", "widget_opacity", float(_settings.get("widget_opacity", 0.90)), 0.35, 1.0)
    _add_toggle("Movimiento reducido", "reduced_motion", bool(_settings.get("reduced_motion", false)))

func _render_general() -> void:
    _add_group("GENERAL")
    _add_toggle("Iniciar con el sistema", "autostart", bool(_settings.get("autostart", false)))
    _add_toggle("Mostrar JARVIS al iniciar", "show_widget_on_start", bool(_settings.get("show_widget_on_start", true)))
    _add_info("Modo inicial", String(_settings.get("initial_mode", "COMPACT")))
    _add_toggle("Siempre visible", "always_on_top", bool(_settings.get("always_on_top", false)))
    _add_toggle("Continuar activo al cerrar", "continue_active_on_close", bool(_settings.get("continue_active_on_close", true)))
    _add_toggle("Minimizar al cerrar", "minimize_on_close", bool(_settings.get("minimize_on_close", true)))
    _add_toggle("Notificaciones", "notifications_enabled", bool(_settings.get("notifications_enabled", true)))
    _add_info("Privacidad", "Godot no abre micrófono ni accede a datasets")
    _add_info("Registros", "Gestionados por el núcleo")
    _add_info("Avanzado", "Qt/QML permanece como fallback legacy")
    _add_action("Salir de JARVIS", "exit_jarvis", {})

func _render_capability_category(category: String, limit: int) -> void:
    var shown := 0
    for item in _catalog:
        if String(item.get("category", "")) != category:
            continue
        _add_capability_button(item)
        shown += 1
        if shown >= limit:
            return
    if shown == 0:
        _add_info(_categoria_visible(category), "No configurado")

func _add_capability_button(item: Dictionary) -> void:
    var status := String(item.get("status", "unknown"))
    var label := String(item.get("label", item.get("id", "Comando"))) + "  " + _status_visible(status)
    _add_action(label, "invoke_capability", {"capability_id": String(item.get("id", ""))}, status != "available")

func _find_capability(id: String) -> Dictionary:
    for item in _catalog:
        if String(item.get("id", "")) == id:
            return item
    return {}

func _add_group(label: String) -> void:
    var l := Label.new()
    l.text = label
    l.add_theme_font_size_override("font_size", 12)
    l.add_theme_color_override("font_color", Color.html("#00E5FF"))
    content_area.add_child(l)

func _add_info(label: String, value: String) -> void:
    var row := Label.new()
    row.text = label + ": " + value
    row.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
    row.add_theme_font_size_override("font_size", 13)
    row.add_theme_color_override("font_color", Color.html("#89A6C6"))
    content_area.add_child(row)

func _add_action(label: String, command: String, payload: Dictionary, disabled := false) -> void:
    var b := Button.new()
    b.text = label
    b.tooltip_text = label
    b.disabled = disabled
    b.focus_mode = Control.FOCUS_NONE
    b.custom_minimum_size = Vector2(260, 36)
    b.size_flags_horizontal = Control.SIZE_EXPAND_FILL
    b.pressed.connect(func(): command_requested.emit(command, payload))
    content_area.add_child(b)

func _add_toggle(label: String, key: String, value: bool) -> void:
    var c := CheckBox.new()
    c.text = label
    c.tooltip_text = label
    c.button_pressed = value
    c.toggled.connect(func(v: bool): command_requested.emit("set_setting", {"key": key, "value": v}))
    c.size_flags_horizontal = Control.SIZE_EXPAND_FILL
    content_area.add_child(c)

func _add_slider(label: String, key: String, value: float, min_value: float, max_value: float) -> void:
    var l := Label.new()
    l.text = label + ": " + str(snapped(value, 0.01))
    l.add_theme_color_override("font_color", Color.html("#89A6C6"))
    content_area.add_child(l)
    var slider := HSlider.new()
    slider.min_value = min_value
    slider.max_value = max_value
    slider.step = 0.01
    slider.value = value
    slider.size_flags_horizontal = Control.SIZE_EXPAND_FILL
    slider.value_changed.connect(func(v: float): command_requested.emit("set_setting", {"key": key, "value": v}))
    content_area.add_child(slider)

func _refresh_status() -> void:
    if not status_grid:
        return
    var rows := [
        "Micrófono: " + ("silenciado" if bool(_snapshot.get("mic_muted", false)) else "activo"),
        "Palabra de activación: " + ("activa" if bool(_snapshot.get("wake_enabled", true)) else "pausada"),
        "Latencia: " + str(float(_snapshot.get("latency_ms", 0.0))) + " ms",
        "Modelo: " + _modelo_visible(String(_snapshot.get("active_model", "runtime"))),
        "Conexión: " + _conexion_visible(String(_snapshot.get("connection", "local"))),
        "Escucha: " + str(snapped(float(_activity.get("listening_intensity", 0.0)), 0.01)),
        "TTS: " + str(snapped(float(_activity.get("tts_activity", 0.0)), 0.01))
    ]
    while status_labels.size() < rows.size():
        var l := Label.new()
        l.add_theme_color_override("font_color", Color.html("#7290AD"))
        status_grid.add_child(l)
        status_labels.append(l)
    for i in rows.size():
        status_labels[i].text = String(rows[i])
        status_labels[i].visible = true
    for i in range(rows.size(), status_labels.size()):
        status_labels[i].visible = false

func _evento_visible(event: String) -> String:
    match event:
        "audio_level": return "Audio"
        "state_changed": return "Estado"
        "activity_state": return "Actividad"
        "settings_snapshot", "settings_changed": return "Configuración"
        "command_catalog": return "Comandos"
        "capability_result": return "Resultado"
        "backend_disconnected": return "Desconectado"
        _: return event.replace("jarvis.", "").replace("_", " ")

func _payload_visible(payload: Dictionary) -> String:
    var text := JSON.stringify(payload).left(92)
    return text.replace("status", "estado").replace("available", "disponible").replace("failed", "falló")

func _status_visible(status: String) -> String:
    match status:
        "available": return "Disponible"
        "not_installed": return "No instalado"
        "not_configured": return "No configurado"
        _: return "No configurado"

func _categoria_visible(category: String) -> String:
    match category:
        "apps": return "Aplicaciones"
        "files": return "Archivos"
        "multimedia": return "Multimedia"
        "jarvis": return "JARVIS"
        "development": return "Desarrollo"
        _: return "Comandos"

func _modelo_visible(model: String) -> String:
    if model == "runtime":
        return "En ejecución"
    return model

func _conexion_visible(value: String) -> String:
    if value == "local":
        return "local"
    return "desconectada"

func _tema_visible(theme: String) -> String:
    match theme:
        "OBSIDIAN ELECTRIC": return "Obsidiana Eléctrica"
        "AZUL REACTOR": return "Azul Reactor"
        "VIOLETA PROFUNDO": return "Violeta Profundo"
        "NUCLEO DORADO": return "Núcleo Dorado"
        "TITANIO": return "Titanio"
        "ESMERALDA": return "Esmeralda"
        _: return theme.capitalize()

func _apariencia_visible(style: String) -> String:
    match style:
        "SINAPTICA": return "Sináptica"
        "CONSTELACION": return "Constelación"
        "MINIMALISTA": return "Minimalista"
        "HOLOGRAFICA": return "Holográfica"
        _: return style.capitalize()

func _apply_style() -> void:
    if panel_style == null:
        panel_style = StyleBoxFlat.new()
        panel_style.bg_color = Color(0.015, 0.022, 0.034, 0.95)
        panel_style.border_color = Color(0.0, 0.9, 1.0, 0.18)
        panel_style.border_width_left = 1
        panel_style.border_width_top = 1
        panel_style.border_width_right = 1
        panel_style.border_width_bottom = 1
        panel_style.corner_radius_top_left = 10
        panel_style.corner_radius_top_right = 10
        panel_style.corner_radius_bottom_left = 10
        panel_style.corner_radius_bottom_right = 10
        add_theme_stylebox_override("panel", panel_style)
