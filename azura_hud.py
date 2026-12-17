import json
import os
import re
import shutil
import subprocess
import threading
import time
import tkinter as tk
import numpy as np
import psutil
import requests
import sounddevice as sd
from scipy.signal import resample_poly
from faster_whisper import WhisperModel

OLLAMA_URL = "http://localhost:11434/api/chat"
PIPER_BIN = "/mnt/homelab/ai/venv/bin/piper"
PIPER_MODEL = "/mnt/homelab/ai/piper/en_GB-cori-high.onnx"
WHISPER_DIR = "/mnt/homelab/ai/whisper"
HOMELAB_MOUNT = "/mnt/homelab"

CAPTURE_RATE = 48000
BLOCK_SEC = 0.1
RMS_THRESHOLD = 0.018
SILENCE_END_SEC = 1.1
MAX_LISTEN_SEC = 12.0
FOLLOWUP_WINDOW_SEC = 15.0

WAKE_RE = re.compile(r"^\s*(?:hey\s+|oh\s+|lady\s+)?azura[,:\s-]+(.+)$", re.IGNORECASE)
WAKE_ONLY_RE = re.compile(r"^\s*(?:hey\s+|oh\s+|lady\s+)?azura[.!?]*\s*$", re.IGNORECASE)

TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "get_gpu_stats",
            "description": "Read current NVIDIA GPU name, VRAM used and total in MiB, GPU utilization percentage, and temperature in Celsius.",
            "parameters": {"type": "object", "properties": {}, "required": []},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_system_stats",
            "description": "Read current CPU usage percentage, 1-minute load average, and system RAM used and total in GiB.",
            "parameters": {"type": "object", "properties": {}, "required": []},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_homelab_storage",
            "description": "Read total, used, and free disk space in GB on the /mnt/homelab NVMe mount.",
            "parameters": {"type": "object", "properties": {}, "required": []},
        },
    },
]


def get_gpu_stats() -> str:
    try:
        out = subprocess.check_output(
            [
                "nvidia-smi",
                "--query-gpu=name,memory.used,memory.total,utilization.gpu,temperature.gpu",
                "--format=csv,noheader,nounits",
            ],
            text=True,
            timeout=5,
        ).strip()
        line = out.splitlines()[0]
        name, mem_used, mem_total, util, temp = [p.strip() for p in line.split(",")]
        return json.dumps({
            "gpu": name,
            "vram_used_mib": int(float(mem_used)),
            "vram_total_mib": int(float(mem_total)),
            "gpu_util_pct": int(float(util)),
            "temp_c": int(float(temp)),
        })
    except Exception as exc:
        return json.dumps({"error": f"nvidia-smi unavailable: {exc}"})


def get_system_stats() -> str:
    vm = psutil.virtual_memory()
    load1, _, _ = os.getloadavg()
    return json.dumps({
        "cpu_pct": round(psutil.cpu_percent(interval=0.2), 1),
        "load_1m": round(load1, 2),
        "ram_used_gib": round(vm.used / (1024 ** 3), 1),
        "ram_total_gib": round(vm.total / (1024 ** 3), 1),
        "ram_pct": round(vm.percent, 1),
    })


def get_homelab_storage() -> str:
    usage = shutil.disk_usage(HOMELAB_MOUNT)
    gib = 1024 ** 3
    return json.dumps({
        "mount": HOMELAB_MOUNT,
        "total_gib": round(usage.total / gib, 1),
        "used_gib": round(usage.used / gib, 1),
        "free_gib": round(usage.free / gib, 1),
    })


TOOL_REGISTRY = {
    "get_gpu_stats": get_gpu_stats,
    "get_system_stats": get_system_stats,
    "get_homelab_storage": get_homelab_storage,
}


