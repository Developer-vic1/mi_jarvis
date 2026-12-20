extends Control
class_name JarvisNeuralField

const ThemeManagerScript := preload("res://scripts/theme_manager.gd")

@export var agent_style := false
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

const CORE_COLORS := {
    "IDLE": "#749FC7", "WAKE": "#749FC7", "LISTENING": "#27D8FF",
    "UNDERSTANDING": "#B48BFF", "THINKING": "#B48BFF", "SPEAKING": "#43DFD9",
    "LEARNING": "#FFB53C", "EXECUTING": "#21E890", "SUCCESS": "#42DF8B",
    "CONFIRMATION": "#FF9B46", "AWAITING_REPLY": "#F6AB59", "ERROR": "#FF3049",
    "BACKEND_DISCONNECTED": "#526D85",
}
const CORE_ROOTS := [
    Vector3(-0.09, 0.05, 0.77), Vector3(-0.46, 0.36, 0.40),
    Vector3(0.35, 0.25, 0.58), Vector3(0.42, -0.31, 0.31),
    Vector3(-0.33, -0.38, 0.43), Vector3(0.11, -0.36, -0.54),
    Vector3(-0.28, 0.26, -0.52), Vector3(0.40, 0.33, -0.39),
]
var _core_points := PackedVector3Array()
var _core_lanes := PackedInt32Array()
var _core_depths := PackedInt32Array()
var _core_edges: Array[Vector3i] = []
var _core_glow: GradientTexture2D
var _core_accent := Color("#749FC7")
var _core_pulses := 0
var _memory_points := 0
var _visible_memory := 0.0
var _route_lane := 0
var _pointer := Vector2.ZERO
var _arrival := 0.0

func _ready() -> void:
    if agent_style:
        var emission := CanvasItemMaterial.new()
        emission.blend_mode = CanvasItemMaterial.BLEND_MODE_ADD
        material = emission
        _make_core()
        return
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
    if agent_style and next_state != state:
        _arrival = 1.0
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

func set_memory_points(total: int) -> void:
    _memory_points = clampi(total, 0, 96)

func set_route_lane(lane: int) -> void:
    _route_lane = clampi(lane, 0, CORE_ROOTS.size() - 1)

func get_active_pulse_count() -> int:
    return _core_pulses if agent_style else 0

func set_render_enabled(value: bool) -> void:
    _render_enabled = value
    set_process(value)
    if value:
        queue_redraw()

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
    if agent_style:
        quality = density
        _target_update_hz = 60.0 if quality == "HIGH" else 20.0 if quality == "LOW" else 30.0
        queue_redraw()
        return
    _target_update_hz = 18.0 if density == "LOW" else 24.0 if density == "MEDIUM" else 30.0
    if settings.has("neural_density") and String(settings["neural_density"]).to_upper() != quality:
        quality = String(settings["neural_density"]).to_upper()
        _apply_quality()
        _generate_field()

func _process(delta: float) -> void:
    if not _render_enabled:
        return
    if agent_style:
        if not reduced_motion and state != "BACKEND_DISCONNECTED":
            _time += delta * animation_speed
        var target := Color(CORE_COLORS.get(state, "#749FC7"))
        _core_accent = _core_accent.lerp(target, 1.0 - exp(-delta * 7.0))
        _arrival = move_toward(_arrival, 0.0, delta * 1.65)
        _visible_memory = float(_memory_points) if reduced_motion else move_toward(_visible_memory, float(_memory_points), delta * 72.0)
        var local := get_local_mouse_position()
        var hover := Vector2.ZERO
        if not reduced_motion and Rect2(Vector2.ZERO, size).has_point(local):
            hover = (local / size - Vector2(0.5, 0.5)) * 2.0
        _pointer = _pointer.lerp(hover, 1.0 - exp(-delta * 4.2))
        queue_redraw()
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
    if agent_style:
        _draw_core()
        return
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


