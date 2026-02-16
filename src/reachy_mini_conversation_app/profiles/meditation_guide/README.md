# Meditation Guide Profile

A zen meditation guide profile for Reachy Mini that combines OpenAI's realtime voice API with guided breathing sessions and synchronized robot movements.

## Session Flow

```
1. Calming intro TTS   →  "Let's get started… We will breathe in for 6 seconds…"
2. Breathing loop       →  "Breathe in…" (6 s) → "Breathe out…" (8 s) × N cycles
3. Calming outro TTS    →  "Well done… You did beautifully… Namaste."
4. Freshen-up animation →  Gentle head look-around + antenna wiggle (5 s)
```

## Features

- **Voice-guided breathing** — OpenAI TTS cues with configurable inhale (default 6 s) and exhale (default 8 s)
- **Calming intro & outro** — soothing voice messages bookend the session
- **Synchronized head movements** — head tilts up (-6° pitch) on inhale, down (+8° pitch) on exhale
- **Antenna animations** — spread on inhale (±18°), narrow on exhale (±6°)
- **Freshen-up animation** — 5 s post-session wake-up (look left/right/up, antenna wiggle)
- **Voice interrupt** — say "stop" between cues to end early; mic is only muted during TTS playback
- **Session durations** — 3, 5, or 10 minutes
- **Zen personality** — calm, mindful conversational AI

## Default Settings

| Parameter | Default | Range |
|-----------|---------|-------|
| Inhale | 6 seconds | 2–15 s |
| Exhale | 8 seconds | 3–20 s |
| Antennas | Enabled | on/off |
| Breath sound | Disabled | on/off |
| Sound type | Ambient | ambient / ocean / white_noise |

## Voice Commands

| Action | Example |
|--------|---------|
| Start session | "Guide me through a 5 minute meditation" |
| Stop early | "Stop meditation" |
| Configure timing | "Set inhale to 4 seconds" / "Make the exhale 10 seconds" |
| Enable sounds | "Enable breath sounds" / "Use ocean sounds" |
| Disable antennas | "Disable the antennas" |

## Tools

### `start_meditation`
Begin a guided meditation session.
- `duration_minutes` (required): 3, 5, or 10
- `breath_sound` (optional): true/false
- `custom_inhale_s` / `custom_exhale_s` (optional): override timing

### `configure_meditation`
Adjust meditation parameters at runtime.
- `inhale_seconds`, `exhale_seconds`, `enable_antennas`, `enable_breath_sound`, `sound_type`

### `stop_meditation`
Stop the current session early. Sets `stop_session` event, clears `meditation_active` and `mic_muted`, and clears the move queue.

## Architecture

### `meditation_orchestrator.py` — TTS Orchestrator
Runs in a background thread. Generates TTS audio via OpenAI `tts-1` API, plays it on the robot speaker, and sleeps for the phase duration. Manages four threading events:

| Event | Purpose |
|-------|---------|
| `mic_muted` | Set during each TTS playback + 0.5 s tail to prevent audio feedback |
| `meditation_active` | Set for the entire session; suppresses LLM audio output to prevent echoing |
| `stop_session` | Set by `stop_meditation`; checked every 0.25 s for clean interruption |
| `intro_done` | Set after intro TTS finishes; `MeditationMove` waits for this before starting |

### `meditation_move.py` — MeditationMove
Implements the `Move` interface, evaluated at 100 Hz by the `MovementManager`. Stays at neutral pose until `intro_done` is set, then smoothly interpolates head pitch, Z-axis, yaw/roll, and antenna angles through inhale/exhale phases with sinusoidal easing.

### `freshen_up_move.py` — FreshenUpMove
5-second keyframed animation: look left → right → up (antennas spread) → gentle nod → back to neutral. Queued automatically after the outro.

### `meditation_config.py` — Runtime Config
Module-level mutable state. Updated via `configure_meditation` tool. Persists across sessions until changed or reset.

## Files

```
meditation_guide/
├── instructions.txt            # Zen personality prompt for the LLM
├── tools.txt                   # Enabled tools list
├── voice.txt                   # Voice setting (shimmer)
├── __init__.py
├── meditation_orchestrator.py  # TTS orchestrator (intro → loop → outro)
├── meditation_move.py          # 100 Hz head/antenna breathing move
├── freshen_up_move.py          # Post-session wake-up animation
├── start_meditation.py         # start_meditation tool
├── stop_meditation.py          # stop_meditation tool
├── configure_meditation.py     # configure_meditation tool
├── meditation_config.py        # Runtime config management
└── breath_sounds.py            # Audio generation (ambient/ocean/white noise)
```

## Running

```bash
# Set profile via env var
REACHY_MINI_CUSTOM_PROFILE=meditation_guide python -m reachy_mini_conversation_app.main --gradio

# Or set in .env:
# REACHY_MINI_CUSTOM_PROFILE=meditation_guide
```

Open http://localhost:7860, click Connect, and start meditating.
