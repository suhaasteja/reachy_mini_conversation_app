"""Standalone meditation session orchestrator using OpenAI TTS API.

Calls OpenAI TTS in real-time to speak "Breathe in" / "Breathe out",
then sleeps for the exact inhale/exhale duration before the next cue.
Includes calming intro and outro messages.

Usage (standalone test with local speaker):
    python -m reachy_mini_conversation_app.profiles.meditation_guide.meditation_orchestrator --duration 3

Usage (from within the app — called by start_meditation tool):
    from .meditation_orchestrator import run_meditation_session
    run_meditation_session(reachy_mini=robot, duration_minutes=3)
"""

import argparse
import io
import logging
import os
import sys
import threading
import time
import wave
from pathlib import Path
from typing import Callable, Optional

import numpy as np
from openai import OpenAI
from dotenv import find_dotenv, load_dotenv

logger = logging.getLogger(__name__)

# Global flag: when set, the realtime handler should drop mic frames
# to prevent the TTS output from being picked up and looped back.
mic_muted = threading.Event()

# Global flag: when set, the realtime handler should drop outgoing LLM audio
# so the LLM doesn't echo/speak over the orchestrator's TTS cues.
meditation_active = threading.Event()

# Global stop event: set by stop_meditation tool to interrupt the session.
stop_session = threading.Event()

# Set after intro TTS finishes, so MeditationMove can start breathing in sync.
intro_done = threading.Event()

# TTS settings
TTS_MODEL = "tts-1"
TTS_VOICE = "shimmer"
TTS_SPEED = 0.75

# Breathing cues
CUES = {
    "inhale": "Breathe in...",
    "exhale": "Breathe out...",
}

# Default timing
DEFAULT_INHALE_S = 6.0
DEFAULT_EXHALE_S = 8.0


def _tts_to_float32(client: OpenAI, text: str) -> tuple[np.ndarray, int]:
    """Call OpenAI TTS and return (float32 samples, sample_rate)."""
    response = client.audio.speech.create(
        model=TTS_MODEL,
        voice=TTS_VOICE,
        input=text,
        speed=TTS_SPEED,
        response_format="wav",
    )

    # Read wav bytes into numpy
    wav_bytes = response.read()
    with wave.open(io.BytesIO(wav_bytes), "rb") as wf:
        sr = wf.getframerate()
        n_channels = wf.getnchannels()
        sample_width = wf.getsampwidth()
        raw = wf.readframes(wf.getnframes())

    if sample_width == 2:
        samples = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
    elif sample_width == 4:
        samples = np.frombuffer(raw, dtype=np.int32).astype(np.float32) / 2147483648.0
    else:
        samples = np.frombuffer(raw, dtype=np.uint8).astype(np.float32) / 128.0 - 1.0

    if n_channels == 2:
        samples = samples.reshape(-1, 2).mean(axis=1)

    return samples, sr


def _play_on_robot(reachy_mini, samples: np.ndarray, wav_sr: int) -> None:
    """Push audio samples to the robot's speaker.

    Mutes the mic during playback + a short tail to prevent the TTS
    output from being picked up and looped back.
    """
    try:
        robot_sr = int(reachy_mini.media.get_output_audio_samplerate())
        if robot_sr != wav_sr:
            target_len = int(len(samples) * robot_sr / wav_sr)
            indices = np.linspace(0, len(samples) - 1, target_len)
            samples = np.interp(indices, np.arange(len(samples)), samples).astype(np.float32)

        mic_muted.set()
        reachy_mini.media.start_playing()
        reachy_mini.media.push_audio_sample(samples)

        # Keep mic muted for estimated playback duration + tail
        playback_duration = len(samples) / robot_sr
        mute_end = time.time() + playback_duration + 0.5
        while time.time() < mute_end:
            if stop_session.is_set():
                break
            time.sleep(min(0.25, mute_end - time.time()))
        mic_muted.clear()
    except Exception as e:
        mic_muted.clear()
        logger.warning(f"Robot audio playback error: {e}")


