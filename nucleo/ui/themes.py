"""Design tokens, temas y presets de rendimiento para UI inmersiva."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class ThemeDefinition:
    name: str
    background: str
    surface: str
    text: str
    text_dim: str
    primary: str
    accent: str
    core: str
    graph: str
    warning: str = "#FFB800"
    error: str = "#FF3D71"
    success: str = "#00FF9D"
    glow_intensity: float = 0.75
    surface_opacity: float = 0.72


@dataclass(frozen=True)
class DesignTokens:
    spacing: dict = field(default_factory=lambda: {"xs": 4, "sm": 8, "md": 12, "lg": 20, "xl": 32})
    radius: dict = field(default_factory=lambda: {"sm": 4, "md": 8, "lg": 12})
    typography: dict = field(default_factory=lambda: {"body": 14, "label": 12, "title": 20, "mono": "monospace"})
    animation_ms: dict = field(default_factory=lambda: {"fast": 120, "normal": 280, "slow": 520})
    icon_size: dict = field(default_factory=lambda: {"sm": 16, "md": 20, "lg": 28})


@dataclass(frozen=True)
class PerformancePreset:
    name: str
    particle_density: float
    target_fps: int
    graph_detail: float
    blur_enabled: bool
    three_d_enabled: bool


class ThemeManager:
    """Tema live-change con validación básica de contraste."""

    def __init__(self) -> None:
        self.tokens = DesignTokens()
        self._themes = _default_themes()
        self._active = "NEURAL BLUE"
        self._preset = "Balanced"
        self._presets = {
            "Performance": PerformancePreset("Performance", 0.25, 30, 0.45, False, True),
            "Balanced": PerformancePreset("Balanced", 0.55, 60, 0.75, True, True),
            "Cinematic": PerformancePreset("Cinematic", 0.90, 60, 1.00, True, True),
            "Minimal": PerformancePreset("Minimal", 0.10, 24, 0.25, False, False),
        }

    @property
    def active_theme(self) -> ThemeDefinition:
        return self._themes[self._active]

    @property
    def active_preset(self) -> PerformancePreset:
        return self._presets[self._preset]

    def list_themes(self) -> list[str]:
        return list(self._themes.keys())

    def set_theme(self, name: str) -> ThemeDefinition:
        key = name.upper()
        if key not in self._themes:
            raise ValueError(f"unknown_theme:{name}")
        self._active = key
        return self.active_theme

    def set_custom_theme(self, *, primary: str, accent: str, core: str, background: str, graph: str) -> ThemeDefinition:
        theme = ThemeDefinition(
            "CUSTOM",
            background=background,
            surface="#101820",
            text="#F4F8FF",
            text_dim="#9AA8B8",
            primary=primary,
            accent=accent,
            core=core,
            graph=graph,
        )
        if not self.contrast_ok(theme.text, theme.background):
            raise ValueError("custom_theme_contrast_too_low")
        self._themes["CUSTOM"] = theme
        self._active = "CUSTOM"
        return theme

    def set_preset(self, name: str) -> PerformancePreset:
        if name not in self._presets:
            raise ValueError(f"unknown_preset:{name}")
        self._preset = name
        return self.active_preset

    def preview(self, name: str | None = None) -> dict:
        theme = self._themes[(name or self._active).upper()]
        return {
            "theme": theme.__dict__,
            "tokens": self.tokens.__dict__,
            "preset": self.active_preset.__dict__,
            "contrast_ok": self.contrast_ok(theme.text, theme.background),
        }

    @staticmethod
    def contrast_ok(foreground: str, background: str, minimum: float = 4.5) -> bool:
        return _contrast_ratio(foreground, background) >= minimum


def _default_themes() -> dict[str, ThemeDefinition]:
    raw = [
        ThemeDefinition("NEURAL BLUE", "#05070B", "#0A0F17", "#EAF6FF", "#89A6C6", "#00B7FF", "#00E5FF", "#FFB800", "#8A5CFF", warning="#FF8A00", error="#FF4D67", success="#00E38C", glow_intensity=0.82, surface_opacity=0.74),
        ThemeDefinition("OBSIDIAN VOID", "#030406", "#0D1014", "#F1F5F9", "#94A3B8", "#38BDF8", "#A78BFA", "#22D3EE", "#64748B"),
        ThemeDefinition("AURORA", "#07110E", "#10201B", "#F3FFF8", "#9BC9B6", "#5CF2B8", "#B7F25C", "#65F4D5", "#8BC34A"),
        ThemeDefinition("NEON CYAN", "#020B0D", "#092024", "#E9FEFF", "#86B9BF", "#00E5FF", "#FF4FD8", "#00B8D4", "#00E5FF"),
        ThemeDefinition("DEEP SPACE", "#050712", "#101426", "#F8FAFC", "#9AA7C7", "#7AA2FF", "#66E3FF", "#9FB7FF", "#A5B4FC"),
        ThemeDefinition("VIOLET CORE", "#0B0612", "#181023", "#FBF7FF", "#B8A9CC", "#B56CFF", "#42E8F5", "#C084FC", "#A78BFA"),
        ThemeDefinition("TITANIUM", "#0B0F12", "#181D22", "#F5F7FA", "#AAB4BF", "#B8C2CC", "#5EEAD4", "#CBD5E1", "#94A3B8"),
        ThemeDefinition("CARBON", "#050505", "#151515", "#F4F4F5", "#A1A1AA", "#60A5FA", "#34D399", "#93C5FD", "#71717A"),
        ThemeDefinition("EMERALD", "#04100B", "#0C2118", "#ECFDF5", "#9AC8B4", "#34D399", "#22D3EE", "#6EE7B7", "#10B981"),
        ThemeDefinition("SOLAR", "#120D04", "#241A09", "#FFF7ED", "#D6B98B", "#FBBF24", "#38BDF8", "#F59E0B", "#FCD34D"),
        ThemeDefinition("ICE", "#F6FBFF", "#EAF4FA", "#0F172A", "#475569", "#0EA5E9", "#14B8A6", "#38BDF8", "#60A5FA", glow_intensity=0.45),
        ThemeDefinition("MIDNIGHT", "#020617", "#0F172A", "#F8FAFC", "#94A3B8", "#38BDF8", "#F472B6", "#22D3EE", "#818CF8"),
        ThemeDefinition("LIGHT GLASS", "#F8FAFC", "#FFFFFF", "#111827", "#64748B", "#0284C7", "#7C3AED", "#06B6D4", "#2563EB", glow_intensity=0.35, surface_opacity=0.82),
    ]
    return {theme.name: theme for theme in raw}


def _contrast_ratio(fg: str, bg: str) -> float:
    l1, l2 = _relative_luminance(fg), _relative_luminance(bg)
    high, low = max(l1, l2), min(l1, l2)
    return (high + 0.05) / (low + 0.05)


def _relative_luminance(hex_color: str) -> float:
    r, g, b = _hex_to_rgb(hex_color)
    values = []
    for channel in (r, g, b):
        c = channel / 255.0
        values.append(c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4)
    return 0.2126 * values[0] + 0.7152 * values[1] + 0.0722 * values[2]


def _hex_to_rgb(hex_color: str) -> tuple[int, int, int]:
    value = hex_color.strip().lstrip("#")
    if len(value) != 6:
        raise ValueError(f"invalid_hex_color:{hex_color}")
    return int(value[0:2], 16), int(value[2:4], 16), int(value[4:6], 16)
