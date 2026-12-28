"""Small desktop panels for chat search, tasks and the floating widget."""

import json
import time
from pathlib import Path
import tkinter as tk
from tkinter import messagebox

from jarvis import task_reminders

BG = "#101720"
FG = "#D9EDF5"
ACCENT = "#72C8D2"


def _window(parent, title, size):
    window = tk.Toplevel(parent)
    window.title(title)
    window.geometry(size)
    window.configure(bg=BG)
    return window


def _button(parent, title, command):
    return tk.Button(parent, text=title, command=command, bg="#243340", fg=ACCENT,
                     activebackground="#344654", activeforeground=FG, relief="flat", padx=10, pady=5)


def search_chats(parent, threads, on_select):
    window = _window(parent, "Search chats", "560x420")
    tk.Label(window, text="Search saved conversations", bg=BG, fg=FG).pack(anchor="w", padx=14, pady=(14, 6))
    query = tk.StringVar()
    entry = tk.Entry(window, textvariable=query, bg="#0B1118", fg=FG, insertbackground=FG)
    entry.pack(fill="x", padx=14)
    results = tk.Listbox(window, bg="#0B1118", fg=FG, selectbackground="#344654", relief="flat")
    results.pack(fill="both", expand=True, padx=14, pady=12)
    matches = []

    def refresh(*_):
        results.delete(0, tk.END)
        matches.clear()
        needle = query.get().strip().casefold()
        if not needle:
            return
        for thread in threads:
            for persona in ("mcu", "irl"):
                suffix = "" if thread["id"] == "main" else "_" + thread["id"]
                path = Path.home() / ".jarvis" / f"conversation_{persona}{suffix}.json"
                try:
                    entries = json.loads(path.read_text(encoding="utf-8"))
                except (OSError, ValueError):
                    continue
                for item in entries:
                    content = str(item.get("content", ""))
                    if needle in content.casefold():
                        preview = " ".join(content.split())[:100]
                        matches.append((thread, persona, content))
                        results.insert(tk.END, f"{thread['title']} · {persona.upper()}  |  {preview}")
                        if len(matches) >= 100:
                            return

    def select(_event=None):
        selection = results.curselection()
        if selection:
            thread, persona, content = matches[selection[0]]
            on_select(thread, persona, content)
            window.destroy()

    query.trace_add("write", refresh)
    results.bind("<Double-Button-1>", select)
    _button(window, "Open result", select).pack(anchor="e", padx=14, pady=(0, 14))
    entry.focus_set()


def task_panel(parent):
    window = _window(parent, "Tasks and reminders", "560x430")
    tk.Label(window, text="Tasks and reminders", bg=BG, fg=FG, font=("Helvetica Neue", 15, "bold")).pack(
        anchor="w", padx=14, pady=14)
    title = tk.Entry(window, bg="#0B1118", fg=FG, insertbackground=FG)
    title.insert(0, "Task description")
    title.pack(fill="x", padx=14, pady=4)
    due = tk.Entry(window, bg="#0B1118", fg=FG, insertbackground=FG)
    due.insert(0, "tomorrow at 09:00")
    due.pack(fill="x", padx=14, pady=4)
    tk.Label(window, text="Use YYYY-MM-DD HH:MM or tomorrow at 09:00. Reminders appear 30 minutes before due.",
             bg=BG, fg="#8FA2B4", wraplength=520, justify="left").pack(anchor="w", padx=14)
    items = tk.Listbox(window, bg="#0B1118", fg=FG, selectbackground="#344654", relief="flat")
    items.pack(fill="both", expand=True, padx=14, pady=10)
    tasks = []

    def refresh():
        tasks[:] = task_reminders.load_tasks()
        items.delete(0, tk.END)
        for task in tasks:
            mark = "✓" if task.get("done") else "○"
            items.insert(tk.END, f"{mark}  {task['title']}  ·  {task['due'].replace('T', ' ')[:16]}")

    def add():
        try:
            task_reminders.add_task(title.get(), task_reminders.parse_due(due.get()))
        except (ValueError, OSError, OverflowError):
            messagebox.showerror("Task", "Enter a task and a valid future date and time.", parent=window)
            return
        title.delete(0, tk.END)
        refresh()

    def complete():
        selection = items.curselection()
        if selection:
            selected = tasks[selection[0]]["id"]
            current = task_reminders.load_tasks()
            for task in current:
                if task["id"] == selected:
                    task["done"] = not task.get("done", False)
            task_reminders.save_tasks(current)
            refresh()

    buttons = tk.Frame(window, bg=BG)
    buttons.pack(fill="x", padx=14, pady=(0, 14))
    _button(buttons, "Add task", add).pack(side="left")
    _button(buttons, "Toggle complete", complete).pack(side="left", padx=8)
    refresh()


