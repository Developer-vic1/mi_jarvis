extends Control

const BackendClientScript := preload("res://scripts/backend_client.gd")
const StateControllerScript := preload("res://scripts/state_controller.gd")
const AudioReactiveScript := preload("res://scripts/audio_reactive.gd")

var backend
var state_controller
var audio
var tts_audio
var agent
var _agent_snapshot := {}
var _agent_rendering := true
var _agent_profile := "MEDIUM"
var _demo_reduced := false
var widget
var expanded
var _settings_window
var screenshot_path := ""
var demo_mode := false
var demo_state := ""
var demo_section := ""
var _demo_clock := 0.0
var _demo_last_state := ""

# ── Modo: único estado interno entero ──────────────────────────────────────────
const MODE_COLLAPSED := 0
const MODE_COMPACT   := 1
const MODE_EXPANDED  := 2
const MODE_AGENT     := 3

var _mode_id          := MODE_COMPACT   # modo activo actual
var _requested_mode_id := MODE_AGENT  # modo solicitado al abrir

# ── Geometría por modo ─────────────────────────────────────────────────────────
var _last_compact_size     := Vector2i(360, 720)
var _last_expanded_size    := Vector2i(780, 700)
var _last_compact_pos      := Vector2i(60, 60)
var _last_expanded_pos     := Vector2i(60, 60)
var _first_run             := true       # centrar solo si no hay posición guardada

# ── Diagnóstico / flags ────────────────────────────────────────────────────────
var _dragging              := false
var _fps_samples: Array[float] = []
var _tts_level             := 0.0
var diagnostic_metrics     := false
var transparent_window     := false
var disable_neural_render  := false
var _diag_accumulator      := 0.0

# ── Dirty flags para expanded (no re-renderizar innecesariamente) ─────────────
var _expanded_settings_dirty := true
var _expanded_catalog_dirty  := true

# ── Debounce de persistencia ──────────────────────────────────────────────────
var _save_timer            := 0.0
var _save_pending          := false

# ── Debounce de resize ────────────────────────────────────────────────────────
var _resize_timer          := 0.0
var _resize_pending        := false

func _ready() -> void:
	_parse_args()
	get_tree().root.transparent_bg = transparent_window
	DisplayServer.window_set_flag(DisplayServer.WINDOW_FLAG_TRANSPARENT, transparent_window)
	DisplayServer.window_set_flag(DisplayServer.WINDOW_FLAG_BORDERLESS, _requested_mode_id != MODE_AGENT)
	DisplayServer.window_set_title("MI_JARVIS")
	_restore_window()   # carga geometría guardada
	_build_runtime()
	_build_surfaces()
	# Aplicar modo pedido (solo si difiere del default)
	if _requested_mode_id != MODE_COMPACT:
		_set_mode(_requested_mode_id, false)
	if screenshot_path != "":
		await get_tree().create_timer(1.2).timeout
		_save_screenshot(screenshot_path)
		get_tree().quit()

func _process(delta: float) -> void:
	_fps_samples.append(1.0 / max(delta, 0.0001))
	if _fps_samples.size() > 120:
		_fps_samples.pop_front()
	if state_controller:
		state_controller.clear_if_idle()
	if diagnostic_metrics:
		_emit_diagnostic_metrics(delta)
	if _mode_id == MODE_AGENT:
		var rendering := DisplayServer.window_get_mode() != DisplayServer.WINDOW_MODE_MINIMIZED
		if rendering != _agent_rendering:
			_agent_rendering = rendering
			agent.neural_field.set_render_enabled(rendering and not disable_neural_render)
			Engine.max_fps = agent.frame_budget() if rendering else 5
	if demo_mode:
		_drive_demo(delta)
	# Debounce de resize
	if _resize_pending:
		_resize_timer += delta
		if _resize_timer >= 0.08:
			_resize_timer = 0.0
			_resize_pending = false
			_layout_surfaces()
	# Debounce de persistencia
	if _save_pending:
		_save_timer += delta
		if _save_timer >= 0.85:
			_save_timer = 0.0
			_save_pending = false
			_save_window()

func _notification(what: int) -> void:
	if what == NOTIFICATION_WM_CLOSE_REQUEST:
		_close_jarvis()
	elif what == NOTIFICATION_RESIZED:
		# Agrupar notificaciones de resize con debounce
		_resize_pending = true
		_resize_timer = 0.0
		# Marcar guardado pendiente también
		_save_pending = true
		_save_timer = 0.0

