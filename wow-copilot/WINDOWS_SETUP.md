# WoW AI Co-Pilot — Windows Setup Guide (for the Bros)

Ask **Gemini 4** questions by voice while playing World of Warcraft, and get clean text + **circled/annotated screenshots** auto-posted straight into Discord — without ever talking over voice chat!

**Zero extra dependencies** — you only need Python 3 installed on Windows.

---

## 1. Install Python 3 (Skip if you already have it)
- Open the **Microsoft Store**, search **Python 3.12**, and click **Install** (takes ~20 seconds).
- *(Or download from https://www.python.org/downloads/ and check **"Add Python to PATH"**.)*

## 2. Unzip & Launch
1. Unzip the `wow-copilot` folder somewhere handy (e.g., `Desktop\wow-copilot` or `Documents\wow-copilot`).
2. Double-click **`start.bat`**.
   - *(Tip: Right-click `start.bat` → **Show more options → Send to → Desktop (create shortcut)** for a one-click Desktop icon!)*
3. A small black console window opens (leave it running while you play) and your browser opens **`http://127.0.0.1:8765`**.

## 3. One-Time Settings (Top-Right "Settings" Button)
1. **Gemini API Key:** Paste the API key your brother sent you — *or* grab your own at [Google AI Studio](https://ai.studio/projects) (create a project, add \$5 Prepay credits at [aistudio.google.com/billing](https://aistudio.google.com/billing), and create an API key).
2. **Your Name / Character:** Put your name (e.g., `Dash` or `TimeStamp911`) so Discord cards show who asked!
3. **Channel 1 Webhook URL (Brothers):** Paste the Discord Webhook URL for your brothers' channel.
4. *(Optional)* **Channel 2 Webhook URL (Solo):** If you want a private solo feed so you don't spam the brothers' channel, click **`+`** in Discord → **Create My Own** (a 1-person private server) → `#general` → **Edit Channel → Integrations → Webhooks → New Webhook → Copy Webhook URL** and paste it here!
5. *(Optional)* **Game Context:** Add a note like `We play WoW Classic Anniversary (Alliance)` so directions/quests match your version.
6. Click **Save Settings**.

## 4. Play!
1. Click **Enable Mic** (top of the page) and allow microphone access in your browser.
   - Speak normally and confirm the **Mic** meter bar moves (pick your headset in the **Microphone** dropdown if needed).
2. Leave **Screen Capture Source** on **`Native: WoW Window Only (Auto)`** — it silently captures *only* your World of Warcraft window (fullscreen, borderless, or windowed).
   - *(Note: If you use WoW in exclusive fullscreen and get a black frame, switch WoW Graphics → Display Mode to **Windowed (Fullscreen)** — looks identical and captures cleanly!)*
3. Pick your Push-to-Talk trigger:
   - **Keyboard:** Hold **Right Alt** (or change it in **Global Keyboard PTT**).
   - **Xbox / XInput Controller:** Hold **`Y + B`** or **`LB + RB`** (change anytime in **Controller Combo PTT**).
4. Hold your hotkey/controller combo, ask *"Which way do I turn to get to Duskwood?"* or *"What quest should I do next?"*, and release — watch the annotated card pop into Discord!

## Troubleshooting
- **"Windows protected your PC" SmartScreen popup on `start.bat`:** Click **More info → Run anyway** (standard Windows warning for downloaded `.bat` scripts).
- **PlayStation DualSense / Switch Pro controller on Windows:** Windows' built-in XInput natively supports Xbox controllers. If you use a PlayStation controller, run it through **Steam Input** or **DS4Windows** (which emulates XInput), or use a keyboard hotkey.
- **Done playing?** Close the black console window (or press `Ctrl+C`).
