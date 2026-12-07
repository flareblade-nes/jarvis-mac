# J.A.R.V.I.S. for macOS

A desktop voice assistant with a Tkinter HUD, ambient wake-word voice capture, cloud or local language models, speech synthesis, web search, and optional Gmail and file integrations.

## What Jarvis can do

- Answer questions and keep conversational context; request a detailed answer when you want a longer explanation.
- Explain answers in simple paragraphs by default; use tables, lists, or charts when explicitly requested.
- Search the web for requested or current information and include source links.
- Use a configured Groq API, or automatically use the first installed model from a running local Ollama server when no Groq key is configured.
- Read supported text, code, and PDF files; inspect the current screen with a local Ollama vision model, falling back to local OCR when Tesseract is installed.
- Open macOS applications, search in the browser, prepare prompts in ChatGPT/Claude/Gemini/Copilot, search Spotify, open Photo Booth, prepare a QuickTime screen recording, capture screenshots, create Apple Reminders, and adjust system volume.
- Show unread email previews in a Notifications tab and summarize recent or unread email in chat. Gmail can send mail or move a matching message to Trash after a separate confirmation.
- Create new text, Markdown, Python, CSV, and JSON files and folders inside your home folder. Existing files are never overwritten by these commands.
- Run local calculations, report system and disk status, read the macOS clipboard on request, save/read notes in `~/.jarvis/notes.md`, and set/cancel in-process timers and timed reminders.
- Retrieve current weather and today's forecast for a named city using Open-Meteo. Its free API requires no key for non-commercial use; see the [API documentation](https://open-meteo.com/en/docs) and [usage terms](https://open-meteo.com/en/pricing).

Local commands such as calculations, notes, clipboard reads, and timers are handled on-device and are not added to the language-model conversation history. Timers run only while Jarvis is open. Clipboard access, screen capture, volume, and Reminders integration require macOS permissions as prompted. Screen images are sent only to Ollama at the local computer; when no local vision model is available, Jarvis falls back to OCR, which only extracts visible text.

### Device access and app commands

At startup Jarvis requests promptable macOS access and shows links for permissions that must be enabled manually. Choose which access Jarvis should request or guide you through in Settings. macOS still controls whether access is granted; Full Disk Access and some privacy settings must be enabled by you. Example commands include `search browser for ...`, `prompt ChatGPT with "..."` (the prompt is entered for you to review and submit), `play ... on Spotify` (opens Spotify search), `create file ~/Desktop/hello.py with content: print('hello')`, and `create folder ~/Desktop/Project`. After typing a message in an app, `click Send button in WhatsApp` asks for a separate `confirm click`. Opening Photo Booth and preparing a QuickTime recording may require you to complete a step in that app.

### Run language models without a paid API

