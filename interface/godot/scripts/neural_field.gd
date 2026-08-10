extends Control
class_name JarvisNeuralField

const ThemeManagerScript := preload("res://scripts/theme_manager.gd")

@export var node_count := 72
@export var connection_density := 0.42
@export var effect_intensity := 0.86
@export var reduced_motion := false
@export var animation_speed := 0.72
@export var quality := "MEDIUM"

var state := "IDLE"
var audio_intensity := 0.0
var tts_intensity := 0.0
var activity_state := {
    "listening_intensity": 0.0,
    "speech_processing": 0.0,
    "reasoning_activity": 0.0,
    "memory_activity": 0.0,
    "tool_activity": 0.0,
    "tts_activity": 0.0,
    "error_activity": 0.0
}
var theme_manager
var nodes: Array[Dictionary] = []
var edges: Array[Dictionary] = []
var _time := 0.0
var _redraw_accumulator := 0.0
var _render_enabled := true
var _target_update_hz := 24.0
var _wake_pulse := 0.0
var _last_state := "IDLE"
var _primary := Color.html("#0044FF")
var _secondary := Color.html("#00E5FF")
var _gold := Color.html("#FFB000")
var _violet := Color.html("#8257FF")
var _amber := Color.html("#FF8500")
var _error := Color.html("#FF355D")

func _ready() -> void:
    theme_manager = ThemeManagerScript.new()
    add_child(theme_manager)
    _apply_quality()
    _generate_field()
    set_process(true)

func set_agent_state(value: String) -> void:
    var next_state := value.to_upper()
    if next_state == "WAKE" and state != "WAKE":
        _wake_pulse = 1.0
    _last_state = state
    state = next_state
    if theme_manager:
        var palette: Dictionary = theme_manager.state_palette(state)
        _primary = _primary.lerp(palette["primary"], 0.25)
        _secondary = _secondary.lerp(palette["secondary"], 0.25)

func set_audio_intensity(value: float) -> void:
    audio_intensity = clamp(value, 0.0, 1.0)

func set_tts_intensity(value: float) -> void:
    tts_intensity = clamp(value, 0.0, 1.0)

func set_activity_state(value: Dictionary) -> void:
    for key in activity_state.keys():
        if value.has(key):
            activity_state[key] = clamp(float(value[key]), 0.0, 1.0)

func get_active_pulse_count() -> int:
    return 0

func set_render_enabled(value: bool) -> void:
    _render_enabled = value
    set_process(value)

func set_theme_name(value: String) -> void:
    if theme_manager:
        theme_manager.set_theme(value)

func apply_visual_settings(settings: Dictionary) -> void:
    if settings.has("theme"):
        set_theme_name(String(settings["theme"]))
    if settings.has("reduced_motion"):
        reduced_motion = bool(settings["reduced_motion"])
    if settings.has("effect_intensity"):
        effect_intensity = clamp(float(settings["effect_intensity"]), 0.0, 1.0)
    if settings.has("animation_speed"):
        animation_speed = clamp(float(settings["animation_speed"]), 0.2, 1.4)
    var density := String(settings.get("neural_density", quality)).to_upper()
    _target_update_hz = 18.0 if density == "LOW" else 24.0 if density == "MEDIUM" else 30.0
    if settings.has("neural_density") and String(settings["neural_density"]).to_upper() != quality:
        quality = String(settings["neural_density"]).to_upper()
        _apply_quality()
        _generate_field()

func _process(delta: float) -> void:
    if not _render_enabled:
        return
    _time += delta * (0.22 if reduced_motion else animation_speed)
    _wake_pulse = max(0.0, _wake_pulse - delta * 1.75)
    if theme_manager:
        var palette: Dictionary = theme_manager.state_palette(state)
        _primary = _primary.lerp(palette["primary"], min(1.0, delta * 2.4))
        _secondary = _secondary.lerp(palette["secondary"], min(1.0, delta * 2.4))
    _redraw_accumulator += delta
    var interval: float = 1.0 / max(1.0, _target_update_hz)
    if _redraw_accumulator >= interval:
        _redraw_accumulator = 0.0
        queue_redraw()

