# JARVIS Godot UI Architecture

El arranque manual abre la ventana **MI_JARVIS** en modo agente. El modo expandido
se abre desde Actividad, los ajustes viven en una ventana secundaria y el widget
sigue disponible mediante `--mode COMPACT`. Cerrar la ventana principal
termina el renderer y el backend.

El contrato y la validación del modo agente están en
[Neural Core híbrido](desarrollo/neural-core.md). Los contratos descritos abajo
también se conservan para los modos explícitos anteriores.

## Renderer Policy

Godot 4 is the primary visual renderer for JARVIS. The existing PySide6/QML UI is retained only as `legacy_renderer` / fallback / debug until removed in a later migration step.

The Python runtime remains the source of truth for audio, wake word, VAD, STT, memory, commands, TTS, settings and desktop actions. Godot renders and interacts; it does not execute system commands or capture audio.

## Process Model

```text
Python JARVIS backend
  AudioEngine / RingBuffer / VAD / Wake / STT / Memory / TTS / EventBus
        |
        | TCP JSON-lines localhost IPC
        v
Godot 4 renderer
  widget / expanded assistant / neural field / shaders / particles / controls
```

Default IPC endpoint:

```text
127.0.0.1:8765
```

The server refuses non-localhost binds by default.

## Why TCP JSON-lines

TCP is available in Python stdlib and Godot `StreamPeerTCP`, works on Linux and Windows, supports reconnect, avoids HTTP polling and avoids adding a WebSocket dependency before it is needed. Every message is one JSON object followed by `\n`.

## Protocol v1

Outbound Python to Godot:

```json
{"version":1,"type":"state_changed","payload":{"state":"LISTENING"}}
```

Supported outbound message types:

- `hello`
- `state_changed`
- `audio_level`
- `wake_detected`
- `tts_started`
- `tts_level`
- `tts_finished`
- `memory_activity`
- `tool_started`
- `tool_finished`
- `settings_changed`
- `settings_snapshot`
- `status_snapshot`
- `activity_state`
- `command_catalog`
- `capability_result`
- `ui_command`
- `activity_event`
- `backend_disconnected`
- `error`

Inbound Godot to Python commands:

- `toggle_mic`
- `toggle_wake`
- `open_settings`
- `set_setting`
- `expand_widget`
- `collapse_widget`
- `hide_widget`
- `show_widget`
- `restart_ui`
- `exit_jarvis`
- `invoke_capability`
- `request_status`

Godot never sends shell commands. Python receives commands as `ui.godot.command` on the EventBus. Productive actions go through `SafeCapabilityExecutor` and validated capability IDs such as `OPEN_APP:terminal`; arbitrary shell execution is not part of protocol v1.

## Scenes

- `scenes/Main.tscn`: app root, IPC, state sync, window behavior.
- `scenes/JarvisWidget.tscn`: compact voice-first widget.
- `scenes/ExpandedAssistant.tscn`: assistant control/activity view.
- `scenes/SettingsWindow.tscn`: independent secondary configuration window (620x520 min, 760x620 default).
- `scenes/NeuralField.tscn`: abstract neural field renderer.
- `scenes/SettingsPanel.tscn`: focused settings panel container.

## Scripts

- `backend_client.gd`: reconnecting localhost TCP client.
- `state_controller.gd`: agent state and runtime status.
- `audio_reactive.gd`: smoothed 0..1 audio intensity from Python.
- `theme_manager.gd`: theme presets and state color palettes.
- `neural_field.gd`: efficient array-driven neural field drawing.
- `widget_controller.gd`: compact widget controls.
- `expanded_assistant.gd`: voice/control expanded surface.
- `settings_window.gd`: secondary Window controller with independent persistence and responsive autowrap layout.
- `main.gd`: startup, screenshots, window mode, settings window lifecycle and IPC wiring.

## Neural Field Implementation

The current renderer uses one custom `Control` drawing pass with arrays of nodes and edges. This avoids creating hundreds of Godot nodes. It draws:

