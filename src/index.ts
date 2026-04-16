import { definePluginEntry } from "openclaw/plugin-sdk/plugin-entry";
import { exec } from "child_process";
import { GlobalKeyboardListener } from "node-global-key-listener";

export default definePluginEntry({
  id: "jarvis-voice",
  name: "Jarvis Voice Interface",

  register(api) {
    const v = new GlobalKeyboardListener();
    let isAssistantActive = false;

    // 1. Daftarkan perintah slash
    api.registerCommand({
      name: "skill asisten",
      description: "Aktifkan/Matikan mode suara Jarvis",
      async execute() {
        isAssistantActive = !isAssistantActive;
        const status = isAssistantActive ? "Aktif" : "Nonaktif";
        return { content: [{ type: "text", text: `Jarvis Voice: ${status}` }] };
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
        // Panggil skrip Python untuk mendengar
        exec("python3 voice_engine/engine.py listen", (err, stdout) => {
          if (stdout.includes("RESULT:")) {
            const transcript = stdout.split("RESULT:")[1]?.trim();

            // Kirim teks hasil suara ke OpenClaw untuk diproses oleh LLM
            api.runtime.sendUserMessage(transcript);
          }
        });
      }
    });

    // 3. Hook agar Jarvis bicara saat ada balasan dari AI
    api.registerHook("message_received", async (message) => {
      if (isAssistantActive && message.role === "assistant") {
        exec(`python3 voice_engine/engine.py speak "${message.content}"`);
      }
    });
  },
});