func _gui_input(event: InputEvent) -> void:
	if _mode_id == MODE_AGENT:
		return
	if event is InputEventMouseButton and event.button_index == MOUSE_BUTTON_LEFT:
		# Solo iniciar drag en la cabecera (primeros ~58 px), no sobre botones del header
		if event.pressed:
			_dragging = event.position.y <= 58
		else:
			_dragging = false
			if not event.pressed:
				# Guardar posición al soltar el drag
				_save_pending = true
				_save_timer = 0.0
	elif event is InputEventMouseMotion and _dragging:
		var pos := DisplayServer.window_get_position()
		_set_window_position_clamped(pos + Vector2i(event.relative))

# ── Parser de argumentos CLI ──────────────────────────────────────────────────
func _parse_args() -> void:
	var args := OS.get_cmdline_user_args()
	var i := 0
	while i < args.size():
		match args[i]:
			"--ipc-host":
				if i + 1 < args.size():
					ProjectSettings.set_setting("jarvis/ipc_host", args[i + 1])
					i += 1
			"--ipc-port":
				if i + 1 < args.size():
					ProjectSettings.set_setting("jarvis/ipc_port", int(args[i + 1]))
					i += 1
			"--screenshot":
				if i + 1 < args.size():
					screenshot_path = args[i + 1]
					i += 1
			"--mode":
				if i + 1 < args.size():
					# Conversión string CLI → entero UNA SOLA VEZ
					_requested_mode_id = _mode_str_to_id(args[i + 1])
					i += 1
			"--profile":
				if i + 1 < args.size():
					_agent_profile = args[i + 1].to_upper()
					i += 1
			"--reduced-motion":
				_demo_reduced = true
			"--demo":
				demo_mode = true
			"--diagnostic-metrics":
				diagnostic_metrics = true
			"--transparent-window":
				transparent_window = true
			"--disable-neural-render":
				disable_neural_render = true
			"--demo-state":
				if i + 1 < args.size():
					demo_state = String(args[i + 1]).to_upper()
					demo_mode = true
					i += 1
			"--demo-section":
				if i + 1 < args.size():
					demo_section = String(args[i + 1])
					_requested_mode_id = MODE_EXPANDED
					demo_mode = true
					i += 1
		i += 1

# ── Runtime: backend, estado, audio ──────────────────────────────────────────
func _build_runtime() -> void:
	backend = BackendClientScript.new()
	backend.offline_demo = demo_mode
	backend.configure(
		String(ProjectSettings.get_setting("jarvis/ipc_host", "127.0.0.1")),
		int(ProjectSettings.get_setting("jarvis/ipc_port", 8765))
	)
	add_child(backend)

	state_controller = StateControllerScript.new()
	add_child(state_controller)

	audio = AudioReactiveScript.new()
	add_child(audio)
	tts_audio = AudioReactiveScript.new()
	add_child(tts_audio)
	tts_audio.intensity_changed.connect(func(value: float):
		if agent and _mode_id == MODE_AGENT:
			agent.neural_field.set_tts_intensity(value)
	)

	backend.message_received.connect(_on_backend_message)
	backend.connected_to_backend.connect(func(): state_controller.connection = "local")
	backend.disconnected_from_backend.connect(func():
		_agent_snapshot.clear()
		audio.reset()
		tts_audio.reset()
		if agent:
			agent.disconnected()
		state_controller.apply_message({"version": 1, "type": "backend_disconnected", "payload": {}})
	)
	state_controller.state_changed.connect(_on_state_changed)
	state_controller.status_changed.connect(_on_status_changed)
	state_controller.activity_changed.connect(_on_activity_changed)
	state_controller.settings_changed.connect(_on_settings_changed)
	state_controller.command_catalog_changed.connect(_on_command_catalog_changed)
	state_controller.ui_command_received.connect(_on_ui_command)
	state_controller.capability_result_received.connect(_on_capability_result)
	audio.intensity_changed.connect(_on_audio_changed)