- abstract neural nodes;
- weighted synaptic connections;
- traveling energy pulses;
- holographic rings;
- radial morphing by state;
- audio-reactive scale/glow;
- simultaneous activity layers for listening, STT, reasoning, memory, tools and TTS.

This is the correct first PoC path for a compact widget. The next visual upgrade can move nodes to `MultiMeshInstance3D` and particles to `GPUParticles3D` after visual comparison confirms Godot wins.

## States

Godot supports:

- `IDLE`
- `WAKE`
- `LISTENING`
- `UNDERSTANDING`
- `THINKING`
- `EXECUTING`
- `SPEAKING`
- `SUCCESS`
- `ERROR`
- `BACKEND_DISCONNECTED`

Transitions interpolate colors inside the renderer instead of snapping instantly.

## Runtime Integration

Python bridge:

- `nucleo.ui.godot_ipc.GodotIpcServer`
- `scripts/run_godot_ui.py`

Manual run:

```bash
./venv/bin/python scripts/run_godot_ui.py
```

UI-only diagnostic run:

```bash
./venv/bin/python scripts/run_godot_ui.py --ui-only
```

Control an already running instance:

```bash
jarvis --show
jarvis --settings
jarvis --hide
jarvis --status
```

Install as a local desktop app:

```bash
./venv/bin/python scripts/install_jarvis_app.py
```

Direct Godot run:

```bash
godot --path interface/godot -- --ipc-host 127.0.0.1 --ipc-port 8765
```

Development screenshot:

```bash
godot --path interface/godot -- --demo --screenshot /tmp/jarvis_godot_widget.png
```

## Security

- IPC binds to localhost only.
- Message type and payload shape are validated.
- Godot does not open a microphone.
- Godot does not train, fit, promote or modify wake models.
- Godot does not mutate datasets.
- Godot does not access productive SQLite directly.
- Godot does not change active model, thresholds, training data or model promotion state.

## Platform Notes

Detected on this machine:

- Godot: `4.7.1.stable.official.a13da4feb`
- Session: X11
- Vulkan: available
- Renderer during live test: Vulkan Forward+
- GPU selected by Godot: NVIDIA GeForce RTX 4060 Laptop GPU
- Also available: AMD Radeon 780M via RADV and llvmpipe fallback

X11 supports frameless windows reliably. Per-pixel transparency is enabled in project settings, but compositor behavior must be visually verified per desktop session. Wayland may require fallback behavior for window positioning, always-on-top and click-through; those are not assumed.

## Current Milestone Status

Implemented: real Godot project, widget, expanded view, neural field, shaders, local IPC, EventBus integration, screenshots, FPS diagnostic, Python tests.

Still future work: full backend consolidation away from GTK `main.py`, export presets, richer 3D MultiMesh/GPUParticles benchmark, Wayland-specific window fallbacks, and final Qt fallback selection policy. Current voice runtime can be started by the Godot launcher, but STT still has legacy pieces documented elsewhere.


## Rediseño Final Basado En La UI Original

La interfaz principal de Godot vuelve a la identidad compacta vertical de la UI original de Python:

- cabecera minima: `● JARVIS`, Configuracion, Expandir y Cerrar;
- presencia central con campo neuronal abstracto;
- estado visible en español;
- revelado progresivo de Usuario, Intencion y Accion;
- boton inferior permanente `HABLAR` como activacion manual alternativa;
- panel expandido reducido a Voz, Comandos, Memoria, Apariencia y General.

El boton `HABLAR` envia el comando IPC `activar_escucha`; Python llama a `nucleo.cerebro.activar_sesion()` cuando esta disponible. Godot no abre microfono ni crea captura propia.

Capturas generadas durante validacion local:

- `/tmp/jarvis_godot_espera.png`
- `/tmp/jarvis_godot_escuchando.png`
- `/tmp/jarvis_godot_pensando.png`
- `/tmp/jarvis_godot_ejecutando.png`
- `/tmp/jarvis_godot_hablando.png`
- `/tmp/jarvis_godot_configuracion.png`
- `/tmp/jarvis_godot_apariencia.png`