func _draw() -> void:
    var safe_margin_x: float = clamp(size.x * 0.11, 10.0, 32.0)
    var safe_margin_y: float = clamp(size.y * 0.09, 8.0, 26.0)
    var safe_size := Vector2(max(24.0, size.x - safe_margin_x * 2.0), max(24.0, size.y - safe_margin_y * 2.0))
    var center := _dynamic_center(safe_size)
    var min_dim: float = min(safe_size.x, safe_size.y) * 0.72

    # LOD: reducción de conexiones visibles según tamaño del panel
    var panel_min: float = minf(size.x, size.y)
    var lod_ratio: float
    if panel_min < 200.0:
        lod_ratio = 0.45
    elif panel_min < 280.0:
        lod_ratio = 0.65
    elif panel_min < 340.0:
        lod_ratio = 0.80
    else:
        lod_ratio = 1.0
    # Factor de escala visual para radios y anchos de línea
    var scale_factor: float = clamp(panel_min / 360.0, 0.75, 1.35)

    var listening: float = _activity("listening_intensity")
    var reasoning: float = _activity("reasoning_activity")
    var memory: float = _activity("memory_activity")
    var tool: float = _activity("tool_activity")
    var tts: float = max(_activity("tts_activity"), tts_intensity)
    var error_level: float = _activity("error_activity")
    var energy: float = _state_energy() + audio_intensity * 0.30 + tts * 0.32 + reasoning * 0.22 + tool * 0.16
    var morph: Vector2 = _state_morph(reasoning, listening, tts)

    draw_circle(center, min_dim * (0.49 + energy * 0.11), Color(_primary.r, _primary.g, _primary.b, 0.030 * effect_intensity))
    draw_circle(center, min_dim * (0.31 + tts * 0.05), Color(_violet.r, _violet.g, _violet.b, 0.055 * tts * effect_intensity))
    draw_circle(center, min_dim * (0.54 + listening * 0.05), Color(_secondary.r, _secondary.g, _secondary.b, 0.038 * listening * effect_intensity))
    if error_level > 0.01:
        draw_circle(center, min_dim * 0.53, Color(_error.r, _error.g, _error.b, 0.055 * error_level))
    _draw_hologram_rings(center, min_dim, energy, listening, tts)

    var positions: Array[Vector2] = []
    for n in nodes:
        positions.append(_node_position(n, center, min_dim, morph, energy, reasoning))

    # Dibujar conexiones con LOD (slice mantiene el tipo Array[Dictionary])
    var edge_limit := int(edges.size() * lod_ratio)
    for edge in edges.slice(0, edge_limit):
        var a: int = edge["a"]
        var b: int = edge["b"]
        if a >= positions.size() or b >= positions.size():
            continue
        var lane: int = edge["lane"]
        var lane_boost: float = _lane_boost(lane, reasoning, memory, tool, tts, listening)
        var hot: float = fmod(_time * (0.62 + energy * 0.7 + lane_boost * 0.8) + float(edge["phase"]), 1.0)
        var active: bool = hot < (0.16 + lane_boost * 0.13)
        var c: Color = _lane_color(lane, listening, reasoning, memory, tool, tts, error_level)
        var alpha: float = (0.06 + float(edge["weight"]) * 0.09 + lane_boost * 0.18 + (0.18 if active else 0.0)) * effect_intensity
        var line_w: float = (1.0 + lane_boost * 1.4 + (0.8 if active else 0.0)) * scale_factor
        draw_line(positions[a], positions[b], Color(c.r, c.g, c.b, alpha), line_w, true)
        if active:
            var pulse_position: Vector2 = positions[a].lerp(positions[b], min(1.0, hot / max(0.08, 0.25 + lane_boost * 0.10)))
            draw_circle(pulse_position, (2.0 + lane_boost * 4.4) * scale_factor, Color(c.r, c.g, c.b, 0.72 * effect_intensity))

    for i in positions.size():
        var ni := nodes[i]
        var cluster: int = ni["cluster"]
        var cluster_boost: float = _lane_boost(cluster, reasoning, memory, tool, tts, listening)
        var active_node: bool = fmod(_time * (0.82 + cluster_boost * 1.0) + float(ni["phase"]), 1.0) < 0.12 + cluster_boost * 0.15
        var radius: float = (2.0 + float(ni["importance"]) * 2.2 + audio_intensity * 2.2 + tts * 2.0 + cluster_boost * 2.8) * (1.22 if active_node else 1.0) * scale_factor
        var c: Color = _lane_color(cluster, listening, reasoning, memory, tool, tts, error_level) if active_node else _primary
        draw_circle(positions[i], radius * 4.2, Color(c.r, c.g, c.b, 0.050 * effect_intensity))
        draw_circle(positions[i], radius, Color(c.r, c.g, c.b, 0.80 * effect_intensity))

    var core_color: Color = _violet if tts > 0.35 else _gold if reasoning > 0.30 or state == "THINKING" else _secondary if listening > 0.25 else _primary
    draw_circle(center, min_dim * (0.038 + energy * 0.024) * scale_factor, Color(core_color.r, core_color.g, core_color.b, 0.90))
    draw_circle(center, min_dim * (0.12 + max(audio_intensity, tts) * 0.055) * scale_factor, Color(core_color.r, core_color.g, core_color.b, 0.10 * effect_intensity))