# ── Superficies: widget compacto + panel expandido ────────────────────────────
func _build_surfaces() -> void:
	var agent_scene := load("res://scenes/AgentView.tscn")
	agent = agent_scene.instantiate()
	add_child(agent)
	agent.set_demo(demo_mode)
	agent.apply_settings({"neural_density": _agent_profile, "reduced_motion": _demo_reduced})
	agent.command_requested.connect(func(command: String, payload: Dictionary): backend.send_command(command, payload))
	agent.settings_requested.connect(_open_settings_window)
	agent.expanded_requested.connect(func(): _set_mode(MODE_EXPANDED, false))

	var widget_scene := load("res://scenes/JarvisWidget.tscn")
	widget = widget_scene.instantiate()
	add_child(widget)

	var expanded_scene := load("res://scenes/ExpandedAssistant.tscn")
	expanded = expanded_scene.instantiate()
	add_child(expanded)

	var settings_scene := load("res://scenes/SettingsWindow.tscn")
	_settings_window = settings_scene.instantiate()
	add_child(_settings_window)

	_settings_window.setting_requested.connect(func(key: String, value): backend.send_command("set_setting", {"key": key, "value": value}))
	_settings_window.command_requested.connect(func(command: String, payload: Dictionary): backend.send_command(command, payload))
	_settings_window.bring_main_to_front_requested.connect(func(): _show_window(); get_tree().root.grab_focus())

	widget.settings_requested.connect(func(): _open_settings_window())
	widget.expand_requested.connect(func(): _set_mode(MODE_EXPANDED))
	widget.close_requested.connect(func(): _close_jarvis())
	widget.talk_requested.connect(func(): backend.send_command("activar_escucha", {"source": "boton_hablar"}))
	widget.hide_requested.connect(func(): backend.send_command("hide_widget", {}); _hide_window())
	widget.show_requested.connect(func(): backend.send_command("show_widget", {}); _show_window())
	widget.restart_requested.connect(func(): backend.send_command("restart_ui", {}))
	widget.exit_requested.connect(_close_jarvis)
	widget.set_setting_requested.connect(func(key: String, value): backend.send_command("set_setting", {"key": key, "value": value}))

	expanded.collapse_requested.connect(func(): _set_mode(MODE_AGENT if _requested_mode_id == MODE_AGENT else MODE_COMPACT, false))
	expanded.command_requested.connect(_on_expanded_command)

	_on_status_changed(state_controller.snapshot())
	_on_audio_changed(0.0)
	_layout_surfaces()
	if disable_neural_render:
		if widget and widget.neural_field:
			widget.neural_field.set_render_enabled(false)
		if expanded and expanded.neural_field:
			expanded.neural_field.set_render_enabled(false)

# ── Mensajes del backend ──────────────────────────────────────────────────────
func _on_backend_message(message: Dictionary) -> void:
	var msg_type := String(message.get("type", ""))
	var payload: Dictionary = message.get("payload", {})
	if msg_type == "agent_snapshot":
		_apply_agent_snapshot(payload)
		return
	if msg_type == "audio_level":
		if _mode_id != MODE_AGENT or (bool(_agent_snapshot.get("microphone_open", false)) and payload.get("source") == "microphone"):
			audio.set_level(_normalized_level(payload.get("audio_intensity")))
	elif msg_type == "tts_level":
		_tts_level = _normalized_level(payload.get("tts_level"))
		if _agent_snapshot.get("state") == "SPEAKING" and payload.get("source") == "tts":
			tts_audio.set_level(_tts_level)
		if widget:
			widget.set_tts_intensity(_tts_level)
		if expanded and _mode_id == MODE_EXPANDED:
			expanded.set_tts_intensity(_tts_level)
	elif msg_type == "ui_expand":
		_set_mode(MODE_EXPANDED, false)
	elif msg_type == "ui_collapse":
		_set_mode(MODE_COMPACT, false)
	elif msg_type == "ui_hide":
		_hide_window()
	elif msg_type == "ui_show":
		_show_window()
	elif msg_type == "ui_exit":
		get_tree().quit()
	elif msg_type == "ui_command":
		return  # legado — ignorar productivamente
	else:
		state_controller.apply_message(message)
	if expanded and _mode_id == MODE_EXPANDED and not ["audio_level", "tts_level", "activity_state"].has(msg_type):
		expanded.add_activity(msg_type, payload)

func _normalized_level(value: Variant) -> float:
	if typeof(value) not in [TYPE_FLOAT, TYPE_INT] or not is_finite(float(value)):
		return 0.0
	return clampf(float(value), 0.0, 1.0)