func _make_core() -> void:
    # Front and back clusters share a stable volume. Each layer grows from a
    # nearby parent, producing a tree of thicker roots and fine terminal fibers.
    var rng := RandomNumberGenerator.new()
    rng.seed = 77993
    var growth := PackedInt32Array()
    for root: Vector3 in CORE_ROOTS:
        _core_points.append(root)
        _core_lanes.append(_core_points.size() - 1)
        _core_depths.append(0)
        growth.append(0)
    for layer in range(1, 5):
        for lane in CORE_ROOTS.size():
            var count := 5 + ((lane * 3 + layer) % 5) + layer
            for i in count:
                var direction := Vector3(rng.randfn(), rng.randfn(), rng.randfn()).normalized()
                var root: Vector3 = CORE_ROOTS[lane]
                var point := root + direction * rng.randf_range(0.12, 0.21) * layer
                var shape := Vector3(1.04, 1.01 + sin(point.x * 4.0) * 0.05, 0.90)
                if point.length() > 0.99:
                    point = point.normalized() * rng.randf_range(0.87, 1.01)
                point *= shape
                var parent := lane
                var closest := INF
                for j in _core_points.size():
                    if _core_lanes[j] != lane or _core_depths[j] >= layer:
                        continue
                    var distance := point.distance_squared_to(_core_points[j]) + growth[j] * 0.023
                    if distance < closest:
                        parent = j
                        closest = distance
                growth[parent] += 1
                _core_edges.append(Vector3i(parent, _core_points.size(), lane))
                _core_points.append(point)
                _core_lanes.append(lane)
                _core_depths.append(layer)
                growth.append(0)
    # Lightweight lateral branches connect the otherwise separate clusters.
    for a in range(8, _core_points.size(), 2):
        var nearest := -1
        var closest := 0.09
        for b in range(a + 1, _core_points.size()):
            if _core_lanes[a] == _core_lanes[b]:
                continue
            var distance := _core_points[a].distance_squared_to(_core_points[b])
            if distance < closest:
                nearest = b
                closest = distance
        if nearest >= 0:
            _core_edges.append(Vector3i(a, nearest, -1))
    var interior := _core_points.size()
    for i in 108:
        var y := 1.0 - (i + 0.5) * 2.0 / 108.0
        var angle := float(i) * 2.399963 + rng.randf_range(-0.18, 0.18)
        var ring := sqrt(1.0 - y * y)
        var variation := 0.96 + 0.048 * sin(angle * 3.0) * cos(y * 5.0) + rng.randf_range(-0.07, 0.045)
        var point := Vector3(cos(angle) * ring, y * 1.01, sin(angle) * ring * 0.92) * variation
        var nearest := -1
        var closest := INF
        for j in interior:
            var distance := point.distance_squared_to(_core_points[j])
            if distance < closest:
                nearest = j
                closest = distance
        _core_edges.append(Vector3i(nearest, _core_points.size(), _core_lanes[nearest]))
        _core_points.append(point)
        _core_lanes.append(_core_lanes[nearest])
        _core_depths.append(5)
    for a in range(interior, _core_points.size(), 2):
        var nearest := -1
        var closest := 0.18
        for b in range(a + 1, _core_points.size()):
            var distance := _core_points[a].distance_squared_to(_core_points[b])
            if distance < closest:
                nearest = b
                closest = distance
        if nearest >= 0:
            _core_edges.append(Vector3i(a, nearest, -1))
    for index in [1, 2, 3, 4, 5, 6, 7]:
        _core_edges.append(Vector3i(0, index, index))
    var gradient := Gradient.new()
    gradient.offsets = PackedFloat32Array([0.0, 0.23, 0.55, 1.0])
    gradient.colors = PackedColorArray([Color.WHITE, Color(1, 1, 1, 0.42), Color(1, 1, 1, 0.11), Color(1, 1, 1, 0)])
    _core_glow = GradientTexture2D.new()
    _core_glow.gradient = gradient
    _core_glow.fill = GradientTexture2D.FILL_RADIAL
    _core_glow.fill_from = Vector2(0.5, 0.5)
    _core_glow.fill_to = Vector2(1.0, 0.5)
    _core_glow.width = 64
    _core_glow.height = 64


