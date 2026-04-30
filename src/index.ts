import { execFile, spawn, ChildProcess } from "child_process";
import { promisify } from "util";
import { dirname, join } from "path";
import { fileURLToPath } from "url";
import { createInterface } from "readline";
import { readFileSync } from "fs";
import { randomUUID } from "crypto";

const __filename = fileURLToPath(import.meta.url);
const __dirname = dirname(__filename);
const PLUGIN_ROOT = join(__dirname, "..");
const ENGINE_PATH = join(PLUGIN_ROOT, "voice-engine", "engine.py");
const PTT_DAEMON_PATH = join(PLUGIN_ROOT, "voice-engine", "ptt_daemon.py");

const execFileAsync = promisify(execFile);

// Type definitions for OpenClaw Plugin API
interface PluginAPI {
  registerCommand: (command: {
    name: string;
    description: string;
    handler: (context: any) => Promise<{ text: string }>;
  }) => void;
  registerHook: (
    events: string | string[],
    handler: (...args: any[]) => any,
    opts?: { name: string; description?: string },
  ) => void;
  on: (
    event: string,
    handler: (...args: any[]) => any,
    opts?: { name: string },
  ) => void;
  config: any;
  runtime: any;
}

interface PluginEntry {
  id: string;
  name: string;
  description: string;
  register: (api: PluginAPI) => void;
}

// ─── Gateway config reader ──────────────────────────────────────────────────
function readGatewayConfig(): { port: number; token: string } {
  try {
    const configPath = join(
      process.env.HOME || "/home/dragon",
      ".openclaw",
      "openclaw.json",
    );
    const config = JSON.parse(readFileSync(configPath, "utf-8"));
    return {
      port: config.gateway?.port || 18789,
      token: config.gateway?.auth?.token || "",
    };
  } catch {
    return { port: 18789, token: "" };
  }
}

// ─── Send voice transcript via Gateway WebSocket ────────────────────────────
// Connects to the local gateway as an openclaw-tui client, authenticates
// with the gateway token, then calls chat.send to inject the voice
// transcript into the main agent session.
async function sendVoiceTranscript(
  message: string,
  port: number,
  token: string,
): Promise<void> {
  console.log(
    `[asep-voice] Sending transcript via WS: ${message.substring(0, 80)}...`,
  );

  return new Promise<void>((resolve) => {
    const ws = new WebSocket(`ws://127.0.0.1:${port}/ws`);
    let reqId = 0;
    let done = false;

    const finish = () => {
      if (done) return;
      done = true;
      try {
        ws.close();
      } catch {}
      resolve();
    };

    const timeout = setTimeout(() => {
      console.error("[asep-voice] WebSocket timeout");
      finish();
    }, 15000);

    ws.onmessage = (event: any) => {
      try {
        const data = JSON.parse(String(event.data));

        if (data.type === "event" && data.event === "connect.challenge") {
          // Respond to challenge: connect as TUI client with gateway token
          ws.send(
            JSON.stringify({
              type: "req",
              id: String(++reqId),
              method: "connect",
              params: {
                minProtocol: 3,
                maxProtocol: 3,
                client: {
                  id: "openclaw-tui",
                  version: "1.0.0",
                  platform: "linux",
                  mode: "backend",
                },
                auth: { token },
                role: "operator",
                scopes: [
                  "operator.admin",
                  "operator.read",
                  "operator.write",
                ],
              },
            }),
          );
        } else if (data.type === "res" && data.id === "1") {
          if (!data.ok) {
            console.error(
              "[asep-voice] WS connect failed:",
              JSON.stringify(data.error),
            );
            clearTimeout(timeout);
            finish();
            return;
          }
          // Connected! Send chat.send to inject voice transcript
          ws.send(
            JSON.stringify({
              type: "req",
              id: String(++reqId),
              method: "chat.send",
              params: {
                sessionKey: "agent:main:main",
                message: message,
                idempotencyKey: randomUUID(),
              },
            }),
          );
        } else if (data.type === "res" && data.id === "2") {
          clearTimeout(timeout);
          if (data.ok) {
            console.log("[asep-voice] ✅ Voice transcript sent to session!");
          } else {
            console.error(
              "[asep-voice] chat.send failed:",
              JSON.stringify(data.error),
            );
          }
          // Close after a short delay (don't wait for agent response)
          setTimeout(finish, 300);
        }
      } catch {
        // Ignore parse errors from streaming events
      }
    };

    ws.onerror = (err: any) => {
      console.error("[asep-voice] WS error:", err.message || err);
      clearTimeout(timeout);
      finish();
    };

    ws.onclose = () => {
      clearTimeout(timeout);
      finish();
    };
  });
}