def _play_locally(samples: np.ndarray, sr: int) -> None:
    """Play audio through local speakers using sounddevice (for testing).

    Mutes the mic during playback + a short tail.
    """
    try:
        import sounddevice as sd
        mic_muted.set()
        sd.play(samples, samplerate=sr)
        sd.wait()
        time.sleep(0.5)
        mic_muted.clear()
    except Exception as e:
        mic_muted.clear()
        logger.warning(f"Local playback error: {e}")


def _get_openai_client() -> OpenAI:
    """Load API key and return OpenAI client."""
    dotenv_path = find_dotenv(usecwd=True)
    if dotenv_path:
        load_dotenv(dotenv_path=dotenv_path, override=True)

    api_key = os.getenv("OPENAI_API_KEY")
    if not api_key:
        print("Error: OPENAI_API_KEY not set.")
        sys.exit(1)

    return OpenAI(api_key=api_key)


def _interruptible_sleep(seconds: float) -> bool:
    """Sleep in small increments, checking stop_session between each.

    Returns True if sleep completed normally, False if interrupted.
    """
    end = time.time() + seconds
    while time.time() < end:
        if stop_session.is_set():
            return False
        time.sleep(min(0.25, end - time.time()))
    return True


def run_meditation_session(
    duration_minutes: int = 3,
    inhale_s: float = DEFAULT_INHALE_S,
    exhale_s: float = DEFAULT_EXHALE_S,
    reachy_mini=None,
    movement_manager=None,
    on_progress: Optional[Callable[[str], None]] = None,
) -> None:
    """Run a complete meditation session with real-time TTS cues.

    Flow:
        1. Calming intro message
        2. Loop: TTS "Breathe in..." → sleep → TTS "Breathe out..." → sleep
        3. Calming outro message
        4. Freshen-up animation

    Args:
        duration_minutes: Total session length (3, 5, or 10)
        inhale_s: Inhale phase duration in seconds
        exhale_s: Exhale phase duration in seconds
        reachy_mini: Robot instance (None = play on local speakers)
        movement_manager: MovementManager for queueing post-meditation animation
        on_progress: Optional callback(status_str) for UI updates
    """
    client = _get_openai_client()
    total_s = duration_minutes * 60.0
    cycle_s = inhale_s + exhale_s
    total_cycles = int(total_s // cycle_s)
    use_robot = reachy_mini is not None

    # Reset flags from any previous session
    stop_session.clear()
    intro_done.clear()

    def _play(samples, sr):
        if use_robot:
            _play_on_robot(reachy_mini, samples, sr)
        else:
            _play_locally(samples, sr)

    def _speak(text: str) -> None:
        """Generate TTS and play it."""
        try:
            samples, sr = _tts_to_float32(client, text)
            _play(samples, sr)
        except Exception as e:
            logger.warning(f"TTS error: {e}")

    def _progress(msg: str) -> None:
        print(msg)
        if on_progress:
            try:
                on_progress(msg)
            except Exception:
                pass

    _progress(f"\n🧘 Meditation session: {duration_minutes} min ({total_cycles} cycles)")
    _progress(f"   Inhale: {inhale_s}s | Exhale: {exhale_s}s | Cycle: {cycle_s}s")

    # Mark meditation as active — suppresses LLM audio output
    meditation_active.set()

    try:
        # ── Intro message ──
        inhale_int = int(inhale_s)
        exhale_int = int(exhale_s)
        intro_text = (
            f"Let's get started... "
            f"We will breathe in for {inhale_int} seconds... "
            f"and breathe out for {exhale_int} seconds... "
            f"Find a comfortable position... close your eyes if you'd like... "
            f"and let's begin."
        )
        _progress("  🎶 Intro...")
        _speak(intro_text)
        # Brief pause after intro before first cycle
        if not _interruptible_sleep(2.0):
            _progress("  ⏹ Session interrupted.")
            return

        # Signal that intro is done — MeditationMove can start breathing
        intro_done.set()
        session_start = time.time()

        for cycle in range(total_cycles):
            if stop_session.is_set():
                _progress("  ⏹ Session interrupted.")
                break

            elapsed = time.time() - session_start
            if elapsed >= total_s:
                break

            remaining_s = total_s - elapsed
            remaining_min = int(remaining_s // 60)
            remaining_sec = int(remaining_s % 60)

            # ── Inhale phase ──
            phase_start = time.time()

            try:
                samples, sr = _tts_to_float32(client, CUES["inhale"])
                tts_latency = time.time() - phase_start
                _progress(
                    f"  [{cycle+1}/{total_cycles}] Breathe in... "
                    f"(TTS: {tts_latency:.2f}s | remaining: {remaining_min}m{remaining_sec:02d}s)"
                )
                _play(samples, sr)
            except Exception as e:
                logger.warning(f"TTS error (inhale): {e}")

            # Sleep for the remainder of the inhale phase
            elapsed_in_phase = time.time() - phase_start
            remaining = max(0, inhale_s - elapsed_in_phase)
            if remaining > 0:
                if not _interruptible_sleep(remaining):
                    _progress("  ⏹ Session interrupted.")
                    break

            # ── Exhale phase ──
            if stop_session.is_set():
                _progress("  ⏹ Session interrupted.")
                break

            phase_start = time.time()

            try:
                samples, sr = _tts_to_float32(client, CUES["exhale"])
                tts_latency = time.time() - phase_start
                _progress(
                    f"  [{cycle+1}/{total_cycles}] Breathe out... "
                    f"(TTS: {tts_latency:.2f}s)"
                )
                _play(samples, sr)
            except Exception as e:
                logger.warning(f"TTS error (exhale): {e}")

            # Sleep for the remainder of the exhale phase
            elapsed_in_phase = time.time() - phase_start
            remaining = max(0, exhale_s - elapsed_in_phase)
            if remaining > 0:
                if not _interruptible_sleep(remaining):
                    _progress("  ⏹ Session interrupted.")
                    break

        # ── Outro message (only if not interrupted) ──
        if not stop_session.is_set():
            total_elapsed = time.time() - session_start
            outro_text = (
                "Well done... You did beautifully... "
                "Take a moment to notice how you feel... "
                "Gently open your eyes whenever you're ready... "
                "Namaste."
            )
            _progress("  🎶 Outro...")
            _speak(outro_text)
            _progress(f"\n🧘 Session complete. Total time: {total_elapsed:.1f}s")

            # Queue freshen-up animation
            if movement_manager is not None:
                try:
                    from reachy_mini_conversation_app.profiles.meditation_guide.freshen_up_move import FreshenUpMove
                    movement_manager.queue_move(FreshenUpMove())
                    _progress("  🌟 Freshen up!")
                except Exception as e:
                    logger.warning(f"Could not queue freshen-up move: {e}")
        else:
            _progress("\n🧘 Session ended early.")

    finally:
        # Always clean up flags when session ends
        mic_muted.clear()
        meditation_active.clear()
        stop_session.clear()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Run a meditation session with OpenAI TTS")
    parser.add_argument("--duration", type=int, choices=[3, 5, 10], default=3,
                        help="Session duration in minutes (default: 3)")
    parser.add_argument("--inhale", type=float, default=DEFAULT_INHALE_S,
                        help=f"Inhale duration in seconds (default: {DEFAULT_INHALE_S})")
    parser.add_argument("--exhale", type=float, default=DEFAULT_EXHALE_S,
                        help=f"Exhale duration in seconds (default: {DEFAULT_EXHALE_S})")
    args = parser.parse_args()

    run_meditation_session(
        duration_minutes=args.duration,
        inhale_s=args.inhale,
        exhale_s=args.exhale,
        reachy_mini=None,  # Standalone mode: local speakers
    )
