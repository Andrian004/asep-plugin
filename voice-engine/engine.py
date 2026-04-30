import sys
import os
import tempfile
import shutil
import logging
import subprocess

# Setup logging
logging.basicConfig(level=logging.INFO, format='%(levelname)s: %(message)s')
logger = logging.getLogger(__name__)

# Lazy-load Whisper model hanya saat dibutuhkan (listen)
_whisper_model = None

def get_whisper_model():
    global _whisper_model
    if _whisper_model is None:
        from faster_whisper import WhisperModel
        try:
            _whisper_model = WhisperModel("small", device="cuda", compute_type="float16")
            logger.info("Loaded model on CUDA")
        except Exception as e:
            logger.warning(f"CUDA not available, falling back to CPU: {e}")
            try:
                _whisper_model = WhisperModel("small", device="cpu", compute_type="int8")
                logger.info("Loaded model on CPU")
            except Exception as e:
                logger.error(f"Failed to load model: {e}")
                sys.exit(1)
    return _whisper_model

def listen_and_transcribe(duration=5):
    """
    Record audio and transcribe using Whisper (fixed-duration mode, legacy).
    Args:
        duration: Recording duration in seconds (default: 5)
    """
    temp_dir = tempfile.gettempdir()
    wav_file = os.path.join(temp_dir, f"asep_voice_{os.getpid()}.wav")
    
    try:
        # Record audio
        logger.info(f"Recording audio for {duration} seconds...")
        record_cmd = f"arecord -d {duration} -f S16_LE -r 16000 {wav_file}"
        result = subprocess.run(
            record_cmd,
            shell=True,
            capture_output=True,
            text=True,
            timeout=duration + 5
        )
        
        if result.returncode != 0:
            logger.error(f"Recording failed: {result.stderr}")
            print("ERROR:Recording failed")
            return
        
        if not os.path.exists(wav_file):
            logger.error("WAV file was not created")
            print("ERROR:WAV file creation failed")
            return
        
        # Transcribe
        logger.info("Transcribing audio...")
        segments, _ = get_whisper_model().transcribe(wav_file)
        text = " ".join([seg.text for seg in segments])
        
        if not text.strip():
            logger.warning("No speech detected")
            print("RESULT:")
        else:
            logger.info(f"Transcription: {text}")
            print(f"RESULT:{text}")
            
    except subprocess.TimeoutExpired:
        logger.error("Recording timeout")
        print("ERROR:Recording timeout")
    except Exception as e:
        logger.error(f"Transcription error: {e}")
        print(f"ERROR:{str(e)}")
    finally:
        # Cleanup
        if os.path.exists(wav_file):
            try:
                os.remove(wav_file)
                logger.info(f"Cleaned up {wav_file}")
            except Exception as e:
                logger.warning(f"Failed to cleanup {wav_file}: {e}")


# ─── Push-to-Talk: record-start / record-stop / transcribe ───────────────────

# Shared paths for PTT recording
PTT_WAV = os.path.join(tempfile.gettempdir(), "asep_ptt.wav")
PTT_PID_FILE = os.path.join(tempfile.gettempdir(), "asep_ptt.pid")