func _apply_agent_snapshot(payload: Dictionary) -> void:
	var seq: Variant = payload.get("seq")
	if typeof(seq) not in [TYPE_INT, TYPE_FLOAT] or int(seq) <= int(_agent_snapshot.get("seq", -1)):
		return
	if not agent.PALETTE.has(payload.get("state")):
		return
	_agent_snapshot = payload
	if not bool(payload.get("microphone_open", false)):
		audio.reset()
	if payload.get("state") != "SPEAKING":
		tts_audio.reset()
	agent.apply_snapshot(payload)
	if _mode_id == MODE_AGENT and _agent_rendering:
		Engine.max_fps = agent.frame_budget()

# ── Señales del estado ────────────────────────────────────────────────────────
func _on_state_changed(next_state: String) -> void:
	if _mode_id != MODE_AGENT:
		_apply_frame_budget(next_state)
	if widget and widget.neural_field:
		widget.neural_field.set_agent_state(next_state)
	if expanded and expanded.neural_field:
		expanded.neural_field.set_agent_state(next_state)

func _on_status_changed(snapshot: Dictionary) -> void:
	if widget:
		widget.apply_snapshot(snapshot)
	if expanded and _mode_id == MODE_EXPANDED:
		expanded.apply_snapshot(snapshot)

func _on_audio_changed(value: float) -> void:
	if agent and _mode_id == MODE_AGENT:
		agent.neural_field.set_audio_intensity(value)
	if widget:
		widget.set_audio_intensity(value)
	if expanded and _mode_id == MODE_EXPANDED:
		expanded.set_audio_intensity(value)

func _on_activity_changed(activity: Dictionary) -> void:
	if agent and _mode_id == MODE_AGENT:
		agent.neural_field.set_activity_state(activity)
	if widget:
		widget.apply_activity_state(activity)
	if expanded and _mode_id == MODE_EXPANDED:
		expanded.apply_activity_state(activity)

func _on_settings_changed(settings: Dictionary) -> void:
	DisplayServer.window_set_flag(DisplayServer.WINDOW_FLAG_ALWAYS_ON_TOP, _mode_id != MODE_AGENT and bool(settings.get("always_on_top", false)))
	if agent and not demo_mode:
		agent.apply_settings(settings)
		if _mode_id == MODE_AGENT and _agent_rendering:
			Engine.max_fps = agent.frame_budget()
	if widget:
		widget.apply_settings(settings)
	if _settings_window:
		_settings_window.apply_settings(settings)
	if expanded and _mode_id == MODE_EXPANDED:
		expanded.apply_settings(settings)
		_expanded_settings_dirty = false
	else:
		_expanded_settings_dirty = true

func _on_command_catalog_changed(catalog: Array) -> void:
	if _settings_window:
		_settings_window.apply_command_catalog(catalog)
	if expanded and _mode_id == MODE_EXPANDED:
		expanded.apply_command_catalog(catalog)
		_expanded_catalog_dirty = false
	else:
		_expanded_catalog_dirty = true

func _on_capability_result(result: Dictionary) -> void:
	if expanded:
		expanded.add_activity("capability_result", result)

func _open_settings_window() -> void:
	if _settings_window:
		_settings_window.open_settings()

func _on_expanded_command(command: String, payload: Dictionary) -> void:
	if command == "exit_jarvis":
		_close_jarvis()
	else:
		backend.send_command(command, payload)

func _on_ui_command(command: String, _payload: Dictionary) -> void:
	match command:
		"open_settings":
			_open_settings_window()
		"expand_widget":
			_set_mode(MODE_EXPANDED, false)
		"collapse_widget":
			_set_mode(MODE_COMPACT, false)
		"hide_widget":
			_hide_window()
		"show_widget":
			_show_window()
		"exit_jarvis":
			_close_jarvis()

