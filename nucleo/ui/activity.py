"""Modelo de actividad observable para la UI."""

from __future__ import annotations

import time
from collections import deque
from dataclasses import dataclass, field
from typing import Iterable, Optional


@dataclass(frozen=True)
class UiActivityEvent:
    type: str
    source: str
    target: str = ""
    status: str = "info"
    timestamp: float = field(default_factory=time.time)
    label: str = ""
    importance: int = 1
    duration_ms: int = 1200
    metadata: dict = field(default_factory=dict)


class ActivityStream:
    """Buffer acotado de eventos observables; no representa pensamientos internos."""

    def __init__(self, capacity: int = 200) -> None:
        self.capacity = max(1, int(capacity))
        self._events: deque[UiActivityEvent] = deque(maxlen=self.capacity)

    def append(self, event: UiActivityEvent) -> UiActivityEvent:
        self._events.append(event)
        return event

    def from_bus_event(self, event_name: str, data: Optional[dict] = None) -> UiActivityEvent:
        data = data or {}
        source, target, status, label = _map_bus_event(event_name, data)
        return self.append(
            UiActivityEvent(
                type=event_name,
                source=source,
                target=target,
                status=status,
                label=label,
                importance=int(data.get("importance", 1) or 1),
                metadata=dict(data),
            )
        )

    def list(self, *, limit: Optional[int] = None, status: Optional[str] = None) -> list[UiActivityEvent]:
        events: Iterable[UiActivityEvent] = self._events
        if status:
            events = [event for event in events if event.status == status]
        items = list(events)
        return items[-limit:] if limit else items

    def clear(self) -> None:
        self._events.clear()


def _map_bus_event(event_name: str, data: dict) -> tuple[str, str, str, str]:
    mapping = {
        "wake.detected": ("Wake", "UI", "active", "Wake detected"),
        "wake.score": ("Wake", "UI", "info", "Wake score"),
        "voice.started": ("VAD", "Audio", "active", "Voice started"),
        "voice.ended": ("VAD", "Audio", "completed", "Voice ended"),
        "jarvis.voice.started": ("TTS", "Output", "active", "Speaking"),
        "jarvis.voice.finished": ("TTS", "Output", "completed", "Speech finished"),
        "jarvis.procesando": ("STT", "Reasoning", "active", "Processing"),
        "jarvis.intencion": ("Reasoning", "Actions", "active", "Intent"),
        "jarvis.ejecutando": ("Reasoning", "Actions", "active", "Executing"),
        "jarvis.exito": ("Actions", "UI", "completed", "Completed"),
        "jarvis.error": ("System", "UI", "error", "Error"),
        "memory.retrieved": ("Memory", "Reasoning", "active", "Memory retrieved"),
    }
    source, target, status, fallback_label = mapping.get(event_name, ("System", "UI", "info", event_name))
    label = str(data.get("label") or data.get("mensaje") or data.get("texto") or fallback_label)
    return source, target, status, label