def ptt_record_start():
    """
    Start recording in background (no duration limit).
    arecord runs until killed. PID is saved so record-stop can kill it.
    """
    import signal

    # Kill any leftover recording first
    ptt_record_stop(quiet=True)

    # Remove old wav if exists
    if os.path.exists(PTT_WAV):
        os.remove(PTT_WAV)

    try:
        proc = subprocess.Popen(
            ["arecord", "-f", "S16_LE", "-r", "16000", "-t", "wav", PTT_WAV],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        # Save PID so record-stop can find it
        with open(PTT_PID_FILE, "w") as f:
            f.write(str(proc.pid))

        logger.info(f"Recording started (PID {proc.pid}) -> {PTT_WAV}")
        print(f"RECORDING:started:{proc.pid}")
    except Exception as e:
        logger.error(f"Failed to start recording: {e}")
        print(f"ERROR:Failed to start recording: {e}")


def ptt_record_stop(quiet=False):
    """
    Stop the background arecord process by sending SIGINT
    (SIGINT lets arecord finalize the WAV header properly).
    """
    import signal
    import time

    if not os.path.exists(PTT_PID_FILE):
        if not quiet:
            logger.warning("No recording PID file found")
            print("ERROR:No active recording")
        return

    try:
        with open(PTT_PID_FILE, "r") as f:
            pid = int(f.read().strip())

        # SIGINT so arecord writes the WAV header before exiting
        os.kill(pid, signal.SIGINT)
        logger.info(f"Sent SIGINT to arecord PID {pid}")

        # Wait for process to finish writing (max ~2s)
        for _ in range(20):
            try:
                os.kill(pid, 0)  # check if still alive
                time.sleep(0.1)
            except OSError:
                break  # process exited

        if not quiet:
            print("RECORDING:stopped")
    except ProcessLookupError:
        if not quiet:
            logger.warning("Recording process already exited")
            print("RECORDING:stopped")
    except Exception as e:
        if not quiet:
            logger.error(f"Failed to stop recording: {e}")
            print(f"ERROR:Failed to stop recording: {e}")
    finally:
        if os.path.exists(PTT_PID_FILE):
            os.remove(PTT_PID_FILE)


def ptt_transcribe():
    """
    Transcribe the PTT WAV file that was recorded via record-start/record-stop.
    Cleans up the WAV file after transcription.
    """
    try:
        if not os.path.exists(PTT_WAV):
            logger.error("No PTT WAV file found")
            print("ERROR:No recording file found")
            return

        file_size = os.path.getsize(PTT_WAV)
        logger.info(f"PTT WAV size: {file_size} bytes")

        # WAV header = 44 bytes; anything under ~1KB is too short
        if file_size < 1000:
            logger.warning("Recording too short (< 1KB), likely no speech")
            print("RESULT:")
            return

        logger.info("Transcribing PTT audio...")
        segments, _ = get_whisper_model().transcribe(PTT_WAV)
        text = " ".join([seg.text for seg in segments])

        if not text.strip():
            logger.warning("No speech detected")
            print("RESULT:")
        else:
            logger.info(f"Transcription: {text}")
            print(f"RESULT:{text}")

    except Exception as e:
        logger.error(f"Transcription error: {e}")
        print(f"ERROR:{str(e)}")
    finally:
        if os.path.exists(PTT_WAV):
            try:
                os.remove(PTT_WAV)
                logger.info(f"Cleaned up {PTT_WAV}")
            except Exception as e:
                logger.warning(f"Failed to cleanup: {e}")

# Available voice models
VOICE_MODELS = {
    "id": "id_ID-news_tts-medium.onnx",
    "en": "en_US-lessac-medium.onnx",
}

def detect_language(text):
    """
    Simple language detection based on common words.
    Returns 'id' for Indonesian, 'en' for English.
    """
    # Common Indonesian words
    id_words = {'dan', 'yang', 'di', 'ini', 'itu', 'dengan', 'untuk', 'pada',
                'adalah', 'dari', 'dalam', 'tidak', 'akan', 'juga', 'sudah',
                'saya', 'anda', 'bisa', 'ada', 'ke', 'ya', 'se', 'kami',
                'kita', 'mereka', 'dia', 'apa', 'kalau', 'atau', 'tapi',
                'hanya', 'bukan', 'seperti', 'lebih', 'sangat', 'harus',
                'baru', 'karena', 'sebuah', 'telah', 'belum', 'masih',
                'sedang', 'tentang', 'oleh', 'setelah', 'tanpa', 'bahwa',
                'mau', 'lagi', 'jadi', 'kalau', 'bagaimana', 'kenapa',
                'siapa', 'dimana', 'kapan', 'tolong', 'terima', 'kasih',
                'baik', 'benar', 'salah', 'besar', 'kecil'}
    
    words = text.lower().split()
    if not words:
        return "id"  # default
    
    id_count = sum(1 for w in words if w.strip('.,!?;:') in id_words)
    ratio = id_count / len(words)
    
    return "id" if ratio > 0.15 else "en"

def speak(text, model_path=None, lang=None):
    """
    Text-to-Speech using Piper
    Args:
        text: Text to speak
        model_path: Path to Piper model
        lang: Language code ('id' or 'en'). Auto-detected if None.
    """
    try:
        if not text or not text.strip():
            logger.warning("Empty text, skipping TTS")
            return
        
        logger.info(f"Speaking: {text[:100]}...")
        
        # Default model path with language support
        if model_path is None:
            script_dir = os.path.dirname(os.path.abspath(__file__))
            
            # Auto-detect language if not specified
            if lang is None:
                # lang = detect_language(text)
                lang = "id"
                logger.info(f"Auto-detected language: {lang}")
            
            model_file = VOICE_MODELS.get(lang, VOICE_MODELS["id"])
            model_path = os.path.join(script_dir, model_file)
            logger.info(f"Using voice model: {model_file}")
        
        # Check if model exists, skip TTS if not available
        if not os.path.exists(model_path):
            logger.warning(f"Piper model not found at {model_path}, skipping TTS")
            logger.info(f"[TTS would say]: {text[:100]}...")
            return
        
        # Use temp file approach for reliable playback
        tts_wav = os.path.join(tempfile.gettempdir(), f"asep_tts_{os.getpid()}.wav")
        
        try:
            # Step 1: Generate WAV with Piper
            piper_bin = "/home/dragon/.local/bin/piper"
            piper_proc = subprocess.run(
                [piper_bin, "--model", model_path, "-f", tts_wav],
                input=text,
                capture_output=True,
                text=True,
                timeout=20
            )
            
            if piper_proc.returncode != 0:
                logger.error(f"Piper failed: {piper_proc.stderr}")
                print("ERROR:TTS synthesis failed")
                return
            
            if not os.path.exists(tts_wav):
                logger.error("Piper did not produce output file")
                print("ERROR:TTS output missing")
                return
            
            # Step 2: Play WAV with aplay
            play_proc = subprocess.run(
                ["aplay", tts_wav],
                capture_output=True,
                text=True,
                timeout=30
            )
            
            if play_proc.returncode != 0:
                logger.error(f"aplay failed: {play_proc.stderr}")
                print("ERROR:Audio playback failed")
            else:
                logger.info("TTS completed")
        finally:
            if os.path.exists(tts_wav):
                try:
                    os.remove(tts_wav)
                except Exception:
                    pass
            
    except subprocess.TimeoutExpired:
        logger.error("TTS timeout")
        print("ERROR:TTS timeout")
    except Exception as e:
        logger.error(f"TTS error: {e}")
        print(f"ERROR:{str(e)}")

if __name__ == "__main__":
    try:
        if len(sys.argv) < 2:
            logger.error("Missing command argument")
            sys.exit(1)
            
        command = sys.argv[1]
        
        if command == "listen":
            listen_and_transcribe()
        elif command == "record-start":
            ptt_record_start()
        elif command == "record-stop":
            ptt_record_stop()
        elif command == "transcribe":
            ptt_transcribe()
        elif command == "speak":
            if len(sys.argv) < 3:
                logger.error("Missing text argument for speak")
                sys.exit(1)
            text = sys.argv[2]
            # Optional: --lang id|en
            lang = None
            if len(sys.argv) >= 5 and sys.argv[3] == "--lang":
                lang = sys.argv[4]
            speak(text, lang=lang)
        elif command == "voices":
            # List available voice models
            script_dir = os.path.dirname(os.path.abspath(__file__))
            print("Available voices:")
            for code, model_file in VOICE_MODELS.items():
                path = os.path.join(script_dir, model_file)
                status = "✓ installed" if os.path.exists(path) else "✗ not installed"
                print(f"  {code}: {model_file} [{status}]")
        else:
            logger.error(f"Unknown command: {command}")
            sys.exit(1)
            
    except KeyboardInterrupt:
        logger.info("Interrupted by user")
        sys.exit(0)
    except Exception as e:
        logger.error(f"Unexpected error: {e}")
        sys.exit(1)