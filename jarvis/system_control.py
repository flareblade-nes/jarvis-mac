import platform
import subprocess
import os
import re
import time
import threading
import urllib.parse


def request_accessibility_permission():
    """Ask macOS to prompt for Accessibility access for the current process."""
    if platform.system() != "Darwin":
        return True
    try:
        import ctypes

        application_services = ctypes.CDLL(
            "/System/Library/Frameworks/ApplicationServices.framework/ApplicationServices"
        )
        core_foundation = ctypes.CDLL(
            "/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation"
        )
        prompt_key = ctypes.c_void_p.in_dll(application_services, "kAXTrustedCheckOptionPrompt").value
        prompt_value = ctypes.c_void_p.in_dll(core_foundation, "kCFBooleanTrue").value
        keys = (ctypes.c_void_p * 1)(prompt_key)
        values = (ctypes.c_void_p * 1)(prompt_value)
        create_dictionary = core_foundation.CFDictionaryCreate
        create_dictionary.restype = ctypes.c_void_p
        create_dictionary.argtypes = [
            ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(ctypes.c_void_p),
            ctypes.c_long, ctypes.c_void_p, ctypes.c_void_p,
        ]
        options = create_dictionary(None, keys, values, 1, None, None)
        if not options:
            return None
        is_trusted = application_services.AXIsProcessTrustedWithOptions
        is_trusted.argtypes = [ctypes.c_void_p]
        is_trusted.restype = ctypes.c_bool
        trusted = bool(is_trusted(options))
        core_foundation.CFRelease.argtypes = [ctypes.c_void_p]
        core_foundation.CFRelease(options)
        return trusted
    except (AttributeError, OSError, ValueError):
        return None


def open_accessibility_settings():
    if platform.system() == "Darwin":
        subprocess.Popen(["open", "x-apple.systempreferences:com.apple.preference.security?Privacy_Accessibility"])

APP_MAP = {
    # System Preferences & Core Tools
    "system preferences": "System Preferences",
    "preferences": "System Preferences",
    "settings": "System Preferences",
    "system settings": "System Preferences",
    "finder": "Finder",
    "terminal": "Terminal",
    "app store": "App Store",
    "store": "App Store",
    "automator": "Automator",
    "books": "Books",
    "calculator": "Calculator",
    "calc": "Calculator",
    "calendar": "Calendar",
    "ccleaner": "CCleaner",
    "chess": "Chess",
    "cloudflare warp": "Cloudflare WARP",
    "warp": "Cloudflare WARP",
    "cloudflare": "Cloudflare WARP",
    "contacts": "Contacts",
    "copyclip": "CopyClip",
    "dictionary": "Dictionary",
    "facetime": "FaceTime",
    "discord": "Discord",
    "find my": "Find My",
    "font book": "Font Book",
    
    # Browsers
    "google chrome": "Google Chrome",
    "chrome": "Google Chrome",
    "opera gx": "Opera GX",
    "opera": "Opera GX",
    "safari": "Safari",
    "tor browser": "Tor Browser",
    "tor": "Tor Browser",
    
    # Media & Apps
    "home": "Home",
    "image capture": "Image Capture",
    "launchpad": "Launchpad",
    "macports": "MacPorts",
    "mail": "Mail",
    "maps": "Maps",
    "messages": "Messages",
    "mission control": "Mission Control",
    "music": "Music",
    "notes": "Notes",
    "photo booth": "Photo Booth",
    "photos": "Photos",
    "podcasts": "Podcasts",
    "preview": "Preview",
    "protonvpn": "ProtonVPN",
    "proton vpn": "ProtonVPN",
    "pycharm": "PyCharm",
    "visual studio code": "Visual Studio Code",
    "vs code": "Visual Studio Code",
    "vscode": "Visual Studio Code",
    "xcode": "Xcode",
    "cursor": "Cursor",
    "zed": "Zed",
    "intellij": "IntelliJ IDEA",
    "python": "Python 3.14",
    "python 3.14": "Python 3.14",
    "quicktime player": "QuickTime Player",
    "quicktime": "QuickTime Player",
    "reminders": "Reminders",
    "sandisk": "SANDISK",
    "shortcuts": "Shortcuts",
    "siri": "Siri",
    "spotify": "Spotify",
    "whatsapp": "WhatsApp",
    "stickies": "Stickies",
    "stocks": "Stocks",
    "textedit": "TextEdit",
    "the unarchiver": "The Unarchiver",
    "unarchiver": "The Unarchiver",
    "time machine": "Time Machine",
    "tv": "TV",
    "utilities": "Utilities",
    "voice memos": "Voice Memos",
    "wine stable": "Wine Stable",
    "wine": "Wine Stable",
    "minecraft": "Minecraft"
}

