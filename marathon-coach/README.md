# Marathon AI Video Coach (Gemini 4 Agentic Video)

An AI FPS video review and coaching app for **Bungie's Marathon**, built for **Xbox Share clips** (via OneDrive auto-watch), **60-minute Xbox USB recordings**, and **GeForce NOW / OBS clips**.

## Features
- **Gemini 4 Agentic Video Understanding (`"processing": "agentic"`):** Dynamically navigates long gameplay recordings, skips quiet looting, and zooms in at high frame rate/resolution on gunfights, deaths, and extractions (up to 88% fewer video tokens).
- **Auto-Compression & Keyframes via `ffmpeg`:** Automatically compresses huge (>1.5 GB) 60-minute 4K Xbox USB files before uploading, and extracts crisp freeze-frames at every key coaching timestamp with glowing tactical callout boxes.
- **Clickable Timestamp VOD Player:** Click any coaching card to jump the built-in video player straight to that second.
- **Follow-up Coach Q&A:** Ask follow-up questions about any reviewed run using Gemini 4's `previous_interaction_id` memory.
- **Xbox OneDrive Auto-Watch + Discord Auto-Post:** Point **Settings → Watch Folder** at your OneDrive Xbox Captures folder, toggle **Auto-Watch**, and every time you tap Xbox Share after a fight, the breakdown auto-posts straight to Discord (`Brothers` or `Solo`).
- **Cross-Match Habit Tracker:** Tracks your recurring grades, mistake categories, and habit tags locally in `data/reviews.json`.

## Quick Start
1. Double-click **Marathon Coach** on your Desktop (or run `./start.sh`).
2. Opens at `http://127.0.0.1:8766` (runs cleanly alongside WoW AI Co-Pilot on `8765`).
3. Drop any `.mp4` clip (or paste a `/Volumes/XBOX/...mp4` path directly for zero-copy 60-min USB reviews) and hit **Analyze**!
