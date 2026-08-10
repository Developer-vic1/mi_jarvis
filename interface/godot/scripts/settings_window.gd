extends Window
class_name JarvisSettingsWindow

signal setting_requested(key: String, value)
signal command_requested(command: String, payload: Dictionary)
signal bring_main_to_front_requested()

var current_section_label: Label
var content_area: VBoxContainer
var scroll_area: ScrollContainer
var sidebar: VBoxContainer
var _settings: Dictionary = {}
var _catalog: Array = []
var _section: String = "Voz"
var _section_dirty: bool = true

func _ready() -> void:
	title = "JARVIS · Configuración"
	visible = false
	transient = true
	exclusive = false
	min_size = Vector2i(620, 520)
	size = Vector2i(760, 620)
	wrap_controls = true
	close_requested.connect(func(): hide())
	_build_ui()

func open_settings() -> void:
	if not visible:
		show()
	grab_focus()

func apply_settings(settings: Dictionary) -> void:
	var changed: bool = (settings != _settings)
	_settings = settings
	if changed:
		_section_dirty = true
		_render_section()

func apply_command_catalog(catalog: Array) -> void:
	if catalog != _catalog:
		_catalog = catalog
		_section_dirty = true
		_render_section()

func _build_ui() -> void:
	var panel := PanelContainer.new()
	panel.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	panel.size_flags_vertical = Control.SIZE_EXPAND_FILL
	
	var style := StyleBoxFlat.new()
	style.bg_color = Color(0.015, 0.022, 0.034, 0.98)
	style.border_color = Color(0.0, 0.9, 1.0, 0.25)
	style.border_width_left = 1
	style.border_width_top = 1
	style.border_width_right = 1
	style.border_width_bottom = 1
	style.corner_radius_top_left = 8
	style.corner_radius_top_right = 8
	style.corner_radius_bottom_left = 8
	style.corner_radius_bottom_right = 8
	panel.add_theme_stylebox_override("panel", style)
	add_child(panel)

	var margin := MarginContainer.new()
	margin.add_theme_constant_override("margin_left", 16)
	margin.add_theme_constant_override("margin_top", 14)
	margin.add_theme_constant_override("margin_right", 16)
	margin.add_theme_constant_override("margin_bottom", 14)
	panel.add_child(margin)

	var root := VBoxContainer.new()
	root.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	root.size_flags_vertical = Control.SIZE_EXPAND_FILL
	root.add_theme_constant_override("separation", 12)
	margin.add_child(root)

	# ── Header ───────────────────────────────────────────────────────────────
	var header := HBoxContainer.new()
	header.add_theme_constant_override("separation", 10)
	root.add_child(header)

	var dot := Label.new()
	dot.text = "●"
	dot.add_theme_color_override("font_color", Color.html("#00E5FF"))
	dot.add_theme_font_size_override("font_size", 16)
	header.add_child(dot)

	var title_lbl := Label.new()
	title_lbl.text = "JARVIS · Configuración"
	title_lbl.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	title_lbl.add_theme_font_size_override("font_size", 18)
	title_lbl.add_theme_color_override("font_color", Color.html("#EAF6FF"))
	header.add_child(title_lbl)

	var btn_front := Button.new()
	btn_front.text = "Traer JARVIS al frente"
	btn_front.tooltip_text = "Enfocar el widget principal de JARVIS"
	btn_front.focus_mode = Control.FOCUS_NONE
	btn_front.custom_minimum_size = Vector2(170, 30)
	btn_front.pressed.connect(func(): bring_main_to_front_requested.emit())
	header.add_child(btn_front)

	var btn_close := Button.new()
	btn_close.text = "✕"
	btn_close.tooltip_text = "Cerrar Configuración"
	btn_close.focus_mode = Control.FOCUS_NONE
	btn_close.custom_minimum_size = Vector2(32, 30)
	btn_close.pressed.connect(func(): hide())
	header.add_child(btn_close)

	# ── Columns (Sidebar + Content) ──────────────────────────────────────────
	var columns := HBoxContainer.new()
	columns.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	columns.size_flags_vertical = Control.SIZE_EXPAND_FILL
	columns.add_theme_constant_override("separation", 16)
	root.add_child(columns)

	# Sidebar
	sidebar = VBoxContainer.new()
	sidebar.custom_minimum_size = Vector2(170, 0)
	sidebar.add_theme_constant_override("separation", 8)
	columns.add_child(sidebar)

	var nav_title := Label.new()
	nav_title.text = "Secciones"
	nav_title.add_theme_font_size_override("font_size", 14)
	nav_title.add_theme_color_override("font_color", Color.html("#7290AD"))
	sidebar.add_child(nav_title)

	for sec in ["Voz", "Comandos", "Memoria", "Apariencia", "General"]:
		var sec_name: String = String(sec)
		var b := Button.new()
		b.text = sec_name
		b.tooltip_text = "Sección " + sec_name
		b.focus_mode = Control.FOCUS_NONE
		b.custom_minimum_size = Vector2(160, 36)
		b.size_flags_horizontal = Control.SIZE_EXPAND_FILL
		b.pressed.connect(func(): _set_section(sec_name))
		sidebar.add_child(b)

	# Page Area
	var page_area := VBoxContainer.new()
	page_area.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	page_area.size_flags_vertical = Control.SIZE_EXPAND_FILL
	page_area.add_theme_constant_override("separation", 10)
	columns.add_child(page_area)

	current_section_label = Label.new()
	current_section_label.text = _section
	current_section_label.add_theme_font_size_override("font_size", 20)
	current_section_label.add_theme_color_override("font_color", Color.html("#EAF6FF"))
	page_area.add_child(current_section_label)

	scroll_area = ScrollContainer.new()
	scroll_area.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	scroll_area.size_flags_vertical = Control.SIZE_EXPAND_FILL
	scroll_area.horizontal_scroll_mode = ScrollContainer.SCROLL_MODE_DISABLED
	page_area.add_child(scroll_area)

	content_area = VBoxContainer.new()
	content_area.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	content_area.add_theme_constant_override("separation", 12)
	scroll_area.add_child(content_area)

	_render_section()

