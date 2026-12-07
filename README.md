# Gaming AI Coaches (Gemini 4 + Discord)

Two zero-dependency local AI gaming coaches powered by **Gemini 4** (`gemini-4-hydrogen` / `gemini-4-neon`) and **Discord** — built so you can get fast, visual, non-intrusive AI help without stepping on your squad in voice chat.

---

## 1. [WoW AI Coach](./wow-copilot)
Real-time on-demand voice-to-visual + **two-way Discord Bot** coach for **World of Warcraft** (macOS & Windows).

- **How it works:** Hold a global keyboard hotkey (**Right Option / Right Alt**) or game controller combo (**`Y + B`** / **`LB + RB`**) while playing → silently captures just your World of Warcraft window → sends your voice clip + screenshot to **Gemini 4** (`thinking_level=low` + **Google Search grounding**) → draws glowing numbered callout boxes on your screenshot → auto-posts a clean Discord card to your **3 Bros / Brothers** or **Solo** channel.
- **Two-Way Discord Bot (`bridge/discord_bot.py`):** Zero-dependency Discord Gateway v10 bot sharing the **exact same conversation memory (`previous_interaction_id`)** between your Mac and phone — reply from Discord mobile with text, **Discord voice messages (`.ogg`)**, or pasted screenshots!
  - **Fast text-only by default in Discord (~4.8s median):** Replies automatically in DMs & Solo channel; responds only on `@mention` or reply-to-card in your Brothers channel.
  - **On-demand live screen snap:** Type `!snap` (or mention `screen`, `minimap`, `quest log`, `tooltip`, `upgrade`, `where am i`, etc.) to silently capture your live WoW window (~6.7s median), or type `!new` to reset conversation memory.
- **Built-in Latency Profiling (`data/latency.jsonl` & `scripts/benchmark.py`):** Every request receives a `trace_id` with per-step timings (capture, Gemini API, parse, annotate, Discord POST) logged strictly as metadata/timings only (never prompts, audio, or screenshots).
- **Zero idle token burn:** Only calls Gemini when you hold Push-to-Talk or send a message in Discord.
- **Cross-platform:** Native macOS Swift helpers ([InputBridge.swift](./wow-copilot/bridge/InputBridge.swift), [FindWindow.swift](./wow-copilot/bridge/FindWindow.swift)) + zero-install Windows helpers ([windows_bridge.py](./wow-copilot/bridge/windows_bridge.py), [windows_capture.ps1](./wow-copilot/bridge/windows_capture.ps1)).
- **Quick start:**
  - macOS: `./wow-copilot/start.sh` (runs on `http://127.0.0.1:8765`)
  - Windows: Double-click `wow-copilot\start.bat` (see [WINDOWS_SETUP.md](./wow-copilot/WINDOWS_SETUP.md))

---

## 2. [FPS AI Coach](./marathon-coach)
Trends-first post-fight and full-match VOD video coaching dashboard for **any FPS** — Bungie's **Marathon**, **Apex Legends**, **Destiny 2**, **Fortnite (First-Person)**, **Call of Duty**, **THE FINALS**, **Halo**, and more (macOS).

- **Performance Trends Hero & Calibrated Scoring (`gemini-decision-1`):** Every clip runs a single deterministic 0-output-token pass on `gemini-decision-1` (~$0.001/clip) for calibrated 0–100 **Overall + 4 Skill Pillars** (*Positioning & Cover*, *Aim & Peeks*, *Shields & Reloads*, *Game Sense*), **Clip Outcome & Fight Context** filters (*All / Losses Only / Wins & Clutches*), **6 Fixed Mistake Rate Detectors**, **true chronological play dates**, **clickable per-pillar trendlines**, and a closed-loop **Active Drill** tracker with automatic `N/A` filtering and graduation prompts.
- **Hands-Free Xbox OneDrive Auto-Watch:** Starts **active by default** whenever your `WATCH_FOLDER` is configured (safely skipping existing clips on launch), paired with a collapsed-by-default top upload bar and a managed **Reviewed Runs** Table of Contents sidebar (latest 5 upfront, older runs collapsible).
- **How it works:** Drop in a 30–60s Xbox Share clip or a 60-minute Xbox USB recording (or let Xbox OneDrive Auto-Watch catch new captures automatically) → auto-compresses huge (>1.5 GB) files with `ffmpeg` → uploads to the **Gemini Files API** → analyzes with **Gemini 4 Hydrogen (`High` thinking + Agentic Video Understanding**, up to 88% fewer video tokens on long VODs) → extracts annotated freeze-frames at every key timestamp → lets you click timestamps to seek, ask follow-up questions, and auto-post breakdowns to Discord.
- **Quick start:** `./marathon-coach/start.sh` (runs on `http://127.0.0.1:8766`, alongside WoW AI Coach)

---

## Configuration & Privacy
- API keys (`GEMINI_API_KEY`), Discord Webhooks (`DISCORD_WEBHOOK_URL`, `DISCORD_WEBHOOK_SOLO`), Discord Bot Token (`DISCORD_BOT_TOKEN`), `.session_state.json`, and `data/` (latency logs & local VOD reviews) live strictly on your machine and are gitignored.
- Copy `.env.example` to `.env` or configure everything from each app's in-browser **Settings** dialog.