# ── Cambio de modo ────────────────────────────────────────────────────────────
# next_id: MODE_COLLAPSED / MODE_COMPACT / MODE_EXPANDED
func _set_mode(next_id: int, notify_backend := true) -> void:
	if next_id == _mode_id:
		return
	# Guardar geometría del modo que se abandona
	var cur_pos  := DisplayServer.window_get_position()
	var cur_size := DisplayServer.window_get_size()
	if _mode_id == MODE_COMPACT:
		_last_compact_pos  = cur_pos
		_last_compact_size = cur_size
	elif _mode_id == MODE_EXPANDED:
		_last_expanded_pos  = cur_pos
		_last_expanded_size = cur_size

	_mode_id = next_id
	DisplayServer.window_set_flag(DisplayServer.WINDOW_FLAG_BORDERLESS, _mode_id != MODE_AGENT)
	DisplayServer.window_set_flag(DisplayServer.WINDOW_FLAG_ALWAYS_ON_TOP, _mode_id != MODE_AGENT and bool(state_controller.settings.get("always_on_top", false)))

	# Ajustar geometría de ventana para el nuevo modo
	_apply_mode_geometry()
	_layout_surfaces()

	if notify_backend and _mode_id != MODE_AGENT:
		match _mode_id:
			MODE_EXPANDED:
				backend.send_command("expand_widget", {})
			MODE_COLLAPSED:
				backend.send_command("collapse_widget", {"mode": "COLLAPSED"})
			_:
				backend.send_command("collapse_widget", {})

	_save_pending = true
	_save_timer   = 0.0

# Aplica geometría de ventana al cambiar de modo.
# NO impone tamaño fijo — solo garantiza mínimos.
func _apply_mode_geometry() -> void:
	var rect     := _screen_rect()
	var cur_size := DisplayServer.window_get_size()
	var cur_pos  := DisplayServer.window_get_position()

	if _mode_id == MODE_AGENT:
		var cfg := ConfigFile.new()
		cfg.load(_config_path())
		var maximum := Vector2i(maxi(1, rect.size.x - 24), maxi(1, rect.size.y - 46))
		var minimum := Vector2i(mini(380, maximum.x), mini(480, maximum.y))
		get_window().min_size = minimum
		var requested := Vector2i(cfg.get_value("agent_window", "size", Vector2i(560, 680)))
		DisplayServer.window_set_size(requested.clamp(minimum, maximum))
		_center_window_once()
		return
	get_window().min_size = Vector2i.ZERO
	if _mode_id == MODE_EXPANDED:
		# Restaurar tamaño expandido previo o proponer mínimo necesario
		var target_size := _last_expanded_size
		# Mínimo para modo expandido
		var min_w := 560
		var min_h := 520
		if target_size.x < min_w or target_size.y < min_h:
			target_size = Vector2i(max(target_size.x, min_w), max(target_size.y, min_h))
		# Solo crecer si el actual es insuficiente
		if cur_size.x < target_size.x or cur_size.y < target_size.y:
			var new_size := Vector2i(max(cur_size.x, target_size.x), max(cur_size.y, target_size.y))
			new_size.x = min(new_size.x, rect.size.x - 16)
			new_size.y = min(new_size.y, rect.size.y - 16)
			DisplayServer.window_set_size(new_size)
		# Restaurar posición del modo expandido (sin recentrar)
		var target_pos := _last_expanded_pos
		if _last_expanded_pos == Vector2i(60, 60) and _last_compact_pos != Vector2i(60, 60):
			target_pos = cur_pos  # mantener posición actual si no hay historial expandido
		_set_window_position_clamped(target_pos)
	else:
		# Modo compacto: restaurar tamaño compacto previo
		var target_size := _last_compact_size
		var min_w := 300
		var min_h := 520
		if target_size.x < min_w or target_size.y < min_h:
			target_size = Vector2i(max(target_size.x, min_w), max(target_size.y, min_h))
		DisplayServer.window_set_size(target_size)
		_set_window_position_clamped(_last_compact_pos)

