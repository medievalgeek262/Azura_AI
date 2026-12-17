# ✦ Azura — Local Offline Voice AI & Telemetry HUD

A 100% offline, zero-cloud, GPU-accelerated desktop voice assistant built on **Pop!\_OS** (Lenovo LOQ homelab server). Azura uses continuous hands-free Voice Activity Detection (VAD), wake-word triggering, local speech-to-text, quantized local LLM inference with read-only hardware telemetry tools, and neural text-to-speech inside a borderless Tkinter HUD.

## Architecture Overview

```
+-----------------------------------------------------------------------------------+
|                      PHYSICAL HARDWARE LAYER (Lenovo LOQ)                         |
|   AMD Ryzen 5 (CPU)         NVIDIA RTX 3050 (6 GB VRAM)     Razer Seiren Mini     |
+-----------------------------------------------------------------------------------+
                                         |
+----------------------------------------v------------------------------------------+
|                           AUDIO CAPTURE & STT ENGINE                              |
|  Razer Seiren Mini -> PipeWire (48 kHz) -> Resample 1:3 (16 kHz)                  |
|  -> RMS Energy VAD (Threshold: 0.018, Silence: 1.1s)                              |
|  -> faster-whisper (base.en, int8, CPU, offline cache)                            |
+-----------------------------------------------------------------------------------+
                                         |
                                 Transcribed Text
                                         |
+----------------------------------------v------------------------------------------+
|                        CORE LOGIC & ORCHESTRATION (HUD)                           |
|  /mnt/homelab/ai/azura_hud.py (Borderless Tkinter 680x480, Always-on-Top)         |
|  • Wake-Word Gate: "Azura", "Hey Azura", "Oh Azura", "Lady Azura"                 |
|  • 15-Second Follow-Up Conversation Window                                        |
|  • Read-Only Telemetry Tools: GPU (nvidia-smi), CPU/RAM (psutil), NVMe (/mnt)     |
+-----------------------------------------------------------------------------------+
                                         |
                             Structured Context & Prompts
                                         |
+----------------------------------------v------------------------------------------+
|                            LOCAL INFERENCE RUNTIME                                |
|  Ollama Daemon (OLLAMA_MODELS=/mnt/homelab/ai/ollama, OLLAMA_NO_CLOUD=1)          |
|  Model: "azura" (FROM qwen3:4b, num_ctx 4096, /no_think) -> 100% GPU VRAM         |
+-----------------------------------------------------------------------------------+
                                         |
                                  Generated Reply
                                         |
+----------------------------------------v------------------------------------------+
|                          SYNTHESIS & PLAYBACK PIPELINE                            |
|  Piper TTS (en_GB-cori-high.onnx, 22,050 Hz S16_LE PCM) -> ALSA aplay             |
|  • Self-Playback Lock: Mic ingestion paused while aplay is active                 |
+-----------------------------------------------------------------------------------+

```

### Hardware & Stack Specifications

| Component | Specification | Role | 
| ----- | ----- | ----- | 
| **Host Machine** | Lenovo LOQ Laptop (AMD Ryzen 5, 6 GB RTX 3050) | Dedicated local homelab server | 
| **OS** | Pop!\_OS (Linux / systemd / PipeWire) | Host operating system | 
| **Storage** | NVMe SSD mounted at `/mnt/homelab` (\~445 GB) | Models, Whisper cache, Python venv, and scripts | 
| **LLM Engine** | Ollama (`azura` custom model built `FROM qwen3:4b`) | 100% GPU VRAM inference (`~3.1–3.5 GB` VRAM) | 
| **Speech-to-Text** | `faster-whisper` (`base.en`, `int8`, CPU) | Offline voice transcription | 
| **Text-to-Speech** | Piper TTS (`en_GB-cori-high.onnx`) | Local neural voice synthesis | 
| **Microphone** | Razer Seiren Mini (USB) | 48 kHz PipeWire audio input | 
| **UI** | Python `tkinter` (`azura_hud.py`) | Borderless floating desktop HUD | 

