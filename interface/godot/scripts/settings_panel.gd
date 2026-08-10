extends PanelContainer
class_name JarvisSettingsPanel

signal setting_requested(key: String, value)

func _ready() -> void:
    visible = false
