"""Local tasks and reminders for the Jarvis desktop session."""

import json
import re
import uuid
from datetime import datetime, timedelta
from pathlib import Path


TASKS_PATH = Path.home() / ".jarvis" / "tasks.json"


def load_tasks():
    try:
        data = json.loads(TASKS_PATH.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except (OSError, ValueError):
        return []


def save_tasks(tasks):
    TASKS_PATH.parent.mkdir(parents=True, exist_ok=True)
    temporary = TASKS_PATH.with_suffix(".tmp")
    temporary.write_text(json.dumps(tasks, indent=2, ensure_ascii=False), encoding="utf-8")
    temporary.replace(TASKS_PATH)


def add_task(title, due, now=None):
    now = now or datetime.now()
    if not title.strip() or due <= now:
        raise ValueError("Enter a task and a future due date.")
    tasks = load_tasks()
    task = {"id": uuid.uuid4().hex, "title": title.strip(), "due": due.isoformat(),
            "remind": max(now, due - timedelta(minutes=30)).isoformat(),
            "done": False, "reminded": False}
    tasks.append(task)
    save_tasks(tasks)
    return task


def parse_due(value, now=None):
    now = now or datetime.now()
    value = value.strip().lower()
    match = re.fullmatch(r"in (\d+) (minutes?|hours?|days?)", value)
    if match:
        unit = match[2].rstrip("s") + "s"
        return now + timedelta(**{unit: int(match[1])})
    match = re.fullmatch(r"(today|tomorrow) at (\d{1,2}):(\d{2})", value)
    if match:
        day = now + timedelta(days=int(match[1] == "tomorrow"))
        return day.replace(hour=int(match[2]), minute=int(match[3]), second=0, microsecond=0)
    try:
        return datetime.strptime(value, "%Y-%m-%d %H:%M")
    except ValueError:
        return datetime.strptime(value, "%Y-%m-%d").replace(hour=9)


def take_due_reminders(now=None):
    now = now or datetime.now()
    tasks = load_tasks()
    due = []
    for task in tasks:
        if task.get("done") or task.get("reminded"):
            continue
        try:
            ready = datetime.fromisoformat(task["remind"]) <= now
        except (KeyError, TypeError, ValueError):
            continue
        if ready:
            task["reminded"] = True
            due.append(task)
    if due:
        save_tasks(tasks)
    return due