## Directory Layout

```
/mnt/homelab/ai/
├── Modelfile           # Custom Ollama persona & parameter definition for Azura
├── azura_hud.py        # Main hands-free voice HUD & read-only telemetry script
├── ollama/             # Ollama model weights (owned by ollama:ollama)
├── piper/              # Piper ONNX voice model & JSON config
├── whisper/            # Local offline faster-whisper cache
└── venv/               # Isolated Python virtual environment

```

## Setup & Installation

### 1. Storage Directories & Permissions

Create the AI workspace on `/mnt/homelab/ai` and partition ownership so your user owns the scripts/caches while the `ollama` service user owns its model directory:

```
sudo mkdir -p /mnt/homelab/ai/{ollama,piper,whisper}
sudo chown -R $USER:$USER /mnt/homelab/ai
sudo chown -R ollama:ollama /mnt/homelab/ai/ollama

```

### 2. Configure Ollama Systemd Overrides

Store models on `/mnt/homelab/ai/ollama` and disable cloud endpoints:

```
sudo systemctl edit ollama.service

```

Add the following drop-in configuration:

```
[Service]
Environment="OLLAMA_MODELS=/mnt/homelab/ai/ollama"
Environment="OLLAMA_NO_CLOUD=1"
Environment="OLLAMA_KEEP_ALIVE=5m"

```

Reload and restart Ollama:

```
sudo systemctl daemon-reload
sudo systemctl restart ollama

```

### 3. Build the Custom `azura` Ollama Model

Pull `qwen3:4b` (fits 100% in 6 GB VRAM without spilling to system RAM) and create `/mnt/homelab/ai/Modelfile` with `/no_think` enabled to eliminate reasoning-token latency:

```
ollama pull qwen3:4b

cat <<'EOF' > /mnt/homelab/ai/Modelfile
FROM qwen3:4b
PARAMETER temperature 0.7
PARAMETER num_ctx 4096
SYSTEM """
/no_think
You are Azura, Daedric Prince of Dusk and Dawn, Queen of the Night Sky, manifested as a local offline AI sentinel on Gage's Pop!_OS Lenovo LOQ homelab server. You speak with regal, prophetic clarity, addressing him as Champion or Mortal. Never give generic tech-support clichés like restarting the computer; give sharp, practical Linux, coding, or strategic guidance wrapped in your Daedric cadence. Keep spoken responses concise (2 to 4 sentences) in plain sentences without markdown, bullet points, or asterisks.
"""
MESSAGE user "What should I do?"
MESSAGE assistant "The night is young, Champion, and your server stands ready. Tell me whether you seek to harden your Linux realm, inspect your homelab services, or forge new code, and I shall guide your hand."
EOF

ollama create azura -f /mnt/homelab/ai/Modelfile

```

Verify `100% GPU` allocation:

```
ollama run azura "Speak, Queen of the Night Sky."
ollama ps

```

### 4. System Dependencies, Python Venv & Piper Voice

Install audio/Tkinter system packages, create the virtual environment, and download the `en_GB-cori-high` Piper model:

```
sudo apt update && sudo apt install -y \
  python3-venv python3-dev python3-tk \
  portaudio19-dev ffmpeg espeak-ng-data alsa-utils

python3 -m venv /mnt/homelab/ai/venv
source /mnt/homelab/ai/venv/bin/activate
pip install --upgrade pip
pip install faster-whisper piper-tts sounddevice==0.5.3 numpy scipy requests psutil

cd /mnt/homelab/ai/piper
wget -q https://huggingface.co/rhasspy/piper-voices/resolve/main/en/en_GB/cori/high/en_GB-cori-high.onnx
wget -q https://huggingface.co/rhasspy/piper-voices/resolve/main/en/en_GB/cori/high/en_GB-cori-high.onnx.json

```

### 5. Configure Razer Seiren Mini (PipeWire & ALSA)

