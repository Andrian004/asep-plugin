import sys
from faster_whisper import WhisperModel
import subprocess

# Inisialisasi model
model = WhisperModel("small", device="cuda", compute_type="float16")

def listen_and_transcribe():
    # Logika merekam audio menggunakan 'arecord' (Linux native)
    subprocess.run("arecord -d 5 -f S16_LE -r 16000 temp.wav", shell=True)
    segments, _ = model.transcribe("temp.wav")
    text = " ".join([seg.text for seg in segments])
    print(f"RESULT:{text}") # Kirim hasil ke stdout untuk dibaca TypeScript

def speak(text):
    # Gunakan Piper TTS (Sangat cepat di Linux)
    cmd = f'echo "{text}" | piper --model id_ID.onnx --output_wav | aplay'
    subprocess.run(cmd, shell=True)

if __name__ == "__main__":
    if sys.argv[1] == "listen":
        listen_and_transcribe()
    elif sys.argv[1] == "speak":
        speak(sys.argv[2])