WEB_APPS = {
    "chatgpt": "https://chatgpt.com/",
    "chat gpt": "https://chatgpt.com/",
    "claude": "https://claude.ai/new",
    "anthropic claude": "https://claude.ai/new",
    "gemini": "https://gemini.google.com/app",
    "google gemini": "https://gemini.google.com/app",
    "copilot": "https://copilot.microsoft.com/",
    "microsoft copilot": "https://copilot.microsoft.com/",
    "discord web": "https://discord.com/app",
    "whatsapp web": "https://web.whatsapp.com/",
}
WEB_FALLBACKS = {
    "discord": "https://discord.com/app",
    "whatsapp": "https://web.whatsapp.com/",
}
_PENDING_UI_CLICK = None
_PENDING_UI_CLICK_LOCK = threading.Lock()


def _open_url(url: str, app_name: str = "") -> bool:
    command = ["open"]
    if app_name:
        command.extend(["-a", app_name])
    command.append(url)
    try:
        return subprocess.run(command, capture_output=True, timeout=10).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def _browser_search(query: str, app_name: str = "") -> str:
    url = "https://www.google.com/search?" + urllib.parse.urlencode({"q": query})
    if not _open_url(url, app_name=app_name):
        return f"I couldn't open a search in {app_name}." if app_name else "I couldn't open a browser search."
    return f"Searching for {query} in {app_name}." if app_name else f"Searching the web for {query}."


def _spotify_search(query: str) -> str:
    url = "spotify:search:" + urllib.parse.quote(query, safe="")
    if not _open_url(url):
        return "I couldn't open Spotify search. Check that Spotify is installed and signed in."
    return f"Opened Spotify search for {query}. Choose a result to play it."


