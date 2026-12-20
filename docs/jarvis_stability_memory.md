# JARVIS Stability And Memory Notes

Registro histórico anterior a la etapa de arranque manual. El estado actual se
documenta en [la guía de operaciones](desarrollo/operaciones.md).

## Scope

This block stops visual expansion work and hardens the resident Godot renderer,
TTS self-listening protection, and productive audio startup.

No wake model, threshold, active model, training dataset, or custom training
artifact is modified by these changes.

## Reproduction

Synthetic visual diagnostic:

```bash
systemd-run --user --scope \
  -p MemoryMax=1500M \
  -p MemorySwapMax=512M \
  ./venv/bin/python scripts/run_godot_ui.py \
    --diagnostic-tts-visual \
    --diagnostic-cycles 2 \
    --diagnostic-idle-pre 2 \
    --diagnostic-speaking 2 \
    --diagnostic-idle-post 2
```

This mode does not use Piper, microphone, STT, NLP, wake word, or training.
It only sends compact visual events over the Godot IPC bridge.

## Cause Found

The leak was reproducible without microphone, STT, NLP or Piper.

Repeated public state/activity messages, especially repeated `jarvis.reposo`,
caused Godot to process full UI snapshots and add activity rows even when the
compact widget was visible and the expanded panel was hidden. The renderer then
kept reallocating visual/control resources. Godot object metrics did not show
orphan nodes, but RSS grew linearly until the process hit the OOM killer.

## Fix

- Godot state updates are now idempotent: repeated `state_changed` messages with
  the same state do not emit a full snapshot.
- Unhandled `activity_event` messages no longer force a full UI refresh.
- The hidden expanded activity list is no longer updated while hidden.
- High-rate visual IPC events (`audio_level`, `tts.level`, `wake.score`) are
  throttled to the UI cadence.
- Native transparent windows are opt-in, not default, until compositor behavior
  is validated for the resident process.
- The resident renderer defaults to `gl_compatibility` for stability.
- FPS budget is conservative for residency: 1 FPS in idle/disconnected, 15 FPS
  for active states, 5 FPS when hidden.
- The launcher includes a renderer RSS watchdog. Default: 1200 MB.
- Diagnostic stdout goes to a bounded log file, not an unread pipe.

## Current Diagnostic Result

10 compressed TTS visual cycles under `MemoryMax=1500M`:

- Godot RSS initial: 241072 KiB
- Godot RSS final: 242692 KiB
- Godot RSS peak: 242692 KiB
- RSS delta: 1620 KiB
- CPU average: 5.59 %
- CPU max during startup/warmup: 39.98 %
- TTS started: 10
- TTS finished: 10
- waveform length: 96
- pulse count: 0
- object count: stable around 1743
- orphan nodes: 0
- result: no OOM, no watchdog kill

CSV:

```text
artifacts/diagnostics/godot_memory_tts.csv
```

Godot log:

```text
artifacts/diagnostics/godot_memory_tts_godot.log
```

## Self-Listening Protection

The listener now asks `nucleo.voz.debe_ignorar_transcripcion_por_tts()` before
emitting `COMMAND_RECEIVED` or calling NLP.

During active TTS, immediately after TTS, or when recognized text strongly
overlaps the last Piper output, the transcription is blocked and
`jarvis.self_listening.blocked` is emitted.

This is a temporary safe mode. It does not implement final barge-in/AEC.

## Audio Startup

The Godot launcher starts Python `AudioEngine` before `MonitorAudio`, so the
monitor can consume `AudioEngine -> RingBuffer` instead of opening a legacy
PyAudio stream.

The remaining known debt is STT legacy: `nucleo/escucha.py` can still use
`sr.Microphone` during productive speech recognition. It is guarded against
self-listening, but full one-stream STT requires a later RingBuffer STT adapter.

## Safe Commands

Short synthetic check:

```bash
systemd-run --user --scope \
  -p MemoryMax=1500M \
  -p MemorySwapMax=512M \
  ./venv/bin/python scripts/run_godot_ui.py \
    --diagnostic-tts-visual \
    --diagnostic-cycles 10 \
    --diagnostic-idle-pre 3 \
    --diagnostic-speaking 2 \
    --diagnostic-idle-post 3
```

Full requested 10-cycle synthetic profile:

```bash
systemd-run --user --scope \
  -p MemoryMax=1500M \
  -p MemorySwapMax=512M \
  ./venv/bin/python scripts/run_godot_ui.py \
    --diagnostic-tts-visual \
    --diagnostic-cycles 10 \
    --diagnostic-idle-pre 30 \
    --diagnostic-speaking 10 \
    --diagnostic-idle-post 20
```

## Not Done In This Block

- No custom wake-word training.
- No model promotion.
- No threshold modification.
- No dataset mutation.
- No Qt/QML visual work.
- No AEC implementation.
- No complete STT RingBuffer migration.


## Single AudioEngine Runtime Update

Productive runtime now starts audio in this order:

```text
AudioEngine.start()
  -> MonitorAudio consumes AudioEngine.ring_buffer
  -> WakeWordRuntime consumes AudioEngine.ring_buffer
  -> listener_voz uses STT from AudioEngine.ring_buffer when a session is active
```

`listener_voz -> escucha.py -> sr.Microphone` is no longer the default runtime
path. It is available only when explicitly requested:

```bash
./venv/bin/python scripts/run_godot_ui.py --legacy-stt
```

or by setting:

```bash
JARVIS_LEGACY_STT=1
```

The new `nucleo.audio.stt.RingBufferSttSource` creates
`speech_recognition.AudioData` from frames already captured by AudioEngine. It
does not instantiate `sr.Microphone` and does not open hardware.

ALC257 runtime check on this machine:

- physical device: `HD-Audio Generic: ALC257 Analog (hw:1,0)`
- physical stream count: `1`
- active hardware sample rate: `44100`
- native sample rate: `44100`
- VAD/Wake derived sample rate: `16000` through their resamplers
- frames in 10 s AudioEngine-only check: `355`
- `Invalid sample rate`: not observed in productive check
- `Device unavailable`: not observed in productive check
- `PortAudio not initialized`: not observed in productive check

AudioEngine now caches the last successful sample rate per device UID and tries
that negotiated/native rate before falling back to broad candidate probing.
Reconnect uses bounded backoff instead of a tight retry loop.
