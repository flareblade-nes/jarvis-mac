import platform
import subprocess
import os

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
    "python": "Python 3.14",
    "python 3.14": "Python 3.14",
    "quicktime player": "QuickTime Player",
    "quicktime": "QuickTime Player",
    "reminders": "Reminders",
    "sandisk": "SANDISK",
    "shortcuts": "Shortcuts",
    "siri": "Siri",
    "spotify": "Spotify",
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

def open_application(app_name):
    clean = app_name.strip().lower()
    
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
        
        return f"Unable to locate {target_app} on your system, sir."

    elif platform.system() == "Windows":
        subprocess.Popen(f'start "" "{target_app}"', shell=True)
        return f"Launching {target_app} on Windows, sir."

    return f"Launching {target_app}."