# ── Layout de superficies (sin recrear nodos) ─────────────────────────────────
func _layout_surfaces() -> void:
	var win_size      := DisplayServer.window_get_size()
	var expanded_active := _mode_id == MODE_EXPANDED
	var agent_active := _mode_id == MODE_AGENT
	var widget_active := not expanded_active and not agent_active
	if agent:
		agent.visible = agent_active
		agent.neural_field.set_render_enabled(agent_active and _agent_rendering and not disable_neural_render)
		if agent_active:
			Engine.max_fps = agent.frame_budget() if _agent_rendering else 5
	if widget:
		widget.visible       = widget_active
		widget.modulate.a    = 1.0
		widget.mouse_filter  = Control.MOUSE_FILTER_STOP if widget_active else Control.MOUSE_FILTER_IGNORE
		widget.anchor_left   = 0; widget.anchor_top    = 0
		widget.anchor_right  = 1; widget.anchor_bottom = 1
		widget.offset_left   = 0; widget.offset_top    = 0
		widget.offset_right  = 0; widget.offset_bottom = 0
		if widget.neural_field and widget.neural_field.has_method("set_render_enabled"):
			widget.neural_field.set_render_enabled(widget_active and not disable_neural_render)
		if widget_active and widget.has_method("apply_responsive_layout"):
			widget.apply_responsive_layout(win_size)
	if expanded:
		expanded.visible      = expanded_active
		expanded.modulate.a   = 1.0
		expanded.mouse_filter = Control.MOUSE_FILTER_STOP if expanded_active else Control.MOUSE_FILTER_IGNORE
		expanded.anchor_left  = 0; expanded.anchor_top    = 0
		expanded.anchor_right = 1; expanded.anchor_bottom = 1
		expanded.offset_left  = 0; expanded.offset_top    = 0
		expanded.offset_right = 0; expanded.offset_bottom = 0
		if expanded.neural_field and expanded.neural_field.has_method("set_render_enabled"):
			expanded.neural_field.set_render_enabled(expanded_active and not disable_neural_render)
		if expanded_active:
			expanded.apply_snapshot(state_controller.snapshot())
			if _expanded_settings_dirty:
				expanded.apply_settings(state_controller.settings)
				_expanded_settings_dirty = false
			if _expanded_catalog_dirty:
				expanded.apply_command_catalog(state_controller.command_catalog)
				_expanded_catalog_dirty = false
			expanded.apply_activity_state(state_controller.activity_state)
			if expanded.has_method("apply_responsive_layout"):
				expanded.apply_responsive_layout(win_size)

# ── Ventana ───────────────────────────────────────────────────────────────────
func _close_jarvis() -> void:
	_save_window()
	get_tree().quit()


func _hide_window() -> void:
	Engine.max_fps = 1
	if widget and widget.neural_field:
		widget.neural_field.set_render_enabled(false)
	if expanded and expanded.neural_field:
		expanded.neural_field.set_render_enabled(false)
	DisplayServer.window_set_mode(DisplayServer.WINDOW_MODE_MINIMIZED)

func _show_window() -> void:
	DisplayServer.window_set_mode(DisplayServer.WINDOW_MODE_WINDOWED)
	_apply_frame_budget(state_controller.state)
	_layout_surfaces()

func _apply_frame_budget(current_state: String) -> void:
	if current_state in ["IDLE", "BACKEND_DISCONNECTED"]:
		Engine.max_fps = 15
	else:
		Engine.max_fps = 30

# ── Demo ──────────────────────────────────────────────────────────────────────
func _drive_demo(delta: float) -> void:
	if _mode_id == MODE_AGENT:
		_demo_clock += delta
		_drive_agent_demo()
		return
	var states := ["IDLE", "WAKE", "LISTENING", "UNDERSTANDING", "THINKING", "EXECUTING", "SPEAKING", "SUCCESS"]
	var idx := int(Time.get_ticks_msec() / 1800) % states.size()
	var selected_state: String = demo_state if demo_state != "" else String(states[idx])
	state_controller.set_state(selected_state)
	if selected_state != "IDLE":
		state_controller.user_text           = "Abre Antigravity"
		state_controller.intent_text         = "Abrir aplicación"
		state_controller.action_text         = "Abriendo Antigravity…"
		state_controller.last_interaction_ms = Time.get_ticks_msec()
	if expanded and demo_section != "":
		expanded.call_deferred("mostrar_seccion", demo_section)
	var activity := {
		"listening_intensity": (sin(Time.get_ticks_msec() * 0.004) + 1.0) * 0.35 if selected_state == "LISTENING" else 0.05,
		"speech_processing":   0.55 if selected_state == "UNDERSTANDING" else 0.0,
		"reasoning_activity":  1.0  if selected_state == "THINKING"      else 0.0,
		"memory_activity":     0.65 if selected_state == "THINKING"      else 0.0,
		"tool_activity":       0.8  if selected_state == "EXECUTING"     else 0.0,
		"tts_activity":        0.9  if selected_state == "SPEAKING"      else 0.0,
		"error_activity":      0.0,
		"last_event":          "demo.visual"
	}
	_on_activity_changed(activity)
	state_controller.status_changed.emit(state_controller.snapshot())
	audio.set_level((sin(Time.get_ticks_msec() * 0.006) + 1.0) * 0.5)