Install [Ollama for macOS](https://ollama.com/download), start its local server, and download models that fit your Mac's memory. Jarvis automatically discovers installed models through Ollama's local API and uses one when a Groq key is unavailable. Set `ollama_model` in `~/.jarvis/config.json` to select a text model and `ollama_vision_model` to select a vision model by exact installed name. Vision-capable models can describe the screen; Ollama documents its [vision API](https://docs.ollama.com/capabilities/vision) and [local chat API](https://docs.ollama.com/api/chat).

The model download uses disk space and local inference speed depends on your hardware. Web search and weather still need an internet connection. Voice recognition and speech synthesis use the project's configured models and devices.

## Current interface

- At startup, complete the on-device voice check by speaking for about three seconds. Then say **“Jarvis”** or **“Hey Jarvis”** once; Jarvis verifies the speaker and accepts later speech without repeating the wake word until the app closes. Hold **Left Control** while the HUD is focused as a fallback.
- Saying **“Hey Jarvis”** while Jarvis is speaking interrupts playback and starts a new request. The Stop button remains available for immediate manual interruption.
- Press **⌘ + ,** (or **Ctrl + ,**) to open settings.
- The launcher opens the full HUD implemented in `jarvis/gui.py`; `jarvis/app.py` contains an alternate compact HUD.

## Run

Use Python 3.10 or newer. Install the project dependencies and launch the app with:

```sh
python3 -m venv venv
source venv/bin/activate
python -m pip install -e .
jarvis
```

To make macOS identify the Automation request as Jarvis, build and open the local app bundle:

```sh
bash macos/build_app.sh
open dist/Jarvis.app
```

Launching with `python -m jarvis.main` runs under the terminal's macOS privacy identity, so Automation may be listed under Terminal rather than Jarvis. The app bundle includes the Apple Events usage description and requests control of System Events directly through macOS at launch. Rebuild it after changing the launcher or permission metadata.

The launcher calls `jarvis.main:main`. The optional intro animation uses `ffplay` from FFmpeg; without it, the HUD still starts. Microphone access must be granted to the terminal or app running the assistant. PyAudio may require PortAudio development files when installing on a new Mac.

The first voice check downloads an Apache-2.0 ECAPA-TDNN ONNX model once to `~/.jarvis/models/`. It runs locally. The enrolled voice embedding stays in memory for the current app session, and the enrollment audio is not saved.

## Configuration and credentials

Runtime settings are stored in `~/.jarvis/config.json`; the Settings window edits them. The Groq API key is read from the project's `.env` file as `GROQ_API_KEY`. Gmail uses Google OAuth with read, send, and modify permissions; enable the Gmail API in Google Cloud and place a Google OAuth desktop client file at `~/Desktop/Important Files/client_secret_*.json`, `~/.jarvis/credentials.json`, `~/.config/jarvis-mac/credentials.json`, or in the project root as `credentials.json`. Open Notifications, select **Connect Gmail**, and review Google's consent screen. Existing read-only tokens need fresh consent before mail can be sent or moved to Trash. OAuth tokens stay in `~/.jarvis/` with restricted file permissions. Keep `.env`, OAuth credentials, OAuth tokens, and personal memory files private; never commit them.

The speaker looks for local ONNX voice files under `~/.jarvis/models/`. Large voice models and user-specific audio are not included in source control; obtain or provision them there. `jarvis/assets/intro.mp4` is the optional intro animation.

## Project map

| File or folder | Role |
| --- | --- |
| `jarvis/main.py` | Application entry point and optional intro playback |
| `jarvis/gui.py`, `jarvis/app.py` | HUD interfaces |
| `jarvis/brain.py` | LLM requests and conversation context |
| `jarvis/listener.py`, `jarvis/stt_fast.py`, `jarvis/vad.py` | Audio capture, transcription, and voice activity detection |
| `jarvis/speaker.py`, `jarvis/tts_streaming.py`, `jarvis/gradium_tts.py` | Speech synthesis and playback |
| `jarvis/settings_ui.py`, `jarvis/config.py` | Preferences and settings storage |
| `jarvis/connectors.py`, `jarvis/auth.py`, `jarvis/mail.py` | Optional integrations, including Gmail |
| `jarvis/actions.py`, `jarvis/system_control.py`, `jarvis/file_reader.py`, `jarvis/vision.py` | Assistant actions and local system/file features |
| `jarvis/models/`, `jarvis/assets/` | Local models and media assets |

## Dependencies

`pyproject.toml` is the source of truth for Python dependencies. `requirements.txt` delegates to the project metadata so the two installation paths stay aligned. Some integrations are optional at runtime but are installed with the base project for a complete setup.

### Connect a Discord server

Jarvis can run as a bot in a server you choose. It responds only to the Discord account whose numeric user ID is in `DISCORD_OWNER_ID`. It does not sign in as your personal Discord account or read private DMs. `/jarvis ask` replies privately to you, `/jarvis summarize` summarizes recent readable messages in the current channel, and `/jarvis send` posts only after you confirm the preview.

1. Create an application in the [Discord Developer Portal](https://discord.com/developers/applications), open its **Bot** page, and create a bot user.
2. Copy the bot token into your local project `.env` as `DISCORD_BOT_TOKEN=...`. Keep the token private and never commit it.
3. The bot works without privileged intents for asking and sending. To enable `/jarvis summarize`, turn on **Message Content Intent** on the Bot page and set `DISCORD_MESSAGE_CONTENT=true` in `.env`. The bot also needs **View Channels** and **Read Message History** in channels it summarizes.
4. Find your numeric Discord user ID by enabling Developer Mode in Discord, then use **Copy User ID** on your profile. Add `DISCORD_OWNER_ID=your_numeric_id` to `.env`.
5. In **OAuth2 → URL Generator**, select the `bot` and `applications.commands` scopes. Grant only **View Channels**, **Send Messages**, and **Read Message History**, then use the generated URL to add the bot to your server.
6. Restart Jarvis. In a server channel where the bot can speak, use `/jarvis ask`, `/jarvis summarize`, or `/jarvis send`.



After you start a DM with Jarvis, it can send a friendly, funny, or informative note after 30 minutes without a DM exchange while the desktop app is running. Set `DISCORD_PROACTIVE_INTERVAL_MINUTES` to change the interval (minimum 15 minutes), or `DISCORD_PROACTIVE_MESSAGES=false` to disable proactive messages.

Discord's [privileged-intent guidance](https://support-dev.discord.com/hc/en-us/articles/6207308062871-What-are-Privileged-Intents) explains when message content is available.
After you start a DM with Jarvis, it sends three or four short, friendly, funny, or informative notes at random, well-spaced times each local day while the desktop app is running. The schedule is saved locally to avoid repeats after restart. Set `DISCORD_PROACTIVE_MESSAGES=false` in `.env` to disable it.

The small animated desktop orb stays above other windows and across macOS Spaces; click it to show Jarvis. Press **Option + Z** to hide or restore it.