func _draw_core() -> void:
    if _core_glow == null or size.x < 10.0 or size.y < 10.0:
        return
    _core_pulses = 0
    var frozen := reduced_motion or state == "BACKEND_DISCONNECTED"
    var time := 0.0 if frozen else _time
    var center := size * Vector2(0.5, 0.51)
    var breath := sin(time * 1.16) * 0.015 if not frozen else 0.0
    var lift := _arrival * 0.014 if not frozen else 0.0
    var radius := minf(size.x * 0.389, size.y * 0.426) * (1.0 + breath + lift)
    var phase := time * (0.09 if state == "IDLE" else 0.15)
    var mic := audio_intensity if state == "LISTENING" else 0.0
    var speech := tts_intensity if state == "SPEAKING" else 0.0
    var talking := state == "SPEAKING"
    var cool := Color("#218DFF")
    var hot_blue := Color("#24D6FF")
    var violet := Color("#944BFF")
    var dim := 0.36 if state == "BACKEND_DISCONNECTED" else 0.72 if state == "IDLE" else 1.0
    _halo(center, radius * 1.41, Color("#173A83"), 0.24 * dim)
    _halo(center + Vector2(-0.19, 0.07) * radius, radius * 0.98, hot_blue, 0.065 * dim)
    _halo(center + Vector2(0.27, -0.15) * radius, radius * 0.95, violet, 0.078 * dim)
    _draw_orbits(center, radius, time, dim)
    if not frozen and (mic >= 0.016 or talking):
        # Listening contracts from the sides. Playback expands from the center.
        # In the absence of TTS PCM, only a subdued playback transition moves.
        var amplitude := maxf(speech, 0.10) if talking else mic
        _draw_voice_wave(center, radius, time, amplitude, talking)

    var positions := PackedVector2Array()
    var depths := PackedFloat32Array()
    var pitch := -0.12 + sin(time * 0.13) * 0.07 - _pointer.y * 0.10
    var yaw := phase + 0.22 + _pointer.x * 0.15
    var cy := cos(yaw)
    var sy := sin(yaw)
    var cx := cos(pitch)
    var sx := sin(pitch)
    for p in _core_points:
        var x := p.x * cy + p.z * sy
        var z := p.z * cy - p.x * sy
        var y := p.y * cx - z * sx
        z = z * cx + p.y * sx
        var perspective := 2.9 / (2.9 - z * 0.48)
        positions.append(center + Vector2(x, y) * radius * perspective)
        depths.append(z)

    var edge_stride := 2 if quality == "LOW" else 1
    var lit_lane := 0
    if state in ["THINKING", "UNDERSTANDING"]:
        lit_lane = 6 if float(activity_state["memory_activity"]) > 0.40 else _route_lane
    elif state in ["EXECUTING", "SUCCESS"]:
        lit_lane = _route_lane
    elif state == "LEARNING":
        lit_lane = 4
    elif state == "ERROR":
        lit_lane = 3
    for layer in 2:
        var filaments := PackedVector2Array()
        var colors := PackedColorArray()
        var roots := PackedVector2Array()
        var root_colors := PackedColorArray()
        var root_halos := PackedColorArray()
        for index in range(0, _core_edges.size(), edge_stride):
            var edge := _core_edges[index]
            var depth := (depths[edge.x] + depths[edge.y]) * 0.5
            if (depth >= 0.0) != (layer == 1):
                continue
            var a := positions[edge.x]
            var b := positions[edge.y]
            var cross_link := edge.z < 0
            var trunk := _core_depths[edge.x] < 1 and not cross_link
            var tangent := (b - a).orthogonal().normalized()
            var bend := tangent * minf(a.distance_to(b) * 0.22, radius * 0.09) * (1.0 if index % 2 == 0 else -1.0)
            var c := (a + b) * 0.5 + bend
            var near := clampf((depth + 0.8) * 0.58, 0.08, 1.0)
            var routed := edge.z == lit_lane or (state == "LEARNING" and edge.z == 1)
            var hot := not cross_link and routed and state not in ["IDLE", "BACKEND_DISCONNECTED", "CONFIRMATION", "AWAITING_REPLY"]
            var lane_tone := violet if edge.z in [2, 3, 6, 7] else hot_blue
            var palette_mix := 0.53 if state == "THINKING" else 0.19
            var tone := cool.lerp(lane_tone, 0.59)
            tone = tone.lerp(_core_accent, 0.78 if hot else palette_mix)
            if state == "CONFIRMATION" and (index % 3 == 0 or trunk):
                tone = tone.lerp(_core_accent, 0.66)
            var strength := (0.09 + near * 0.17 + (0.28 if trunk else 0.0) + (0.20 if hot else 0.0)) * dim
            if cross_link:
                strength *= 0.47
            var line := PackedVector2Array([a, a.lerp(c, 0.32).lerp(c.lerp(b, 0.32), 0.32),
                a.lerp(c, 0.67).lerp(c.lerp(b, 0.67), 0.67), b])
            var tint := Color(tone.lightened(0.23 if trunk else 0.08), strength)
            for segment in 3:
                if trunk:
                    roots.append(line[segment])
                    roots.append(line[segment + 1])
                    root_colors.append(tint)
                    root_halos.append(Color(tone, strength * 0.24))
                else:
                    filaments.append(line[segment])
                    filaments.append(line[segment + 1])
                    colors.append(tint)
            var signal_phase := fposmod(time * (0.49 + mic * 0.88 + speech * 0.75) - _core_depths[edge.x] * 0.115 + index % 5 * 0.028, 1.0)
            var active := hot or mic > 0.11 or speech > 0.13
            var quiet_impulse := state == "IDLE" and index % 47 == 0
            if not frozen and (active or quiet_impulse) and (index % 5 == 0 or trunk) and not cross_link and signal_phase < 0.49:
                var t := signal_phase / 0.49
                if state == "LISTENING":
                    t = 1.0 - t
                var glow := a.lerp(c, t).lerp(c.lerp(b, t), t)
                var tail := a.lerp(c, clampf(t - 0.14, 0.0, 1.0)).lerp(c.lerp(b, clampf(t - 0.14, 0.0, 1.0)), t)
                var power := sin(PI * t) * (1.0 if active else 0.34)
                var pulse_color := lane_tone.lerp(_core_accent, 0.65)
                draw_line(tail, glow, Color(pulse_color, power * 0.41), 1.35, true)
                _halo(glow, 11.0 if trunk else 5.8, pulse_color, 0.67 * power)
                draw_circle(glow, 1.42 if trunk else 0.88, Color(pulse_color.lightened(0.65), power), true, -1, true)
                _core_pulses += 1

        if not filaments.is_empty():
            draw_multiline_colors(filaments, colors, 0.8, true)
        if not roots.is_empty():
            draw_multiline_colors(roots, root_halos, 4.3, true)
            draw_multiline_colors(roots, root_colors, 1.25, true)

        for index in positions.size():
            var near := clampf((depths[index] + 0.83) * 0.59, 0.07, 1.0)
            if (depths[index] >= 0.0) != (layer == 1):
                continue
            var root := index < CORE_ROOTS.size()
            var lane := _core_lanes[index]
            var active := lane == lit_lane or (state == "LEARNING" and lane == 1)
            var pair := violet if lane in [2, 3, 6, 7] else hot_blue
            var tone := cool.lerp(pair, 0.67).lerp(_core_accent, 0.74 if active else 0.14)
            if state == "CONFIRMATION" and (index % 4 == 0 or root):
                tone = tone.lerp(_core_accent, 0.74)
            var flicker := 0.82 + 0.18 * sin(time * 2.6 + float(index) * 4.74) if not frozen else 0.90
            var alpha := (0.28 + near * 0.56) * dim * flicker
            if root and active and state == "ERROR":
                tone = Color("#FF3049")
            var point_radius := (0.51 + near * 0.85 + 0.25 * sin(index * 4.2)) if not root else (1.45 + near * 1.45)
            if root or (index % 3 == 0 and quality != "LOW"):
                _halo(positions[index], point_radius * (7.0 if root else 4.2), tone, alpha * (0.81 if root else 0.35))
            if root:
                var star_mix := 0.94 if active else 0.68
                var flare := (0.80 + sin(time * 2.2 + float(index)) * 0.20) * star_mix
                _draw_star(positions[index], point_radius, tone, flare * dim, active)
            draw_circle(positions[index], point_radius, Color(tone.lightened(0.56), alpha), true, -1, true)
    _draw_memory_dots(positions, depths, dim)


