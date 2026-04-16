# Voice Plugin - Perbaikan & Improvements

## 📋 Perubahan Utama

### 1. **engine.py - Error Handling & Robustness**

- ✅ **Logging System**: Tambah logging untuk debugging dan monitoring
- ✅ **CUDA Fallback**: Otomatis fallback ke CPU jika CUDA tidak tersedia
- ✅ **Absolute Paths**: Gunakan `tempfile.gettempdir()` untuk temp files, hindari collision
- ✅ **Process ID**: Include PID dalam filename untuk multi-instance safety
- ✅ **Timeout Handling**: Tambah timeout di subprocess untuk prevent hanging
- ✅ **Error Messages**: Structured error output dengan prefix `ERROR:` untuk parsing
- ✅ **Cleanup**: Automatic cleanup temp files di finally block
- ✅ **Shell Escaping**: Proper quote escaping untuk TTS text to prevent injection
- ✅ **Validation**: Check command arguments dan output sebelum processing

### 2. **index.ts - Security & Reliability**

- ✅ **execFile Instead of exec**: Gunakan `execFile` untuk security (no shell injection)
- ✅ **Async/Await**: Proper promise-based execution dengan `promisify`
- ✅ **Process Tracking**: Track ongoing processes untuk prevent multiple instances
- ✅ **Timeout Management**: Configurable timeout dengan auto-kill
- ✅ **Error Handling**: Comprehensive try-catch dengan user-facing error messages
- ✅ **Cleanup**: Kill processes properly di timeout/error scenarios
- ✅ **Buffer Management**: Increased buffer size untuk long responses
- ✅ **Regex Parsing**: More robust result parsing dengan regex

### 3. **Masalah yang Sudah Diperbaiki**

| Masalah             | Solusi                    |
| ------------------- | ------------------------- |
| Hardcoded CUDA      | Fallback otomatis ke CPU  |
| Temp file collision | Gunakan PID + tempdir     |
| No error feedback   | Structured ERROR: output  |
| Shell injection     | execFile + argument array |
| Process hanging     | Timeout + auto-kill       |
| Missing cleanup     | Finally block + SIGTERM   |
| Race conditions     | Process tracking variable |
| No logging          | Comprehensive logging     |

## 🚀 Fitur Baru

### Logging

- Semua operasi tercatat di stdout (bisa redirect ke file)
- Levels: INFO, WARNING, ERROR

### Timeout Protection

- Voice input: 15 detik timeout
- TTS: 30 detik timeout
- Auto-recovery jika timeout terjadi

### User Feedback

- ✓ Ikon status di response
- ❌ Error messages dengan details
- 🎤 Listening indicator
- 🔊 Speaking indicator

## 📝 Cara Menggunakan

### 1. Setup Python Environment

```bash
cd voice-engine
pip install -r requirements.txt
```

### 2. Install Piper TTS (Linux)

```bash
# Download model
wget https://huggingface.co/rhasspy/piper-voices/resolve/main/id/id_ID-arjun-x_low.onnx
# Install piper
pip install piper-tts
```

### 3. Compile TypeScript

```bash
npx tsc
```

### 4. Test

```bash
# Test Python engine directly
python3 voice-engine/engine.py listen
python3 voice-engine/engine.py speak "Hello"
```

## ⚙️ Konfigurasi

### Timeout Duration

Edit `index.ts`:

```typescript
await executeWithTimeout("python3", [...], 15000) // Voice: 15s
await executeWithTimeout("python3", [...], 30000) // TTS: 30s
```

### Audio Recording Duration

Edit `engine.py`:

```python
def listen_and_transcribe(duration=5):  # duration dalam detik
```

### Whisper Model Size

Edit `engine.py`:

```python
model = WhisperModel("small", ...)  # "tiny", "small", "base", "medium", "large"
```

### Piper Model

Edit `engine.py`:

```python
speak(text, model_path="id_ID.onnx")  # Ganti path model
```

## 🐛 Debugging

### View logs

```bash
# Run dengan logging visible
node index.js 2>&1 | tee app.log
```

### Test components independently

```bash
# Test recording
arecord -d 5 -f S16_LE -r 16000 test.wav

# Test transcription
python3 -c "from faster_whisper import WhisperModel; model = WhisperModel('small', device='cpu'); print(model.transcribe('test.wav'))"

# Test TTS
echo "Halo" | piper --model id_ID.onnx --output_wav | aplay
```

## 🔒 Security Notes

- **execFile**: Digunakan untuk menghindari shell injection
- **Argument Array**: Parameter dipass sebagai array, bukan string concatenation
- **Shell Escaping**: Quote dan special chars di-escape di Python layer
- **Process Isolation**: Setiap command berjalan di subprocess terpisah

## 📊 Performance Notes

- **First Load**: Model loading bisa 5-10 detik pertama kali
- **CUDA**: Jauh lebih cepat jika CUDA available (GPU)
- **CPU Mode**: Slower tapi selalu available
- **Whisper "small"**: Good balance antara speed & accuracy

## 🆘 Troubleshooting

### "Command timeout"

- Cek apakah Python process berjalan: `ps aux | grep python`
- Cek microphone: `arecord --list-devices`
- Cek speaker: `aplay --list-devices`

### "CUDA not available"

- Cek NVIDIA GPU: `nvidia-smi`
- Reinstall torch dengan CUDA support
- Fallback ke CPU mode otomatis

### "No speech detected"

- Cek microphone input level
- Tingkatkan recording duration di config
- Cek environment noise

### "TTS failed"

- Cek Piper installation: `which piper`
- Verify model file exists
- Cek speaker/audio output

## 📚 References

- [Faster Whisper Documentation](https://github.com/SYSTRAN/faster-whisper)
- [Piper TTS](https://github.com/rhasspy/piper)
- [Node.js child_process](https://nodejs.org/api/child_process.html)
- [ALSA Tools (arecord/aplay)](https://www.alsa-project.org/)
