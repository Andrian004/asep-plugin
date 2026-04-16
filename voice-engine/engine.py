import sys
import os
import tempfile
import shutil
import logging
from faster_whisper import WhisperModel
import subprocess

# Setup logging
logging.basicConfig(level=logging.INFO, format='%(levelname)s: %(message)s')
logger = logging.getLogger(__name__)

# Inisialisasi model dengan fallback CPU jika CUDA tidak tersedia
try:
    model = WhisperModel("small", device="cuda", compute_type="float16")
    logger.info("Loaded model on CUDA")
except Exception as e:
    logger.warning(f"CUDA not available, falling back to CPU: {e}")
    try:
        model = WhisperModel("small", device="cpu", compute_type="int8")
        logger.info("Loaded model on CPU")
    except Exception as e:
        logger.error(f"Failed to load model: {e}")
        sys.exit(1)

def listen_and_transcribe(duration=5):
    """
    Record audio and transcribe using Whisper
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
        segments, _ = model.transcribe(wav_file)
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

def speak(text, model_path="id_ID.onnx"):
    """
    Text-to-Speech using Piper
    Args:
        text: Text to speak
        model_path: Path to Piper model
    """
    try:
        if not text or not text.strip():
            logger.warning("Empty text, skipping TTS")
            return
        
        logger.info(f"Speaking: {text[:100]}...")
        
        # Escape quotes for shell
        escaped_text = text.replace('"', '\\"').replace('$', '\\$')
        cmd = f'echo "{escaped_text}" | piper --model {model_path} --output_wav | aplay'
        
        result = subprocess.run(
            cmd,
            shell=True,
            capture_output=True,
            text=True,
            timeout=30
        )
        
        if result.returncode != 0:
            logger.error(f"TTS failed: {result.stderr}")
            print(f"ERROR:TTS failed")
        else:
            logger.info("TTS completed")
            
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
        elif command == "speak":
            if len(sys.argv) < 3:
                logger.error("Missing text argument for speak")
                sys.exit(1)
            speak(sys.argv[2])
        else:
            logger.error(f"Unknown command: {command}")
            sys.exit(1)
            
    except KeyboardInterrupt:
        logger.info("Interrupted by user")
        sys.exit(0)
    except Exception as e:
        logger.error(f"Unexpected error: {e}")
        sys.exit(1)