class AzuraHandsFreeHUD:
    def __init__(self, root):
        self.root = root
        self.root.title("AZURA // HANDS-FREE HUD")
        self.root.geometry("680x480+60+60")
        self.root.configure(bg="#0b0f19")
        self.root.attributes("-topmost", True)
        self.root.attributes("-alpha", 0.92)
        self.root.overrideredirect(True)

        self.hands_free = True
        self.speaking = False
        self.last_reply_time = 0.0
        self.history = []
        self.stt = None

        header = tk.Frame(root, bg="#131b2e", height=28)
        header.pack(fill="x")
        header.bind("<ButtonPress-1>", self.start_move)
        header.bind("<B1-Motion>", self.do_move)

        title = tk.Label(
            header, text="✦ AZURA // VOICE COMMANDS", fg="#38bdf8",
            bg="#131b2e", font=("Monospace", 13, "bold")
        )
        title.pack(side="left", padx=10, pady=4)
        title.bind("<ButtonPress-1>", self.start_move)
        title.bind("<B1-Motion>", self.do_move)

        close_btn = tk.Button(
            header, text="✕", command=root.destroy, bg="#131b2e", fg="#94a3b8",
            bd=0, activebackground="#ef4444", activeforeground="white", font=("Monospace", 13, "bold")
        )
        close_btn.pack(side="right", padx=8)

        self.status_var = tk.StringVar(value="LOADING WHISPER...")
        self.status_lbl = tk.Label(
            root, textvariable=self.status_var, fg="#f59e0b",
            bg="#0b0f19", font=("Monospace", 12, "bold")
        )
        self.status_lbl.pack(pady=(8, 4))

        self.log = tk.Text(
            root, height=14, bg="#0f172a", fg="#e2e8f0", bd=0,
            wrap="word", font=("Sans", 12), padx=8, pady=6
        )
        self.log.pack(fill="both", expand=True, padx=12, pady=4)
        self.log.configure(state="disabled")

        self.mode_btn = tk.Button(
            root, text="HANDS-FREE: ON (SAY \"AZURA\")", command=self.toggle_mode,
            bg="#065f46", fg="#ecfdf5", activebackground="#047857",
            activeforeground="white", bd=0, pady=8, font=("Monospace", 12, "bold")
        )
        self.mode_btn.pack(fill="x", padx=12, pady=(4, 12))

        threading.Thread(target=self.load_and_run, daemon=True).start()

    def start_move(self, event):
        self._x = event.x
        self._y = event.y

    def do_move(self, event):
        x = self.root.winfo_x() + event.x - self._x
        y = self.root.winfo_y() + event.y - self._y
        self.root.geometry(f"+{x}+{y}")

    def append_log(self, speaker, text):
        self.log.configure(state="normal")
        self.log.insert("end", f"{speaker}: {text}\n\n")
        self.log.see("end")
        self.log.configure(state="disabled")

    def set_status(self, text, color="#38bdf8"):
        self.root.after(0, lambda: (self.status_var.set(text), self.status_lbl.configure(fg=color)))

    def toggle_mode(self):
        self.hands_free = not self.hands_free
        if self.hands_free:
            self.mode_btn.configure(text="HANDS-FREE: ON (SAY \"AZURA\")", bg="#065f46", fg="#ecfdf5")
            self.set_status("LISTENING FOR \"AZURA\"...", "#10b981")
        else:
            self.mode_btn.configure(text="MIC MUTED (CLICK TO RE-ENABLE)", bg="#334155", fg="#cbd5e1")
            self.set_status("MIC MUTED", "#94a3b8")

    def load_and_run(self):
        self.stt = WhisperModel(
            "base.en", device="cpu", compute_type="int8",
            download_root=WHISPER_DIR, local_files_only=True
        )
        self.set_status("LISTENING FOR \"AZURA\"...", "#10b981")
        self.listen_loop()

    def capture_utterance(self):
        block_size = int(CAPTURE_RATE * BLOCK_SEC)
        pre_roll = []
        speech_chunks = []
        speaking_detected = False
        silence_elapsed = 0.0
        total_elapsed = 0.0

        with sd.InputStream(samplerate=CAPTURE_RATE, channels=1, dtype="float32") as stream:
            while self.hands_free and not self.speaking and total_elapsed < MAX_LISTEN_SEC:
                data, _ = stream.read(block_size)
                samples = data.flatten()
                rms = float(np.sqrt(np.mean(samples ** 2))) if samples.size else 0.0
                total_elapsed += BLOCK_SEC

                if not speaking_detected:
                    pre_roll.append(samples)
                    if len(pre_roll) > 4:
                        pre_roll.pop(0)
                    if rms >= RMS_THRESHOLD:
                        speaking_detected = True
                        speech_chunks.extend(pre_roll)
                        speech_chunks.append(samples)
                        silence_elapsed = 0.0
                        self.set_status("CAPTURING VOICE...", "#f59e0b")
                else:
                    speech_chunks.append(samples)
                    if rms < RMS_THRESHOLD:
                        silence_elapsed += BLOCK_SEC
                        if silence_elapsed >= SILENCE_END_SEC:
                            break
                    else:
                        silence_elapsed = 0.0

        if not speaking_detected or not speech_chunks:
            return None

        audio_48k = np.concatenate(speech_chunks)
        return resample_poly(audio_48k, 1, 3).astype(np.float32)

    def extract_command(self, transcript):
        text = transcript.strip()
        if not text:
            return None

        m = WAKE_RE.match(text)
        if m:
            return m.group(1).strip()

        if WAKE_ONLY_RE.match(text):
            self.last_reply_time = time.time()
            self.set_status("AWAITING COMMAND...", "#38bdf8")
            return None

        if (time.time() - self.last_reply_time) <= FOLLOWUP_WINDOW_SEC:
            return text

        return None

    def ask_azura_with_tools(self, command):
        turn_messages = list(self.history) + [{"role": "user", "content": command}]
        new_turns = [{"role": "user", "content": command}]

        for _ in range(3):
            resp = requests.post(
                OLLAMA_URL,
                json={
                    "model": "azura",
                    "messages": turn_messages,
                    "tools": TOOLS,
                    "stream": False,
                },
                timeout=60,
            ).json()

            msg = resp.get("message", {})
            tool_calls = msg.get("tool_calls") or []
            if not tool_calls:
                reply = (msg.get("content") or "").strip()
                new_turns.append({"role": "assistant", "content": reply})
                self.history.extend(new_turns)
                return reply

            turn_messages.append(msg)
            new_turns.append(msg)
            self.set_status("INSPECTING REALM TELEMETRY...", "#a855f7")

            for call in tool_calls:
                fn_name = (call.get("function") or {}).get("name", "")
                fn = TOOL_REGISTRY.get(fn_name)
                tool_output = fn() if fn else json.dumps({"error": f"Unknown tool: {fn_name}"})
                tool_msg = {"role": "tool", "tool_name": fn_name, "content": tool_output}
                turn_messages.append(tool_msg)
                new_turns.append(tool_msg)

        reply = "The omens of your hardware remain clouded, Champion."
        new_turns.append({"role": "assistant", "content": reply})
        self.history.extend(new_turns)
        return reply

    def listen_loop(self):
        while True:
            if not self.hands_free or self.speaking:
                time.sleep(0.1)
                continue

            self.set_status("LISTENING FOR \"AZURA\"...", "#10b981")
            audio_16k = self.capture_utterance()
            if audio_16k is None:
                continue

            self.set_status("TRANSCRIBING...", "#f59e0b")
            segments, _ = self.stt.transcribe(audio_16k, language="en", vad_filter=True)
            transcript = " ".join(s.text.strip() for s in segments).strip()
            command = self.extract_command(transcript)

            if not command:
                continue

            self.root.after(0, lambda t=command: self.append_log("YOU", t))
            self.set_status("COMMUNING WITH AZURA...", "#a855f7")

            reply = self.ask_azura_with_tools(command)

            self.root.after(0, lambda r=reply: self.append_log("AZURA", r))
            self.speak(reply)
            self.last_reply_time = time.time()

    def speak(self, text):
        self.speaking = True
        self.set_status("SPEAKING...", "#38bdf8")
        try:
            piper_proc = subprocess.Popen(
                [PIPER_BIN, "--model", PIPER_MODEL, "--output_raw"],
                stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            )
            aplay_proc = subprocess.Popen(
                ["aplay", "-r", "22050", "-f", "S16_LE", "-t", "raw", "-q", "-"],
                stdin=piper_proc.stdout,
            )
            piper_proc.stdin.write(text.encode("utf-8"))
            piper_proc.stdin.close()
            aplay_proc.wait()
        finally:
            self.speaking = False


if __name__ == "__main__":
    root = tk.Tk()
    app = AzuraHandsFreeHUD(root)
    root.mainloop()