func _draw_memory_dots(positions: PackedVector2Array, depths: PackedFloat32Array, dim: float) -> void:
    var count := mini(ceili(_visible_memory), 96)
    for index in count:
        var anchor := (index * 73 + 91) % positions.size()
        var neighbor := (anchor + 1 + index % 5) % positions.size()
        var parent := positions[anchor]
        var along := 0.05 + 0.12 * sin(float(index) * 12.3)
        var data_point := parent.lerp(positions[neighbor], along)
        var visible := clampf(_visible_memory - index, 0.0, 1.0) * dim
        var tint := Color("#54F7E5") if index % 4 != 0 else Color("#A795FF")
        var near := clampf(depths[anchor] + 0.4, 0.12, 1.0)
        draw_line(parent, data_point, Color(tint, (0.15 + near * 0.26) * visible), 0.9, true)
        _halo(data_point, 6.0 + near * 4.0, tint, 0.38 * visible)
        draw_circle(data_point, 0.80 + near * 0.52, Color(tint.lightened(0.46), 0.93 * visible), true, -1, true)


func _draw_star(point: Vector2, r: float, tint: Color, intensity: float, major: bool) -> void:
    _halo(point, r * (17.0 if major else 10.0), tint, intensity * 0.27)
    _halo(point, r * 5.9, tint, intensity * 0.82)
    _halo(point, r * 2.75, tint.lightened(0.25), intensity)
    var horizontal := Vector2(r * 7.5, r * 0.87)
    var vertical := Vector2(r * 0.87, r * 4.7)
    draw_texture_rect(_core_glow, Rect2(point - horizontal, horizontal * 2.0), false, Color(tint, intensity * 0.49))
    draw_texture_rect(_core_glow, Rect2(point - vertical, vertical * 2.0), false, Color(tint, intensity * 0.40))
    draw_circle(point, r * 0.57, Color(tint.lightened(0.82), intensity), true, -1, true)