func _set_section(sec: String) -> void:
	if sec == _section:
		return
	_section = sec
	_section_dirty = true
	_render_section()

func _render_section() -> void:
	if not content_area:
		return
	if not _section_dirty:
		return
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
	_add_group("ESCUCHA Y ACTIVACIÓN")
	_add_info("Palabra de activación", "Jarvis (" + ("Activa" if bool(_settings.get("wake_enabled", true)) else "Pausada") + ")")
	_add_action("Cambiar estado palabra de activación", "toggle_wake", {})
	_add_toggle("Micrófono silenciado", "mic_muted", bool(_settings.get("mic_muted", false)))
	_add_slider("Sensibilidad", "sensitivity", float(_settings.get("sensitivity", 0.5)), 0.0, 1.0)
	_add_toggle("Interrumpir mientras JARVIS habla (Barge-in)", "barge_in_enabled", bool(_settings.get("barge_in_enabled", false)))
	
	_add_group("CONVERSACIÓN")
	_add_toggle("Silencio automático", "push_to_talk", bool(_settings.get("push_to_talk", false)))
	_add_slider("Tiempo de espera (ms)", "silence_timeout_ms", float(_settings.get("silence_timeout_ms", 1200)), 250.0, 10000.0)
	_add_toggle("Mostrar transcripción", "show_transcription", bool(_settings.get("show_transcription", false)))
	_add_info("Estilo de respuesta", String(_settings.get("response_style", "natural")))

	_add_group("VOZ DE JARVIS (PIPER TTS)")
	_add_slider("Volumen", "voice_volume", float(_settings.get("voice_volume", 0.85)), 0.0, 1.0)
	_add_slider("Velocidad", "voice_speed", float(_settings.get("voice_speed", 1.0)), 0.5, 1.8)
	_add_slider("Tono", "voice_tone", float(_settings.get("voice_tone", 0.0)), -1.0, 1.0)