func _generate_field() -> void:
    nodes.clear()
    edges.clear()
    var rng := RandomNumberGenerator.new()
    rng.seed = 4427
    for i in range(node_count):
        nodes.append({
            "angle": rng.randf_range(0.0, TAU),
            "radius": rng.randf_range(0.13, 0.53),
            "band": i % 5,
            "cluster": i % 6,
            "importance": rng.randf_range(0.15, 1.0),
            "phase": rng.randf(),
            "depth": rng.randf_range(0.75, 1.22),
            "jitter": Vector2(rng.randf_range(-0.08, 0.08), rng.randf_range(-0.08, 0.08))
        })
    for i in range(node_count):
        for j in range(i + 1, node_count):
            if rng.randf() > connection_density:
                continue
            if abs(int(nodes[i]["band"]) - int(nodes[j]["band"])) > 2:
                continue
            edges.append({"a": i, "b": j, "weight": rng.randf_range(0.1, 1.0), "phase": rng.randf(), "lane": int(nodes[i]["cluster"])})
            if edges.size() >= node_count * 4:
                return

func _dynamic_center(safe_size: Vector2) -> Vector2:
    var base := Vector2(size.x * 0.50, size.y * 0.48)
    var drift := Vector2(
        sin(_time * 0.31) * safe_size.x * 0.075,
        cos(_time * 0.23 + 0.7) * safe_size.y * 0.055
    )
    if state == "LISTENING":
        drift.x -= safe_size.x * 0.035
    elif state == "SPEAKING":
        drift.x += safe_size.x * 0.035
    elif state in ["AWAITING_REPLY", "ESPERANDO_RESPUESTA"]:
        drift.y += safe_size.y * 0.025
    drift *= 1.0 - _wake_pulse * 0.70
    return base + drift

func _node_position(n: Dictionary, center: Vector2, min_dim: float, morph: Vector2, energy: float, reasoning: float) -> Vector2:
    var angle := float(n["angle"]) + _time * (0.030 + float(n["band"]) * 0.007) * (1.0 + reasoning * 0.45)
    var base_radius := float(n["radius"]) * min_dim * float(n["depth"])
    var wobble := sin(_time * (0.8 + float(n["importance"])) + float(n["phase"]) * TAU) * min_dim * 0.017 * (1.0 + energy)
    var x := cos(angle) * (base_radius + wobble) * morph.x
    var y := sin(angle) * (base_radius + wobble) * morph.y
    var jitter: Vector2 = n["jitter"] * min_dim * (0.24 if reasoning > 0.4 else 0.09)
    return center + Vector2(x, y) + jitter

