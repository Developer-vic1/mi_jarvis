extends Node
class_name JarvisAudioReactive

signal intensity_changed(value: float)

var intensity := 0.0
var target_intensity := 0.0
var attack := 15.0
var release := 5.5
var _age := 1.0

func reset() -> void:
    _age = 1.0
    target_intensity = 0.0
    intensity = 0.0
    intensity_changed.emit(0.0)


func set_level(value: float) -> void:
    _age = 0.0
    target_intensity = clampf(value, 0.0, 1.0) if is_finite(value) and value > 0.022 else 0.0

func _process(delta: float) -> void:
    _age += delta
    if _age > 0.18:
        target_intensity = 0.0
    var rate := attack if target_intensity > intensity else release
    var old := intensity
    intensity = lerpf(intensity, target_intensity, 1.0 - exp(-delta * rate))
    if target_intensity == 0.0 and intensity < 0.005:
        intensity = 0.0
    if abs(old - intensity) > 0.002:
        intensity_changed.emit(intensity)
