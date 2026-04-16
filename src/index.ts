import { definePluginEntry } from "openclaw/plugin-sdk/plugin-entry";
import { execFile } from "child_process";
import { promisify } from "util";
import { GlobalKeyboardListener } from "node-global-key-listener";

const execFileAsync = promisify(execFile);

export default definePluginEntry({
  id: "asep-voice",
  name: "Asep Voice Interface",

  register(api) {
    const v = new GlobalKeyboardListener();
    let isAssistantActive = false;
    let listenerProcess: any = null;

    // 1. Daftarkan perintah slash
    api.registerCommand({
      name: "skill asisten",
      description: "Aktifkan/Matikan mode suara Asep",
      async execute() {
        isAssistantActive = !isAssistantActive;
        const status = isAssistantActive ? "✓ Aktif" : "✗ Nonaktif";
        return { content: [{ type: "text", text: `Asep Voice: ${status}` }] };
      },
    });

    // 2. Logika Push-to-Talk (Ctrl+Shift+M)
    v.addListener((e, down) => {
      if (
        isAssistantActive &&
        e.state === "DOWN" &&
        e.name === "M" &&
        down["LEFT CTRL"] &&
        down["LEFT SHIFT"]
      ) {
        handleVoiceInput();
      }
    });

    // 3. Hook agar Asep bicara saat ada balasan dari AI
    api.registerHook("message_received", async (message) => {
      if (isAssistantActive && message.role === "assistant") {
        try {
          await speakResponse(message.content);
        } catch (error) {
          console.error("Error speaking response:", error);
        }
      }
    });

    /**
     * Handle voice input with proper error handling and cleanup
     */
    async function handleVoiceInput() {
      if (listenerProcess) {
        console.warn("Voice listening already in progress");
        return;
      }

      try {
        console.log("🎤 Listening...");

        const { stdout, stderr } = await executeWithTimeout(
          "python3",
          ["voice_engine/engine.py", "listen"],
          15000, // 15 second timeout
        );

        if (stderr) {
          console.error("Engine stderr:", stderr);
          if (stderr.includes("ERROR:")) {
            api.runtime.sendUserMessage(
              `❌ Voice input error: ${stderr.split("ERROR:")[1]?.trim()}`,
            );
            return;
          }
        }

        if (!stdout) {
          console.warn("No output from voice engine");
          return;
        }

        const resultMatch = stdout.match(/RESULT:(.+)/);
        if (!resultMatch || !resultMatch[1]?.trim()) {
          console.log("No speech detected");
          return;
        }

        const transcript = resultMatch[1].trim();
        console.log("📝 Transcript:", transcript);

        // Kirim teks hasil suara ke OpenClaw untuk diproses oleh LLM
        api.runtime.sendUserMessage(transcript);
      } catch (error: any) {
        const errorMsg =
          error.code === "ETIMEDOUT"
            ? "Voice input timeout"
            : `Voice input error: ${error.message}`;

        console.error(errorMsg, error);
        api.runtime.sendUserMessage(`❌ ${errorMsg}`);
      } finally {
        listenerProcess = null;
      }
    }

    /**
     * Speak response with proper error handling
     */
    async function speakResponse(text: string) {
      if (!text || text.trim() === "") {
        console.warn("Empty text, skipping TTS");
        return;
      }

      try {
        console.log("🔊 Speaking:", text.substring(0, 100) + "...");

        const { stderr } = await executeWithTimeout(
          "python3",
          ["voice_engine/engine.py", "speak", text],
          30000, // 30 second timeout
        );

        if (stderr && stderr.includes("ERROR:")) {
          console.error("TTS error:", stderr);
          throw new Error(stderr.split("ERROR:")[1]?.trim());
        }

        console.log("✓ Speech completed");
      } catch (error: any) {
        console.error("TTS failed:", error.message);
        // Don't send error to user for TTS failures, just log it
      }
    }

    /**
     * Execute command with timeout and proper cleanup
     */
    function executeWithTimeout(
      command: string,
      args: string[],
      timeoutMs: number = 15000,
    ): Promise<{ stdout: string; stderr: string }> {
      return new Promise((resolve, reject) => {
        const timeout = setTimeout(() => {
          if (listenerProcess) {
            listenerProcess.kill("SIGTERM");
            listenerProcess = null;
          }
          reject(new Error("Command timeout"));
        }, timeoutMs);

        try {
          const process = execFile(
            command,
            args,
            { maxBuffer: 10 * 1024 * 1024 }, // 10MB buffer
            (error, stdout, stderr) => {
              clearTimeout(timeout);
              listenerProcess = null;

              if (error && error.code !== 0 && !stdout) {
                reject(
                  new Error(`${command} failed: ${stderr || error.message}`),
                );
              } else {
                resolve({ stdout: stdout.trim(), stderr: stderr.trim() });
              }
            },
          );

          listenerProcess = process;
        } catch (error) {
          clearTimeout(timeout);
          reject(error);
        }
      });
    }
  },
});
