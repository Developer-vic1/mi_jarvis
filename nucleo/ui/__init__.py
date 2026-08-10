"""
Infraestructura UI inmersiva para JARVIS.

Este paquete contiene modelos y controladores puros Python para alimentar una
interfaz GTK/PySide/QML sin acoplarla al backend de voz, memoria o wake-word.
No abre audio, no entrena modelos y no modifica configuración productiva.
"""

from nucleo.ui.activity import ActivityStream, UiActivityEvent
from nucleo.ui.graph import (
    GraphEdge,
    GraphLayoutEngine,
    GraphModel,
    GraphNode,
    GraphNodeState,
    GraphViewMode,
    JarvisGraphController,
)
from nucleo.ui.reactive import AudioReactiveController, AudioReactiveParameters
from nucleo.ui.service import ImmersiveUiService, UiRuntimeSnapshot
from nucleo.ui.settings import SettingOption, SettingsSearchIndex, UiPreferencesStore
from nucleo.ui.themes import (
    DesignTokens,
    PerformancePreset,
    ThemeDefinition,
    ThemeManager,
)
from nucleo.ui.transitions import CoreVisualState, StateTransitionController

__all__ = [
    "ActivityStream",
    "AudioReactiveController",
    "AudioReactiveParameters",
    "CoreVisualState",
    "DesignTokens",
    "GraphEdge",
    "GraphLayoutEngine",
    "GraphModel",
    "GraphNode",
    "GraphNodeState",
    "GraphViewMode",
    "ImmersiveUiService",
    "JarvisGraphController",
    "PerformancePreset",
    "SettingOption",
    "SettingsSearchIndex",
    "StateTransitionController",
    "ThemeDefinition",
    "ThemeManager",
    "UiActivityEvent",
    "UiPreferencesStore",
    "UiRuntimeSnapshot",
]
