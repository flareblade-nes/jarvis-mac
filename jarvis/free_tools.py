"""Useful assistant actions backed by local tools and free public data."""

from __future__ import annotations

import ast
import datetime as dt
import math
import operator
import os
import platform
import re
import shutil
import subprocess
import threading
import urllib.parse
import urllib.request
import json
from pathlib import Path


_TIMERS: dict[int, threading.Timer] = {}
_NEXT_TIMER_ID = 1
_TIMER_LOCK = threading.Lock()


def _notify(title: str, message: str) -> None:
    if platform.system() == "Darwin":
        escaped_title = title.replace("\\", "\\\\").replace('"', '\\"')
        escaped_message = message.replace("\\", "\\\\").replace('"', '\\"')
        try:
            subprocess.Popen(
                ["osascript", "-e", f'display notification "{escaped_message}" with title "{escaped_title}"'],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
            subprocess.Popen(["say", message], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except OSError:
            pass


def _calculate(expression: str) -> str:
    expression = expression.strip().rstrip("?.!")
    expression = re.sub(r"^(?:what is|calculate|compute|work out)\s+", "", expression, flags=re.I)
    expression = re.sub(r"\bdivided by\b", "/", expression, flags=re.I)
    expression = re.sub(r"\btimes\b|\bmultiplied by\b", "*", expression, flags=re.I)
    expression = re.sub(r"\bplus\b", "+", expression, flags=re.I)
    expression = re.sub(r"\bminus\b", "-", expression, flags=re.I)
    expression = re.sub(r"\bmodulo\b|\bmod\b", "%", expression, flags=re.I)
    expression = expression.replace("^", "**")
    operations = {
        ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
        ast.Div: operator.truediv, ast.FloorDiv: operator.floordiv,
        ast.Mod: operator.mod, ast.Pow: operator.pow,
        ast.UAdd: operator.pos, ast.USub: operator.neg,
    }

    def evaluate(node):
        if isinstance(node, ast.Expression):
            return evaluate(node.body)
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
            return node.value
        if isinstance(node, ast.BinOp) and type(node.op) in operations:
            left, right = evaluate(node.left), evaluate(node.right)
            if isinstance(node.op, ast.Pow) and abs(right) > 100:
                raise ValueError("Exponent is too large")
            return operations[type(node.op)](left, right)
        if isinstance(node, ast.UnaryOp) and type(node.op) in operations:
            return operations[type(node.op)](evaluate(node.operand))
        raise ValueError("Use numbers and arithmetic operators only")

    try:
        tree = ast.parse(expression, mode="eval")
        if sum(1 for _ in ast.walk(tree)) > 80:
            raise ValueError("Expression is too long")
        result = evaluate(tree)
        if isinstance(result, complex) or not math.isfinite(float(result)):
            raise ValueError("Result is not a finite real number")
        if isinstance(result, float) and result.is_integer():
            result = int(result)
        return f"{expression} = {result}"
    except (SyntaxError, ValueError, ZeroDivisionError, OverflowError) as exc:
        return f"I couldn't calculate that safely: {exc}."


def _weather(location: str) -> str:
    params = urllib.parse.urlencode({"name": location, "count": 1, "language": "en", "format": "json"})
    request = urllib.request.Request(
        f"https://geocoding-api.open-meteo.com/v1/search?{params}",
        headers={"User-Agent": "JarvisMac/1.0"},
    )
    with urllib.request.urlopen(request, timeout=8) as response:
        places = json.loads(response.read().decode("utf-8")).get("results", [])
    if not places:
        return f"I couldn't find a location matching {location}. Try adding the country or region."
    place = places[0]
    params = urllib.parse.urlencode({
        "latitude": place["latitude"], "longitude": place["longitude"],
        "current": "temperature_2m,apparent_temperature,relative_humidity_2m,precipitation,weather_code,wind_speed_10m",
        "daily": "temperature_2m_max,temperature_2m_min,precipitation_probability_max",
        "forecast_days": 1, "timezone": place.get("timezone", "auto"),
    })
    request = urllib.request.Request(
        f"https://api.open-meteo.com/v1/forecast?{params}",
        headers={"User-Agent": "JarvisMac/1.0"},
    )
    with urllib.request.urlopen(request, timeout=8) as response:
        data = json.loads(response.read().decode("utf-8"))
    current, daily = data["current"], data["daily"]
    code = int(current.get("weather_code", 0))
    conditions = (
        "Clear" if code == 0 else "Mainly clear" if code in (1, 2) else "Cloudy" if code == 3
        else "Fog" if code in (45, 48) else "Drizzle" if code in (51, 53, 55, 56, 57)
        else "Rain" if code in (61, 63, 65, 66, 67, 80, 81, 82)
        else "Snow" if code in (71, 73, 75, 77, 85, 86) else "Thunderstorms" if code in (95, 96, 99)
        else "Unknown conditions"
    )
    name = ", ".join(x for x in (place.get("name"), place.get("admin1"), place.get("country")) if x)
    return (
        f"Weather in {name}: {conditions}, {current['temperature_2m']}°C "
        f"(feels like {current['apparent_temperature']}°C). Today's high/low: "
        f"{daily['temperature_2m_max'][0]}°C / {daily['temperature_2m_min'][0]}°C; "
        f"rain chance {daily.get('precipitation_probability_max', ['unknown'])[0]}%; "
        f"wind {current['wind_speed_10m']} km/h. Data: Open-Meteo."
    )


def _start_timer(seconds: int, message: str = "Your timer is complete.") -> str:
    global _NEXT_TIMER_ID
    timer_id = _NEXT_TIMER_ID

    def done():
        with _TIMER_LOCK:
            _TIMERS.pop(timer_id, None)
        _notify("J.A.R.V.I.S. timer", message)

    timer = threading.Timer(seconds, done)
    timer.daemon = True
    with _TIMER_LOCK:
        _TIMERS[timer_id] = timer
        _NEXT_TIMER_ID += 1
    timer.start()
    if seconds % 3600 == 0:
        duration = f"{seconds // 3600} hour{'s' if seconds != 3600 else ''}"
    elif seconds % 60 == 0:
        duration = f"{seconds // 60} minute{'s' if seconds != 60 else ''}"
    else:
        duration = f"{seconds} seconds"
    return f"Timer set for {duration}. I'll notify you when it finishes."


def _stop_timers() -> str:
    with _TIMER_LOCK:
        timers = list(_TIMERS.values())
        _TIMERS.clear()
    for timer in timers:
        timer.cancel()
    return f"Cancelled {len(timers)} active timer{'s' if len(timers) != 1 else ''}."


def _create_reminder(task: str) -> str:
    if platform.system() != "Darwin":
        return "Reminders integration is currently available on macOS only."
    script = (
        "on run argv\n"
        "tell application \"Reminders\"\n"
        "make new reminder with properties {name:item 1 of argv}\n"
        "end tell\n"
        "return \"Reminder added\"\n"
        "end run"
    )
    try:
        result = subprocess.run(["osascript", "-e", script, task], capture_output=True, text=True, timeout=10)
        if result.returncode == 0:
            return f"Added to Reminders: {task}"
        return f"I couldn't add that reminder. Check Jarvis's Reminders permission in macOS Privacy & Security. {result.stderr.strip()}"
    except (OSError, subprocess.SubprocessError) as exc:
        return f"I couldn't add that reminder: {exc}"


def _adjust_volume(direction: str, absolute: int | None = None) -> str:
    if platform.system() != "Darwin":
        return "System volume control is currently available on macOS only."
    if absolute is None:
        read = subprocess.run(
            ["osascript", "-e", "output volume of (get volume settings)"],
            capture_output=True, text=True, timeout=3, check=True,
        )
        current = int(read.stdout.strip())
        level = min(100, max(0, current + (10 if direction == "up" else -10)))
    else:
        level = min(100, max(0, absolute))
    result = subprocess.run(
        ["osascript", "-e", f"set volume output volume {level}"],
        capture_output=True, text=True, timeout=3,
    )
    return f"Volume set to {level}%." if result.returncode == 0 else "I couldn't change the system volume."


def _duration_seconds(number: str, unit: str) -> int:
    multiplier = {"s": 1, "sec": 1, "second": 1, "seconds": 1,
                  "m": 60, "min": 60, "minute": 60, "minutes": 60,
                  "h": 3600, "hr": 3600, "hour": 3600, "hours": 3600}[unit.lower()]
    return max(1, min(30 * 24 * 3600, int(number) * multiplier))



def _user_path(path_text: str) -> Path:
    path = Path(os.path.expandvars(os.path.expanduser(path_text.strip().strip("\"'")))).resolve()
    home = Path.home().resolve()
    if path != home and home not in path.parents:
        raise ValueError("For safety, file creation is limited to your home folder.")
    return path


def _create_user_file(path_text: str, content: str) -> str:
    try:
        path = _user_path(path_text)
        if path.suffix.casefold() not in {".txt", ".md", ".py", ".csv", ".json"}:
            return "For now, I can create text, Markdown, Python, CSV, and JSON files."
        with path.open("x", encoding="utf-8") as output:
            output.write(content)
        return f"Created {path}. I did not overwrite any existing file."
    except FileExistsError:
        return "That file already exists. I left it unchanged. Choose a new name."
    except (OSError, ValueError) as exc:
        return f"I couldn't create that file: {exc}"


def _create_user_folder(path_text: str) -> str:
    try:
        path = _user_path(path_text)
        path.mkdir(parents=True, exist_ok=False)
        return f"Created folder {path}."
    except FileExistsError:
        return "That folder or file already exists. I left it unchanged."
    except (OSError, ValueError) as exc:
        return f"I couldn't create that folder: {exc}"


def handle_free_command(query: str) -> str | None:
    """Handle deterministic, no-subscription actions. Return None if unmatched."""
    q = query.strip()
    low = q.casefold()

    folder = re.fullmatch(r"create folder (.+)", q, re.I | re.S)
    if folder:
        return _create_user_folder(folder.group(1))
    new_file = re.fullmatch(r"create (?:file|document) (.+?) with content:\s*(.*)", q, re.I | re.S)
    if new_file:
        return _create_user_file(new_file.group(1), new_file.group(2))

    if re.search(r"\b(what time is it|what's the time|current time|tell me the time)\b", low):
        return dt.datetime.now().astimezone().strftime("It's %A, %B %-d, %Y at %-I:%M %p %Z.")
    if re.search(r"\b(what is the date|what's the date|today's date|current date)\b", low):
        return dt.date.today().strftime("Today is %A, %B %-d, %Y.")

    if re.search(r"\b(cancel|stop) (?:all )?(?:my )?timers?\b", low):
        return _stop_timers()
    timer = re.search(r"\b(?:set|start|create) (?:a )?timer(?: for)? (\d+)\s*(seconds?|secs?|s|minutes?|mins?|m|hours?|hrs?|h)\b", low)
    if timer:
        try:
            seconds = _duration_seconds(timer.group(1), timer.group(2))
            task = q[timer.end():].strip(" \t,.:;-!")
            task = re.sub(r"^to\s+", "", task, flags=re.I)
            notice = f"Timer finished: {task}." if task else "Your timer is complete."
            return _start_timer(seconds, notice)
        except (KeyError, ValueError):
            return "Please give a timer duration in seconds, minutes, or hours."
    if "remind me" in low:
        reminder = re.search(r"\bremind me in (\d+)\s*(seconds?|secs?|s|minutes?|mins?|m|hours?|hrs?|h)(?: to)?\s*(.*)$", q, re.I)
        if reminder:
            seconds = _duration_seconds(reminder.group(1), reminder.group(2))
            task = reminder.group(3).strip() or "Your reminder is due."
            return _start_timer(seconds, f"Reminder: {task}.")
        task = re.search(r"\bremind me to\s+(.+)$", q, re.I)
        if task:
            return _create_reminder(task.group(1).strip().rstrip(".!?"))

    absolute_volume = re.search(r"\b(?:set|change) (?:the )?volume to (\d{1,3})(?:\s*%|\b)", low)
    if absolute_volume:
        try:
            return _adjust_volume("set", int(absolute_volume.group(1)))
        except (OSError, subprocess.SubprocessError) as exc:
            return f"I couldn't change the system volume: {exc}"
    if re.search(r"\b(?:turn|volume) up\b|\bincrease (?:the )?volume\b", low):
        try:
            return _adjust_volume("up")
        except (OSError, subprocess.SubprocessError) as exc:
            return f"I couldn't change the system volume: {exc}"
    if re.search(r"\b(?:turn|volume) down\b|\blower (?:the )?volume\b", low):
        try:
            return _adjust_volume("down")
        except (OSError, subprocess.SubprocessError) as exc:
            return f"I couldn't change the system volume: {exc}"

    if re.search(r"\b(weather|forecast)\b", low):
        match = re.search(r"\b(?:weather|forecast)(?:\s+(?:like|today|tomorrow))?(?:\s+(?:in|for))\s+(.+?)[?.!]*$", q, re.I)
        if not match:
            return "Tell me a city or region for the weather forecast, for example: ‘weather in Mumbai’."
        try:
            return _weather(match.group(1).strip())
        except Exception as exc:
            return f"I couldn't retrieve the weather right now ({exc})."

    if re.search(r"\b(what is on my clipboard|read my clipboard|clipboard contents|what did i copy)\b", low):
        if platform.system() != "Darwin":
            return "Clipboard reading is currently available on macOS only."
        try:
            result = subprocess.run(["pbpaste"], capture_output=True, text=True, timeout=3, check=True)
            return result.stdout.strip() or "Your clipboard is empty."
        except Exception as exc:
            return f"I couldn't read the clipboard: {exc}"

    if re.search(r"\b(read|show|open) my (?:jarvis )?notes\b", low):
        notes_path = Path.home() / ".jarvis" / "notes.md"
        try:
            notes = notes_path.read_text(encoding="utf-8").strip()
            return notes or "Your Jarvis notes are empty."
        except FileNotFoundError:
            return "You don't have any saved Jarvis notes yet. Say ‘take a note’ followed by the note text."
        except OSError as exc:
            return f"I couldn't read your notes: {exc}"

    if re.search(r"\b(system status|system information|computer specs|how much storage|disk space)\b", low):
        disk = shutil.disk_usage(Path.home())
        free_gb = disk.free / (1024 ** 3)
        report = [f"System: {platform.system()} {platform.release()}", f"Architecture: {platform.machine()}",
                  f"Python: {platform.python_version()}", f"Free disk space: {free_gb:.1f} GB"]
        if platform.system() == "Darwin":
            try:
                battery = subprocess.run(["pmset", "-g", "batt"], capture_output=True, text=True, timeout=3).stdout
                found = re.search(r"(\d+)%", battery)
                if found:
                    report.append(f"Battery: {found.group(1)}%")
            except (OSError, subprocess.SubprocessError):
                pass
        return "\n".join(report)

    note = re.search(r"\b(?:take a note|remember this note|save a note)\s*[:,-]?\s*(.+)$", q, re.I | re.S)
    if note:
        text = note.group(1).strip()
        if not text:
            return "What would you like me to write in your notes?"
        notes_path = Path.home() / ".jarvis" / "notes.md"
        try:
            notes_path.parent.mkdir(parents=True, exist_ok=True)
            with notes_path.open("a", encoding="utf-8") as notes:
                notes.write(f"\n- {dt.datetime.now().astimezone().isoformat(timespec='minutes')}: {text}\n")
            return f"Note saved locally to {notes_path}."
        except OSError as exc:
            return f"I couldn't save that note: {exc}"

    if (re.search(r"\b(?:calculate|compute|work out)\b", low)
            or re.search(r"\bwhat is\s+[-+\d(].*(?:[+*/^%()-]|\b(?:plus|minus|times|divided by)\b)", low)):
        return _calculate(q)

    return None
