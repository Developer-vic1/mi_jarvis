# Qt/QML renderer status

This renderer is now legacy/fallback/debug. Godot 4 under `interface/godot/` is the primary UI renderer going forward.

# JARVIS Qt Renderer

Bloque JARVIS Immersive UI: renderer real con PySide6/Qt Quick.

## Superficies

- `scripts/run_jarvis_widget.py --widget`: widget de escritorio con modos collapsed/compact/expanded, transparencia y tray cuando el sistema lo soporta.
- `scripts/run_jarvis_ui.py`: Command Center con paginas Home, Chat, Voice, Memory, Graph, System y Settings.

Ambas superficies comparten `nucleo.ui.qt_bridge.UiBridge`, que a su vez consume `ImmersiveUiService`. La UI no abre microfono, no llama APIs de training, no cambia modelos activos y no modifica thresholds.

## Render

`JarvisCore3D.qml` usa Qt Quick 3D cuando el backend grafico lo permite. En plataformas offscreen/minimal se fuerza `Core2DFallback.qml` para tests y entornos sin RHI funcional.

## Autostart

`scripts/install_jarvis_autostart.py status|remove` inspecciona o retira el arranque heredado del usuario.

- Linux: `~/.config/autostart/jarvis-widget.desktop`
- Windows: `%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup\jarvis-widget.cmd`

## Validacion local

```bash
QT_QPA_PLATFORM=offscreen ./venv/bin/python scripts/run_jarvis_widget.py --demo --screenshot /tmp/jarvis_widget.png --duration-ms 1500
QT_QPA_PLATFORM=offscreen ./venv/bin/python scripts/run_jarvis_ui.py --demo --screenshot /tmp/jarvis_command_center.png --duration-ms 1500
./venv/bin/python -m pytest tests/ui -q
```