func _halo(point: Vector2, r: float, tint: Color, alpha: float) -> void:
    var half := Vector2.ONE * r
    draw_texture_rect(_core_glow, Rect2(point - half, half * 2.0), false, Color(tint, alpha * effect_intensity))


func _draw_orbits(center: Vector2, radius: float, time: float, dim: float) -> void:
    for orbit in 3:
        var tilt := -0.32 + orbit * 0.39
        var major := radius * (1.22 + orbit * 0.045)
        var minor := radius * (0.27 + orbit * 0.09)
        for segment in range(0, 108 if quality != "LOW" else 72, 2):
            var angle := TAU * float(segment) / (108.0 if quality != "LOW" else 72.0) + time * 0.035
            var position := center + Vector2(cos(angle) * major, sin(angle) * minor).rotated(tilt)
            draw_circle(position, 0.58, Color(_core_accent.lightened(0.20), (0.16 + (0.36 if sin(angle) > 0.0 else 0.0)) * dim))
        var phi := time * (0.37 + orbit * 0.07) + orbit * 2.2
        var orbiter := center + Vector2(cos(phi) * major, sin(phi) * minor).rotated(tilt)
        _halo(orbiter, 7.0, _core_accent, 0.42 * dim)
        draw_circle(orbiter, 1.25, Color(_core_accent.lightened(0.56), 0.85 * dim))
        for speck in 9:
            var offset := float(speck) * 0.023
            var tail := center + Vector2(cos(phi - offset) * major, sin(phi - offset) * minor).rotated(tilt)
            draw_circle(tail, 0.62, Color(_core_accent, (1.0 - offset * 4.0) * 0.33 * dim))


func _draw_voice_wave(center: Vector2, radius: float, time: float, level: float, outgoing: bool) -> void:
    var segments := PackedVector2Array()
    var inner := PackedColorArray()
    var outer := PackedColorArray()
    for ring in 4:
        var progress := fposmod(time * 0.75 + ring * 0.25, 1.0)
        if not outgoing:
            progress = 1.0 - progress
        var span := radius * (0.74 + progress * 0.59)
        var weight := (0.33 + level * 0.67) * sin(PI * progress)
        for side in [-1.0, 1.0]:
            for segment in 24:
                var start := float(segment) / 24.0
                var finish := float(segment + 1) / 24.0
                var theta := lerpf(-0.80, 0.80, start)
                var next := lerpf(-0.80, 0.80, finish)
                segments.append(center + Vector2(side * cos(theta) * span, sin(theta) * span))
                segments.append(center + Vector2(side * cos(next) * span, sin(next) * span))
                var fade := pow(sin(PI * (start + finish) * 0.5), 1.9)
                outer.append(Color(_core_accent, weight * level * fade * 0.36))
                inner.append(Color(_core_accent.lightened(0.24), weight * level * fade * 0.85))
    draw_multiline_colors(segments, outer, 7.0, true)
    draw_multiline_colors(segments, inner, 1.65, true)