// Shared state across register() calls — survives re-registration
const sharedState = {
  isAssistantActive: false,
  pttDaemon: null as ChildProcess | null,
};

// Simple plugin entry definition
function definePluginEntry(entry: PluginEntry): PluginEntry {
  return entry;
}

export default definePluginEntry({
  id: "asep-voice-assistant",
  name: "Asep Voice Interface",
  description: "Voice assistant plugin with push-to-talk and TTS for OpenClaw",

  register(api: PluginAPI) {
    let listenerProcess: any = null;
    const { port, token } = readGatewayConfig();

    // 1. Daftarkan perintah slash
    api.registerCommand({
      name: "asisten",
      description: "Aktifkan/Matikan mode suara Asep",
      async handler(_context: any) {
        sharedState.isAssistantActive = !sharedState.isAssistantActive;

        if (sharedState.isAssistantActive) {
          startPttDaemon();
        } else {
          stopPttDaemon();
        }

        const status = sharedState.isAssistantActive
          ? "✓ Aktif"
          : "✗ Nonaktif";
        return { text: `Asep Voice: ${status}` };
      },
    });

    // 2. Hook agar Asep bicara saat ada balasan dari AI
    console.log("[asep-voice] Registering agent_end hook via api.on...");
    (api as any).on(
      "agent_end",
      async (event: {
        messages: Array<{ role: string; content: any }>;
        success: boolean;
      }) => {
        if (!sharedState.isAssistantActive || !event.success) return;

        const lastAssistant = [...event.messages]
          .reverse()
          .find((m: any) => m.role === "assistant");
        if (!lastAssistant) return;

        let rawText = "";
        const content = lastAssistant.content as any;
        if (typeof content === "string") {
          rawText = content;
        } else if (content && typeof content === "object") {
          if (content[0]?.text) {
            const parts: string[] = [];
            for (let i = 0; content[i] !== undefined; i++) {
              if (content[i]?.text) parts.push(content[i].text);
            }
            rawText = parts.join(" ");
          } else if (content.text) {
            rawText = content.text;
          } else if (typeof content.forEach === "function") {
            const parts: string[] = [];
            content.forEach((block: any) => {
              if (block?.text) parts.push(block.text);
            });
            rawText = parts.join(" ");
          }
        }

        if (rawText) {
          try {
            const cleanText = rawText
              .replace(/```[\s\S]*?```/g, "")
              .replace(/\[.*?\]\(.*?\)/g, "")
              .replace(/[#*_~`>]/g, "")
              .replace(/\n+/g, " ")
              .trim()
              .slice(0, 500);
            if (cleanText) await speakResponse(cleanText);
          } catch (error) {
            console.error("[asep-voice] Error speaking response:", error);
          }
        }
      },
      { name: "asep-voice-tts" },
    );

    // ─── PTT Daemon Management ──────────────────────────────────────────

    function startPttDaemon() {
      if (sharedState.pttDaemon) {
        console.log("[PTT] Daemon already running");
        return;
      }

      try {
        console.log("[PTT] Starting ptt_daemon.py...");
        const daemon = spawn("python3", [PTT_DAEMON_PATH], {
          stdio: ["pipe", "pipe", "pipe"],
          env: { ...process.env },
        });

        sharedState.pttDaemon = daemon;

        const rl = createInterface({ input: daemon.stdout! });
        rl.on("line", (line: string) => {
          console.log(`[PTT] daemon: ${line}`);

          if (line.startsWith("RESULT:")) {
            const transcript = line.slice(7).trim();
            if (transcript) {
              console.log(`[PTT] ✅ Transcript: ${transcript}`);
              // Send transcript to main session via gateway WebSocket
              sendVoiceTranscript(transcript, port, token).catch(
                (err: any) => {
                  console.error(
                    `[PTT] Failed to send transcript: ${err.message}`,
                  );
                },
              );
            } else {
              console.log("[PTT] No speech detected");
            }
          } else if (line.startsWith("ERROR:")) {
            const errMsg = line.slice(6).trim();
            console.error(`[PTT] ❌ Error: ${errMsg}`);
          } else if (line.startsWith("STATUS:")) {
            const status = line.slice(7).trim();
            console.log(`[PTT] Status: ${status}`);
            if (status === "recording") {
              console.log("[PTT] 🎤 Recording...");
            } else if (status === "transcribing") {
              console.log("[PTT] 📝 Transcribing...");
            }
          }
        });

        const rlErr = createInterface({ input: daemon.stderr! });
        rlErr.on("line", (line: string) => {
          console.log(`[PTT-py] ${line}`);
        });

        daemon.on("exit", (code: number | null) => {
          console.log(`[PTT] Daemon exited with code ${code}`);
          sharedState.pttDaemon = null;

          if (sharedState.isAssistantActive && code !== 0) {
            console.log("[PTT] Auto-restarting daemon in 2s...");
            setTimeout(() => {
              if (sharedState.isAssistantActive) startPttDaemon();
            }, 2000);
          }
        });

        daemon.on("error", (err: Error) => {
          console.error(`[PTT] Daemon spawn error: ${err.message}`);
          sharedState.pttDaemon = null;
        });

        console.log("[PTT] 🎹 Push-to-Talk daemon started (Ctrl+Shift+M)");
        console.log("[PTT]    Hold = record, Release = send");
      } catch (err: any) {
        console.error(`[PTT] Failed to start daemon: ${err.message}`);
      }
    }

    function stopPttDaemon() {
      const daemon = sharedState.pttDaemon;
      if (!daemon) return;

      try {
        console.log("[PTT] Stopping daemon...");
        daemon.stdin?.write("QUIT\n");
        setTimeout(() => {
          if (sharedState.pttDaemon === daemon) {
            daemon.kill("SIGTERM");
            sharedState.pttDaemon = null;
          }
        }, 2000);
      } catch (err: any) {
        console.error(`[PTT] Error stopping daemon: ${err.message}`);
        daemon.kill("SIGKILL");
        sharedState.pttDaemon = null;
      }
    }

    // ─── TTS ────────────────────────────────────────────────────────────

    async function speakResponse(text: string) {
      if (!text || text.trim() === "") {
        console.warn("Empty text, skipping TTS");
        return;
      }

      try {
        console.log("[asep-voice] 🔊 Speaking:", text.substring(0, 100));

        const { stderr } = await executeWithTimeout(
          "python3",
          [ENGINE_PATH, "speak", text],
          30000,
        );

        if (stderr && stderr.includes("ERROR:")) {
          console.error("TTS error:", stderr);
          throw new Error(stderr.split("ERROR:")[1]?.trim());
        }

        console.log("✓ Speech completed");
      } catch (error: any) {
        console.error("TTS failed:", error.message);
      }
    }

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
          const proc = execFile(
            command,
            args,
            { maxBuffer: 10 * 1024 * 1024 },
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

          listenerProcess = proc;
        } catch (error) {
          clearTimeout(timeout);
          reject(error);
        }
      });
    }
  },
});