def _spotify_action(action: str) -> str:
    scripts = {
        "play": ("play", "Started Spotify playback."),
        "pause": ("pause", "Paused Spotify."),
        "next": ("next track", "Skipped to the next Spotify track."),
        "previous": ("previous track", "Returned to the previous Spotify track."),
    }
    command, success = scripts[action]
    try:
        result = subprocess.run(
            ["osascript", "-e", f'tell application "Spotify" to {command}'],
            capture_output=True, text=True, timeout=10,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return f"I couldn't control Spotify: {exc}"
    if result.returncode == 0:
        return success
    error = result.stderr.strip()
    if "not authorized" in error.casefold() or "not allowed" in error.casefold():
        return "macOS blocked Spotify control. Allow Jarvis under System Settings > Privacy & Security > Automation, then enable Spotify."
    return f"Spotify didn't complete that action: {error or 'unknown error'}"


def _spotify_liked_songs() -> str:
    if not _open_url("spotify:collection:tracks", app_name="Spotify"):
        return "I couldn't open Liked Songs in Spotify."
    time.sleep(1)
    result = _spotify_action("play")
    return "Opened Liked Songs and started Spotify playback." if result == "Started Spotify playback." else result


def open_application(app_name):
    clean = app_name.strip().lower()

    web_app = WEB_APPS.get(clean)
    if web_app:
        return f"Opening {clean.title()} in your browser." if _open_url(web_app) else f"I couldn't open {clean.title()}."
    
    # Direct match or partial alias match
    target_app = APP_MAP.get(clean)
    if not target_app:
        for alias, formal_name in APP_MAP.items():
            if alias in clean or clean in alias:
                target_app = formal_name
                break

    if not target_app:
        target_app = app_name.strip()

    if platform.system() == "Darwin":
        res = subprocess.run(["open", "-a", target_app], capture_output=True, text=True)
        if res.returncode == 0:
            return f"Opening {target_app} now, sir."
        
        # Fallback to direct bundle path search
        for prefix in ["/Applications", "/System/Applications", "/System/Applications/Utilities", "/Applications/Utilities"]:
            full_path = f"{prefix}/{target_app}.app"
            if os.path.exists(full_path):
                subprocess.run(["open", full_path])
                return f"Opening {target_app} now, sir."
        
        fallback_url = WEB_FALLBACKS.get(clean)
        if fallback_url and _open_url(fallback_url):
            return f"Opening {clean.title()} in your browser."
        return f"Unable to locate {target_app} on your system, sir."

    elif platform.system() == "Windows":
        subprocess.Popen(f'start "" "{target_app}"', shell=True)
        return f"Launching {target_app} on Windows, sir."

    return f"Launching {target_app}."


def _run_ui_script(script, *arguments):
    try:
        result = subprocess.run(
            ["osascript", "-e", script, *arguments], capture_output=True, text=True, timeout=12,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return False, str(exc)
    if result.returncode:
        error = result.stderr.strip()
        if "not allowed assistive access" in error.casefold() or "assistive access" in error.casefold():
            return False, "Allow Jarvis under System Settings > Privacy & Security > Accessibility, then try again."
        return False, error or "The app did not complete that action."
    return True, result.stdout.strip()


def _type_into_app(text, app_name=""):
    script = '''on run argv
set appName to item 1 of argv
set textToType to item 2 of argv
tell application "System Events"
    if appName is not "" then tell process appName to set frontmost to true
    delay 0.25
    keystroke textToType
end tell
end run'''
    ok, detail = _run_ui_script(script, app_name, text)
    if ok:
        return f"Typed into {app_name}." if app_name else "Typed into the active app."
    return f"I couldn't type into the app. {detail}"


def _click_button(button_name, app_name="", confirmed=False):
    global _PENDING_UI_CLICK
    if re.search(r"\b(send|delete|remove|purchase|buy|pay|transfer|submit|post|publish|confirm)\b", button_name, re.I):
        if not confirmed:
            with _PENDING_UI_CLICK_LOCK:
                _PENDING_UI_CLICK = (button_name, app_name)
            target = f" in {app_name}" if app_name else " in the active app"
            return f"Ready to click {button_name}{target}. Review the screen, then say ‘confirm click’ or ‘cancel app action’."
    script = '''on run argv
set appName to item 1 of argv
set targetName to item 2 of argv
tell application "System Events"
    if appName is not "" then tell process appName to set frontmost to true
    tell (first process whose frontmost is true)
        if not (exists front window) then error "No active app window"
        click (first button of front window whose name is targetName)
    end tell
end tell
end run'''
    ok, detail = _run_ui_script(script, app_name, button_name)
    if ok:
        return f"Clicked {button_name} in {app_name or 'the active app'}."
    return f"I couldn't find or click {button_name}. {detail}"


def _press_key(key_spec, app_name=""):
    parts = [part.strip().casefold() for part in key_spec.split("+") if part.strip()]
    modifiers = {"cmd": "command down", "command": "command down", "shift": "shift down",
                 "option": "option down", "alt": "option down", "control": "control down", "ctrl": "control down"}
    key_codes = {"return": 36, "enter": 36, "tab": 48, "escape": 53, "esc": 53,
                 "backspace": 51, "delete": 51, "space": 49, "forward delete": 117, "up": 126,
                 "down": 125, "left": 123, "right": 124, "home": 115, "end": 119,
                 "page up": 116, "page down": 121}
    key = parts[-1] if parts else ""
    modifier_list = [modifiers[item] for item in parts[:-1] if item in modifiers]
    if key not in key_codes and len(key) != 1:
        return "That key isn't supported yet. Try a letter, Return, Tab, Escape, or an arrow key."
    if key in {"return", "enter"} and app_name.casefold() in {
        "mail", "messages", "message", "google chrome", "chrome", "safari", "opera", "opera gx",
    }:
        return "I won't press Return in a messaging or browser app through a generic command because it could send or submit something."
    modifier_clause = " using {" + ", ".join(modifier_list) + "}" if modifier_list else ""
    script = '''on run argv
set appName to item 1 of argv
set keyName to item 2 of argv
tell application "System Events"
    if appName is not "" then tell process appName to set frontmost to true
    if keyName is "" then error "Missing key"
    if keyName is "character" then
        keystroke (item 3 of argv)MODIFIER_CLAUSE
    else
        key code (item 3 of argv as integer)MODIFIER_CLAUSE
    end if
end tell
end run'''.replace("MODIFIER_CLAUSE", modifier_clause)
    key_value = str(key_codes[key]) if key in key_codes else key
    args = [app_name, "character" if key not in key_codes else "special", key_value]
    ok, detail = _run_ui_script(script, *args)
    if ok:
        return f"Pressed {key_spec} in {app_name or 'the active app'}."
    return f"I couldn't press {key_spec}. {detail}"


def handle_system_command(query):
    """Run an explicit, limited macOS app-control command; otherwise return None."""
    global _PENDING_UI_CLICK
    if platform.system() != "Darwin":
        return None
    q = query.strip()
    if re.fullmatch(r"confirm click", q, re.I):
        with _PENDING_UI_CLICK_LOCK:
            pending = _PENDING_UI_CLICK
            _PENDING_UI_CLICK = None
        if not pending:
            return "There isn't a pending app action to confirm."
        return _click_button(pending[0], pending[1], confirmed=True)
    if re.fullmatch(r"cancel app action", q, re.I):
        with _PENDING_UI_CLICK_LOCK:
            existed = _PENDING_UI_CLICK is not None
            _PENDING_UI_CLICK = None
        return "Cancelled the pending app action." if existed else "There is no pending app action."
    match = re.fullmatch(
        r"(?:please\s+)?(?:open|launch|start)\s+spotify\s+and\s+(play|pause|resume|skip|next(?:\s+track)?|previous(?:\s+track)?)\s*(?:music|songs|track)?",
        q, re.I,
    )
    if match:
        action = match.group(1).casefold()
        return _spotify_action("play" if action in {"play", "resume"} else "pause" if action == "pause" else "previous" if action.startswith("previous") else "next")
    if re.fullmatch(r"(?:play from my (?:existing )?playlist|play a playlist)", q, re.I):
        return "Which Spotify playlist should I open?"
    if re.fullmatch(r"liked songs|play (?:my )?liked songs|play from (?:my )?liked songs", q, re.I):
        return _spotify_liked_songs()
    playlist_match = re.fullmatch(r"play from (?:my )?(?:existing )?playlist\s+(.+)", q, re.I)
    if playlist_match:
        playlist_name = playlist_match.group(1).strip()
        if playlist_name.casefold() == "liked songs":
            return _spotify_liked_songs()
        return _spotify_search("playlist:" + playlist_name)
    if re.fullmatch(r"(?:since you have opened spotify,\s*)?(?:play|resume|start playing)(?:\s+(?:the\s+)?(?:music|songs|spotify|it))?(?:\s+(?:in|on)\s+(?:spotify|it))?", q, re.I):
        return _spotify_action("play")
    if re.fullmatch(r"(?:pause|stop)(?:\s+(?:the\s+)?(?:music|songs|spotify|it))?", q, re.I):
        return _spotify_action("pause")
    if re.fullmatch(r"(?:skip|next)(?:\s+(?:the\s+)?(?:track|song))?(?:\s+(?:in|on)\s+spotify)?", q, re.I):
        return _spotify_action("next")
    if re.fullmatch(r"(?:previous|back)(?:\s+(?:the\s+)?(?:track|song))?(?:\s+(?:in|on)\s+spotify)?", q, re.I):
        return _spotify_action("previous")
    if re.fullmatch(r"play\s+(?:it\s+)?(?:fast|faster)", q, re.I):
        return "Spotify playback speed isn't available through Jarvis controls. If you mean faster music, tell me a genre or tempo."
    match = re.fullmatch(
        r"(?:please\s+)?(?:open|launch|start)\s+(.+?)\s+and\s+(?:search|google)\s+(?:for\s+)?(.+)",
        q, re.I,
    )
    if match:
        app_name = match.group(1).strip().strip("\"'")
        query = match.group(2).strip().strip("\"'")
        return _browser_search(query, app_name=app_name)
    match = re.fullmatch(
        r"(?:please\s+)?(?:open|launch|start)\s+(.+?)\s+and\s+(?:type|write)\s+[\"'](.+?)[\"']",
        q, re.I | re.S,
    )
    if match:
        app_name, text = match.group(1).strip(), match.group(2)
        opened = open_application(app_name)
        if opened.startswith("Unable to") or opened.startswith("I couldn't"):
            return opened
        time.sleep(0.4)
        return _type_into_app(text, app_name)
    match = re.fullmatch(
        r"(?:please\s+)?(?:open|launch|start)\s+(.+?)\s+and\s+click\s+(?:the\s+)?(.+?)\s+button",
        q, re.I,
    )
    if match:
        app_name, button = match.group(1).strip(), match.group(2).strip()
        opened = open_application(app_name)
        if opened.startswith("Unable to") or opened.startswith("I couldn't"):
            return opened
        time.sleep(0.4)
        return _click_button(button, app_name)
    match = re.fullmatch(
        r"(?:please\s+)?(?:open|launch|start)\s+(.+?)\s+and\s+press\s+(?:the\s+)?(.+?)(?:\s+key)?",
        q, re.I,
    )
    if match:
        app_name, key = match.group(1).strip(), match.group(2).strip()
        opened = open_application(app_name)
        if opened.startswith("Unable to") or opened.startswith("I couldn't"):
            return opened
        time.sleep(0.4)
        return _press_key(key, app_name)
    match = re.fullmatch(r"(?:search|google) (?:the )?(?:web|internet|browser) for (.+)", q, re.I)
    if match:
        return _browser_search(match.group(1).strip())
    match = re.fullmatch(r"(?:search|find) (.+?) on spotify", q, re.I)
    if match:
        return _spotify_search(match.group(1).strip())
    match = re.fullmatch(r"play (.+?) on spotify", q, re.I)
    if match:
        return _spotify_search(match.group(1).strip())
    match = re.fullmatch(r"prompt (chatgpt|chat gpt|claude|anthropic claude|gemini|google gemini|copilot|microsoft copilot) with (.+)", q, re.I | re.S)
    if match:
        service, prompt = match.group(1).casefold(), match.group(2).strip().strip("\"'")
        if not _open_url(WEB_APPS[service]):
            return f"I couldn't open {service.title()}."
        time.sleep(2.5)
        typed = _type_into_app(prompt)
        if typed.startswith("I couldn't"):
            return typed
        return f"I entered the prompt in {service.title()}. Review it in the browser and submit it when ready."
    if re.fullmatch(r"(?:open|start) (?:the )?camera", q, re.I):
        return open_application("Photo Booth")
    if re.fullmatch(r"take (?:a )?(?:photo|picture)", q, re.I):
        opened = open_application("Photo Booth")
        if opened.startswith("Unable to"):
            return opened
        time.sleep(1.5)
        return _press_key("space", "Photo Booth")
    if re.fullmatch(r"(?:start )?screen recording", q, re.I):
        opened = open_application("QuickTime Player")
        if opened.startswith("Unable to"):
            return opened
        time.sleep(0.7)
        result = _press_key("ctrl+cmd+n", "QuickTime Player")
        return f"{result} Review the QuickTime recording window and start the capture there."
    match = re.fullmatch(r"(?:switch to|activate) (?:the )?(.+)", q, re.I)
    if match:
        return open_application(match.group(1).strip())
    match = re.fullmatch(r"type [\"'](.+)[\"'](?: (?:in|into) (?:the )?(.+))?", q, re.I | re.S)
    if match:
        app_name = match.group(2).strip() if match.group(2) else ""
        if app_name:
            opened = open_application(app_name)
            if opened.startswith("Unable to locate"):
                return opened
        return _type_into_app(match.group(1), app_name)
    match = re.fullmatch(r"click (?:the )?(.+?) button(?: in (?:the )?(.+))?", q, re.I)
    if match:
        return _click_button(match.group(1).strip(), match.group(2).strip() if match.group(2) else "")
    match = re.fullmatch(r"press (?:the )?(.+?)(?: key)?(?: in (?:the )?(.+))?", q, re.I)
    if match:
        app_name = match.group(2).strip() if match.group(2) else ""
        if app_name:
            opened = open_application(app_name)
            if opened.startswith("Unable to locate"):
                return opened
        return _press_key(match.group(1).strip(), app_name)
    return None
