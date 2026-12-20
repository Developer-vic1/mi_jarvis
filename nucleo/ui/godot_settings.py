"""Persistent settings for the primary Godot renderer.

Godot is the visual client. Python owns validation and persistence so there is
only one source of truth for runtime/UI settings.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from nucleo.paths import paths as default_paths


THEMES = {
    "OBSIDIAN ELECTRIC",
    "AZUL REACTOR",
    "VIOLETA PROFUNDO",
    "NUCLEO DORADO",
    "TITANIO",
    "ESMERALDA",
    "ELECTRIC BLUE",
    "NEURAL GOLD",
    "OBSIDIAN",
    "VIOLET CORE",
    "AURORA",
    "TITANIUM",
    "EMERALD",
}
QUALITY_LEVELS = {"LOW", "MEDIUM", "HIGH", "AUTO"}
GLOW_LEVELS = {"LOW", "MEDIUM", "HIGH"}
WINDOW_MODES = {"COLLAPSED", "COMPACT", "EXPANDED"}
VISUAL_SPEEDS = {"LENTA", "NORMAL", "RAPIDA"}
APPEARANCE_STYLES = {"SINAPTICA", "CONSTELACION", "MINIMALISTA", "HOLOGRAFICA"}


@dataclass
class GodotUiSettings:
    mic_muted: bool = False
    wake_enabled: bool = True
    push_to_talk: bool = False
    barge_in_enabled: bool = False
    show_transcription: bool = False
    sensitivity: float = 0.50
    silence_timeout_ms: int = 1200
    response_style: str = "natural"
    voice_profile: str = "owner"
    voice_volume: float = 0.85
    voice_speed: float = 1.0
    voice_tone: float = 0.0
    theme: str = "OBSIDIAN ELECTRIC"
    appearance_style: str = "SINAPTICA"
    neural_density: str = "MEDIUM"
    glow: str = "MEDIUM"
    particles_enabled: bool = True
    connection_density: float = 0.42
    effect_intensity: float = 0.86
    animation_speed: float = 0.72
    visual_speed: str = "NORMAL"
    reduced_motion: bool = False
    widget_opacity: float = 0.88
    widget_size: str = "COMPACT"
    initial_mode: str = "EXPANDED"
    always_on_top: bool = False
    show_widget_on_start: bool = False
    continue_active_on_close: bool = False
    minimize_on_close: bool = False
    notifications_enabled: bool = False
    autostart: bool = False
    language: str = "es"
    favorite_capabilities: list[str] = field(
        default_factory=lambda: [
            "OPEN_APP:firefox",
            "OPEN_APP:terminal",
            "OPEN_PROJECT_FOLDER",
            "VOICE_QUICK_CHECK",
        ]
    )
    user_tags: list[str] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


# Compatibility for older settings snapshots. These controls cannot re-enable
# startup or conclude a session by hiding the app.
DISABLED_SETTINGS = {
    "autostart", "show_widget_on_start", "continue_active_on_close",
    "minimize_on_close", "notifications_enabled",
}


class GodotSettingsStore:
    def __init__(self, config_path: Path | None = None) -> None:
        self.path = config_path or (default_paths.config_dir / "godot_ui_settings.json")

    def load(self) -> GodotUiSettings:
        if not self.path.exists():
            return GodotUiSettings()
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return GodotUiSettings()
        return self._from_dict(data)

    def save(self, settings: GodotUiSettings) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(settings.as_dict(), ensure_ascii=False, indent=2), encoding="utf-8")

    def update(self, key: str, value: Any) -> GodotUiSettings:
        settings = self.load()
        if not hasattr(settings, key):
            raise ValueError(f"unknown_setting:{key}")
        setattr(settings, key, value)
        settings = self._validate(settings)
        self.save(settings)
        return settings

    def _from_dict(self, data: dict[str, Any]) -> GodotUiSettings:
        current = GodotUiSettings()
        for key, value in data.items():
            if hasattr(current, key):
                setattr(current, key, value)
        return self._validate(current)

    def _validate(self, settings: GodotUiSettings) -> GodotUiSettings:
        for key in DISABLED_SETTINGS:
            setattr(settings, key, False)
        settings.sensitivity = _clamp_float(settings.sensitivity, 0.0, 1.0)
        settings.voice_volume = _clamp_float(settings.voice_volume, 0.0, 1.0)
        settings.voice_speed = _clamp_float(settings.voice_speed, 0.5, 1.8)
        settings.voice_tone = _clamp_float(settings.voice_tone, -1.0, 1.0)
        settings.connection_density = _clamp_float(settings.connection_density, 0.05, 1.0)
        settings.effect_intensity = _clamp_float(settings.effect_intensity, 0.0, 1.0)
        settings.animation_speed = _clamp_float(settings.animation_speed, 0.2, 2.0)
        settings.visual_speed = str(settings.visual_speed).upper()
        if settings.visual_speed not in VISUAL_SPEEDS:
            settings.visual_speed = "NORMAL"
        speed_map = {"LENTA": 0.48, "NORMAL": 0.72, "RAPIDA": 1.08}
        settings.animation_speed = speed_map.get(settings.visual_speed, settings.animation_speed)
        settings.widget_opacity = _clamp_float(settings.widget_opacity, 0.35, 1.0)
        settings.silence_timeout_ms = max(250, min(10000, int(settings.silence_timeout_ms)))
        settings.theme = str(settings.theme).upper()
        if settings.theme not in THEMES:
            settings.theme = "OBSIDIAN ELECTRIC"
        settings.appearance_style = str(settings.appearance_style).upper()
        if settings.appearance_style not in APPEARANCE_STYLES:
            settings.appearance_style = "SINAPTICA"
        settings.neural_density = str(settings.neural_density).upper()
        if settings.neural_density not in QUALITY_LEVELS:
            settings.neural_density = "MEDIUM"
        settings.glow = str(settings.glow).upper()
        if settings.glow not in GLOW_LEVELS:
            settings.glow = "MEDIUM"
        settings.widget_size = str(settings.widget_size).upper()
        if settings.widget_size not in WINDOW_MODES:
            settings.widget_size = "COMPACT"
        settings.initial_mode = str(settings.initial_mode).upper()
        if settings.initial_mode not in WINDOW_MODES:
            settings.initial_mode = "EXPANDED"
        settings.language = str(settings.language or "es")[:8]
        settings.favorite_capabilities = [str(item) for item in settings.favorite_capabilities[:8]]
        settings.user_tags = [str(item) for item in settings.user_tags[:24]]
        return settings


def _clamp_float(value: Any, low: float, high: float) -> float:
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        parsed = low
    return max(low, min(high, parsed))
