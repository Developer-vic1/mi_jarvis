extends Node
class_name JarvisAudioReactive

signal intensity_changed(value: float)

var intensity := 0.0
var target_intensity := 0.0
var attack := 10.0
var release := 3.5

func set_level(value: float) -> void:
    target_intensity = clamp(value, 0.0, 1.0)

func _process(delta: float) -> void:
    var rate := attack if target_intensity > intensity else release
    var old := intensity
    intensity = lerpf(intensity, target_intensity, clamp(delta * rate, 0.0, 1.0))
    if abs(old - intensity) > 0.002:
        intensity_changed.emit(intensity)
