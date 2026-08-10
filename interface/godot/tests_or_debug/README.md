# Godot UI Diagnostics

Manual checks:

```bash
godot --path interface/godot -- --demo --screenshot /tmp/jarvis_godot_widget.png
godot --path interface/godot --print-fps -- --ipc-host 127.0.0.1 --ipc-port 8765
```

The renderer must not request microphone access. Audio reactivity arrives through the Python IPC server as `audio_level` messages.
