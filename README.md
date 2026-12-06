# Gaming AI Co-Pilots (Gemini 4 + Discord)

Two zero-dependency local AI gaming tools powered by **Gemini 4** (`gemini-4-hydrogen` / `gemini-4-neon`) and **Discord** — built so you can get visual, non-intrusive AI help without stepping on your squad in voice chat.

---

## 1. [WoW AI Coach](./wow-copilot)
Real-time on-demand voice-to-visual + **two-way Discord Bot** assistant for **World of Warcraft** (macOS & Windows).

- **How it works:** Hold a global keyboard hotkey (**Right Option / Right Alt**) or game controller combo (**`Y + B`** / **`LB + RB`**) while playing → silently captures just your World of Warcraft window → sends your voice clip + screenshot to **Gemini 4** with **Google Search grounding** → draws glowing numbered callout boxes on your screenshot → auto-posts a clean Discord card to your **3 Bros / Brothers** or **Solo** channel.
- **Two-Way Discord Bot (`bridge/discord_bot.py`):** Zero-dependency Discord Gateway v10 bot sharing the **exact same conversation memory (`previous_interaction_id`)** between your Mac and phone — reply from Discord mobile with text, **Discord voice messages (`.ogg`)**, or pasted screenshots! Always responds in DMs & Solo channel; responds only on `@mention` or reply-to-card in your Brothers channel. Type `!new` in Discord to reset memory, or mention `"look at my screen"` / `!snap` to silently snap your live WoW window.
- **Zero idle token burn:** Only calls Gemini when you hold Push-to-Talk or send a message in Discord.
- **Cross-platform:** Native macOS Swift helpers ([InputBridge.swift](./wow-copilot/bridge/InputBridge.swift), [FindWindow.swift](./wow-copilot/bridge/FindWindow.swift)) + zero-install Windows helpers ([windows_bridge.py](./wow-copilot/bridge/windows_bridge.py), [windows_capture.ps1](./wow-copilot/bridge/windows_capture.ps1)).
- **Quick start:**
  - macOS: `./wow-copilot/start.sh` (runs on `http://127.0.0.1:8765`)
  - Windows: Double-click `wow-copilot\start.bat` (see [WINDOWS_SETUP.md](./wow-copilot/WINDOWS_SETUP.md))

---

## 2. [Marathon AI Video Coach](./marathon-coach)
Post-fight and full-run VOD video coaching app for **Bungie's Marathon** (macOS).

- **How it works:** Drop in a 30–60s Xbox Share clip or a 60-minute Xbox USB recording (or auto-watch your Xbox OneDrive captures folder) → auto-compresses huge files with `ffmpeg` → uploads to the **Gemini Files API** → analyzes with **Gemini 4 Agentic Video Understanding** (`"processing": "agentic"`, up to 88% fewer video tokens on long VODs) → extracts annotated freeze-frames at every key timestamp → lets you click timestamps to seek, ask follow-up questions, track cross-match habits, and post breakdowns to Discord.
- **Quick start:** `./marathon-coach/start.sh` (runs on `http://127.0.0.1:8766`, alongside WoW Co-Pilot)

---

## Configuration & Privacy
- API keys (`GEMINI_API_KEY`) and Discord Webhooks (`DISCORD_WEBHOOK_URL`, `DISCORD_WEBHOOK_SOLO`) live strictly in local `.env` files (`chmod 600`) and are gitignored.
- Copy `.env.example` to `.env` or configure everything from each app's in-browser **Settings** dialog.
