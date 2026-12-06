# WoW AI Co-Pilot (Gemini Live + macOS Input Bridge)

An on-demand **voice + screen vision** gaming co-pilot built for **World of Warcraft** on macOS.
Hold a **global keyboard hotkey** or **game controller combo** while playing, ask a question (*"Hey Gemini, look at my minimap—why are the dots these colors?"*), and hear a real-time spoken answer backed by **Gemini 3.8 Live** and **Google Search grounding**.

## Features
- **Zero-install dependencies:** Runs on macOS's built-in `python3` and `swiftc`—no Node/npm or pip installs required.
- **On-demand Push-to-Talk + Crisp Screen Vision:** Uses Gemini Live manual activity detection (`activityStart` / `activityEnd`) and captures fresh high-res JPEG frames when you hold Push-to-Talk, keeping minimap dots, buffs, and tooltips readable without streaming video 24/7.
- **Google Search Grounding:** Looks up WoW quests, minimap icons, spells, and mechanics in real time.
- **Native macOS Global Hotkey & Game Controller Bridge (`bridge/InputBridge.swift`):**
  - Works **even while World of Warcraft is focused**.
  - Supports **Xbox, PlayStation DualSense/DualShock, Switch Pro, and MFi controllers** via Apple's `GameController` background monitoring (`L1+R1 / LB+RB`, `L3+R3`, `L1+L3`, `Share/Options`).
  - Supports global keyboard PTT (`Right Option`, `Right Command`, `Option+Space`, `Control+Space`, `F13`, or `` ` ``).
- **Discord Screenshot Sharing:** Paste a Discord Webhook URL in Settings to either click **Send Snapshot to Discord** or ask Gemini by voice (*"drop a screenshot of this and those tips into our Discord"*).
- **Future-ready Model Selector:** Defaults to `gemini-3.8-live`, supports `gemini-3.8-live-extended-thinking`, plus a **Custom Model ID** field for future Live releases.

## Quick Start

1. Make sure you have a Gemini API key from [Google AI Studio](https://aistudio.google.com/apikey).
2. Run the launcher:
   ```bash
   ./start.sh
   ```
3. In the browser window (`http://127.0.0.1:8765`):
   - Click **Settings** (top right) and paste your **Gemini API Key** (saved locally to `.env`).
   - Put World of Warcraft in **Windowed (Fullscreen)** / Borderless mode.
   - Click **Share Game Window** and select WoW (or your display).
   - Click **Connect Gemini** and hold Push-to-Talk to ask a question!

## macOS Permissions (for Global Hotkeys While WoW Is Focused)
- **Global Keyboard Hotkey:** Grant your Terminal app (or Antigravity) access in **System Settings → Privacy & Security → Accessibility** (and **Input Monitoring** if prompted), then restart `./start.sh`.
- **Game Controllers:** Work automatically in the background via Apple's `GameController` framework—no Accessibility permission required.
- **Screen Sharing:** Grant your browser screen recording permission when macOS prompts you the first time.

## Discord Integration Setup (Optional)
1. In Discord, open your brothers' channel → **Edit Channel → Integrations → Webhooks → New Webhook → Copy Webhook URL**.
2. Paste it into **Settings → Discord Webhook URL** and click **Save Settings**.
3. Reconnect Gemini, then either click **Send Snapshot to Discord** or say *"Post a screenshot of this to Discord with the explanation."*