func _drive_agent_demo() -> void:
	var states := ["IDLE", "LISTENING", "THINKING", "SPEAKING", "LEARNING", "EXECUTING", "CONFIRMATION", "ERROR", "SUCCESS", "BACKEND_DISCONNECTED"]
	var selected: String = demo_state if agent.PALETTE.has(demo_state) else states[int(_demo_clock / 2.2) % states.size()]
	var details := {
		"LISTENING": "Una frase · micrófono de demostración",
		"THINKING": "Verificando la intención de la petición",
		"SPEAKING": "Respuesta de demostración",
		"LEARNING": "Simulación de una relación guardada",
		"EXECUTING": "Acción de prueba en curso",
		"CONFIRMATION": "¿Confirmas los cambios de esta prueba?",
		"ERROR": "No se pudo completar la acción de prueba.",
		"BACKEND_DISCONNECTED": "El núcleo local no está conectado.",
	}
	var microphone := selected == "LISTENING"
	if _demo_last_state != selected:
		_demo_last_state = selected
		agent.apply_snapshot({
			"state": selected, "detail": details.get(selected, ""),
			"microphone_open": microphone, "listening_requested": microphone, "voice_enabled": true,
			"route": ["Petición", "Interpretación", "Cálculo local"] if selected == "THINKING" else [
				"Petición", "Intención", "Herramienta"] if selected == "EXECUTING" else [],
			"route_lane": 2 if selected in ["THINKING", "EXECUTING"] else 0,
			"memory_total": 46 if selected == "LEARNING" else 28,
		})
		agent.neural_field.set_activity_state({"memory_activity": 0.6 if selected == "THINKING" else 0.0})
		Engine.max_fps = agent.frame_budget()
	var level := (sin(_demo_clock * 8.0) + 1.0) * 0.40 + 0.10
	agent.neural_field.set_audio_intensity(level if microphone else 0.0)
	agent.neural_field.set_tts_intensity(level if selected == "SPEAKING" else 0.0)

# ── Diagnóstico ───────────────────────────────────────────────────────────────
func _emit_diagnostic_metrics(delta: float) -> void:
	_diag_accumulator += delta
	if _diag_accumulator < 1.0:
		return
	_diag_accumulator = 0.0
	var metrics := {
		"fps":               Performance.get_monitor(Performance.TIME_FPS),
		"frame_ms":          delta * 1000.0,
		"static_bytes":      OS.get_static_memory_usage(),
		"video_bytes":       RenderingServer.get_rendering_info(RenderingServer.RENDERING_INFO_VIDEO_MEM_USED),
		"object_count":      Performance.get_monitor(Performance.OBJECT_COUNT),
		"node_count":        Performance.get_monitor(Performance.OBJECT_NODE_COUNT),
		"resource_count":    Performance.get_monitor(Performance.OBJECT_RESOURCE_COUNT),
		"orphan_node_count": Performance.get_monitor(Performance.OBJECT_ORPHAN_NODE_COUNT),
		"waveform_length":   widget.get_waveform_length() if widget and widget.has_method("get_waveform_length") else 0,
		"pulse_count":       agent.neural_field.get_active_pulse_count() if _mode_id == MODE_AGENT else widget.neural_field.get_active_pulse_count() if widget and widget.neural_field and widget.neural_field.has_method("get_active_pulse_count") else 0
	}
	print("JARVIS_GODOT_METRICS=" + JSON.stringify(metrics))

func _save_screenshot(path: String) -> void:
	await RenderingServer.frame_post_draw
	var image := get_viewport().get_texture().get_image()
	image.save_png(path)
	if _fps_samples.size() > 0:
		var total := 0.0
		for fps in _fps_samples:
			total += fps
		print("JARVIS_GODOT_AVG_FPS=", total / _fps_samples.size())

# ── Persistencia ──────────────────────────────────────────────────────────────
func _config_path() -> String:
	return "user://jarvis_godot_ui.cfg"

