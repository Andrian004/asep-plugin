#!/usr/bin/env python3
"""
Push-to-Talk Daemon for Asep Voice Plugin.
Uses evdev to capture keyboard events (works on Wayland + X11).

Requires: user must be in 'input' group to access /dev/input/
  → sudo usermod -aG input $USER && reboot

Communication with Node.js parent via stdout:
  STATUS:ready
  STATUS:recording
  STATUS:transcribing
  RESULT:<transcribed text>
  ERROR:<error message>

Stdin commands from Node.js:
  QUIT  → graceful shutdown
"""

import os
import sys
import signal
import tempfile
import subprocess
import threading
import time
import logging
import asyncio

import evdev
from evdev import ecodes

# ─── Config ──────────────────────────────────────────────────────────────────
PTT_WAV = os.path.join(tempfile.gettempdir(), "asep_ptt.wav")
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))

# Key combo: Ctrl + Shift + M
COMBO_KEYS = {ecodes.KEY_LEFTCTRL, ecodes.KEY_LEFTSHIFT, ecodes.KEY_M}
# Also support right ctrl/shift
CTRL_KEYS = {ecodes.KEY_LEFTCTRL, ecodes.KEY_RIGHTCTRL}
SHIFT_KEYS = {ecodes.KEY_LEFTSHIFT, ecodes.KEY_RIGHTSHIFT}
M_KEY = ecodes.KEY_M

# ─── Logging (to stderr so stdout stays clean for IPC) ───────────────────────
logging.basicConfig(
    level=logging.INFO,
    format="%(levelname)s: %(message)s",
    stream=sys.stderr,
)
logger = logging.getLogger(__name__)

# ─── Whisper model (lazy-loaded) ─────────────────────────────────────────────
_whisper_model = None


def get_whisper_model():
    global _whisper_model
    if _whisper_model is None:
        from faster_whisper import WhisperModel
        try:
            _whisper_model = WhisperModel("small", device="cuda", compute_type="float16")
            logger.info("Loaded Whisper on CUDA")
        except Exception:
            try:
                _whisper_model = WhisperModel("small", device="cpu", compute_type="int8")
                logger.info("Loaded Whisper on CPU")
            except Exception as e:
                logger.error(f"Failed to load Whisper: {e}")
                emit("ERROR:Failed to load Whisper model")
                return None
    return _whisper_model


# ─── IPC helpers ─────────────────────────────────────────────────────────────
def emit(line: str):
    """Send a line to Node.js parent via stdout."""
    try:
        print(line, flush=True)
    except BrokenPipeError:
        sys.exit(0)


# ─── Recording state ────────────────────────────────────────────────────────
recording_proc = None
is_recording = False
transcribe_lock = threading.Lock()

# Track pressed keys
pressed_keys = set()