func _render_commands() -> void:
	_add_group("COMANDOS Y CAPACIDADES")
	_add_info("Buscar comando", "Catálogo integrado activo")
	_add_group("Favoritos")
	var favs: Array = _settings.get("favorite_capabilities", [])
	for fav in favs:
		var item: Dictionary = _find_capability(String(fav))
		if item.size() > 0:
			_add_capability_button(item)
	_add_group("Aplicaciones")
	_render_capability_category("apps", 6)
	_add_group("Archivos")
	_render_capability_category("files", 6)
	_add_group("Multimedia")
	_render_capability_category("multimedia", 6)
	_add_group("Sistema")
	_render_capability_category("jarvis", 6)
	_add_group("Desarrollo")
	_render_capability_category("development", 6)

func _render_memory() -> void:
	_add_group("MEMORIA Y CONTEXTO")
	_add_info("Historial persistente", "Activo en SQLite local")
	_add_slider("Límite de memoria a corto plazo (turnos)", "max_history_turns", float(_settings.get("max_history_turns", 10)), 3.0, 30.0)
	_add_toggle("Aprender preferencias del usuario", "learn_preferences", bool(_settings.get("learn_preferences", true)))
	_add_action("Limpiar memoria de conversación reciente", "clear_recent_memory", {})

func _render_appearance() -> void:
	_add_group("APARIENCIA Y TEMA")
	_add_info("Tema visual", String(_settings.get("theme", "OBSIDIAN ELECTRIC")))
	_add_info("Estilo de animación", String(_settings.get("animation_style", "SINAPTICA")))
	_add_toggle("Siempre visible al frente (Always on top)", "always_on_top", bool(_settings.get("always_on_top", false)))
	_add_slider("Opacidad de fondo", "ui_opacity", float(_settings.get("ui_opacity", 0.95)), 0.5, 1.0)

func _render_general() -> void:
	_add_group("CONFIGURACIÓN GENERAL")
	_add_toggle("Iniciar JARVIS con el sistema", "start_with_system", bool(_settings.get("start_with_system", false)))
	_add_toggle("Continuar activo en segundo plano al cerrar ventana", "continue_active_on_close", bool(_settings.get("continue_active_on_close", true)))
	_add_toggle("Notificaciones de escritorio", "desktop_notifications", bool(_settings.get("desktop_notifications", true)))
	_add_info("Ruta del proyecto", "Portable Local-First")
	_add_info("Dispositivo GPU", "NVIDIA GeForce RTX 4060")

func _render_capability_category(category: String, limit: int) -> void:
	var shown: int = 0
	for item in _catalog:
		if String(item.get("category", "")) == category:
			_add_capability_button(item)
			shown += 1
			if shown >= limit:
				break
	if shown == 0:
		_add_info("Categoría " + category, "Sin comandos registrados")

func _add_capability_button(item: Dictionary) -> void:
	var status: String = String(item.get("status", "available"))
	var label: String = String(item.get("label", item.get("id", "Comando"))) + "  [" + status + "]"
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
	row.size_flags_horizontal = Control.SIZE_EXPAND_FILL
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
	c.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	c.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	c.toggled.connect(func(v: bool): setting_requested.emit(key, v))
	content_area.add_child(c)

func _add_slider(label: String, key: String, value: float, min_value: float, max_value: float) -> void:
	var l := Label.new()
	l.text = label + ": " + str(snapped(value, 0.01))
	l.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	l.add_theme_color_override("font_color", Color.html("#89A6C6"))
	content_area.add_child(l)
	
	var slider := HSlider.new()
	slider.min_value = min_value
	slider.max_value = max_value
	slider.step = 0.01
	slider.value = value
	slider.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	slider.value_changed.connect(func(v: float): setting_requested.emit(key, v))
	content_area.add_child(slider)