func _restore_window() -> void:
	var cfg := ConfigFile.new()
	if cfg.load(_config_path()) == OK:
		var x    := int(cfg.get_value("window", "x",      60))
		var y    := int(cfg.get_value("window", "y",      60))
		var w    := int(cfg.get_value("window", "width",  360))
		var h    := int(cfg.get_value("window", "height", 720))
		var mode := String(cfg.get_value("window", "mode", "COMPACT")).to_upper()
		# Guardar tamaños históricos
		if mode == "COMPACT":
			_last_compact_size = Vector2i(w, h)
			_last_compact_pos  = Vector2i(x, y)
		else:
			_last_expanded_size = Vector2i(w, h)
			_last_expanded_pos  = Vector2i(x, y)
		_first_run = false
		# Aplicar tamaño restaurado
		DisplayServer.window_set_size(Vector2i(w, h))
		_set_window_position_clamped(Vector2i(x, y))

		if _settings_window and cfg.has_section("settings_window"):
			var sx := int(cfg.get_value("settings_window", "x", 120))
			var sy := int(cfg.get_value("settings_window", "y", 120))
			var sw := int(cfg.get_value("settings_window", "width", 760))
			var sh := int(cfg.get_value("settings_window", "height", 620))
			_settings_window.size = Vector2i(max(620, sw), max(520, sh))
			_settings_window.position = _clamp_position(Vector2i(sx, sy), _settings_window.size)
	else:
		# Primer inicio: centrar UNA vez
		_first_run = true
		_center_window_once()

func _center_window_once() -> void:
	var rect  := _screen_rect()
	var wsize := DisplayServer.window_get_size()
	var cx    := rect.position.x + (rect.size.x - wsize.x) / 2
	var cy    := rect.position.y + (rect.size.y - wsize.y) / 2
	DisplayServer.window_set_position(Vector2i(cx, cy))

func _save_window() -> void:
	if demo_mode:
		return
	var cfg := ConfigFile.new()
	cfg.load(_config_path())
	if _mode_id == MODE_AGENT:
		if DisplayServer.window_get_mode() == DisplayServer.WINDOW_MODE_WINDOWED:
			cfg.set_value("agent_window", "size", DisplayServer.window_get_size())
			cfg.save(_config_path())
		return
	var pos    := DisplayServer.window_get_position()
	var wsize  := DisplayServer.window_get_size()
	cfg.set_value("window", "x",      pos.x)
	cfg.set_value("window", "y",      pos.y)
	cfg.set_value("window", "width",  wsize.x)
	cfg.set_value("window", "height", wsize.y)
	cfg.set_value("window", "mode",   _mode_id_to_str(_mode_id))
	cfg.set_value("window", "screen", DisplayServer.window_get_current_screen())

	if _settings_window:
		cfg.set_value("settings_window", "x",      _settings_window.position.x)
		cfg.set_value("settings_window", "y",      _settings_window.position.y)
		cfg.set_value("settings_window", "width",  _settings_window.size.x)
		cfg.set_value("settings_window", "height", _settings_window.size.y)

	cfg.save(_config_path())

# ── Utilidades de pantalla ────────────────────────────────────────────────────
func _screen_rect() -> Rect2i:
	var screen := DisplayServer.window_get_current_screen()
	return DisplayServer.screen_get_usable_rect(screen)

func _set_window_position_clamped(pos: Vector2i) -> void:
	DisplayServer.window_set_position(_clamp_position(pos, DisplayServer.window_get_size()))

func _clamp_position(pos: Vector2i, window_size: Vector2i) -> Vector2i:
	var rect           := _screen_rect()
	var visible_header := Vector2i(min(window_size.x, 160), 48)
	var min_x := rect.position.x - window_size.x + visible_header.x
	var max_x := rect.position.x + rect.size.x - visible_header.x
	var min_y := rect.position.y
	var max_y := rect.position.y + rect.size.y - visible_header.y
	return Vector2i(clamp(pos.x, min_x, max_x), clamp(pos.y, min_y, max_y))

# ── Helpers de conversión de modo ─────────────────────────────────────────────
func _mode_str_to_id(s: String) -> int:
	match s.to_upper():
		"AGENT": return MODE_AGENT
		"EXPANDED":  return MODE_EXPANDED
		"COLLAPSED": return MODE_COLLAPSED
		_:           return MODE_COMPACT

func _mode_id_to_str(id: int) -> String:
	match id:
		MODE_AGENT: return "AGENT"
		MODE_EXPANDED:  return "EXPANDED"
		MODE_COLLAPSED: return "COLLAPSED"
		_:              return "COMPACT"