def compact_chat(parent, history, submit, open_main):
    window = _window(parent, "Jarvis quick chat", "400x390")
    window.attributes("-topmost", True)
    window.configure(bg=BG)
    transcript = tk.Text(window, bg="#0B1118", fg=FG, wrap="word", relief="flat", height=12)
    transcript.pack(fill="both", expand=True, padx=10, pady=10)

    def append(speaker, message):
        transcript.insert(tk.END, f"{speaker}  {message}\n\n")
        transcript.see(tk.END)

    for item in history[-10:]:
        append("Jarvis" if item.get("role") == "assistant" else "You", item.get("content", ""))
    row = tk.Frame(window, bg=BG)
    row.pack(fill="x", padx=10, pady=(0, 10))
    entry = tk.Entry(row, bg="#0B1118", fg=FG, insertbackground=FG, relief="flat")
    entry.pack(side="left", fill="x", expand=True, ipady=5)

    def send(_event=None):
        message = entry.get().strip()
        if message and submit(message):
            entry.delete(0, tk.END)

    entry.bind("<Return>", send)
    _button(row, "Send", send).pack(side="right", padx=(6, 0))
    _button(window, "Open main window", open_main).pack(anchor="e", padx=10, pady=(0, 10))
    entry.focus_set()
    return window, append


def checkup_panel(parent, get_status, get_permissions, pipeline, connect_gmail, check_model, retry_discord, test_voice):
    previous_grab = parent.grab_current()
    window = _window(parent, "Jarvis checkup", "520x460")
    window.transient(previous_grab or parent)
    window.grab_set()
    tk.Label(window, text="Service and permission checkup", bg=BG, fg=FG,
             font=("Helvetica Neue", 15, "bold")).pack(anchor="w", padx=14, pady=14)
    details = tk.Text(window, bg="#0B1118", fg=FG, wrap="word", relief="flat", height=14)
    details.pack(fill="both", expand=True, padx=14, pady=(0, 10))
    row = tk.Frame(window, bg=BG)
    row.pack(fill="x", padx=14, pady=6)
    meter = tk.Canvas(row, width=125, height=12, bg="#243340", highlightthickness=0)
    testing = False
    last_refresh = 0

    def refresh():
        nonlocal last_refresh
        if not window.winfo_exists():
            return
        if time.monotonic() - last_refresh >= 2:
            last_refresh = time.monotonic()
            details.configure(state="normal")
            details.delete("1.0", tk.END)
            for label, value in get_status().items():
                details.insert(tk.END, f"{label}  ·  {value}\n")
            details.insert(tk.END, "\nPermissions\n")
            for label, value in get_permissions().items():
                details.insert(tk.END, f"{label.replace('_', ' ').title()}  ·  {value}\n")
            details.configure(state="disabled")
        if testing:
            meter.delete("all")
            meter.create_rectangle(0, 0, min(125, pipeline.audio_level * 125 * 8), 12,
                                   fill=ACCENT, outline="")
        window.after(150, refresh)

    def toggle_test():
        nonlocal testing
        if not getattr(pipeline, "_running", False):
            messagebox.showinfo("Microphone", "The input stream is unavailable. Enable the microphone in Jarvis settings and review macOS access.", parent=window)
            return
        testing = not testing
        pipeline.meter_enabled = testing
        test_button.configure(text="Stop mic test" if testing else "Test microphone")
        if not testing:
            meter.delete("all")

    def close():
        pipeline.meter_enabled = False
        window.destroy()
        if previous_grab and previous_grab.winfo_exists():
            previous_grab.grab_set()

    test_button = _button(row, "Test microphone", toggle_test)
    test_button.pack(side="left")
    meter.pack(side="left", padx=8)
    recovery = tk.Frame(window, bg=BG)
    recovery.pack(fill="x", padx=14, pady=(0, 12))
    for label, action in (("Check model", check_model), ("Test voice", test_voice),
                          ("Retry Discord", retry_discord), ("Gmail", connect_gmail)):
        _button(recovery, label, action).pack(side="left", padx=(0, 4))
    window.protocol("WM_DELETE_WINDOW", close)
    refresh()
    return window
