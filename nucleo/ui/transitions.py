"""Control centralizado de estados visuales y transiciones."""

from __future__ import annotations

import math
import time
from dataclasses import dataclass, field
from enum import Enum
from typing import Callable


class CoreVisualState(str, Enum):
    IDLE = "idle"
    WAKE = "wake"
    LISTENING = "listening"
    UNDERSTANDING = "understanding"
    REASONING = "reasoning"
    EXECUTING = "executing"
    SPEAKING = "speaking"
    ERROR = "error"


@dataclass(frozen=True)
class VisualParameters:
    core_scale: float = 1.0
    halo: float = 0.2
    particle_density: float = 0.25
    orbital_speed: float = 0.4
    graph_focus: float = 0.0
    waveform: float = 0.0

    def interpolate(self, other: "VisualParameters", t: float) -> "VisualParameters":
        return VisualParameters(
            core_scale=_lerp(self.core_scale, other.core_scale, t),
            halo=_lerp(self.halo, other.halo, t),
            particle_density=_lerp(self.particle_density, other.particle_density, t),
            orbital_speed=_lerp(self.orbital_speed, other.orbital_speed, t),
            graph_focus=_lerp(self.graph_focus, other.graph_focus, t),
            waveform=_lerp(self.waveform, other.waveform, t),
        )


@dataclass(frozen=True)
class StateTransition:
    source: CoreVisualState
    target: CoreVisualState
    duration_ms: int = 320
    easing: str = "ease_out_cubic"


class StateTransitionController:
    """Evita if/else visuales dispersos en renderers."""

    DEFAULTS: dict[CoreVisualState, VisualParameters] = {
        CoreVisualState.IDLE: VisualParameters(1.0, 0.18, 0.20, 0.35, 0.15, 0.0),
        CoreVisualState.WAKE: VisualParameters(1.14, 0.95, 0.65, 1.20, 0.45, 0.35),
        CoreVisualState.LISTENING: VisualParameters(1.08, 0.75, 0.50, 0.95, 0.55, 0.65),
        CoreVisualState.UNDERSTANDING: VisualParameters(1.05, 0.60, 0.55, 1.10, 0.70, 0.30),
        CoreVisualState.REASONING: VisualParameters(1.03, 0.72, 0.75, 1.45, 0.95, 0.15),
        CoreVisualState.EXECUTING: VisualParameters(1.10, 0.80, 0.70, 1.55, 0.85, 0.25),
        CoreVisualState.SPEAKING: VisualParameters(1.12, 0.88, 0.58, 1.00, 0.60, 0.95),
        CoreVisualState.ERROR: VisualParameters(0.98, 0.95, 0.40, 1.80, 0.35, 0.05),
    }

    def __init__(self, now: Callable[[], float] = time.monotonic) -> None:
        self._now = now
        self._state = CoreVisualState.IDLE
        self._from = CoreVisualState.IDLE
        self._started_at = now()
        self._transition = StateTransition(CoreVisualState.IDLE, CoreVisualState.IDLE, 0)

    @property
    def state(self) -> CoreVisualState:
        return self._state

    def set_state(self, state: str | CoreVisualState, duration_ms: int = 320, easing: str = "ease_out_cubic") -> None:
        target = CoreVisualState(state)
        if target == self._state:
            return
        self._from = self._state
        self._state = target
        self._started_at = self._now()
        self._transition = StateTransition(self._from, target, duration_ms, easing)

    def snapshot(self) -> dict:
        elapsed_ms = (self._now() - self._started_at) * 1000.0
        duration = max(1, self._transition.duration_ms)
        raw = min(1.0, elapsed_ms / duration)
        eased = _ease(raw, self._transition.easing)
        params = self.DEFAULTS[self._from].interpolate(self.DEFAULTS[self._state], eased)
        return {
            "state": self._state.value,
            "from": self._from.value,
            "progress": round(eased, 5),
            "parameters": params.__dict__,
        }


def _lerp(a: float, b: float, t: float) -> float:
    return a + (b - a) * t


def _ease(t: float, name: str) -> float:
    t = max(0.0, min(1.0, t))
    if name == "linear":
        return t
    if name == "ease_in_out":
        return 0.5 - 0.5 * math.cos(math.pi * t)
    return 1.0 - pow(1.0 - t, 3)
