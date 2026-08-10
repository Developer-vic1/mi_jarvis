"""Settings search and persistence helpers for the immersive UI."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from nucleo.paths import JarvisPaths


@dataclass(frozen=True)
class SettingOption:
    key: str
    title: str
    description: str
    category: str
    tags: tuple[str, ...] = ()
    developer_key: str = ""


class SettingsSearchIndex:
    """Small local search index for UI settings."""

    def __init__(self, options: Optional[list[SettingOption]] = None) -> None:
        self.options = options or default_settings_options()

    def search(self, query: str) -> list[SettingOption]:
        q = query.strip().lower()
        if not q:
            return []
        scored: list[tuple[int, SettingOption]] = []
        for option in self.options:
            haystack = " ".join([
                option.key, option.title, option.description, option.category,
                " ".join(option.tags), option.developer_key,
            ]).lower()
            if q in haystack:
                score = 3 if q in option.title.lower() else 1
                scored.append((score, option))
        return [option for _score, option in sorted(scored, key=lambda item: (-item[0], item[1].title))]


@dataclass
class UiPreferences:
    theme: str = "NEURAL BLUE"
    quality: str = "Balanced"
    reduced_motion: bool = False
    auto_layout: bool = True
    voice_mode: bool = False
    graph_filters: list[str] = field(default_factory=list)
    mic_muted: bool = False
    wake_word_enabled: bool = True
    push_to_talk: bool = False
    voice_sensitivity: float = 0.52
    auto_stop_silence_ms: int = 900
    response_volume: float = 0.76
    voice_speed: float = 1.0
    voice_tone: float = 0.0
    effects_intensity: float = 0.85


class UiPreferencesStore:
    """JSON persistence with portable JarvisPaths default."""

    def __init__(self, path: Optional[Path] = None, paths: Optional[JarvisPaths] = None) -> None:
        self.paths = paths or JarvisPaths()
        self.path = path or (self.paths.config_dir / "ui_immersive.json")

    def load(self) -> UiPreferences:
        if not self.path.exists():
            return UiPreferences()
        data = json.loads(self.path.read_text(encoding="utf-8"))
        return UiPreferences(
            theme=str(data.get("theme", "NEURAL BLUE")),
            quality=str(data.get("quality", "Balanced")),
            reduced_motion=bool(data.get("reduced_motion", False)),
            auto_layout=bool(data.get("auto_layout", True)),
            voice_mode=bool(data.get("voice_mode", False)),
            graph_filters=[str(v) for v in data.get("graph_filters", [])],
            mic_muted=bool(data.get("mic_muted", False)),
            wake_word_enabled=bool(data.get("wake_word_enabled", True)),
            push_to_talk=bool(data.get("push_to_talk", False)),
            voice_sensitivity=float(data.get("voice_sensitivity", 0.52)),
            auto_stop_silence_ms=int(data.get("auto_stop_silence_ms", 900)),
            response_volume=float(data.get("response_volume", 0.76)),
            voice_speed=float(data.get("voice_speed", 1.0)),
            voice_tone=float(data.get("voice_tone", 0.0)),
            effects_intensity=float(data.get("effects_intensity", 0.85)),
        )

    def save(self, preferences: UiPreferences) -> Path:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(preferences.__dict__, ensure_ascii=False, indent=2), encoding="utf-8")
        return self.path


def default_settings_options() -> list[SettingOption]:
    return [
        SettingOption("theme", "Theme", "Change colors and visual identity.", "Appearance", ("color", "palette", "tema", "color")),
        SettingOption("quality", "Quality preset", "Performance, Balanced, Cinematic or Minimal.", "Performance", ("fps", "particles", "GPU")),
        SettingOption("wake_word", "Wake word", "Enable or disable local wake-word listening intent.", "Voice", ("jarvis", "wake", "voice")),
        SettingOption("audio_sensitivity", "Audio sensitivity", "Controls microphone and wake sensitivity preferences.", "Voice", ("microfono", "micrófono", "microphone", "voice", "tts")),
        SettingOption("voice_output", "Voice output", "Controls response volume, speed and tone preferences.", "Voice", ("piper", "tts", "volume")),
        SettingOption("reduced_motion", "Reduced motion", "Limits animation intensity for accessibility.", "Accessibility", ("accessibility", "motion")),
        SettingOption("memory", "Memory", "Controls persistent memory visibility and retention preferences.", "Memory", ("memory", "memoria", "retention")),
        SettingOption("effects", "Neural field effects", "Controls glow, particles and transparency.", "Appearance", ("particles", "glow", "transparency")),
        SettingOption("developer_mode", "Developer mode", "Shows technical keys and raw values.", "Advanced", ("debug", "fps", "GPU", "memoria")),
    ]