def start_recording():
    global recording_proc, is_recording

    if is_recording:
        return

    # Clean up old file
    if os.path.exists(PTT_WAV):
        try:
            os.remove(PTT_WAV)
        except OSError:
            pass

    try:
        recording_proc = subprocess.Popen(
            ["arecord", "-f", "S16_LE", "-r", "16000", "-t", "wav", PTT_WAV],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        is_recording = True
        logger.info(f"Recording started (PID {recording_proc.pid})")
        emit("STATUS:recording")
    except Exception as e:
        logger.error(f"Failed to start recording: {e}")
        emit(f"ERROR:Failed to start recording: {e}")


def stop_recording_and_transcribe():
    global recording_proc, is_recording

    if not is_recording or recording_proc is None:
        return

    is_recording = False
    proc = recording_proc
    recording_proc = None

    # Run in thread to not block the event loop
    threading.Thread(target=_do_stop_and_transcribe, args=(proc,), daemon=True).start()


def _do_stop_and_transcribe(proc):
    with transcribe_lock:
        try:
            # Send SIGINT so arecord writes WAV header properly
            proc.send_signal(signal.SIGINT)
            logger.info(f"Sent SIGINT to arecord PID {proc.pid}")

            # Wait for arecord to finish (max 3s)
            try:
                proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
                logger.warning("Had to kill arecord")

            # Check WAV file
            if not os.path.exists(PTT_WAV):
                logger.error("No WAV file after recording")
                emit("ERROR:No recording file")
                return

            file_size = os.path.getsize(PTT_WAV)
            logger.info(f"WAV size: {file_size} bytes")

            if file_size < 1000:
                logger.warning("Recording too short")
                emit("RESULT:")
                return

            # Transcribe
            emit("STATUS:transcribing")
            logger.info("Transcribing...")

            model = get_whisper_model()
            if model is None:
                return

            segments, _ = model.transcribe(PTT_WAV)
            text = " ".join([seg.text for seg in segments]).strip()

            if not text:
                logger.warning("No speech detected")
                emit("RESULT:")
            else:
                logger.info(f"Transcript: {text}")
                emit(f"RESULT:{text}")

        except Exception as e:
            logger.error(f"Stop/transcribe error: {e}")
            emit(f"ERROR:{e}")
        finally:
            if os.path.exists(PTT_WAV):
                try:
                    os.remove(PTT_WAV)
                except OSError:
                    pass
            emit("STATUS:ready")


# ─── Find keyboard devices ──────────────────────────────────────────────────
def find_keyboards():
    """Find all keyboard input devices."""
    keyboards = []
    devices = [evdev.InputDevice(path) for path in evdev.list_devices()]

    for dev in devices:
        caps = dev.capabilities()
        # Check if device has EV_KEY capability with actual keyboard keys
        if ecodes.EV_KEY in caps:
            key_caps = caps[ecodes.EV_KEY]
            # Check for common keyboard keys (KEY_A=30, KEY_Z=44)
            if ecodes.KEY_A in key_caps and ecodes.KEY_Z in key_caps:
                keyboards.append(dev)
                logger.info(f"Found keyboard: {dev.path} - {dev.name}")

    return keyboards


# ─── Keyboard event handler ─────────────────────────────────────────────────
def handle_key_event(event):
    """Process a single key event."""
    global pressed_keys

    if event.type != ecodes.EV_KEY:
        return

    key_code = event.code
    # value: 0=UP, 1=DOWN, 2=REPEAT
    value = event.value

    if value == 1:  # KEY DOWN
        pressed_keys.add(key_code)

        # Check if Ctrl+Shift+M combo is active
        has_ctrl = bool(pressed_keys & CTRL_KEYS)
        has_shift = bool(pressed_keys & SHIFT_KEYS)
        has_m = M_KEY in pressed_keys

        if has_ctrl and has_shift and has_m and not is_recording:
            logger.info("Ctrl+Shift+M DOWN — starting recording")
            start_recording()

    elif value == 0:  # KEY UP
        pressed_keys.discard(key_code)

        # If we're recording and any combo key is released, stop
        if is_recording:
            is_ctrl = key_code in CTRL_KEYS
            is_shift = key_code in SHIFT_KEYS
            is_m = key_code == M_KEY

            if is_ctrl or is_shift or is_m:
                logger.info(f"Key {key_code} UP — stopping recording")
                stop_recording_and_transcribe()


# ─── Stdin listener (for QUIT command from Node.js) ─────────────────────────
def stdin_listener(loop):
    """Listen for commands from Node.js on stdin."""
    try:
        for line in sys.stdin:
            cmd = line.strip().upper()
            if cmd == "QUIT":
                logger.info("Received QUIT command")
                loop.call_soon_threadsafe(loop.stop)
                return
    except (EOFError, BrokenPipeError):
        logger.info("Stdin closed, exiting")
        loop.call_soon_threadsafe(loop.stop)


# ─── Async event reading ────────────────────────────────────────────────────
async def read_keyboard_events(device):
    """Read events from a single keyboard device."""
    try:
        async for event in device.async_read_loop():
            handle_key_event(event)
    except (OSError, IOError) as e:
        logger.warning(f"Device {device.path} disconnected: {e}")


async def async_main():
    """Main async loop — read from all keyboards concurrently."""
    keyboards = find_keyboards()

    if not keyboards:
        logger.error("No keyboard devices found!")
        logger.error("Make sure user is in 'input' group: sudo usermod -aG input $USER")
        emit("ERROR:No keyboard devices found. Run: sudo usermod -aG input $USER && reboot")
        return

    emit("STATUS:ready")
    logger.info(f"PTT Daemon ready — listening on {len(keyboards)} keyboard(s)")
    logger.info("Waiting for Ctrl+Shift+M...")

    # Start stdin listener in a thread
    loop = asyncio.get_event_loop()
    stdin_thread = threading.Thread(target=stdin_listener, args=(loop,), daemon=True)
    stdin_thread.start()

    # Read from all keyboards concurrently
    tasks = [asyncio.create_task(read_keyboard_events(kb)) for kb in keyboards]

    try:
        await asyncio.gather(*tasks)
    except asyncio.CancelledError:
        pass
    finally:
        for kb in keyboards:
            try:
                kb.close()
            except Exception:
                pass


# ─── Main ────────────────────────────────────────────────────────────────────
def main():
    logger.info("PTT Daemon starting (evdev backend)...")
    logger.info(f"WAV path: {PTT_WAV}")

    # Check /dev/input access
    devices = evdev.list_devices()
    if not devices:
        logger.error("Cannot access /dev/input/ — user not in 'input' group?")
        emit("ERROR:Cannot access /dev/input. Run: sudo usermod -aG input $USER && reboot")
        sys.exit(1)

    logger.info(f"Found {len(devices)} input devices")

    try:
        asyncio.run(async_main())
    except KeyboardInterrupt:
        logger.info("Interrupted")


if __name__ == "__main__":
    main()
