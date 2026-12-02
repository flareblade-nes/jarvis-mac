# J.A.R.V.I.S. for macOS

A desktop voice assistant with a Tkinter HUD, ambient wake-word voice capture, cloud or local language models, speech synthesis, web search, and optional Gmail and file integrations.

## What Jarvis can do

- Answer questions and keep conversational context; request a detailed answer when you want a longer explanation.
- Explain answers in simple paragraphs by default; use tables, lists, or charts when explicitly requested.
- Search the web for requested or current information and include source links.
- Use a configured Groq API, or automatically use the first installed model from a running local Ollama server when no Groq key is configured.
- Read supported text, code, and PDF files; inspect the current screen with a local Ollama vision model, falling back to local OCR when Tesseract is installed.
- Open macOS applications, capture screenshots, create Apple Reminders, adjust system volume, and access Gmail after OAuth is configured.
- Show read-only unread email previews in a Notifications tab and summarize recent or unread email in chat when asked.
- Run local calculations, report system and disk status, read the macOS clipboard on request, save/read notes in `~/.jarvis/notes.md`, and set/cancel in-process timers and timed reminders.
- Retrieve current weather and today's forecast for a named city using Open-Meteo. Its free API requires no key for non-commercial use; see the [API documentation](https://open-meteo.com/en/docs) and [usage terms](https://open-meteo.com/en/pricing).

Local commands such as calculations, notes, clipboard reads, and timers are handled on-device and are not added to the language-model conversation history. Timers run only while Jarvis is open. Clipboard access, screen capture, volume, and Reminders integration require macOS permissions as prompted. Screen images are sent only to Ollama at the local computer; when no local vision model is available, Jarvis falls back to OCR, which only extracts visible text.

### Run language models without a paid API

Install [Ollama for macOS](https://ollama.com/download), start its local server, and download models that fit your Mac's memory. Jarvis automatically discovers installed models through Ollama's local API and uses one when a Groq key is unavailable. Set `ollama_model` in `~/.jarvis/config.json` to select a text model and `ollama_vision_model` to select a vision model by exact installed name. Vision-capable models can describe the screen; Ollama documents its [vision API](https://docs.ollama.com/capabilities/vision) and [local chat API](https://docs.ollama.com/api/chat).

The model download uses disk space and local inference speed depends on your hardware. Web search and weather still need an internet connection. Voice recognition and speech synthesis use the project's configured models and devices.

## Current interface

- Say **“Jarvis”** or **“Hey Jarvis”** to start an ambient voice request; Jarvis detects the end of speech after a short pause. Hold **Left Control** while the HUD is focused as a fallback.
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

The launcher calls `jarvis.main:main`. The optional intro animation uses `ffplay` from FFmpeg; without it, the HUD still starts. Microphone access must be granted to the terminal or app running the assistant. PyAudio may require PortAudio development files when installing on a new Mac.

## Configuration and credentials

Runtime settings are stored in `~/.jarvis/config.json`; the Settings window edits them. The Groq API key is read from the project's `.env` file as `GROQ_API_KEY`. Gmail uses read-only OAuth; enable the Gmail API in Google Cloud and place a Google OAuth desktop client file at `~/.jarvis/credentials.json`, `~/.config/jarvis-mac/credentials.json`, or in the project root as `credentials.json`. Open Notifications, select **Connect Gmail**, and complete Google's consent screen. OAuth tokens stay in `~/.jarvis/`. Keep `.env`, OAuth credentials, OAuth tokens, and personal memory files private; never commit them.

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