func _draw_hologram_rings(center: Vector2, min_dim: float, energy: float, listening: float, tts: float) -> void:
    var radii: Array[float] = [0.30, 0.42, 0.54, 0.63]
    for i in radii.size():
        var ring_radius: float = min_dim * (radii[i] + energy * 0.022 + tts * 0.018)
        var points := PackedVector2Array()
        var segments := 112
        for s in segments:
            var a := (float(s) / float(segments)) * TAU + _time * (0.12 + i * 0.05) * (1.0 if i % 2 == 0 else -1.0)
            var oval := 0.29 + i * 0.055 + listening * 0.06
            points.append(center + Vector2(cos(a) * ring_radius, sin(a) * ring_radius * oval))
        var c := _secondary if i % 2 == 0 else _violet
        draw_polyline(points, Color(c.r, c.g, c.b, (0.10 + energy * 0.08) * effect_intensity), 1.15, true)

func _lane_boost(lane: int, listening: float, reasoning: float, memory: float, tool: float, tts: float) -> float:
    match lane:
        0: return listening
        1: return reasoning
        2: return memory
        3: return tool
        4: return tts
        _: return max(0.0, audio_intensity * 0.35)

func _lane_color(lane: int, listening: float, reasoning: float, memory: float, tool: float, tts: float, error_level: float) -> Color:
    if error_level > 0.45:
        return _error
    match lane:
        0: return _secondary if listening > 0.05 else _primary
        1: return _gold if reasoning > 0.05 else _primary
        2: return _violet if memory > 0.05 else _primary
        3: return _amber if tool > 0.05 else _primary
        4: return _violet if tts > 0.05 else _primary
        _: return _primary

func _activity(key: String) -> float:
    return clamp(float(activity_state.get(key, 0.0)), 0.0, 1.0)

func _state_energy() -> float:
    match state:
        "WAKE": return 0.78 + _wake_pulse * 0.28
        "LISTENING": return 0.70
        "UNDERSTANDING": return 0.76
        "THINKING": return 0.90
        "AWAITING_REPLY", "ESPERANDO_RESPUESTA": return 0.68
        "EXECUTING": return 0.82
        "SPEAKING": return 0.88
        "SUCCESS": return 0.62
        "ERROR", "BACKEND_DISCONNECTED": return 0.35
        _: return 0.30

func _state_morph(reasoning: float, listening: float, tts: float) -> Vector2:
    if _wake_pulse > 0.05:
        var k := sin((1.0 - _wake_pulse) * PI)
        return Vector2(1.0 + k * 0.18, 1.0 + k * 0.12)
    if state == "LISTENING" or listening > 0.45:
        return Vector2(1.18, 0.90)
    if state in ["AWAITING_REPLY", "ESPERANDO_RESPUESTA"]:
        return Vector2(1.05 + sin(_time * 1.5) * 0.03, 1.05 + cos(_time * 1.5) * 0.03)
    if state == "THINKING" or reasoning > 0.35:
        return Vector2(1.08 + sin(_time) * 0.04, 1.05 + cos(_time * 0.7) * 0.05)
    if state == "SPEAKING" or tts > 0.35:
        return Vector2(1.0 + tts * 0.18, 1.0 + tts * 0.18)
    if state == "ERROR" or state == "BACKEND_DISCONNECTED":
        return Vector2(0.92, 0.86)
    return Vector2(1.0, 1.0)

func _apply_quality() -> void:
    match quality.to_upper():
        "LOW":
            node_count = 44
            connection_density = 0.24
            effect_intensity = min(effect_intensity, 0.58)
        "HIGH":
            node_count = 104
            connection_density = 0.43
        _:
            node_count = 78
            connection_density = 0.34