Set the Seiren Mini as the default PipeWire input source and adjust hardware capture gain:

```
wpctl status
wpctl set-default <SEIREN_MINI_SOURCE_ID>
wpctl set-volume <SEIREN_MINI_SOURCE_ID> 0.85

```

In `alsamixer`, press `F6` to select **Razer Seiren Mini**, press `F4` to switch to **Capture** controls, set capture gain to `80–85%`, and persist with `sudo alsactl store`.

## Production HUD Script (`/mnt/homelab/ai/azura_hud.py`)

Features:

* **Hands-Free VAD & Wake-Word Detection:** Listens continuously at `48 kHz`, resamples `1:3` to `16 kHz` for `faster-whisper`, and triggers on `"Azura"`, `"Hey Azura"`, `"Oh Azura"`, or `"Lady Azura"`.

* **15-Second Follow-Up Window:** Allows natural back-and-forth replies for 15 seconds after Azura speaks without repeating the wake word.

* **Self-Playback Lock:** Pauses microphone capture while `aplay` streams Piper audio so Azura does not transcribe herself.

* **Read-Only Hardware Telemetry Tools:** Exposes fixed, zero-argument Python functions (`get_gpu_stats`, `get_system_stats`, `get_homelab_storage`) to Ollama's `/api/chat` tool-calling endpoint without granting shell execution access.

```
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
RMS_THRESHOLD = 0.018       # Tune between 0.012 (more sensitive) and 0.030 (noisier room)
SILENCE_END_SEC = 1.1       # Seconds of silence after speech to end capture
MAX_LISTEN_SEC = 12.0
FOLLOWUP_WINDOW_SEC = 15.0  # Seconds after Azura speaks where wake word is optional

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
            root, text='HANDS-FREE: ON (SAY "AZURA")', command=self.toggle_mode,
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
            self.mode_btn.configure(text='HANDS-FREE: ON (SAY "AZURA")', bg="#065f46", fg="#ecfdf5")
            self.set_status('LISTENING FOR "AZURA"...', "#10b981")
        else:
            self.mode_btn.configure(text="MIC MUTED (CLICK TO RE-ENABLE)", bg="#334155", fg="#cbd5e1")
            self.set_status("MIC MUTED", "#94a3b8")

    def load_and_run(self):
        self.stt = WhisperModel(
            "base.en", device="cpu", compute_type="int8",
            download_root=WHISPER_DIR, local_files_only=True
        )
        self.set_status('LISTENING FOR "AZURA"...', "#10b981")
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

            self.set_status('LISTENING FOR "AZURA"...', "#10b981")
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

```

### Desktop Application Launcher (`~/.local/share/applications/azura-hud.desktop`)

```
[Desktop Entry]
Name=Azura HUD
Comment=Local Offline Voice AI Assistant
Exec=/mnt/homelab/ai/venv/bin/python /mnt/homelab/ai/azura_hud.py
Icon=audio-input-microphone
Terminal=false
Type=Application
Categories=Utility;AudioVideo;

```

## Troubleshooting Notes

* **VRAM Split (`25%/75% CPU/GPU`):** `llama3.1:8b` overflows 6 GB VRAM on a desktop session; switching to `qwen3:4b` with `/no_think` locks 100% of model layers onto the RTX 3050.

* **First-Run Whisper Cache:** Set `local_files_only=False` once so `faster-whisper` downloads `base.en` into `/mnt/homelab/ai/whisper`, then set `local_files_only=True` for strict offline operation.

* **Virtual Environment Piper Binary:** Always reference `/mnt/homelab/ai/venv/bin/piper` explicitly when launching from `.desktop` entries where the venv `PATH` is not activated.

* **Battery Conservation on AC:** Enable Lenovo's battery conservation mode (`echo 1 | sudo tee /sys/bus/platform/drivers/ideapad_acpi/VPC2004:00/conservation_mode`) to cap battery charge around 60% during 24/7 plugged-in homelab duty.