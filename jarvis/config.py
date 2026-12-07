import os
import json

# Load project-level .env (GRADIUM_API_KEY, GRADIUM_VOICE_ID, GROQ_API_KEY, ...)
# so credentials are available process-wide. This module is imported early by
# almost everything, so loading here covers all entry points.
try:
    from dotenv import load_dotenv
    _PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    load_dotenv(os.path.join(_PROJECT_ROOT, ".env"))
except Exception:
    pass

CONFIG_DIR = os.path.expanduser("~/.jarvis")
CONFIG_PATH = os.path.join(CONFIG_DIR, "config.json")

DEFAULT_CONFIG = {
    "user_name": "Nesplayzzz",
    "call_sign": "sir",
    "assistant_persona": "mcu",
    "avatar_path": "",
    "hud_accent_color": "#5CE1E6",
    "chat_font_family": "Georgia",
    "chat_font_size": 12,
    "nav_panel_width": 132,
    "info_panel_width": 278,
    "home_panel_width": 475,
    "chat_panel_width": 390,
    "model": "openai/gpt-oss-120b",
    "reasoning_effort": "medium",
    "silent_mode": False,
    "idle_checkins_enabled": True,
    "continuous_listening": False,
    "device_permissions": {
        "microphone": True,
        "accessibility": True,
        "screen_recording": True,
        "camera": True,
        "files": True,
        "automation": True,
        "gmail": True,
    },
    "enable_intro": True,
    "enable_outro": True
}

def load_config():
    if not os.path.exists(CONFIG_DIR):
        os.makedirs(CONFIG_DIR, exist_ok=True)
    
    if os.path.exists(CONFIG_PATH):
        try:
            with open(CONFIG_PATH, "r") as f:
                data = json.load(f)
                # Ensure all default keys exist
                for k, v in DEFAULT_CONFIG.items():
                    if k not in data:
                        data[k] = dict(v) if isinstance(v, dict) else v
                stored_permissions = data.get("device_permissions", {})
                data["device_permissions"] = {
                    **DEFAULT_CONFIG["device_permissions"],
                    **(stored_permissions if isinstance(stored_permissions, dict) else {}),
                }
                return data
        except Exception:
            pass
            
    save_config(DEFAULT_CONFIG)
    return DEFAULT_CONFIG

def save_config(config_data):
    if not os.path.exists(CONFIG_DIR):
        os.makedirs(CONFIG_DIR, exist_ok=True)
    try:
        with open(CONFIG_PATH, "w") as f:
            json.dump(config_data, f, indent=4)
    except Exception as e:
        print(f"[CONFIG ERROR]: {e}")
