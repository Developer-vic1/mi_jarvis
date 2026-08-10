# JARVIS Immersive UI Foundation

This block establishes renderer-agnostic UI infrastructure. It deliberately
does not add training, wake-word promotion, active model changes, or audio
capture.

## Implemented Foundation

- `AudioReactiveController`: RMS/level/TTS/wake-score smoothing with attack,
  release, sensitivity and noise gate.
- `StateTransitionController`: central visual state transitions for IDLE,
  WAKE, LISTENING, UNDERSTANDING, REASONING, EXECUTING, SPEAKING and ERROR.
- `GraphModel`: system/context/memory-ready graph data model with search,
  filters, selection, edge pulses and snapshots.
- `GraphLayoutEngine`: portable layouts with no external dependency:
  `system_flow`, `radial`, and a small force-directed layout.
- `JarvisGraphController`: maps observable EventBus events to graph node/edge
  activity.
- `ActivityStream`: append-only live activity buffer for observable events.
- `ThemeManager`: design tokens, live theme switching, custom theme contrast
  validation and quality presets.
- `ImmersiveUiService`: single orchestration layer for future GTK/PySide/QML
  renderers.

## Dependency Decision

No new runtime dependency was added in this foundation pass.

| Candidate | License | Portability | Weight | Decision |
| --- | --- | --- | --- | --- |
| Native GTK4/Cairo | LGPL stack | Linux first, existing project | Already present | Keep as current fallback renderer |
| PySide6 / Qt Quick 3D | LGPL/commercial | Linux/Windows | Medium | Future renderer target, not added here |
| networkx | BSD | Linux/Windows pure Python | Medium | Not needed for current layout scope |
| fa2 / ForceAtlas2 ports | Mixed by port | Varies | Medium/native risk | Avoid until graph sizes demand it |
| browser-based graph libs | Varies | Portable but WebView cost | Heavy | Avoid; prompt rejects browser just for graph |

The current implementation uses pure Python data models so GTK4 can consume it
now and PySide6/QML can bind to the same service later through QObject/ListModel
adapters.

## Truthfulness Rules

The graph and activity stream only react to real events already emitted by the
backend. There are no fake LLM thoughts, fake GPU statuses, fake memory lookups,
or synthetic system readiness claims.

## Future Renderer Notes

- 3D core renderer should subscribe to `ImmersiveUiService.snapshot()`.
- Voice mode can enlarge core and waveform while retaining the same service.
- Command Center can use the same graph snapshot with filters enabled.
- Memory Graph must only add nodes from real `MemoryEngine` records.
- TTS reactivity should emit `tts.amplitude` from the TTS playback layer when
  that audio data is available.
