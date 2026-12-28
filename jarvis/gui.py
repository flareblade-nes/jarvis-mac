import os
import re
import json
import uuid
import time
import math
import random
import logging
import platform
import shutil
import webbrowser
import tkinter as tk
from tkinter import ttk
import threading
import subprocess
from pathlib import Path
from PIL import Image, ImageTk, ImageDraw

from jarvis.config import load_config
from jarvis.settings_ui import open_settings

try:
    from jarvis.brain import get_brain
except ImportError:
    def get_brain():
        class MockBrain:
            conversation_history = []
            def ask(self, q): return "All systems nominal, sir."
            def set_chat_context(self, chat_id): pass
        return MockBrain()

try:
    from jarvis.speaker import speak_full
except ImportError:
    def speak_full(text): pass

try:
    from jarvis.pipeline import VoicePipeline
except ImportError:
    class VoicePipeline:
        def __init__(self, **kwargs): pass
        def start(self): pass
        def stop(self): pass
        def push_to_talk_start(self): pass
        def push_to_talk_stop(self): pass
        def set_vad_active(self, active): pass
        def shutdown(self): pass

try:
    from jarvis.vision import capture_screen
except ImportError:
    def capture_screen(): return None

logger = logging.getLogger(__name__)

class JarvisHUD(tk.Frame):
    def __init__(self, master=None, on_close_callback=None, *args, **kwargs):
        if master is None:
            self.root = tk.Tk()
            super().__init__(self.root, *args, **kwargs)
        else:
            self.root = master
            super().__init__(master, *args, **kwargs)

        self.on_close_callback = on_close_callback
        self.config_data = load_config()
        self.brain = get_brain()
        self.chat_threads, self.active_chat_id = self._load_chat_threads()
        active_thread = next(item for item in self.chat_threads if item["id"] == self.active_chat_id)
        self.config_data["assistant_persona"] = active_thread.get("persona", "mcu")
        from jarvis.config import save_config
        save_config(self.config_data)
        self.brain.set_chat_context(self.active_chat_id)

        self.root.title("J.A.R.V.I.S.")
        self.root.geometry("1640x1060")
        self.root.configure(bg="#0B1118")
        self.root.minsize(1400, 850)
        self.root.resizable(True, True)

        self.is_fullscreen = True
        self.is_shutting_down = False
        self._outro_process = None
        self._theme_process = None
        self._theme_playing = False
        self.ctrl_held = False
        self.ambient_voice_active = False
        self._ambient_activity_generation = 0
        self.processing_lock = False
        self._speech_interrupted = False
        self.sidebar_open = False
        self.dashboard_sidebar_open = False
        self.last_right_panel = "dashboard_right"
        self.active_nav_icon = "home"
        self.email_notifications_next_page = None
        self.email_notifications_count = 0
        self.email_notifications_loading = False
        self._animation_started_at = time.monotonic()
        self._boot_duration = 1.8
        self._status_text = ""
        self.voice_session_active = False
        self.discord_bot = None
        self.discord_status = "Not connected"
        self.gmail_status = "Not checked yet"
        self.model_status = "Not checked yet"
        self.widget_chat = None
        self.widget_append = None
        self.checkup_window = None
        self.floating_jarvis_icon = None
        self.floating_icon_hotkey = None
        self.microphone_muted = bool(self.config_data.get("microphone_muted", False))
        self._last_user_activity_at = time.monotonic()
        self._last_idle_checkin_at = None
        self._status_fg = "#5CE1E6"
        self._status_border = "#344654"
        
        self.root.protocol("WM_DELETE_WINDOW", self._hide_to_menu_bar)

        self.pack(fill="both", expand=True)

        # Keep one continuous input stream for hands-free speech capture.
        self.voice_pipeline = VoicePipeline(
            stt_model="tiny.en",
            vad_threshold=0.5,
            vad_silence_ms=400,
            tts_backend="say",
            use_vad=False,
        )
        device_permissions = self.config_data.get("device_permissions", {})
        microphone_enabled = device_permissions.get("microphone", True) and not self.microphone_muted
        if microphone_enabled:
            self.voice_pipeline.start()

        self._animation_started_at = time.monotonic()
        self.avatar_img_tk = None
        self.reactor_img_tk = None
        self.angle_offset = 0.0

        self._build_ui()
        self._bind_events()
        self.root.after_idle(self._start_floating_jarvis_icon)
        self.root.after(1200, self._start_discord_bot)
        if microphone_enabled:
            self._start_ambient_voice()
        elif self.microphone_muted:
            self._update_status("MICROPHONE MUTED", "#FFB140", "#FFB140")
            self.voice_mode_label.configure(text="◉  MICROPHONE MUTED")
        else:
            self._update_status("MICROPHONE OFF · ENABLE IN SETTINGS", "#FFB140", "#FFB140")
            self.voice_mode_label.configure(text="◉  MICROPHONE OFF")
        if device_permissions.get("gmail", True):
            self.root.after_idle(self._connect_gmail)
        self.root.after_idle(lambda: self.root.attributes("-fullscreen", True))
        self._animate_reactor()
        self.root.after(1000, self._check_idle_conversation)
        self.root.after(1500, self._check_task_reminders)

    def _on_close(self):
        try:
            if self.floating_icon_hotkey:
                self.floating_icon_hotkey.stop()
            if self.floating_jarvis_icon:
                self.floating_jarvis_icon.close()
            if self.discord_bot:
                self.discord_bot.stop()
            if self.on_close_callback:
                self.on_close_callback()
            if hasattr(self, 'voice_pipeline'):
                self.voice_pipeline.shutdown()
        finally:
            if getattr(self, "menu_bar", None):
                self.menu_bar.close()
            self.root.destroy()

    def _start_floating_jarvis_icon(self):
        if self.is_shutting_down:
            return
        try:
            from jarvis.floating_icon import FloatingJarvisIcon
            self.floating_jarvis_icon = FloatingJarvisIcon(self.root, self._toggle_widget_chat)
            from pynput import keyboard
            self.floating_icon_hotkey = keyboard.GlobalHotKeys({
                "<alt>+z": lambda: self.root.after(0, self.floating_jarvis_icon.toggle)
            })
            self.floating_icon_hotkey.start()
        except Exception:
            logger.exception("Could not start the floating Jarvis icon")

    def _start_discord_bot(self):
        if self.is_shutting_down:
            return
        try:
            from jarvis.discord_bot import start_discord_bot

            def report_status(message):
                try:
                    def update():
                        self.discord_status = message
                        self._log_entry("System", message)
                    self.root.after(0, update)
                except tk.TclError:
                    pass

            self.discord_bot = start_discord_bot(report_status)
            if not self.discord_bot:
                self.discord_status = "Not configured · check Discord settings"
        except Exception:
            logger.exception("Could not start Discord bot integration")

    def _hide_to_menu_bar(self):
        if not self.is_shutting_down:
            self.root.withdraw()

    def _toggle_widget_chat(self):
        from jarvis.desktop_panels import compact_chat
        if self.widget_chat and self.widget_chat.winfo_exists():
            self.widget_chat.destroy()
            self.widget_chat = None
            self.widget_append = None
            return
        self.widget_chat, self.widget_append = compact_chat(
            self.root, self.brain.conversation_history, self._submit_text, self._show_from_menu_bar
        )

    def _search_chats(self):
        from jarvis.desktop_panels import search_chats

        def select(thread, persona, content):
            thread["persona"] = persona
            self._activate_chat(thread)
            self._show_conversation()
            position = self.txt_console.search(content[:80], "1.0", stopindex=tk.END)
            if position:
                self.txt_console.see(position)

        search_chats(self.root, self.chat_threads, select)

    def _open_tasks(self):
        from jarvis.desktop_panels import task_panel
        task_panel(self.root)

    def _check_task_reminders(self):
        if self.is_shutting_down:
            return
        try:
            from jarvis.task_reminders import take_due_reminders
            for task in take_due_reminders():
                message = f"Reminder, sir. {task['title']} is due at {task['due'].replace('T', ' ')[:16]}."
                self._log_entry("J.A.R.V.I.S.", message)
                notice = tk.Toplevel(self.root)
                notice.title("Jarvis reminder")
                notice.attributes("-topmost", True)
                notice.configure(bg="#101720")
                tk.Label(notice, text=message, bg="#101720", fg="#D9EDF5", wraplength=340,
                         justify="left", padx=16, pady=14).pack()
                tk.Button(notice, text="Dismiss", command=notice.destroy, bg="#243340",
                          fg="#72C8D2", relief="flat").pack(pady=(0, 10))
                if not self.config_data.get("silent_mode", False):
                    threading.Thread(target=speak_full, args=(message,), daemon=True).start()
        except OSError:
            logger.exception("Could not load task reminders")
        self.root.after(15000, self._check_task_reminders)

    def _service_status(self):
        from jarvis.gradium_tts import is_configured
        from jarvis.speaker import gradium_status
        from jarvis.mail import has_gmail_token
        voice = gradium_status() if is_configured() else "Not configured · check Gradium setup"
        mic = "Input stream running" if getattr(self.voice_pipeline, "_running", False) else "Unavailable · check microphone access"
        if self.microphone_muted:
            mic = "Muted"
        return {"Microphone": mic, "Gradium": voice, "Discord": self.discord_status,
                "Gmail": self.gmail_status if self.gmail_status != "Not checked yet" else
                ("Account token present · connection unverified" if has_gmail_token() else "Not connected · connect Gmail"),
                "Language model": self.model_status}

    def _open_checkup(self):
        if self.checkup_window and self.checkup_window.winfo_exists():
            self.checkup_window.lift()
            return
        from jarvis.desktop_panels import checkup_panel
        from jarvis.permissions import permission_checkup

        def permissions():
            return permission_checkup(self.config_data.get("device_permissions", {}),
                                      getattr(self.voice_pipeline, "_running", False))

        self.checkup_window = checkup_panel(self.root, self._service_status, permissions,
                                            self.voice_pipeline, self._connect_gmail, self._check_model,
                                            self._retry_discord, self._test_voice)

    def _check_model(self):
        self.model_status = "Checking connection…"

        def check():
            try:
                client, model, local = self.brain._get_chat_backend(load_config())
                if not client:
                    raise RuntimeError("No model backend configured")
                available = client.with_options(timeout=8).models.list()
                found = any(item.id == model for item in available.data)
                provider = "Ollama" if local else "Groq"
                status = f"{provider} connected" if found else f"{provider} connected · selected model unavailable"
            except Exception:
                logger.exception("Model connection check failed")
                status = "Unavailable · check Groq or Ollama connection and model settings"
            self.model_status = status

        threading.Thread(target=check, daemon=True).start()

    def _retry_discord(self):
        if self.discord_bot and self.discord_bot.thread.is_alive():
            return
        self.discord_status = "Connecting…"
        self._start_discord_bot()

    def _test_voice(self):
        threading.Thread(target=speak_full, args=("Jarvis voice test. Audio is ready, sir.",), daemon=True).start()

    def _show_from_menu_bar(self):
        if self.is_shutting_down:
            return
        self.root.deiconify()
        self.root.lift()
        self.root.attributes("-fullscreen", True)

    def _install_menu_bar(self):
        try:
            from jarvis.macos_menu import MenuBarController

            self.menu_bar = MenuBarController({
                "show": lambda: self.root.after(0, self._show_from_menu_bar),
                "settings": lambda: self.root.after(0, self._open_settings_dialog),
                "quit": lambda: self.root.after(0, self._trigger_shutdown),
            })
        except Exception:
            logger.exception("Could not create the macOS menu bar item")

    def _trigger_shutdown(self):
        if self.is_shutting_down:
            return
        self.is_shutting_down = True

        outro_path = Path(__file__).resolve().parent.parent / "outro.mp3"
        user_name = self.config_data.get("user_name", "Nesplayzzz")

        self._update_status("SHUTTING DOWN PROTOCOLS...", "#FF5F56", "#FF5F56")
        self._log_entry("J.A.R.V.I.S.", f"Powering down systems. Goodbye, {user_name}.")
        if self._theme_process is not None and self._theme_process.poll() is None:
            self._theme_process.terminate()

        if not self.config_data.get("enable_outro", True):
            self._on_close()
            return

        try:
            if not outro_path.is_file():
                self._on_close()
                return
            self._outro_process = subprocess.Popen(
                ["afplay", str(outro_path)],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        except OSError:
            self._on_close()
            return

        self.root.after(2000, self._on_close)

    def _wait_for_outro(self):
        if self._outro_process is None or self._outro_process.poll() is not None:
            self._on_close()
            return
        self.root.after(100, self._wait_for_outro)

    def _skip_outro(self):
        if not self.is_shutting_down:
            return False
        if self._outro_process is not None and self._outro_process.poll() is None:
            self._outro_process.terminate()
        self._on_close()
        return True

    def mainloop(self, *args, **kwargs):
        return self.root.mainloop(*args, **kwargs)

    def _toggle_fullscreen(self, event=None):
        self.is_fullscreen = not self.is_fullscreen
        self.root.attributes("-fullscreen", self.is_fullscreen)

    def _exit_fullscreen(self, event=None):
        if self._skip_outro():
            return "break"
        if self.is_fullscreen:
            self.is_fullscreen = False
            self.root.attributes("-fullscreen", False)

    def _update_status(self, text, fg_color, border_color):
        self._status_text = text
        self._status_fg = fg_color
        self._status_border = border_color
        self.lbl_status_pill.configure(text=text)
        if hasattr(self, "lbl_task_state"):
            active = any(word in text.upper() for word in ("LISTENING", "TRANSCRIBING", "THINKING", "ANALYZING"))
            self.lbl_task_state.configure(
                text="Processing your request…" if "THINK" in text.upper() else "Listening…" if active else "Waiting for your voice…",
                fg="#FFB140" if "THINK" in text.upper() or "TRANSCRIBING" in text.upper() else "#4EC5ED",
            )
            self.lbl_task_hint.configure(
                text="J.A.R.V.I.S. is preparing a response" if "THINK" in text.upper() else
                "Say your request after the wake word" if "LISTENING" in text.upper() else
                "Say Jarvis or Hey Jarvis to start talking"
            )

    def _build_ui(self):
        self.config_data = load_config()
        accent = self.config_data.get("hud_accent_color", "#5CE1E6")
        user_name = self.config_data.get("user_name", "Nesplayzzz")
        # Use Anthropic's serif face if it has been installed locally; Georgia
        # is the matching fallback used when that web font is unavailable.
        installed_fonts = {str(name).casefold(): str(name) for name in self.tk.call("font", "families")}
        requested_font = str(self.config_data.get("chat_font_family", "Georgia"))
        self.chat_serif_family = next(
            (installed_fonts[name.casefold()] for name in (requested_font, "Anthropic Serif", "Georgia", "Times New Roman", "Times")
             if name.casefold() in installed_fonts),
            "Georgia",
        )
        self.chat_font_size = max(10, min(20, int(self.config_data.get("chat_font_size", 12))))

        # A calm, dark workspace that keeps the reactor artwork intact.
        self.configure(bg="#0B1118")
        self.container = tk.Frame(self, bg="#0B1118")
        self.container.pack(fill="both", expand=True, padx=12, pady=10)
        self.container.rowconfigure(1, weight=1)
        self.container.columnconfigure(0, weight=1)

        header = self._rounded_panel(self.container, "#121B25", "#2A3A48")
        header.grid(row=0, column=0, sticky="ew", pady=(0, 12))
        header.columnconfigure(2, weight=1)
        brand = tk.Frame(header, bg="#121B25")
        brand.grid(row=0, column=0, sticky="w", padx=(17, 18), pady=10)
        self.canvas_logo = tk.Canvas(brand, width=42, height=42, bg="#121B25", highlightthickness=0)
        self.canvas_logo.pack(side="left", padx=(0, 11))
        self._draw_ui_icon(self.canvas_logo, "reactor", accent)
        brand_type = tk.Frame(brand, bg="#121B25")
        brand_type.pack(side="left")
        tk.Label(brand_type, text="J.A.R.V.I.S.", font=("Helvetica Neue", 23, "bold"),
                 fg=accent, bg="#121B25").pack(anchor="w", pady=3)
        tk.Frame(brand, bg="#344654", width=1, height=34).pack(side="left", padx=15)
        tk.Label(brand, text="Your personal AI assistant", font=("Helvetica Neue", 11, "bold"),
                 fg="#56C8E8", bg="#121B25").pack(side="left")

        self.lbl_header_status = tk.Label(header, text="●  ONLINE", font=("Helvetica Neue", 9, "bold"),
                                          fg="#45D6AF", bg="#1A2733", padx=13, pady=9)
        self.lbl_header_status.grid(row=0, column=1, padx=(3, 14))
        self.lbl_header_status.configure(cursor="hand2")
        self.lbl_header_status.bind("<Button-1>", lambda event: self._open_checkup())
        self.lbl_clock = tk.Label(header, text="", font=("Helvetica Neue", 10, "bold"),
                                  fg="#C7E3EF", bg="#121B25", justify="right", padx=13, pady=7)
        self.lbl_clock.grid(row=0, column=3, padx=(8, 12), sticky="e")
        user_info_box = tk.Frame(header, bg="#121B25")
        user_info_box.grid(row=0, column=4, padx=(0, 14))
        self.canvas_avatar = tk.Canvas(user_info_box, width=38, height=38, bg="#121B25", highlightthickness=0)
        self.canvas_avatar.pack(side="left", padx=(0, 9))
        self._refresh_avatar_badge()
        profile_text = tk.Frame(user_info_box, bg="#121B25")
        profile_text.pack(side="left")
        hour = time.localtime().tm_hour
        greeting = "Good morning" if hour < 12 else "Good afternoon" if hour < 18 else "Good evening"
        call_sign = self.config_data.get("call_sign", "sir")
        self.lbl_user_name = tk.Label(profile_text, text=user_name,
                                      font=("Helvetica Neue", 10, "bold"), fg="#D9F2FC", bg="#121B25")
        self.lbl_user_name.pack(anchor="w")
        self.lbl_greeting = tk.Label(profile_text, text=f"{greeting}, {call_sign}.", font=("Helvetica Neue", 9),
                                     fg="#88AFC0", bg="#121B25")
        self.lbl_greeting.pack(anchor="w", pady=(1, 0))
        self.btn_settings = tk.Canvas(header, width=42, height=42, bg="#1B2835", highlightthickness=1,
                                      highlightbackground="#344654", cursor="hand2")
        self.btn_right_sidebar_toggle = tk.Button(
            header, text="Hide right", command=self._toggle_right_sidebar,
            width=9, height=1, bg="#1B2835", fg=accent,
            activebackground="#293A48", activeforeground="#FFFFFF",
            relief="flat", bd=0, highlightthickness=1,
            highlightbackground="#344654", font=("Helvetica Neue", 9, "bold"), cursor="hand2"
        )
        self.btn_right_sidebar_toggle.grid(row=0, column=5, padx=(0, 8), pady=8)
        self._draw_right_sidebar_toggle()
        self.btn_settings.grid(row=0, column=6, padx=(0, 14), pady=8)
        self._draw_ui_icon(self.btn_settings, "settings", accent)
        self.btn_settings.bind("<ButtonRelease-1>", lambda event: self._open_settings_dialog())
        self.btn_settings.bind("<Enter>", lambda event: self.btn_settings.configure(bg="#293A48"))
        self.btn_settings.bind("<Leave>", lambda event: self.btn_settings.configure(bg="#1B2835"))

        body = self.body = tk.Frame(self.container, bg="#0B1118")
        body.grid(row=1, column=0, sticky="nsew")
        body.rowconfigure(0, weight=1)
        self._apply_panel_sizes()

        # Compact navigation rail; each destination remains a real action.
        self.nav_rail = tk.Frame(body, bg="#121B25", highlightthickness=1, highlightbackground="#2A3A48")
        self.nav_rail.grid(row=0, column=0, sticky="nsew", padx=(0, 10))
        self.nav_items = {}
        tk.Label(self.nav_rail, text="NAVIGATION", font=("Helvetica Neue", 8, "bold"),
                 fg="#55C8DE", bg="#121B25").pack(anchor="w", padx=13, pady=(19, 12))
        self._nav_item("home", "Home", self._show_dashboard, selected=True).pack(fill="x", padx=8, pady=3)
        self._nav_item("files", "Files", self._browse_file).pack(fill="x", padx=8, pady=3)
        self._nav_item("browser", "Web", self._open_browser).pack(fill="x", padx=8, pady=3)
        self._nav_item("apps", "Apps", self._open_apps_folder).pack(fill="x", padx=8, pady=3)
        self._nav_item("chat", "Chat", self._show_conversation).pack(fill="x", padx=8, pady=3)
        self._nav_item("notifications", "Notifications", self._show_email_notifications).pack(fill="x", padx=8, pady=3)
        self._nav_item("settings", "Settings", self._open_settings_dialog).pack(fill="x", padx=8, pady=3)
        tk.Frame(self.nav_rail, bg="#18374A", height=1).pack(fill="x", padx=13, pady=13)
        voice_hint = tk.Frame(self.nav_rail, bg="#151F2A", highlightthickness=1, highlightbackground="#17445A")
        voice_hint.pack(side="bottom", fill="x", padx=9, pady=12)
        tk.Label(voice_hint, text="VOICE INPUT", font=("Helvetica Neue", 8, "bold"),
                 fg="#64899C", bg="#151F2A").pack(anchor="w", padx=9, pady=(8, 4))
        keycap = tk.Frame(voice_hint, bg="#253543", highlightthickness=1, highlightbackground="#28617A")
        keycap.pack(anchor="w", padx=8, pady=(0, 8))
        self.voice_mode_label = tk.Label(keycap, text="◉  SAY JARVIS ONCE", font=("Helvetica Neue", 8, "bold"),
                 fg=accent, bg="#253543", padx=7, pady=4)
        self.voice_mode_label.pack()

        # Left column: real configuration, file actions, and voice controls.
        self.left_pane = tk.Frame(body, bg="#0B1118")
        self.left_pane.grid(row=0, column=1, sticky="nsew", padx=(0, 10))
        self.left_pane.grid_remove()
        self.left_pane.columnconfigure(0, weight=1)
        self.left_pane.rowconfigure(4, weight=1)
        system_card = self._rounded_panel(self.left_pane, "#151F2A", "#2A3A48")
        system_card.grid(row=0, column=0, sticky="ew", pady=(0, 10))
        self._section_title(system_card, "system", "SYSTEM STATUS")
        self.lbl_network_state = tk.Label(system_card, text="● CHECKING API KEY", font=("Helvetica Neue", 10, "bold"),
                                          fg="#41D6A4", bg="#151F2A", anchor="w")
        self.lbl_network_state.pack(fill="x", padx=13, pady=(0, 4))
        tk.Label(system_card, text="Connection credentials", font=("Helvetica Neue", 9),
                 fg="#7190A1", bg="#151F2A").pack(anchor="w", padx=13, pady=(0, 12))

        config_card = self._rounded_panel(self.left_pane, "#151F2A", "#2A3A48")
        config_card.grid(row=1, column=0, sticky="ew", pady=(0, 10))
        self._section_title(config_card, "model", "ACTIVE MODEL", bottom=(4, 4))
        self.model_options = {
            "qwen/qwen3.8-27b": "Qwen 3.8 27B (preview)",
            "openai/gpt-oss-120b": "GPT-OSS 120B",
        }
        current_model = self.config_data.get("model", "qwen/qwen3.8-27b")
        self.model_var = tk.StringVar(value=self.model_options.get(current_model, current_model))
        self.model_dropdown = self._rounded_panel(config_card, "#1B2835", "#344654", cursor="hand2")
        self.model_dropdown.pack(fill="x", padx=10, pady=(0, 12))
        self.model_display_label = tk.Label(
            self.model_dropdown, text=self.model_var.get(), font=("Helvetica Neue", 10, "bold"),
            fg=accent, bg="#1B2835", anchor="w", padx=11, pady=8, cursor="hand2"
        )
        self.model_display_label.pack(side="left", fill="x", expand=True)
        self.model_chevron = tk.Label(self.model_dropdown, text="⌄", font=("Helvetica Neue", 14, "bold"),
                                      fg="#6FC9D8", bg="#1B2835", padx=10, cursor="hand2")
        self.model_chevron.pack(side="right")
        for widget in (self.model_dropdown, self.model_display_label, self.model_chevron):
            widget.bind("<ButtonRelease-1>", self._show_model_menu)

        action_card = self._rounded_panel(self.left_pane, "#151F2A", "#2A3A48")
        action_card.grid(row=2, column=0, sticky="ew", pady=(0, 10))
        self._section_title(action_card, "quick", "QUICK ACTIONS", bottom=(7, 7))
        self._action_button(action_card, "settings", "Open settings", self._open_settings_dialog).pack(fill="x", padx=10, pady=3)
        self._action_button(action_card, "files", "Read a file", self._browse_file).pack(fill="x", padx=10, pady=(3, 12))

        voice_card = self._rounded_panel(self.left_pane, "#151F2A", "#2A3A48")
        voice_card.grid(row=3, column=0, sticky="ew")
        self._section_title(voice_card, "voice", "VOICE INTERFACE")
        self.lbl_input_state = tk.Label(voice_card, text="INPUT   ·   HEY JARVIS / TINY.EN", font=("Helvetica", 9),
                                        fg="#B4D1DE", bg="#151F2A", anchor="w")
        self.lbl_input_state.pack(fill="x", padx=13, pady=(0, 7))
        self.lbl_tts_state = tk.Label(voice_card, text="OUTPUT · GRADIUM + LOCAL BACKUP", font=("Helvetica", 9),
                                      fg="#B4D1DE", bg="#151F2A", anchor="w")
        self.lbl_tts_state.pack(fill="x", padx=13, pady=(0, 12))

        logs_card = self._rounded_panel(self.left_pane, "#111923", "#2A3A48")
        logs_card.grid(row=4, column=0, sticky="nsew", pady=(10, 10))
        logs_card.columnconfigure(0, weight=1)
        logs_header = tk.Frame(logs_card, bg="#111923")
        logs_header.pack(fill="x", padx=12, pady=(10, 4))
        self._draw_icon_in(logs_header, "system", accent, 20)
        tk.Label(logs_header, text="LOGS", font=("Helvetica Neue", 9, "bold"),
                 fg="#57C9E2", bg="#111923").pack(side="left", padx=(6, 0))
        tk.Button(logs_header, text="Clear", command=self._clear_activity,
                  font=("Helvetica Neue", 8), bg="#1A2733", fg="#8AB8CE",
                  activebackground="#293A48", activeforeground="#D7F4FD",
                  relief="flat", bd=0, padx=7, pady=2, cursor="hand2").pack(side="right")
        self.txt_activity = tk.Text(logs_card, height=7, bg="#0B1118", fg="#93B4C3",
                                    font=("Helvetica Neue", 8), relief="flat", bd=0,
                                    padx=10, pady=7, wrap="word", state="disabled")
        self.txt_activity.pack(fill="both", expand=True, padx=7, pady=(0, 7))

        theme_card = self._rounded_panel(self.left_pane, "#111923", "#2A3A48")
        theme_card.grid(row=5, column=0, sticky="ew")
        theme_head = tk.Frame(theme_card, bg="#111923")
        theme_head.pack(fill="x", padx=12, pady=(10, 2))
        self._draw_icon_in(theme_head, "audio", accent, 24)
        theme_titles = tk.Frame(theme_head, bg="#111923")
        theme_titles.pack(side="left", padx=(8, 0))
        tk.Label(theme_titles, text="Jarvis Theme", font=("Helvetica Neue", 10, "bold"),
                 fg="#B8E4F0", bg="#111923").pack(anchor="w")
        tk.Label(theme_titles, text="Custom audio", font=("Helvetica Neue", 8),
                 fg="#7598A9", bg="#111923").pack(anchor="w")
        self.theme_wave = tk.Canvas(theme_card, height=24, bg="#111923", highlightthickness=0)
        self.theme_wave.pack(fill="x", padx=14, pady=(0, 2))
        self.theme_wave.bind("<Configure>", lambda event: self._draw_theme_wave())
        self._draw_theme_wave()
        theme_controls = tk.Frame(theme_card, bg="#111923")
        theme_controls.pack(fill="x", padx=15, pady=(0, 9))
        self.btn_theme_play = tk.Button(theme_controls, text="▶  PLAY THEME", command=self._toggle_theme,
                                        font=("Helvetica Neue", 8, "bold"), bg="#1B2835", fg="#6BD6E7",
                                        activebackground="#2A3A48", activeforeground="#DDFBFF",
                                        relief="flat", bd=0, padx=9, pady=5, cursor="hand2")
        self.btn_theme_play.pack(side="left")

        # Center stage: preserve the original arc reactor artwork and state colors.
        self.center_pane = tk.Frame(body, bg="#0B1118")
        self.center_pane.grid(row=0, column=2, sticky="nsew", padx=(0, 10))
        self.center_pane.rowconfigure(1, weight=1)
        self.center_pane.columnconfigure(0, weight=1)
        stage_heading = tk.Frame(self.center_pane, bg="#0B1118")
        stage_heading.grid(row=0, column=0, sticky="ew", pady=(2, 7))
        stage_heading.columnconfigure(0, weight=1)
        core_brand = tk.Frame(stage_heading, bg="#0B1118")
        core_brand.grid(row=0, column=0, sticky="ew")
        tk.Label(core_brand, text="J . A . R . V . I . S .", font=("Helvetica Neue", 25),
                 fg="#52C8EA", bg="#0B1118").pack(anchor="center")
        tk.Label(core_brand, text="JUST A RATHER VERY INTELLIGENT SYSTEM",
                 font=("Helvetica Neue", 8, "bold"), fg="#5EBDD0", bg="#0B1118").pack(anchor="center", pady=(0, 3))
        tk.Label(stage_heading, text="● LIVE", font=("Helvetica Neue", 8, "bold"),
                 fg="#43CBAF", bg="#0B1118").grid(row=0, column=1, sticky="ne", padx=(5, 0), pady=(8, 0))
        self.canvas_reactor = tk.Canvas(self.center_pane, width=500, height=480, bg="#0B1118", highlightthickness=0)
        self.canvas_reactor.grid(row=1, column=0, sticky="nsew")
        holo_panel = tk.Frame(self.center_pane, bg="#0B1118")
        holo_panel.grid(row=2, column=0, sticky="ew", pady=(3, 1))
        holo_panel.columnconfigure(1, weight=1)
        self.globe_canvas = tk.Canvas(holo_panel, width=190, height=130, bg="#0B1118", highlightthickness=0)
        self.globe_canvas.grid(row=0, column=0, rowspan=2, padx=(8, 14))
        self._draw_hologram_globe()
        tk.Label(holo_panel, text="“The best way to predict the future\nis to invent it.”",
                 font=("Helvetica Neue", 12, "bold"), fg="#43BFE6", bg="#0B1118",
                 justify="left").grid(row=0, column=1, sticky="sw")
        tk.Label(holo_panel, text="— J.A.R.V.I.S.", font=("Helvetica Neue", 9),
                 fg="#6DAFC5", bg="#0B1118").grid(row=1, column=1, sticky="nw", pady=(5, 0))
        self.lbl_status_pill = tk.Label(
            self.center_pane, text="STARTING UP", font=("Helvetica Neue", 9, "bold"),
            fg=accent, bg="#1A2733", highlightthickness=1, highlightbackground="#344654", padx=16, pady=8
        )
        self.lbl_status_pill.grid(row=3, column=0, pady=(4, 10))
        self._update_status("STARTING UP", accent, "#344654")

        # Conversation gets a dedicated console and a visible attachment composer.
        self.right_pane = tk.Frame(body, bg="#0B1118")
        self.right_pane.grid(row=0, column=3, sticky="nsew")
        self.right_pane.rowconfigure(1, weight=1)
        self.right_pane.columnconfigure(0, weight=1)
        chat_header = self._rounded_panel(self.right_pane, "#151F2A", "#2A3A48")
        chat_header.grid(row=0, column=0, sticky="ew", pady=(0, 9))
        chat_title = tk.Frame(chat_header, bg="#151F2A")
        chat_title.pack(side="left", padx=14, pady=9)
        chat_icon = tk.Canvas(chat_title, width=23, height=23, bg="#151F2A", highlightthickness=0)
        chat_icon.pack(side="left", padx=(0, 8))
        self._draw_ui_icon(chat_icon, "chat", "#59CFE0")
        tk.Label(chat_title, text="CONVERSATION", font=("Helvetica Neue", 11, "bold"),
                 fg="#59CFE0", bg="#151F2A").pack(side="left")
        tk.Label(chat_header, text="◉ VOICE  +  TEXT", font=("Helvetica Neue", 8, "bold"),
                 fg="#7198AD", bg="#151F2A").pack(side="right", padx=14)
        chat_controls = tk.Frame(chat_header, bg="#151F2A")
        chat_controls.pack(fill="x", padx=10, pady=(0, 8))
        self.chat_var = tk.StringVar()
        self.chat_selector = ttk.Combobox(chat_controls, textvariable=self.chat_var, state="readonly", width=13)
        self.chat_selector.pack(side="left", fill="x", expand=True, padx=(0, 6))
        self.chat_selector.bind("<<ComboboxSelected>>", self._on_chat_selected)
        self.persona_var = tk.StringVar(value="MCU")
        self.persona_selector = ttk.Combobox(
            chat_controls, textvariable=self.persona_var, values=("MCU", "IRL"), state="readonly", width=6,
        )
        self.persona_selector.pack(side="left", padx=(0, 6))
        self.persona_selector.bind("<<ComboboxSelected>>", self._on_chat_persona_selected)
        tk.Button(chat_controls, text="+ New", command=self._new_chat,
                  font=("Helvetica Neue", 8, "bold"), bg="#1A2733", fg=accent,
                  activebackground="#293A48", activeforeground="#FFFFFF",
                  relief="flat", bd=0, padx=8, pady=5, cursor="hand2").pack(side="right")
        for label, command in (("Search", self._search_chats), ("Tasks", self._open_tasks)):
            tk.Button(chat_controls, text=label, command=command, bg="#1A2733", fg=accent,
                      relief="flat", bd=0, padx=7, pady=5, cursor="hand2").pack(side="right", padx=2)
        self._refresh_chat_controls()

        console_outer = self._rounded_panel(self.right_pane, "#263543", "#263543")
        console_outer.configure(padx=1, pady=1)
        console_outer.grid(row=1, column=0, sticky="nsew", pady=(0, 9))
        console_outer.rowconfigure(0, weight=1)
        console_outer.columnconfigure(0, weight=1)
        self.chat_scrollbar = tk.Scrollbar(
            console_outer, orient="vertical", width=9, command=lambda *args: self.txt_console.yview(*args),
            bg="#22313D", troughcolor="#0D141C", activebackground="#59CFE0",
            relief="flat", bd=0, highlightthickness=0,
        )
        self.chat_scrollbar.grid(row=0, column=1, sticky="ns", padx=(0, 5), pady=5)
        self.txt_console = tk.Text(
            console_outer, bg="#0D141C", fg="#A8C9D8", font=(self.chat_serif_family, self.chat_font_size),
            relief="flat", highlightthickness=0, padx=17, pady=16, wrap="word", insertbackground=accent,
            yscrollcommand=self.chat_scrollbar.set,
        )
        self.txt_console.grid(row=0, column=0, sticky="nsew")
        for sequence in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
            self.txt_console.bind(sequence, self._on_chat_mousewheel, add="+")
        self.txt_console.tag_config("jarvis_tag", foreground=accent, font=(self.chat_serif_family, self.chat_font_size, "bold"))
        self.txt_console.tag_config("user_tag", foreground="#EDF8FC", font=(self.chat_serif_family, self.chat_font_size, "bold"))
        self.txt_console.tag_config("body_text", foreground="#A8C9D8", font=(self.chat_serif_family, self.chat_font_size))
        try:
            self.txt_console.drop_target_register(tk.DND_FILES)
            self.txt_console.dnd_bind("<<Drop>>", self._on_file_drop)
        except Exception:
            pass

        input_outer = self._rounded_panel(self.right_pane, "#263543", "#263543")
        input_outer.configure(padx=1, pady=1)
        input_outer.grid(row=2, column=0, sticky="ew")
        input_inner = tk.Frame(input_outer, bg="#151F2A")
        input_inner.pack(fill="x")
        self.ent_input = tk.Entry(
            input_inner, bg="#151F2A", fg="#7898A9", font=(self.chat_serif_family, self.chat_font_size),
            relief="flat", insertbackground=accent
        )
        self.ent_input.pack(side="left", fill="x", expand=True, padx=14, pady=12)
        self.ent_input.bind("<KeyPress>", lambda event: self._mark_user_activity(), add="+")
        self.ent_input.bind("<Return>", lambda e: self._send_text_command())
        self.btn_read_file = self._composer_button(input_inner, "attach", self._browse_file, accent, primary=False)
        self.btn_read_file.pack(side="right", padx=6, pady=6)
        self.btn_send = self._composer_button(input_inner, "send", self._send_text_command, accent, primary=True)
        self.btn_send.pack(side="right", padx=(6, 14), pady=6)
        self.btn_interrupt = tk.Button(input_inner, text="Stop", command=self._interrupt_response,
                                       bg="#40252A", fg="#FF938B", activebackground="#5B3035",
                                       activeforeground="#FFFFFF", relief="flat", bd=0,
                                       font=("Helvetica Neue", 9, "bold"), padx=10, pady=8,
                                       cursor="hand2", state="disabled")
        self.btn_interrupt.pack(side="right", padx=4, pady=6)
        self.silent_mode_var = tk.BooleanVar(value=bool(self.config_data.get("silent_mode", False)))
        tk.Checkbutton(input_inner, text="Silent", variable=self.silent_mode_var,
                       command=self._set_silent_mode, bg="#151F2A", fg="#A8C9D8",
                       activebackground="#151F2A", activeforeground="#5CE1E6",
                       selectcolor="#0B1118", font=("Helvetica Neue", 9),
                       highlightthickness=0).pack(side="right", padx=6)
        self.btn_mic_mute = tk.Button(
            input_inner, text="Mute mic", command=self._toggle_microphone_mute,
            bg="#102A3B", fg="#71D5E3", activebackground="#17415A",
            activeforeground="#FFFFFF", relief="flat", bd=0,
            font=("Helvetica Neue", 9, "bold"), padx=9, pady=8, cursor="hand2",
        )
        self.btn_mic_mute.pack(side="right", padx=4, pady=6)
        self._update_microphone_button()

        self.dashboard_right = tk.Frame(body, bg="#0B1118")
        self.dashboard_right.grid(row=0, column=3, sticky="nsew")
        self._build_dashboard_right(accent)
        self.dashboard_right.grid_remove()

        self.notifications_pane = tk.Frame(body, bg="#0B1118")
        self.notifications_pane.grid(row=0, column=3, sticky="nsew")
        self.notifications_pane.rowconfigure(1, weight=1)
        self.notifications_pane.columnconfigure(0, weight=1)
        notifications_header = self._rounded_panel(self.notifications_pane, "#151F2A", "#2A3A48")
        notifications_header.grid(row=0, column=0, sticky="ew", pady=(0, 9))
        tk.Label(notifications_header, text="UNREAD EMAIL", font=("Helvetica Neue", 10, "bold"),
                 fg="#59CFE0", bg="#151F2A").pack(side="left", padx=13, pady=12)
        self.lbl_notifications_count = tk.Label(notifications_header, text="", font=("Helvetica Neue", 8),
                                                fg="#8BA8B6", bg="#151F2A")
        self.lbl_notifications_count.pack(side="left", padx=(0, 6))
        self.btn_gmail_connect = tk.Button(
            notifications_header, text="Connect Gmail", command=self._connect_gmail,
            font=("Helvetica Neue", 8, "bold"), bg="#1A2733", fg=accent,
            activebackground="#293A48", activeforeground="#FFFFFF",
            relief="flat", bd=0, padx=9, pady=5, cursor="hand2"
        )
        self.btn_gmail_connect.pack(side="right", padx=(0, 7), pady=7)
        self.btn_notifications_refresh = tk.Button(
            notifications_header, text="Refresh", command=self._refresh_email_notifications,
            font=("Helvetica Neue", 8, "bold"), bg="#1A2733", fg=accent,
            activebackground="#293A48", activeforeground="#FFFFFF",
            relief="flat", bd=0, padx=9, pady=5, cursor="hand2"
        )
        self.btn_notifications_refresh.pack(side="right", padx=9, pady=7)

        notification_list_panel = tk.Frame(
            self.notifications_pane, bg="#0D141C", highlightthickness=1, highlightbackground="#24313C"
        )
        notification_list_panel.grid(row=1, column=0, sticky="nsew")
        notification_list_panel.rowconfigure(0, weight=1)
        notification_list_panel.columnconfigure(0, weight=1)
        self.notifications_canvas = tk.Canvas(notification_list_panel, bg="#111923", highlightthickness=0, bd=0)
        self.notifications_canvas.grid(row=0, column=0, sticky="nsew", padx=(5, 0), pady=5)
        notifications_scrollbar = tk.Scrollbar(
            notification_list_panel, orient="vertical", command=self.notifications_canvas.yview,
            width=9, bg="#22313D", troughcolor="#0D141C", activebackground="#59CFE0",
            relief="flat", bd=0, highlightthickness=0
        )
        notifications_scrollbar.grid(row=0, column=1, sticky="ns", padx=(0, 5), pady=5)
        self.notifications_canvas.configure(yscrollcommand=notifications_scrollbar.set)
        for sequence in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
            self.notifications_canvas.bind(sequence, self._on_notification_mousewheel, add="+")
        self.notifications_list = tk.Frame(self.notifications_canvas, bg="#111923")
        self.notifications_window = self.notifications_canvas.create_window(
            (0, 0), window=self.notifications_list, anchor="nw"
        )
        self.notifications_list.bind(
            "<Configure>", lambda event: self.notifications_canvas.configure(
                scrollregion=self.notifications_canvas.bbox("all")
            )
        )
        self.notifications_canvas.bind(
            "<Configure>", lambda event: self.notifications_canvas.itemconfigure(
                self.notifications_window, width=event.width
            )
        )
        self.notifications_pane.grid_remove()
        self.right_pane.grid_remove()
        self._draw_right_sidebar_toggle()
        self._apply_panel_sizes()

        self._refresh_system_status()
        self._update_clock()
        hour = time.localtime().tm_hour
        time_greeting = "Good morning" if hour < 12 else "Good afternoon" if hour < 18 else "Good evening"
        greetings = [
            f"{time_greeting}, {user_name}. Ready when you are.",
            f"Online and standing by, {user_name}. What shall we tackle?",
            f"Systems are up, {user_name}. What’s first?",
            f"At your service, {user_name}. Let’s make today interesting.",
            f"Welcome back, {user_name}. I’m here whenever you need me.",
        ]
        greeting_path = Path.home() / ".jarvis" / "last_startup_greeting.txt"
        try:
            last_greeting = greeting_path.read_text(encoding="utf-8")
        except OSError:
            last_greeting = ""
        startup_msg = random.choice([greeting for greeting in greetings if greeting != last_greeting])
        try:
            greeting_path.parent.mkdir(parents=True, exist_ok=True)
            greeting_path.write_text(startup_msg, encoding="utf-8")
        except OSError:
            logger.debug("Could not save the last startup greeting", exc_info=True)
        self._log_entry("J.A.R.V.I.S.", startup_msg)
        if self.voice_pipeline.audio_error:
            self._log_entry("System", f"Microphone unavailable: {self.voice_pipeline.audio_error}")
            self._update_status("MICROPHONE UNAVAILABLE", "#FF7B72", "#FF5F56")
        if not self.config_data.get("silent_mode", False):
            threading.Thread(target=speak_full, args=(startup_msg,), daemon=True).start()

    def _set_silent_mode(self):
        from jarvis.config import save_config
        self.config_data["silent_mode"] = bool(self.silent_mode_var.get())
        save_config(self.config_data)
        if self.config_data["silent_mode"]:
            from jarvis.speaker import stop_speaking
            stop_speaking()

    def _update_microphone_button(self):
        if hasattr(self, "btn_mic_mute"):
            self.btn_mic_mute.configure(
                text="Unmute mic" if self.microphone_muted else "Mute mic",
                fg="#FFB140" if self.microphone_muted else "#71D5E3",
            )

    def _toggle_microphone_mute(self):
        from jarvis.config import save_config

        self.microphone_muted = not self.microphone_muted
        self.config_data["microphone_muted"] = self.microphone_muted
        save_config(self.config_data)
        self._update_microphone_button()
        if self.microphone_muted:
            self.voice_pipeline.stop_ambient()
            self.voice_pipeline.stop()
            self.ctrl_held = False
            self.voice_session_active = False
            self.ambient_voice_active = False
            self._update_status("MICROPHONE MUTED", "#FFB140", "#FFB140")
            self.voice_mode_label.configure(text="◉  MICROPHONE MUTED")
            return

        if not self.config_data.get("device_permissions", {}).get("microphone", True):
            self._update_status("MICROPHONE ACCESS OFF · ENABLE IN SETTINGS", "#FFB140", "#FFB140")
            self.voice_mode_label.configure(text="◉  MICROPHONE ACCESS OFF")
            return
        self.voice_pipeline.start()
        self._start_ambient_voice()

    def _mark_user_activity(self):
        self._last_user_activity_at = time.monotonic()
        self._last_idle_checkin_at = None

    def _check_idle_conversation(self):
        if self.is_shutting_down:
            return
        self.config_data = load_config()
        quiet_for = time.monotonic() - self._last_user_activity_at
        now = time.monotonic()
        try:
            from jarvis.speaker import is_speaking
            assistant_is_speaking = is_speaking()
        except Exception:
            assistant_is_speaking = False
        if (
            self.config_data.get("idle_checkins_enabled", True)
            and quiet_for >= 600
            and (self._last_idle_checkin_at is None or now - self._last_idle_checkin_at >= 600)
            and not self.processing_lock
            and not assistant_is_speaking
        ):
            self._last_idle_checkin_at = now
            checkins = [
                "Quiet stretch, sir. Want a quick laugh, a curious fact, or a hand with something?",
                "Sir, I can offer a tiny brain break: tell me a topic and I’ll find an interesting angle.",
                "Still here, sir. Shall I share something surprising, or let you get back to it?",
                "A little pause in the action, sir. Need a hand, or should I bring you a fun fact?",
            ]
            checkin_path = Path.home() / ".jarvis" / "last_idle_checkin.txt"
            try:
                previous_checkin = checkin_path.read_text(encoding="utf-8")
            except OSError:
                previous_checkin = ""
            message = random.choice([text for text in checkins if text != previous_checkin])
            try:
                checkin_path.parent.mkdir(parents=True, exist_ok=True)
                checkin_path.write_text(message, encoding="utf-8")
            except OSError:
                logger.debug("Could not save the last idle check-in", exc_info=True)
            self._log_entry("J.A.R.V.I.S.", message)
            if not self.config_data.get("silent_mode", False):
                threading.Thread(target=speak_full, args=(message,), daemon=True).start()
        self.root.after(5000, self._check_idle_conversation)

    def _interrupt_response(self):
        self._speech_interrupted = True
        stop_generation = getattr(self.brain, "interrupt", None)
        if stop_generation:
            stop_generation()
        try:
            from jarvis.speaker import stop_speaking
            stop_speaking()
        except Exception:
            pass
        stop_pipeline_speech = getattr(self.voice_pipeline, "stop_speech", None)
        if stop_pipeline_speech:
            stop_pipeline_speech()
        self._update_status("RESPONSE STOPPED", "#FF938B", "#FF5F56")
        self.btn_interrupt.configure(state="disabled")

    def _response_started(self, request=None):
        self._speech_interrupted = False
        self.processing_lock = True
        self.lbl_header_status.configure(text="●  WORKING", fg="#FFB140")
        self.btn_interrupt.configure(state="normal")
        self._update_status("THINKING…", "#FFA800", "#FFA800")
        if request and hasattr(self, "lbl_task_hint"):
            self.lbl_task_hint.configure(text=" ".join(request.split())[:100])

    def _response_finished(self, reply=""):
        self.processing_lock = False
        if reply.startswith(("I couldn't", "I can't", "I don’t have", "I don't have")):
            label, color = "●  REQUEST FAILED", "#FF7B72"
        elif reply.startswith("Task saved, sir."):
            label, color = "●  TASK SAVED", "#45D6AF"
        elif reply.startswith(("Please ", "What ", "Which ", "Say ‘confirm", "Say 'confirm")):
            label, color = "●  NEEDS YOUR INPUT", "#FFB140"
        else:
            label, color = "●  RESPONSE READY", "#45D6AF"
        self.lbl_header_status.configure(text=label, fg=color)
        # Keep Stop available while buffered speech is playing.
        accent = self.config_data.get("hud_accent_color", "#5CE1E6")
        status = "VOICE ACTIVE · SPEAK ANYTIME" if self.voice_session_active else "READY"
        self._update_status(status, accent, "#344654")
        if reply and hasattr(self, "lbl_task_hint"):
            self.lbl_task_hint.configure(text=label.removeprefix("●  ").capitalize())

    def _on_ambient_wake(self):
        """Interrupt current speech as soon as the local wake word is heard."""
        self._mark_user_activity()
        self.voice_session_active = True
        self._speech_interrupted = True
        try:
            from jarvis.speaker import stop_speaking
            stop_speaking()
            self.voice_pipeline.stop_speech()
        except Exception:
            logger.exception("Could not interrupt speech on wake word")

        # Give a quiet, immediate audible cue that the request window is open.
        chime_path = Path("/System/Library/Sounds/Tink.aiff")
        if chime_path.is_file():
            threading.Thread(
                target=lambda: subprocess.run(
                    ["afplay", str(chime_path)],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    check=False,
                ),
                name="jarvis-listening-chime",
                daemon=True,
            ).start()

        def update_status():
            if not self.is_shutting_down:
                self._ambient_activity_generation += 1
                generation = self._ambient_activity_generation
                self.ambient_voice_active = True
                self._update_status("LISTENING · SAY YOUR REQUEST", "#FF5F56", "#FF5F56")
                self.root.after(300, lambda: self._clear_wake_animation(generation))
        self.root.after(0, update_status)

    def _clear_wake_animation(self, generation):
        if generation == self._ambient_activity_generation and not self.is_shutting_down:
            self.ambient_voice_active = False

    def _on_ambient_ready(self):
        def update_ready():
            if self.is_shutting_down:
                return
            if self.microphone_muted:
                return
            self._update_status("VOICE READY · SAY JARVIS ONCE", "#5CE1E6", "#344654")
            if hasattr(self, "voice_mode_label"):
                self.voice_mode_label.configure(text="◉  SAY JARVIS ONCE")
        self.root.after(0, update_ready)

    def _start_ambient_voice(self):
        if self.microphone_muted:
            self.voice_mode_label.configure(text="◉  MICROPHONE MUTED")
            return
        if not self.voice_pipeline._running:
            self._update_status("MICROPHONE ACCESS NEEDED", "#FFB140", "#FFB140")
            if hasattr(self, "voice_mode_label"):
                self.voice_mode_label.configure(text="◉  MICROPHONE ACCESS NEEDED")
            return
        try:
            self.voice_pipeline.start_ambient(
                on_transcript=self._on_ambient_transcript,
                on_wake=self._on_ambient_wake,
                on_speech_activity=self._on_ambient_speech_activity,
                on_ready=self._on_ambient_ready,
            )
        except Exception:
            logger.exception("Could not enable ambient voice")

    def _on_ambient_speech_activity(self, active):
        def update_activity():
            if self.is_shutting_down:
                return
            if active:
                self._mark_user_activity()
            self._ambient_activity_generation += 1
            self.ambient_voice_active = bool(active)
            if active:
                self._update_status("LISTENING · SPEAK YOUR REQUEST", "#FF5F56", "#FF5F56")
        self.root.after(0, update_activity)

    def _on_ambient_transcript(self, transcript):
        """Pass an automatically endpointed ambient request to the normal chat path."""
        def submit():
            if self.is_shutting_down or self.microphone_muted or not transcript.strip():
                return
            self._mark_user_activity()
            normalized = " ".join(transcript.lower().strip().rstrip(".!?").split())
            if normalized in {"stop", "cancel", "cancel that", "stop talking", "be quiet"}:
                self._interrupt_response()
                return
            self.ent_input.delete(0, tk.END)
            self.ent_input.insert(0, transcript.strip())
            self._send_text_command()
        self.root.after(0, submit)

    def _build_dashboard_right(self, accent):
        self.dashboard_right.columnconfigure(0, weight=1)
        self.dashboard_sections = {}

        specs_card, specs = self._dashboard_card(self.dashboard_right, "SYSTEM SPECS", "system")
        specs_card.pack(fill="x", pady=(0, 10))
        self.spec_labels = {}
        for key, icon, label, value in self._get_system_specs():
            self.spec_labels[key] = self._dashboard_info_row(specs, icon, label, value)

        actions_card, actions = self._dashboard_card(self.dashboard_right, "QUICK ACTIONS", "quick")
        actions_card.pack(fill="x", pady=(0, 10))
        action_grid = tk.Frame(actions, bg="#111923")
        action_grid.pack(fill="x", padx=8, pady=(0, 2))
        for column in (0, 1):
            action_grid.columnconfigure(column, weight=1, uniform="quick")
        for index, (icon, label, command) in enumerate((
            ("settings", "Open Settings", self._open_settings_dialog),
            ("camera", "Take Screenshot", self._capture_screen_action),
            ("terminal", "Open Terminal", self._open_terminal),
            ("browser", "Open Browser", self._open_browser),
        )):
            button = self._action_button(action_grid, icon, label, command)
            button.grid(row=index // 2, column=index % 2, sticky="ew", padx=4, pady=4)

        task_card, task = self._dashboard_card(self.dashboard_right, "CURRENT TASK", "voice")
        task_card.pack(fill="x", pady=(0, 10))
        task_content = tk.Frame(task, bg="#111923")
        task_content.pack(fill="x", padx=5, pady=(0, 2))
        self.task_ring = tk.Canvas(task_content, width=56, height=56, bg="#111923", highlightthickness=0)
        self.task_ring.pack(side="left", padx=(0, 12))
        self.task_ring.create_oval(5, 5, 51, 51, outline="#12415C", width=4)
        self.task_ring.create_arc(5, 5, 51, 51, start=35, extent=235, style="arc", outline="#28B9E8", width=4)
        task_text = tk.Frame(task_content, bg="#111923")
        task_text.pack(side="left", fill="x", expand=True)
        self.lbl_task_state = tk.Label(task_text, text="Waiting for your voice…",
                                       font=("Helvetica Neue", 10, "bold"), fg="#4EC5ED",
                                       bg="#111923", anchor="w")
        self.lbl_task_state.pack(fill="x", pady=(7, 2))
        self.lbl_task_hint = tk.Label(task_text, text="Say Jarvis or Hey Jarvis to talk",
                                      font=("Helvetica Neue", 8), fg="#7E9CAD",
                                      bg="#111923", anchor="w", wraplength=230, justify="left")
        self.lbl_task_hint.pack(fill="x")

        voice_card, voice = self._dashboard_card(self.dashboard_right, "VOICE SETTINGS", "voice")
        voice_card.pack(fill="x", pady=(0, 10))
        self.voice_setting_labels = {}
        for key, icon, label, value in (
            ("stt", "voice", "STT Model", "tiny.en"),
            ("tts", "audio", "TTS Backend", "Gradium + Piper backup"),
            ("input", "channels", "Voice Input", "Say Jarvis or Hey Jarvis"),
            ("vad", "system", "Voice Activity", "Silence detection enabled"),
        ):
            self.voice_setting_labels[key] = self._dashboard_info_row(voice, icon, label, value)
        settings_link = self._rounded_panel(voice, "#1A2733", "#2A3A48", cursor="hand2")
        settings_link.pack(fill="x", padx=2, pady=(5, 2))
        tk.Label(settings_link, text="Open Settings", font=("Helvetica Neue", 8, "bold"),
                 fg="#9ACCDD", bg="#1A2733", padx=10, pady=6, cursor="hand2").pack(side="left")
        tk.Label(settings_link, text="›", font=("Helvetica Neue", 15), fg="#56C8E8",
                 bg="#1A2733", padx=9, cursor="hand2").pack(side="right")
        for widget in tuple(settings_link.winfo_children()) + (settings_link,):
            widget.bind("<ButtonRelease-1>", lambda event: self._open_settings_dialog())

        footer = self._rounded_panel(self.dashboard_right, "#111923", "#2A3A48")
        footer.pack(fill="x")
        footer_row = tk.Frame(footer, bg="#111923")
        footer_row.pack(fill="x", padx=12, pady=12)
        self._draw_icon_in(footer_row, "system", accent, 27)
        tk.Label(footer_row, text="Innovation. Intelligence.\nFor a better tomorrow.",
                 font=("Helvetica Neue", 9, "bold"), fg="#54C8E1", bg="#111923",
                 justify="left").pack(side="left", padx=(9, 0))

    def _dashboard_card(self, parent, title, icon):
        card = self._rounded_panel(parent, "#111923", "#2A3A48")
        header = tk.Frame(card, bg="#111923")
        header.pack(fill="x", padx=11, pady=(9, 4))
        self._draw_icon_in(header, icon, "#55C8DE", 19)
        tk.Label(header, text=title, font=("Helvetica Neue", 10, "bold"),
                 fg="#64D0E4", bg="#111923").pack(side="left", padx=(6, 0))
        toggle = tk.Button(header, text="▾", command=lambda name=title: self._toggle_dashboard_section(name),
                           font=("Helvetica Neue", 12, "bold"), bg="#111923", fg="#7FA7B8",
                           activebackground="#1A2733", activeforeground="#64D0E4",
                           relief="flat", bd=0, padx=8, pady=0, cursor="hand2")
        toggle.pack(side="right")
        content = tk.Frame(card, bg="#111923")
        content.pack(fill="x", padx=8, pady=(0, 9))
        self.dashboard_sections[title] = {"content": content, "toggle": toggle, "expanded": True}
        return card, content

    def _toggle_dashboard_section(self, title):
        section = self.dashboard_sections.get(title)
        if not section:
            return
        if section["expanded"]:
            section["content"].pack_forget()
            section["expanded"] = False
            section["toggle"].configure(text="▸")
        else:
            section["content"].pack(fill="x", padx=8, pady=(0, 9))
            section["expanded"] = True
            section["toggle"].configure(text="▾")

    def _dashboard_info_row(self, parent, icon, label, value):
        row = tk.Frame(parent, bg="#111923")
        row.pack(fill="x", padx=12, pady=4)
        self._draw_icon_in(row, icon, "#46B9D2", 19)
        tk.Label(row, text=label, font=("Helvetica Neue", 9), fg="#91ACB9",
                 bg="#111923", width=15, anchor="w").pack(side="left", padx=(5, 5))
        value_label = tk.Label(row, text=value, font=("Helvetica Neue", 9), fg="#BCD4DE",
                               bg="#111923", anchor="e")
        value_label.pack(side="right", fill="x", expand=True)
        return value_label

    def _get_system_specs(self):
        system = platform.system()
        version = platform.mac_ver()[0] if system == "Darwin" else platform.release()
        os_name = f"macOS {version}" if system == "Darwin" and version else f"{system} {version}"
        cpu = ""
        if system == "Darwin":
            try:
                cpu = subprocess.run(["sysctl", "-n", "machdep.cpu.brand_string"],
                                     capture_output=True, text=True, timeout=2).stdout.strip()
            except Exception:
                cpu = ""
        cpu = cpu or platform.processor().strip()
        if not cpu or cpu.lower() in ("arm", "arm64", "x86_64"):
            cpu = f"{platform.machine()} · {os.cpu_count() or '?'} cores"
        try:
            if system == "Darwin":
                raw_memory = subprocess.run(["sysctl", "-n", "hw.memsize"], capture_output=True,
                                            text=True, timeout=2).stdout.strip()
                memory = f"{int(raw_memory) // (1024 ** 3)} GB" if raw_memory.isdigit() else "Available"
            else:
                memory = "Available"
            disk = shutil.disk_usage(Path.home())
            storage = f"{disk.used // (1024 ** 3)} / {disk.total // (1024 ** 3)} GB"
        except Exception:
            memory, storage = "Available", "Available"
        try:
            api_ready = bool(getattr(self.brain, "_get_api_key", lambda: "")())
        except Exception:
            api_ready = False
        return [
            ("os", "system", "OS", os_name),
            ("cpu", "model", "Processor", cpu),
            ("memory", "memory", "Memory", memory),
            ("storage", "disk", "Storage", storage),
            ("network", "browser", "API Status", "API ready" if api_ready else "API key needed"),
        ]

    def _draw_icon_in(self, parent, icon, color, size=20):
        canvas = tk.Canvas(parent, width=size, height=size, bg=parent.cget("bg"), highlightthickness=0)
        canvas.pack(side="left")
        self._draw_ui_icon(canvas, icon, color)
        return canvas

    def _rounded_panel(self, parent, fill, border="#2A3A48", **kwargs):
        outer_bg = parent.cget("bg")
        panel = tk.Frame(parent, bg=outer_bg, bd=0, highlightthickness=0, **kwargs)
        backdrop = tk.Canvas(panel, bg=outer_bg, bd=0, highlightthickness=0)
        backdrop.place(x=0, y=0, relwidth=1, relheight=1)
        panel._rounded_backdrop = backdrop
        panel._rounded_fill = fill
        panel._rounded_border = border

        def redraw(event=None):
            width, height = max(1, panel.winfo_width()), max(1, panel.winfo_height())
            radius = max(1, min(15, width / 10, height / 3))
            radius = min(radius, width / 3, height / 3)
            points = (radius, 1, width-radius, 1, width-1, radius,
                      width-1, height-radius, width-radius, height-1,
                      radius, height-1, 1, height-radius, 1, radius)
            backdrop.delete("all")
            backdrop.create_polygon(*points, smooth=True, splinesteps=24,
                                    fill=panel._rounded_fill, outline=panel._rounded_border, width=1.2)

        panel._redraw_rounded = redraw
        panel.bind("<Configure>", redraw)
        return panel

    @staticmethod
    def _set_rounded_panel_style(panel, fill=None, border=None):
        if fill is not None:
            panel._rounded_fill = fill
        if border is not None:
            panel._rounded_border = border
        panel._redraw_rounded()

    def _draw_theme_wave(self):
        if not hasattr(self, "theme_wave"):
            return
        self.theme_wave.delete("all")
        width = max(80, self.theme_wave.winfo_width())
        height = 24
        points = []
        for x in range(0, width, 3):
            amp = 4 + 7 * (0.5 + 0.5 * math.sin(x * 0.035))
            points.extend((x, height / 2 + math.sin(x * 0.16) * amp))
        if len(points) >= 4:
            self.theme_wave.create_line(*points, fill="#20B6E3", width=1.5, smooth=True)

    def _toggle_theme(self):
        if self._theme_process and self._theme_process.poll() is None:
            self._theme_process.terminate()
            self._theme_process = None
            self._theme_playing = False
            self.btn_theme_play.configure(text="▶  PLAY THEME")
            return
        theme_path = Path(__file__).resolve().parent.parent / "jarvis_hud.mp3"
        if not theme_path.is_file():
            self._log_entry("System", "Custom Jarvis theme audio is unavailable.")
            return
        try:
            self._theme_process = subprocess.Popen(["afplay", str(theme_path)])
            self._theme_playing = True
            self.btn_theme_play.configure(text="Ⅱ  STOP THEME")
        except Exception as exc:
            self._log_entry("System", f"Could not play theme audio: {exc}")

    def _clear_activity(self):
        self.txt_activity.configure(state="normal")
        self.txt_activity.delete("1.0", tk.END)
        self.txt_activity.configure(state="disabled")

    def _show_dashboard(self):
        self._set_active_nav("home")
        self.last_right_panel = "dashboard_right"
        self.right_pane.grid_remove()
        self.notifications_pane.grid_remove()
        if self.dashboard_sidebar_open:
            self.dashboard_right.grid(row=0, column=3, sticky="nsew")
        else:
            self.dashboard_right.grid_remove()
        self._apply_panel_sizes()

    def _show_conversation(self):
        self._set_active_nav("chat")
        self.last_right_panel = "right_pane"
        self.dashboard_right.grid_remove()
        self.notifications_pane.grid_remove()
        self.dashboard_sidebar_open = True
        self.right_pane.grid(row=0, column=3, sticky="nsew")
        self._draw_right_sidebar_toggle()
        self._apply_panel_sizes()
        self._focus_conversation()

    def _load_chat_threads(self):
        path = os.path.expanduser("~/.jarvis/chat_threads.json")
        try:
            with open(path, "r", encoding="utf-8") as threads_file:
                data = json.load(threads_file)
            threads = data.get("threads", [])
            active = data.get("active", "")
            if threads and any(thread.get("id") == active for thread in threads):
                return threads, active
        except (OSError, ValueError, TypeError):
            pass
        config = load_config()
        persona = "irl" if config.get("assistant_persona") == "irl" else "mcu"
        thread = {"id": "main", "title": "Main chat", "persona": persona}
        return [thread], thread["id"]

    def _save_chat_threads(self):
        path = os.path.expanduser("~/.jarvis/chat_threads.json")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as threads_file:
            json.dump({"threads": self.chat_threads, "active": self.active_chat_id}, threads_file, indent=2)
        os.chmod(path, 0o600)

    def _refresh_chat_controls(self):
        thread = next((item for item in self.chat_threads if item["id"] == self.active_chat_id), self.chat_threads[0])
        self.chat_selector.configure(values=[item["title"] for item in self.chat_threads])
        self.chat_var.set(thread["title"])
        self.persona_var.set("IRL" if thread.get("persona") == "irl" else "MCU")

    def _activate_chat(self, thread):
        self.active_chat_id = thread["id"]
        config = load_config()
        config["assistant_persona"] = thread.get("persona", "mcu")
        from jarvis.config import save_config
        save_config(config)
        self.brain.set_chat_context(self.active_chat_id)
        self.config_data = config
        self._save_chat_threads()
        self._refresh_chat_controls()
        self.txt_console.configure(state="normal")
        self.txt_console.delete("1.0", tk.END)
        for entry in self.brain.conversation_history:
            speaker = "J.A.R.V.I.S." if entry.get("role") == "assistant" else config.get("user_name", "You")
            self._log_entry(speaker, entry.get("content", ""))
        self._focus_conversation()

    def _on_chat_selected(self, event=None):
        title = self.chat_var.get()
        thread = next((item for item in self.chat_threads if item["title"] == title), None)
        if thread:
            self._activate_chat(thread)

    def _on_chat_persona_selected(self, event=None):
        thread = next(item for item in self.chat_threads if item["id"] == self.active_chat_id)
        thread["persona"] = self.persona_var.get().casefold()
        self._activate_chat(thread)

    def _new_chat(self):
        persona = self.persona_var.get().casefold()
        thread = {"id": uuid.uuid4().hex, "title": f"Chat {len(self.chat_threads) + 1}", "persona": persona}
        self.chat_threads.append(thread)
        self._activate_chat(thread)

    def _show_email_notifications(self):
        self._set_active_nav("notifications")
        self.last_right_panel = "notifications_pane"
        self.right_pane.grid_remove()
        self.dashboard_right.grid_remove()
        self.dashboard_sidebar_open = True
        self.notifications_pane.grid(row=0, column=3, sticky="nsew")
        self._draw_right_sidebar_toggle()
        self._apply_panel_sizes()
        self._refresh_email_notifications()

    def _refresh_email_notifications(self):
        if self.email_notifications_loading:
            return
        from jarvis.mail import has_gmail_token
        if not has_gmail_token():
            self._render_email_notifications([], "Gmail is not connected. Click Connect Gmail to authorize access.")
            return
        self.email_notifications_next_page = None
        self.email_notifications_count = 0
        self.btn_notifications_refresh.configure(state="disabled")
        self.lbl_notifications_count.configure(text="Checking Gmail…")
        self._load_email_notification_page(reset=True)

    def _load_email_notification_page(self, reset=False):
        if self.email_notifications_loading:
            return
        if not reset and not self.email_notifications_next_page:
            return
        self.email_notifications_loading = True
        self.btn_notifications_refresh.configure(state="disabled")
        if not reset and hasattr(self, "btn_notifications_more"):
            self.btn_notifications_more.configure(state="disabled", text="Loading…")
        page_token = None if reset else self.email_notifications_next_page

        def fetch():
            try:
                from jarvis.mail import clean_snippet, get_gmail_service
                service = get_gmail_service()
                if not service:
                    raise RuntimeError("Gmail is not connected. Click Connect Gmail to authorize access.")
                list_options = {"userId": "me", "q": "is:unread", "maxResults": 25}
                if page_token:
                    list_options["pageToken"] = page_token
                result = service.users().messages().list(**list_options).execute()
                emails = []
                for message in result.get("messages", []):
                    detail = service.users().messages().get(
                        userId="me", id=message["id"], format="metadata"
                    ).execute()
                    headers = {
                        header.get("name", "").casefold(): header.get("value", "")
                        for header in detail.get("payload", {}).get("headers", [])
                    }
                    sender = headers.get("from", "Unknown sender").split("<")[0].strip().replace('"', "")
                    emails.append({
                        "sender": sender or "Unknown sender",
                        "subject": headers.get("subject", "").strip() or "No subject",
                        "date": headers.get("date", ""),
                        "snippet": clean_snippet(detail.get("snippet", "")),
                    })
                next_page = result.get("nextPageToken")
                error = None
            except Exception as exc:
                logger.exception("Could not load Gmail notifications")
                emails, next_page = [], None
                error = str(exc) if "not connected" in str(exc).casefold() else "Unable to access Gmail. Check the connection and try again."
            try:
                self.root.after(0, lambda: self._render_email_notifications(
                    emails, error, reset=reset, next_page=next_page
                ))
            except tk.TclError:
                pass

        threading.Thread(target=fetch, daemon=True).start()

    def _load_more_email_notifications(self):
        self._load_email_notification_page()

    def _connect_gmail(self):
        self.btn_gmail_connect.configure(state="disabled")
        self.lbl_notifications_count.configure(text="Opening Google sign-in…")

        def connect():
            try:
                from jarvis.mail import connect_gmail
                account, error = connect_gmail()
            except Exception:
                logger.exception("Could not connect Gmail")
                account, error = None, "Unable to connect Gmail. Check the OAuth setup and try again."
            try:
                self.root.after(0, lambda: self._on_gmail_connected(account, error))
            except tk.TclError:
                pass

        threading.Thread(target=connect, daemon=True).start()

    def _on_gmail_connected(self, account, error):
        self.btn_gmail_connect.configure(state="normal", text="Reconnect" if account else "Connect Gmail")
        if error:
            self._render_email_notifications([], error)
            return
        self.lbl_notifications_count.configure(text="Connected")
        self._refresh_email_notifications()

    def _render_email_notifications(self, emails, error=None, reset=True, next_page=None):
        self.gmail_status = ("Unavailable · reconnect Gmail and try again" if error else "Connected")
        self.email_notifications_loading = False
        self.btn_notifications_refresh.configure(state="normal")
        if reset:
            self.email_notifications_next_page = None
            for child in self.notifications_list.winfo_children():
                child.destroy()
            self.email_notifications_count = 0
        elif hasattr(self, "btn_notifications_more"):
            self.btn_notifications_more.destroy()

        if error:
            self.btn_gmail_connect.configure(text="Connect Gmail" if "not connected" in error.casefold() else "Reconnect")
            self.lbl_notifications_count.configure(text="Not connected" if "not connected" in error.casefold() else "Unavailable")
            message = "Click Connect Gmail to authorize mail access." if "not connected" in error.casefold() else error
            if not reset and self.email_notifications_count:
                message = "Couldn't load more emails. Try again."
            tk.Label(self.notifications_list, text=message, justify="left", wraplength=300,
                     font=("Helvetica Neue", 10), fg="#A8C9D8", bg="#111923",
                     padx=14, pady=18).pack(fill="x", anchor="w")
            if not reset and self.email_notifications_count:
                self.btn_notifications_more = tk.Button(
                    self.notifications_list, text="Try again", command=self._load_more_email_notifications,
                    font=("Helvetica Neue", 9, "bold"), bg="#151F2A", fg="#59CFE0",
                    activebackground="#1A2733", activeforeground="#FFFFFF",
                    relief="flat", bd=0, padx=10, pady=6, cursor="hand2"
                )
                self.btn_notifications_more.pack(pady=(0, 12))
            self._bind_notification_scrolling(self.notifications_list)
            return

        self.email_notifications_next_page = next_page
        self.email_notifications_count += len(emails)
        count = self.email_notifications_count
        self.btn_gmail_connect.configure(text="Reconnect")
        self.lbl_notifications_count.configure(
            text=f"{count} loaded" if next_page else f"{count} unread" if count else "Up to date"
        )
        if not count:
            tk.Label(self.notifications_list, text="You're all caught up.",
                     font=("Helvetica Neue", 10), fg="#8BA8B6", bg="#111923",
                     padx=14, pady=18).pack(fill="x", anchor="w")
            self._bind_notification_scrolling(self.notifications_list)
            return

        for email in emails:
            row = tk.Frame(self.notifications_list, bg="#111923")
            row.pack(fill="x", padx=13, pady=(10, 0))
            row.columnconfigure(0, weight=1)
            sender_line = tk.Frame(row, bg="#111923")
            sender_line.grid(row=0, column=0, sticky="ew")
            tk.Label(sender_line, text=email["sender"], font=("Helvetica Neue", 9, "bold"),
                     fg="#6DD8E8", bg="#111923", anchor="w", wraplength=220,
                     justify="left").pack(side="left", fill="x", expand=True)
            tk.Label(sender_line, text=email["date"], font=("Helvetica Neue", 8),
                     fg="#718895", bg="#111923", anchor="e", wraplength=120,
                     justify="right").pack(side="right", padx=(6, 0))
            tk.Label(row, text=email["subject"], font=("Helvetica Neue", 10, "bold"),
                     fg="#E1EEF3", bg="#111923", anchor="w", wraplength=310,
                     justify="left").grid(row=1, column=0, sticky="ew", pady=(4, 2))
            tk.Label(row, text=email["snippet"], font=("Helvetica Neue", 9),
                     fg="#9BB2BE", bg="#111923", anchor="w", wraplength=310,
                     justify="left").grid(row=2, column=0, sticky="ew")
            tk.Frame(self.notifications_list, bg="#24313C", height=1).pack(fill="x", padx=13, pady=(10, 0))
        if next_page:
            self.btn_notifications_more = tk.Button(
                self.notifications_list, text="Load more", command=self._load_more_email_notifications,
                font=("Helvetica Neue", 9, "bold"), bg="#151F2A", fg="#59CFE0",
                activebackground="#1A2733", activeforeground="#FFFFFF",
                relief="flat", bd=0, padx=12, pady=7, cursor="hand2"
            )
            self.btn_notifications_more.pack(pady=(9, 13))
        self._bind_notification_scrolling(self.notifications_list)

    def _bind_notification_scrolling(self, widget):
        for sequence in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
            widget.bind(sequence, self._on_notification_mousewheel, add="+")
        for child in widget.winfo_children():
            self._bind_notification_scrolling(child)

    def _on_notification_mousewheel(self, event):
        if self.notifications_pane.winfo_manager() != "grid":
            return
        if getattr(event, "num", None) == 4:
            amount = -3
        elif getattr(event, "num", None) == 5:
            amount = 3
        elif platform.system() == "Darwin":
            amount = -1 if event.delta > 0 else 1
        else:
            amount = int(-event.delta / 120) or (-1 if event.delta > 0 else 1)
        self.notifications_canvas.yview_scroll(amount, "units")
        return "break"

    def _set_active_nav(self, active_icon):
        self.active_nav_icon = active_icon
        for icon, widgets in getattr(self, "nav_items", {}).items():
            selected = icon == active_icon
            background = "#202D39" if selected else "#121B25"
            item, indicator, content, icon_canvas, label_widget = widgets
            self._set_rounded_panel_style(item, fill=background,
                                          border="#344654" if selected else background)
            indicator.configure(bg=self.config_data.get("hud_accent_color", "#5CE1E6") if selected else background)
            content.configure(bg=background)
            icon_canvas.configure(bg=background)
            self._draw_ui_icon(icon_canvas, icon,
                               self.config_data.get("hud_accent_color", "#5CE1E6") if selected else "#84A7B8")
            label_widget.configure(bg=background, fg="#D9F4F8" if selected else "#89A8B8",
                                   font=("Helvetica Neue", 10, "bold" if selected else "normal"))

    def _open_browser(self):
        webbrowser.open("https://www.google.com")

    def _open_apps_folder(self):
        try:
            subprocess.Popen(["open", "/Applications"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except Exception as exc:
            self._log_entry("System", f"Could not open Applications: {exc}")

    def _open_terminal(self):
        try:
            subprocess.Popen(["open", "-a", "Terminal"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except Exception as exc:
            self._log_entry("System", f"Could not open Terminal: {exc}")

    def _capture_screen_action(self):
        try:
            from jarvis.vision import capture_screen
            saved_path = capture_screen()
            if saved_path:
                self._log_entry("System", f"Screenshot saved to {saved_path}")
            else:
                self._log_entry("System", "Screenshot could not be captured.")
        except Exception as exc:
            self._log_entry("System", f"Screenshot failed: {exc}")

    def _on_chat_mousewheel(self, event):
        if getattr(event, "num", None) == 4:
            amount = -3
        elif getattr(event, "num", None) == 5:
            amount = 3
        else:
            delta = getattr(event, "delta", 0)
            if not delta:
                return "break"
            if platform.system() == "Darwin":
                amount = -1 if delta > 0 else 1
            else:
                amount = -3 * int(delta / 120) if abs(delta) >= 120 else (-1 if delta > 0 else 1)
        self.txt_console.yview_scroll(amount, "units")
        return "break"

    def _log_entry(self, speaker, message):
        if self.widget_chat and self.widget_chat.winfo_exists() and self.widget_append:
            self.widget_append("Jarvis" if speaker.startswith("J.A.R.V.I.S.") else speaker, message)
        if speaker.startswith("J.A.R.V.I.S."):
            self.txt_console.insert(tk.END, f"{speaker} > ", "jarvis_tag")
        else:
            self.txt_console.insert(tk.END, f"{speaker} > ", "user_tag")
        
        self.txt_console.insert(tk.END, f"{message}\n\n", "body_text")
        self.txt_console.see(tk.END)
        if hasattr(self, "txt_activity"):
            short_message = " ".join(str(message).split())
            if len(short_message) > 58:
                short_message = short_message[:55].rstrip() + "…"
            self.txt_activity.configure(state="normal")
            self.txt_activity.insert(tk.END, f"{time.strftime('%H:%M')}   {short_message}\n")
            self.txt_activity.see(tk.END)
            line_count = int(self.txt_activity.index("end-1c").split(".")[0])
            if line_count > 7:
                self.txt_activity.delete("1.0", f"{line_count - 6}.0")
            self.txt_activity.configure(state="disabled")

    def _refresh_avatar_badge(self):
        self.canvas_avatar.delete("all")
        accent = self.config_data.get("hud_accent_color", "#5CE1E6")
        path = self.config_data.get("avatar_path", "")

        if path and os.path.exists(path):
            try:
                img = Image.open(path).convert("RGBA").resize((34, 34), Image.Resampling.LANCZOS)
                mask = Image.new("L", (34, 34), 0)
                draw = ImageDraw.Draw(mask)
                draw.ellipse((0, 0, 34, 34), fill=255)
                
                circular_img = Image.new("RGBA", (34, 34), (0, 0, 0, 0))
                circular_img.paste(img, (0, 0), mask=mask)

                self.avatar_img_tk = ImageTk.PhotoImage(circular_img)
                self.canvas_avatar.create_image(19, 19, image=self.avatar_img_tk)
                self.canvas_avatar.create_oval(1, 1, 37, 37, outline=accent, width=1)
                return
            except Exception:
                pass

        self.canvas_avatar.create_oval(2, 2, 36, 36, outline=accent, width=1.5)
        self.canvas_avatar.create_oval(14, 8, 24, 18, outline="#C8EFF8", width=1.5)
        self.canvas_avatar.create_arc(8, 15, 30, 35, start=35, extent=110,
                                     style="arc", outline="#C8EFF8", width=1.5)

    def _draw_hologram_globe(self):
        canvas = self.globe_canvas
        canvas.delete("all")
        color = "#1599D7"
        glow = "#41C8F2"
        canvas.create_oval(38, 4, 154, 120, outline="#123F69", width=5)
        canvas.create_oval(41, 7, 151, 117, outline=glow, width=1.4)
        canvas.create_oval(62, 7, 130, 117, outline=color, width=1)
        canvas.create_oval(81, 7, 111, 117, outline="#126EA8", width=1)
        for y1, y2 in ((31, 93), (47, 77), (58, 66)):
            canvas.create_oval(42, y1, 150, y2, outline=color, width=1)
        canvas.create_line(22, 120, 174, 120, fill="#15517D", width=1)
        for rx, ry, width in ((52, 5, 2), (40, 7, 1)):
            canvas.create_oval(95-rx, 116-ry, 95+rx, 116+ry, outline=glow, width=width)
        for i in range(15):
            x = 25 + ((i * 47) % 150)
            y = 12 + ((i * 31) % 105)
            canvas.create_oval(x, y, x+2, y+2, fill="#2A9DDD", outline="")

    def _draw_hud(self):
        # Keep the familiar reactor animation intact; the surrounding dashboard
        # can change independently from this artwork.
        w, h = 500, 480
        scale = 2
        sw, sh = w * scale, h * scale
        img = Image.new("RGBA", (sw, sh), (3, 9, 18, 255))
        draw = ImageDraw.Draw(img)
        for x in range(0, sw, 120 * scale):
            draw.line((x, 0, x, sh), fill=(8, 28, 40, 255), width=scale)
        for y in range(0, sh, 120 * scale):
            draw.line((0, y, sw, y), fill=(8, 28, 40, 255), width=scale)
        cx, cy = sw // 2, sh // 2
        now = time.monotonic()
        pulse = 0.5 + 0.5 * math.sin(now * 2.8)
        boot_progress = min(1.0, (now - self._animation_started_at) / self._boot_duration)

        if self.ambient_voice_active:
            cyan_neon, cyan_glow, amber_gold = (255, 95, 86, 255), (255, 120, 110, 180), (255, 200, 50, 255)
        elif self.processing_lock:
            cyan_neon, cyan_glow, amber_gold = (255, 177, 64, 255), (255, 177, 64, 165), (255, 225, 140, 255)
        elif self.is_shutting_down:
            cyan_neon, cyan_glow, amber_gold = (255, 95, 86, 255), (255, 95, 86, 160), (255, 130, 80, 255)
        else:
            cyan_neon, cyan_glow, amber_gold = (92, 225, 230, 255), (64, 180, 220, 180), (255, 168, 0, 255)

        r_grid = 215 * scale
        for i in range(48):
            ang = math.radians(i * 7.5)
            x1, y1 = cx + (r_grid - 5 * scale) * math.cos(ang), cy + (r_grid - 5 * scale) * math.sin(ang)
            x2, y2 = cx + r_grid * math.cos(ang), cy + r_grid * math.sin(ang)
            draw.line([(x1, y1), (x2, y2)], fill=(12, 38, 52, 255), width=1 * scale)

        for i in range(24):
            ang = math.radians(i * 15 + self.angle_offset * 0.35)
            radius = (222 + 4 * math.sin(now * 1.8 + i)) * scale
            px, py = cx + radius * math.cos(ang), cy + radius * math.sin(ang)
            alpha = int(45 + 110 * (0.5 + 0.5 * math.sin(now * 2.0 + i * 0.8)))
            draw.ellipse((px - 2 * scale, py - 2 * scale, px + 2 * scale, py + 2 * scale),
                         fill=(92, 225, 230, alpha))

        r_bracket, w_bracket = 205 * scale, 10 * scale
        box_bracket = [cx - r_bracket, cy - r_bracket, cx + r_bracket, cy + r_bracket]
        for start_angle, end_angle in ((30, 120), (145, 215), (240, 330), (345, 380)):
            draw.arc(box_bracket, start=int(self.angle_offset + start_angle), end=int(self.angle_offset + end_angle),
                     fill=cyan_neon, width=w_bracket)

        r_band, w_band = 158 * scale, 18 * scale
        box_band = [cx - r_band, cy - r_band, cx + r_band, cy + r_band]
        draw.arc(box_band, start=int(self.angle_offset + 15), end=int(self.angle_offset + 160), fill=cyan_glow, width=w_band)
        draw.arc(box_band, start=int(self.angle_offset + 175), end=int(self.angle_offset + 355), fill=cyan_glow, width=w_band)
        sweep_angle = math.radians((self.angle_offset * 2.4) % 360)
        sweep_end = (cx + r_band * math.cos(sweep_angle), cy + r_band * math.sin(sweep_angle))
        draw.line([(cx, cy), sweep_end], fill=(92, 225, 230, 95), width=2 * scale)

        r_amber = 132 * scale
        box_amber = [cx - r_amber, cy - r_amber, cx + r_amber, cy + r_amber]
        draw.arc(box_amber, start=int(-self.angle_offset + 40), end=int(-self.angle_offset + 130),
                 fill=amber_gold, width=5 * scale)
        r_core = 94 * scale
        draw.ellipse([cx - r_core, cy - r_core, cx + r_core, cy + r_core], outline=cyan_neon, width=3 * scale)

        for ring in range(3):
            ring_radius = (66 + ring * 11 + 3 * math.sin(now * 3.2 - ring * 0.7)) * scale
            ring_alpha = int(65 + 80 * pulse - ring * 12)
            draw.ellipse([cx-ring_radius, cy-ring_radius, cx+ring_radius, cy+ring_radius],
                         outline=(92, 225, 230, ring_alpha), width=1 * scale)
        for node in range(4):
            node_angle = math.radians(self.angle_offset * (1.5 if node % 2 == 0 else -1.1) + node * 90)
            node_radius = (119 + 4 * math.sin(now * 2.4 + node)) * scale
            nx, ny = cx + node_radius * math.cos(node_angle), cy + node_radius * math.sin(node_angle)
            dot_r = (3 + 1.2 * pulse) * scale
            draw.ellipse((nx-dot_r, ny-dot_r, nx+dot_r, ny+dot_r), fill=amber_gold)
            draw.ellipse((nx-dot_r*2, ny-dot_r*2, nx+dot_r*2, ny+dot_r*2),
                         outline=(92, 225, 230, 120), width=1 * scale)

        if self.ambient_voice_active or self.processing_lock:
            listening = self.ambient_voice_active
            bar_color = "#FF5F56" if listening else "#FFB140"
            bar_count, bar_width, gap = 17, 4 * scale, 5 * scale
            total_width = bar_count * bar_width + (bar_count - 1) * gap
            start_x, base_y = cx - total_width // 2, cy + 52 * scale
            for bar in range(bar_count):
                height = (5 + int((0.5 + 0.5 * math.sin(now * 9 - bar * 0.72)) * 24)) * scale
                x = start_x + bar * (bar_width + gap)
                draw.rounded_rectangle((x, base_y-height//2, x+bar_width, base_y+height//2),
                                       radius=2 * scale, fill=bar_color)
            status_center_text = "LISTENING" if listening else "ANALYZING"
        else:
            status_center_text = "J . A . R . V . I . S ."
            status_color = "#FFFFFF"

        if boot_progress < 1.0 and not self.is_shutting_down:
            boot_box = [cx-222*scale, cy-222*scale, cx+222*scale, cy+222*scale]
            draw.arc(boot_box, start=-90, end=-90+int(360*boot_progress), fill=amber_gold, width=2*scale)
            status_center_text = f"SYSTEM BOOT  {int(boot_progress*100):02d}%"
            status_color = "#A6F4F7"
        elif self.ambient_voice_active:
            status_color = "#FF5F56"
        elif self.processing_lock:
            status_color = "#FFB140"

        final_img = img.resize((w, h), Image.Resampling.LANCZOS)
        self.reactor_img_tk = ImageTk.PhotoImage(final_img)
        self.canvas_reactor.delete("all")
        x_offset = max(0, (self.canvas_reactor.winfo_width() - w) // 2)
        y_offset = max(0, (self.canvas_reactor.winfo_height() - h) // 2)
        self.canvas_reactor.create_image(x_offset, y_offset, anchor="nw", image=self.reactor_img_tk)
        self.canvas_reactor.create_text(x_offset+w//2, y_offset+h//2, text=status_center_text, fill=status_color,
                                        font=("Courier", 12, "bold"))
        if self.canvas_reactor.winfo_width() >= 600:
            mic_x, mic_y = x_offset + 590, y_offset + 142
            listening = self.ambient_voice_active
            mic_color = "#FF6B66" if listening else "#FFB140" if self.processing_lock else "#37C7F1"
            self.canvas_reactor.create_oval(mic_x-36, mic_y-36, mic_x+36, mic_y+36,
                                             outline=mic_color, width=2)
            self.canvas_reactor.create_oval(mic_x-8, mic_y-18, mic_x+8, mic_y+8,
                                             outline=mic_color, width=3)
            self.canvas_reactor.create_arc(mic_x-14, mic_y-11, mic_x+14, mic_y+17,
                                            start=200, extent=140, style="arc",
                                            outline=mic_color, width=3)
            self.canvas_reactor.create_line(mic_x, mic_y+17, mic_x, mic_y+23,
                                             fill=mic_color, width=3)
            self.canvas_reactor.create_line(mic_x-8, mic_y+23, mic_x+8, mic_y+23,
                                             fill=mic_color, width=3)
            mic_state = "LISTENING" if listening else "ANALYZING" if self.processing_lock else "VOICE READY"
            self.canvas_reactor.create_text(mic_x, mic_y+53, text=mic_state,
                                             fill="#C7E3EF", font=("Helvetica Neue", 8, "bold"))
            for bar in range(13):
                bar_height = 5 + int(16 * (0.5 + 0.5 * math.sin(time.monotonic() * 7 - bar * 0.8)))
                bx = mic_x - 30 + bar * 5
                self.canvas_reactor.create_line(bx, mic_y+83-bar_height/2, bx, mic_y+83+bar_height/2,
                                                 fill=mic_color, width=2, capstyle="round")

    def _animate_reactor(self):
        if not self.is_shutting_down:
            speed = 3.5 if self.ambient_voice_active else 1.2
            self.angle_offset = (self.angle_offset + speed) % 360
            self._draw_hud()
            self._animate_status_pulse()
            if time.monotonic() - self._animation_started_at >= self._boot_duration and self._status_text.startswith("STARTING"):
                ready_text = "VOICE ACTIVE · SPEAK ANYTIME" if self.voice_session_active else "VOICE READY · SAY JARVIS ONCE"
                self._update_status(ready_text, "#5CE1E6", "#344654")
            # The reactor is a full-resolution Pillow render. A slower cadence
            # leaves the Tk event loop responsive to buttons and text input.
            self.after(120, self._animate_reactor)

    @staticmethod
    def _blend_hex(first, second, amount):
        amount = max(0.0, min(1.0, amount))
        a = tuple(int(first[i:i + 2], 16) for i in (1, 3, 5))
        b = tuple(int(second[i:i + 2], 16) for i in (1, 3, 5))
        mixed = tuple(round(x + (y - x) * amount) for x, y in zip(a, b))
        return "#%02x%02x%02x" % mixed

    def _animate_status_pulse(self):
        text = self._status_text.upper()
        if any(word in text for word in ("LISTENING", "TRANSCRIBING", "THINKING", "SHUTTING")):
            pulse = 0.5 + 0.5 * math.sin(time.monotonic() * 6.0)
            fg = self._blend_hex(self._status_fg, "#FFFFFF", 0.12 + 0.25 * pulse)
            self.lbl_status_pill.configure(fg=fg)
        else:
            self.lbl_status_pill.configure(fg=self._status_fg)

    def _draw_ui_icon(self, canvas, name, color):
        """Draw crisp, consistent line icons for the chrome around the reactor."""
        canvas.delete("all")
        width = int(canvas.cget("width"))
        height = int(canvas.cget("height"))
        cx, cy = width / 2, height / 2
        stroke = max(1.7, width / 18)
        if name == "home":
            canvas.create_line(cx-10, cy-1, cx, cy-10, cx+10, cy-1,
                               fill=color, width=stroke, capstyle="round", joinstyle="round")
            canvas.create_line(cx-7, cy-3, cx-7, cy+9, cx+7, cy+9, cx+7, cy-3,
                               fill=color, width=stroke, capstyle="round", joinstyle="round")
            canvas.create_line(cx-2, cy+9, cx-2, cy+3, cx+2, cy+3, cx+2, cy+9,
                               fill=color, width=stroke, capstyle="round", joinstyle="round")
        elif name == "files":
            canvas.create_polygon(cx-8, cy-11, cx+3, cy-11, cx+9, cy-5, cx+9, cy+11,
                                  cx-8, cy+11, outline=color, fill="", width=stroke,
                                  joinstyle="round")
            canvas.create_line(cx+3, cy-10, cx+3, cy-5, cx+8, cy-5,
                               fill=color, width=stroke, capstyle="round", joinstyle="round")
            canvas.create_line(cx-4, cy, cx+4, cy, fill=color, width=stroke, capstyle="round")
            canvas.create_line(cx-4, cy+4, cx+4, cy+4, fill=color, width=stroke, capstyle="round")
        elif name == "settings":
            points = []
            for i in range(24):
                angle = math.pi * 2 * i / 24 - math.pi / 2
                radius = 12 if i % 3 else 9.5
                points.extend((cx + radius * math.cos(angle), cy + radius * math.sin(angle)))
            canvas.create_polygon(*points, outline=color, fill="", width=stroke, joinstyle="round")
            canvas.create_oval(cx-4, cy-4, cx+4, cy+4, outline=color, width=stroke)
        elif name == "reactor":
            canvas.create_oval(cx-17, cy-17, cx+17, cy+17, outline="#24617A", width=1.4)
            canvas.create_oval(cx-12, cy-12, cx+12, cy+12, outline=color, width=2)
            canvas.create_polygon(cx, cy-8, cx+8, cy, cx, cy+8, cx-8, cy,
                                  outline=color, fill="#103B50", width=1.5)
        elif name == "system":
            canvas.create_oval(cx-9, cy-9, cx+9, cy+9, outline=color, width=stroke)
            canvas.create_oval(cx-3, cy-3, cx+3, cy+3, fill=color, outline=color)
            for angle in range(0, 360, 45):
                rad = math.radians(angle)
                canvas.create_line(cx+11*math.cos(rad), cy+11*math.sin(rad),
                                   cx+13*math.cos(rad), cy+13*math.sin(rad), fill=color, width=stroke)
        elif name == "model":
            canvas.create_rectangle(cx-8, cy-8, cx+8, cy+8, outline=color, width=stroke)
            canvas.create_rectangle(cx-3, cy-3, cx+3, cy+3, outline=color, width=stroke)
            for offset in (-5, 0, 5):
                canvas.create_line(cx-12, cy+offset, cx-8, cy+offset, fill=color, width=stroke)
                canvas.create_line(cx+8, cy+offset, cx+12, cy+offset, fill=color, width=stroke)
                canvas.create_line(cx+offset, cy-12, cx+offset, cy-8, fill=color, width=stroke)
                canvas.create_line(cx+offset, cy+8, cx+offset, cy+12, fill=color, width=stroke)
        elif name == "quick":
            for row in range(2):
                for col in range(2):
                    x, y = cx + (col-0.5)*10, cy + (row-0.5)*10
                    canvas.create_rectangle(x-3.5, y-3.5, x+3.5, y+3.5,
                                            outline=color, width=stroke)
        elif name in ("apps", "memory"):
            if name == "apps":
                for row in range(2):
                    for col in range(2):
                        x, y = cx + (col - 0.5) * 10, cy + (row - 0.5) * 10
                        canvas.create_rectangle(x - 3.5, y - 3.5, x + 3.5, y + 3.5,
                                                outline=color, width=stroke)
            else:
                canvas.create_rectangle(cx-11, cy-8, cx+11, cy+9, outline=color, width=stroke)
                for offset, height in ((-6, 7), (-2, 11), (2, 8), (6, 13)):
                    canvas.create_line(cx+offset, cy+5, cx+offset, cy+5-height,
                                       fill=color, width=stroke)
        elif name == "browser":
            canvas.create_oval(cx-10, cy-10, cx+10, cy+10, outline=color, width=stroke)
            canvas.create_oval(cx-4, cy-10, cx+4, cy+10, outline=color, width=1.2)
            canvas.create_line(cx-9, cy-4, cx+9, cy-4, fill=color, width=1.2)
            canvas.create_line(cx-9, cy+4, cx+9, cy+4, fill=color, width=1.2)
        elif name == "terminal":
            canvas.create_rectangle(cx-11, cy-8, cx+11, cy+8, outline=color, width=stroke)
            canvas.create_line(cx-6, cy-2, cx-2, cy+1, cx-6, cy+4,
                               fill=color, width=stroke, capstyle="round", joinstyle="round")
            canvas.create_line(cx, cy+4, cx+6, cy+4, fill=color, width=stroke)
        elif name == "camera":
            canvas.create_rectangle(cx-10, cy-7, cx+10, cy+8, outline=color, width=stroke)
            canvas.create_polygon(cx-5, cy-7, cx-2, cy-10, cx+4, cy-10, cx+6, cy-7,
                                  outline=color, fill="", width=stroke)
            canvas.create_oval(cx-4, cy-4, cx+4, cy+4, outline=color, width=stroke)
        elif name == "disk":
            canvas.create_rectangle(cx-9, cy-10, cx+9, cy+10, outline=color, width=stroke)
            canvas.create_line(cx-6, cy+4, cx+6, cy+4, fill=color, width=stroke)
            canvas.create_line(cx-6, cy+7, cx+6, cy+7, fill=color, width=stroke)
        elif name == "audio":
            canvas.create_line(cx-10, cy-3, cx-4, cy-3, cx+4, cy-9, cx+4, cy+9,
                               cx-4, cy+3, cx-10, cy+3, cx-10, cy-3,
                               fill=color, width=stroke, capstyle="round", joinstyle="round")
            canvas.create_arc(cx-1, cy-11, cx+13, cy+11, start=-65, extent=130,
                              style="arc", outline=color, width=stroke)
        elif name == "voice":
            canvas.create_oval(cx-4, cy-11, cx+4, cy+4, outline=color, width=stroke)
            canvas.create_arc(cx-9, cy-6, cx+9, cy+10, start=200, extent=140,
                              style="arc", outline=color, width=stroke)
            canvas.create_line(cx, cy+9, cx, cy+12, fill=color, width=stroke)
            canvas.create_line(cx-5, cy+12, cx+5, cy+12, fill=color, width=stroke)
        elif name == "channels":
            canvas.create_line(cx-7, cy, cx+6, cy, fill=color, width=stroke)
            canvas.create_line(cx, cy-7, cx, cy+7, fill=color, width=stroke)
            for x, y in ((cx-7, cy), (cx+7, cy), (cx, cy-7), (cx, cy+7)):
                canvas.create_oval(x-2.5, y-2.5, x+2.5, y+2.5, fill="#151F2A", outline=color, width=stroke)
        elif name == "chat":
            canvas.create_rectangle(cx-10, cy-8, cx+10, cy+6, outline=color, width=stroke)
            canvas.create_line(cx-5, cy+6, cx-8, cy+10, cx, cy+6,
                               fill=color, width=stroke, capstyle="round", joinstyle="round")
            for x in (-4, 0, 4):
                canvas.create_oval(cx+x-1, cy-2, cx+x+1, cy, fill=color, outline=color)
        elif name == "notifications":
            canvas.create_arc(cx-8, cy-9, cx+8, cy+8, start=0, extent=180,
                              style="arc", outline=color, width=stroke)
            canvas.create_line(cx-8, cy, cx-8, cy+5, cx-11, cy+8,
                               cx+11, cy+8, cx+8, cy+5, cx+8, cy,
                               fill=color, width=stroke, capstyle="round", joinstyle="round")
            canvas.create_oval(cx-2, cy+9, cx+2, cy+12, fill=color, outline=color)
        elif name == "attach":
            canvas.create_line(cx+5, cy-8, cx-4, cy+1, cx-4, cy+6, cx, cy+9,
                               cx+4, cy+7, cx+10, cy+1, fill=color, width=stroke,
                               capstyle="round", joinstyle="round", smooth=True)
            canvas.create_line(cx+2, cy-4, cx-4, cy+2, cx-4, cy+5,
                               fill=color, width=stroke, capstyle="round", smooth=True)
        elif name == "send":
            canvas.create_polygon(cx-11, cy, cx+10, cy-9, cx+5, cy+10, cx, cy+2,
                                  outline=color, fill="#05121C", width=stroke, joinstyle="round")
            canvas.create_line(cx-1, cy+2, cx+10, cy-9, fill=color, width=stroke)

    def _section_title(self, parent, icon, title, bottom=8):
        pady = (12, bottom[0]) if isinstance(bottom, tuple) else (12, bottom)
        heading = tk.Frame(parent, bg="#151F2A")
        heading.pack(anchor="w", fill="x", padx=13, pady=pady)
        canvas = tk.Canvas(heading, width=20, height=20, bg="#151F2A", highlightthickness=0)
        canvas.pack(side="left", padx=(0, 7))
        self._draw_ui_icon(canvas, icon, "#59CFE0")
        tk.Label(heading, text=title, font=("Helvetica Neue", 9, "bold"),
                 fg="#8CE6EF", bg="#151F2A").pack(side="left")

    def _show_model_menu(self, event=None):
        menu = tk.Menu(self.root, tearoff=0, bg="#0B2030", fg="#D7EDF5",
                       activebackground="#16445A", activeforeground="#67E2EA",
                       font=("Helvetica Neue", 10), relief="solid", bd=1)
        for label in self.model_options.values():
            menu.add_command(label=label, command=lambda value=label: self._on_model_changed(value))
        try:
            menu.tk_popup(self.model_dropdown.winfo_rootx(),
                          self.model_dropdown.winfo_rooty() + self.model_dropdown.winfo_height())
        finally:
            menu.grab_release()

    def _composer_button(self, parent, icon, command, accent, primary=False):
        bg = accent if primary else "#102A3B"
        fg = "#04121A" if primary else "#71D5E3"
        border = accent if primary else "#24546B"
        button = self._rounded_panel(parent, bg, border, cursor="hand2", width=46, height=42)
        button.pack_propagate(False)
        canvas = tk.Canvas(button, width=28, height=28, bg=bg, highlightthickness=0)
        canvas.place(relx=0.5, rely=0.5, anchor="center")
        self._draw_ui_icon(canvas, icon, fg)
        for widget in (button, canvas):
            widget.bind("<ButtonRelease-1>", lambda event, action=command: action())
        hover = "#8BF4F2" if primary else "#17415A"
        def set_hover(active):
            color = hover if active else bg
            self._set_rounded_panel_style(button, fill=color)
            canvas.configure(bg=color)

        for widget in (button, canvas):
            widget.bind("<Enter>", lambda event: set_hover(True))
            widget.bind("<Leave>", lambda event: set_hover(False))
        return button

    def _nav_item(self, icon, label, command, selected=False):
        accent = self.config_data.get("hud_accent_color", "#5CE1E6")
        background = "#202D39" if selected else "#121B25"
        item = self._rounded_panel(self.nav_rail, background, "#344654" if selected else background)
        indicator = tk.Frame(item, bg=accent if selected else background, width=3)
        indicator.pack(side="left", fill="y")
        content = tk.Frame(item, bg=background)
        content.pack(side="left", fill="both", expand=True, padx=(10, 5), pady=9)
        icon_canvas = tk.Canvas(content, width=28, height=28, bg=background, highlightthickness=0)
        icon_canvas.pack(side="left", padx=(0, 11))
        self._draw_ui_icon(icon_canvas, icon, accent if selected else "#84A7B8")
        label_widget = tk.Label(content, text=label, font=("Helvetica Neue", 10, "bold" if selected else "normal"),
                                fg="#D9F4F8" if selected else "#89A8B8", bg=background)
        label_widget.pack(side="left")
        self.nav_items[icon] = (item, indicator, content, icon_canvas, label_widget)
        def activate(event=None, action=command, nav_icon=icon):
            self._set_active_nav(nav_icon)
            action()
            return "break"

        # Tk events do not bubble from labels/canvases to their parent frame.
        # Bind the full row so clicks anywhere on a navigation item activate it.
        pending = [item]
        while pending:
            widget = pending.pop()
            widget.bind("<ButtonRelease-1>", activate)
            pending.extend(widget.winfo_children())
        return item

    def _action_button(self, parent, icon, text, command):
        accent = self.config_data.get("hud_accent_color", "#5CE1E6")
        button = self._rounded_panel(parent, "#1A2733", "#2A3A48", cursor="hand2")
        icon_canvas = tk.Canvas(button, width=30, height=30, bg="#1A2733", highlightthickness=0)
        icon_canvas.pack(side="left", padx=(10, 9), pady=5)
        self._draw_ui_icon(icon_canvas, icon, accent)
        label = tk.Label(button, text=text, font=("Helvetica Neue", 10, "bold"),
                         fg="#C7E3EC", bg="#1A2733", anchor="w", cursor="hand2")
        label.pack(side="left", fill="x", expand=True, pady=8)
        chevron = tk.Label(button, text="›", font=("Helvetica Neue", 16), fg="#5C91A8",
                           bg="#1A2733", padx=10, cursor="hand2")
        chevron.pack(side="right")
        def set_hover(active):
            color = "#123247" if active else "#1A2733"
            self._set_rounded_panel_style(button, fill=color)
            for target in (button, icon_canvas, label, chevron):
                target.configure(bg=color)

        for widget in (button, icon_canvas, label, chevron):
            widget.bind("<ButtonRelease-1>", lambda event, action=command: action())
            widget.bind("<Enter>", lambda event: set_hover(True))
            widget.bind("<Leave>", lambda event: set_hover(False))
        return button

    def _refresh_system_status(self):
        try:
            api_key = self.brain._get_api_key()
        except Exception:
            api_key = ""
        configured = bool(api_key and api_key.startswith("gsk_"))
        self.lbl_network_state.configure(
            text="● KEY OK" if configured else "● NO KEY",
            fg="#41D6A4" if configured else "#FFB140",
        )
        if hasattr(self, "spec_labels") and "network" in self.spec_labels:
            self.spec_labels["network"].configure(
                text="API ready" if configured else "API key needed",
                fg="#47D0AB" if configured else "#FFB140",
            )

    def _update_clock(self):
        now = time.localtime()
        self.lbl_clock.configure(text=time.strftime("%I:%M %p\n%a, %d %b %Y", now))
        if self.root.winfo_exists():
            self.root.after(1000, self._update_clock)

    def _focus_conversation(self):
        self.txt_console.see(tk.END)
        self.ent_input.focus_set()

    def _draw_right_sidebar_toggle(self):
        is_open = getattr(self, "dashboard_sidebar_open", True)
        self.btn_right_sidebar_toggle.configure(text="Hide right" if is_open else "Show right")

    def _toggle_left_sidebar(self):
        """Collapse or expand the left content sidebar; keep navigation visible."""
        self.sidebar_open = not self.sidebar_open
        if self.sidebar_open:
            info_width = max(220, min(440, int(self.config_data.get("info_panel_width", 278))))
            self.left_pane.configure(width=info_width)
            self.left_pane.grid(row=0, column=1, sticky="nsew", padx=(0, 10))
        else:
            self.left_pane.grid_remove()
        self._apply_panel_sizes()
    def _toggle_right_sidebar(self):
        """Show or hide the active right pane without flushing the Tk event queue."""
        panels = {
            "right_pane": self.right_pane,
            "dashboard_right": self.dashboard_right,
            "notifications_pane": self.notifications_pane,
        }
        visible_panels = [panel for panel in panels.values() if panel.winfo_manager() == "grid"]
        if visible_panels:
            for panel in visible_panels:
                panel.grid_remove()
            self.dashboard_sidebar_open = False
            self.body.columnconfigure(3, minsize=0, weight=0)
        else:
            nav_panels = {
                "chat": "right_pane",
                "home": "dashboard_right",
                "notifications": "notifications_pane",
            }
            panel_name = nav_panels.get(self.active_nav_icon, self.last_right_panel)
            active_panel = panels[panel_name]
            self.last_right_panel = panel_name
            chat_width = max(320, min(760, int(self.config_data.get("chat_panel_width", 390))))
            active_panel.configure(width=chat_width)
            active_panel.grid(row=0, column=3, sticky="nsew")
            self.dashboard_sidebar_open = True
            self.body.columnconfigure(3, minsize=chat_width, weight=0)
        self._draw_right_sidebar_toggle()

    def _on_right_sidebar_toggle_click(self, event=None):
        self._toggle_right_sidebar()
        return "break"

    def _apply_panel_sizes(self):
        if not hasattr(self, "body"):
            return
        nav_width = max(100, min(220, int(self.config_data.get("nav_panel_width", 132))))
        info_width = max(220, min(440, int(self.config_data.get("info_panel_width", 278))))
        home_width = max(360, min(760, int(self.config_data.get("home_panel_width", 475))))
        chat_width = max(320, min(760, int(self.config_data.get("chat_panel_width", 390))))
        # The navigation rail stays visible; the left content panel and active
        # right panel collapse independently so the center stage can expand.
        for panel_name, panel_width in (
            ("nav_rail", nav_width),
            ("left_pane", info_width if getattr(self, "sidebar_open", True) else 0),
            ("center_pane", home_width),
            ("right_pane", chat_width),
            ("dashboard_right", chat_width),
            ("notifications_pane", chat_width),
        ):
            panel = getattr(self, panel_name, None)
            if panel is not None:
                panel.configure(width=panel_width)
                panel.grid_propagate(False)
        info_visible = getattr(self, "sidebar_open", True)
        self.body.columnconfigure(0, weight=0, minsize=nav_width, pad=0)
        self.body.columnconfigure(1, weight=0, minsize=info_width if info_visible else 0, pad=0)
        right_sidebar_open = getattr(self, "dashboard_sidebar_open", True)
        self.body.columnconfigure(2, weight=1, minsize=home_width)
        self.body.columnconfigure(3, weight=0,
                                  minsize=chat_width if right_sidebar_open else 0)

    def _open_settings_dialog(self):
        try:
            return open_settings(
                self.root,
                on_save_callback=self._on_settings_saved,
                on_checkup=self._open_checkup,
            )
        except Exception as exc:
            logger.exception("Could not open settings dialog")
            from tkinter import messagebox
            messagebox.showerror("Settings unavailable", str(exc), parent=self.root)

    def _on_settings_saved(self, new_config):
        old_accent = str(self.config_data.get("hud_accent_color", "#5CE1E6")).casefold()
        old_microphone = self.config_data.get("device_permissions", {}).get("microphone", True)
        old_gmail = self.config_data.get("device_permissions", {}).get("gmail", True)
        self.config_data = new_config
        new_microphone = new_config.get("device_permissions", {}).get("microphone", True)
        new_gmail = new_config.get("device_permissions", {}).get("gmail", True)
        if hasattr(self, "voice_pipeline") and old_microphone != new_microphone:
            self.voice_pipeline.stop_ambient()
            if not new_microphone or self.microphone_muted:
                self.voice_pipeline.stop()
            elif not old_microphone and new_microphone:
                self.voice_pipeline.start()
            if new_microphone and not self.microphone_muted:
                self._start_ambient_voice()
            elif self.microphone_muted:
                self._update_status("MICROPHONE MUTED", "#FFB140", "#FFB140")
                if hasattr(self, "voice_mode_label"):
                    self.voice_mode_label.configure(text="◉  MICROPHONE MUTED")
            else:
                self._update_status("MICROPHONE OFF · ENABLE IN SETTINGS", "#FFB140", "#FFB140")
                if hasattr(self, "voice_mode_label"):
                    self.voice_mode_label.configure(text="◉  MICROPHONE OFF")
        if new_gmail and not old_gmail:
            self._connect_gmail()
        active_thread = next((item for item in self.chat_threads if item["id"] == self.active_chat_id), None)
        if active_thread:
            active_thread["persona"] = new_config.get("assistant_persona", "mcu")
            self._save_chat_threads()
            self._refresh_chat_controls()
        accent = new_config.get("hud_accent_color", "#5CE1E6")
        self._recolor_accent(old_accent, accent)
        user_name = new_config.get("user_name", "Nesplayzzz")
        self.lbl_user_name.configure(text=user_name)
        hour = time.localtime().tm_hour
        greeting = "Good morning" if hour < 12 else "Good afternoon" if hour < 18 else "Good evening"
        self.lbl_greeting.configure(text=f"{greeting}, {new_config.get('call_sign', 'sir')}.")
        self._refresh_avatar_badge()
        self._apply_panel_sizes()
        installed_fonts = {str(name).casefold(): str(name) for name in self.tk.call("font", "families")}
        self.chat_serif_family = installed_fonts.get(
            str(new_config.get("chat_font_family", "Georgia")).casefold(), installed_fonts.get("georgia", "Georgia")
        )
        self.chat_font_size = max(10, min(20, int(new_config.get("chat_font_size", 12))))
        self.txt_console.configure(font=(self.chat_serif_family, self.chat_font_size), insertbackground=accent)
        self.txt_console.tag_config("jarvis_tag", foreground=accent, font=(self.chat_serif_family, self.chat_font_size, "bold"))
        self.txt_console.tag_config("user_tag", font=(self.chat_serif_family, self.chat_font_size, "bold"))
        self.txt_console.tag_config("body_text", font=(self.chat_serif_family, self.chat_font_size))
        self.ent_input.configure(font=(self.chat_serif_family, self.chat_font_size), insertbackground=accent)
        model_label = self.model_options.get(new_config.get("model"))
        if model_label:
            self.model_var.set(model_label)
            self.model_display_label.configure(text=model_label)
        self._draw_right_sidebar_toggle()
        self._set_active_nav(getattr(self, "active_nav_icon", "home"))
        self._log_entry("System", f"Protocols adjusted for {user_name}.")
        self._refresh_system_status()

    def _recolor_accent(self, old_accent, new_accent):
        if old_accent == str(new_accent).casefold():
            return
        pending = [self]
        while pending:
            widget = pending.pop()
            pending.extend(widget.winfo_children())
            try:
                if getattr(widget, "_rounded_border", "").casefold() == old_accent:
                    self._set_rounded_panel_style(widget, border=new_accent)
                for option in ("fg", "foreground", "highlightbackground", "activeforeground", "insertbackground"):
                    try:
                        if str(widget.cget(option)).casefold() == old_accent:
                            widget.configure(**{option: new_accent})
                    except (tk.TclError, TypeError):
                        pass
                if isinstance(widget, tk.Canvas):
                    for item in widget.find_all():
                        for option in ("fill", "outline"):
                            try:
                                if str(widget.itemcget(item, option)).casefold() == old_accent:
                                    widget.itemconfigure(item, **{option: new_accent})
                            except tk.TclError:
                                pass
            except tk.TclError:
                continue

    def _on_model_changed(self, selected_label):
        # Map label back to model ID
        label_to_model = {v: k for k, v in self.model_options.items()}
        model_id = label_to_model.get(selected_label)
        if not model_id:
            return

        self.model_var.set(selected_label)
        self.model_display_label.configure(text=selected_label)

        # Update in-memory config
        self.config_data["model"] = model_id
        self.config_data["reasoning_effort"] = "medium"

        # Persist to config file
        from jarvis.config import save_config
        save_config(self.config_data)

        self._refresh_system_status()
        self._log_entry("System", f"Reasoning engine switched to {selected_label}.")

    def _bind_events(self):
        self.root.bind("<Command-comma>", lambda e: self._open_settings_dialog())
        self.root.bind("<Control-comma>", lambda e: self._open_settings_dialog())
        self.root.bind("<F11>", self._toggle_fullscreen)
        self.root.bind("<Command-f>", self._toggle_fullscreen)
        self.root.bind("<Escape>", self._exit_fullscreen)

        # macOS debounced Left Control key handlers
        self.root.bind("<KeyPress-Control_L>", self._on_ctrl_left_press)
        self.root.bind("<KeyRelease-Control_L>", self._on_ctrl_left_release)

    def _on_ctrl_left_press(self, event):
        if self.is_shutting_down or self.processing_lock or self.microphone_muted:
            return
        if not self.ctrl_held:
            self.ctrl_held = True
            self._update_status("LISTENING · RELEASE TO SEND", "#FF5F56", "#FF5F56")
            self.voice_pipeline.push_to_talk_start()

    def _on_ctrl_left_release(self, event):
        if self.microphone_muted:
            self.ctrl_held = False
            return
        if self.is_shutting_down or not self.ctrl_held:
            return
        self.ctrl_held = False
        self.processing_lock = True
        self._update_status("TRANSCRIBING…", "#FFA800", "#FFA800")
        
        def _voice_pipeline():
            try:
                query_text = self.voice_pipeline.push_to_talk_stop()
            except Exception as exc:
                logger.exception("Voice transcription failed")

                def _display_error(error_message=str(exc)):
                    self._log_entry("System", f"Voice transcription failed: {error_message}")
                    self._update_status("VOICE TRANSCRIPTION FAILED", "#FF7B72", "#FF5F56")
                    self.processing_lock = False

                self.root.after(0, _display_error)
                return
            
            def _display_query():
                self.config_data = load_config()
                user_name = self.config_data.get("user_name", "Nesplayzzz")
                accent = self.config_data.get("hud_accent_color", "#5CE1E6")
                
                if query_text:
                    self.root.after(0, self._response_started)
                    self._log_entry(user_name, query_text)
                    self._update_status("THINKING…", "#FFA800", "#FFA800")
                else:
                    stt_error = getattr(getattr(self.voice_pipeline, "_stt", None), "last_error", "")
                    audio_error = getattr(self.voice_pipeline, "audio_error", "")
                    if stt_error:
                        self._log_entry("System", f"Speech recognition failed: {stt_error}")
                        self._update_status("VOICE MODEL UNAVAILABLE", "#FF7B72", "#FF5F56")
                    elif audio_error:
                        self._log_entry("System", f"Microphone unavailable: {audio_error}")
                        self._update_status("MICROPHONE UNAVAILABLE", "#FF7B72", "#FF5F56")
                    else:
                        self._log_entry("System", "No speech was captured. Check microphone access and hold Left Ctrl while speaking.")
                        self._update_status("NO VOICE CAPTURED · CHECK MIC", "#FFB140", "#FFB140")
                    self.processing_lock = False

            self.root.after(0, _display_query)

            if not query_text:
                return

            if query_text.lower().strip() in ["exit", "quit", "shutdown", "power down"]:
                self.root.after(0, self._trigger_shutdown)
                return

            reply = self._process_query(query_text)

            def _display_reply_and_speak():
                accent = self.config_data.get("hud_accent_color", "#5CE1E6")
                self._log_entry("J.A.R.V.I.S.", reply)
                ready_text = "VOICE ACTIVE · SPEAK ANYTIME" if self.voice_session_active else "VOICE READY · SAY JARVIS ONCE"
                self._update_status(ready_text, accent, "#344654")
                self.processing_lock = False
                self._response_finished(reply)
                if not self.config_data.get("silent_mode", False) and not self._speech_interrupted:
                    threading.Thread(target=speak_full, args=(reply,), daemon=True).start()

            self.root.after(0, _display_reply_and_speak)

        threading.Thread(target=_voice_pipeline, daemon=True).start()

    def _process_query(self, query: str) -> str:
        try:
            reply = self._process_query_impl(query)
        except Exception:
            logger.exception("Could not process request")
            self.model_status = "Request failed · check the model connection and try again"
            return "I couldn't complete that request. Check the service status in Settings and try again."
        return reply

    def _process_query_impl(self, query: str) -> str:
        """Process a query, using local OCR when it asks about visible screen text."""
        from jarvis.task_reminders import add_task, parse_due
        task_match = re.fullmatch(r"remind me to (.+?) (?:by |at )(.+)", query.strip(), flags=re.I)
        if not task_match:
            task_match = re.fullmatch(r"remind me to (.+?) (in \d+ (?:minutes?|hours?|days?))", query.strip(), flags=re.I)
        if task_match:
            try:
                due = parse_due(task_match[2])
                task = add_task(task_match[1], due)
                return f"Task saved, sir. {task['title']} is due {due:%Y-%m-%d %H:%M}. I'll remind you 30 minutes before it is due, or immediately if it is closer."
            except (ValueError, OverflowError):
                return "Please give me a future date and time, such as tomorrow at 09:00 or 2026-12-30 14:30."
        q_lower = query.lower().strip()
        screen_phrases = ("screen ", "look at my screen", "what's on my screen", "what is on my screen", "read my screen")
        screen_request = q_lower.startswith(screen_phrases)
        if screen_request:
            query = re.sub(r"^(?:screen\s*|look at my screen[:, ]*|what(?:'s| is) on my screen[:, ]*|read my screen[:, ]*)", "", query, flags=re.I).strip()
            screen_path = capture_screen()
            if not screen_path:
                return "I couldn't capture the screen. Check Jarvis's Screen Recording permission in macOS Privacy & Security."
            try:
                image_bytes = screen_path.read_bytes()
                vision_action = getattr(self.brain, "ask_with_image", None)
                vision_reply = vision_action(query, image_bytes) if vision_action else None
                if vision_reply:
                    return vision_reply
                from jarvis.file_reader import read_image_ocr
                screen_text = read_image_ocr(str(screen_path))
            finally:
                screen_path.unlink(missing_ok=True)
            if not screen_text or screen_text.startswith("["):
                return "I captured the screen, but local OCR couldn't read text from it. Install Tesseract and grant Screen Recording permission."
            query = f"[Visible screen text extracted locally with OCR]\n{screen_text}\n\nUser asks: {query or 'Summarize the visible text.'}"
        
        logger.debug(f"Query to brain: {query}")
        pieces = []
        for token, complete in self.brain.ask_stream(query):
            if token:
                pieces.append(token)
        reply = "".join(pieces).strip()
        if reply.startswith(("I couldn't get a response from Groq", "I can't answer general questions", "I couldn't get a response from the language model")):
            self.model_status = "Unavailable · check the model connection and try again"
        else:
            self.model_status = "Last request completed"
        return reply

    def _on_file_drop(self, event):
        """Handle file drop on console area."""
        # Parse dropped file paths
        files = self.root.tk.splitlist(event.data)
        for file_path in files:
            # Trigger file reading via brain
            self._send_text_command_from_file(file_path)

    def _browse_file(self):
        """Open file dialog to select a file to read."""
        from tkinter import filedialog
        file_path = filedialog.askopenfilename(
            parent=self.root,
            title="Select file to read",
            filetypes=[
                ("All files", "*.*"),
                ("PDF files", "*.pdf"),
                ("Images", "*.png *.jpg *.jpeg *.gif *.bmp *.tiff"),
                ("Code files", "*.py *.js *.ts *.json *.md *.txt *.yaml *.yml"),
                ("Text files", "*.txt *.md *.rst")
            ]
        )
        if file_path:
            self._send_text_command_from_file(file_path)

    def _send_text_command_from_file(self, file_path):
        """Send a file reading command to the brain."""
        self.config_data = load_config()
        user_name = self.config_data.get("user_name", "Nesplayzzz")
        self._log_entry(user_name, f"[File: {file_path}]")
        self._mark_user_activity()
        
        def _pipeline():
            self.root.after(0, self._response_started)
            reply = self._process_query(f"read {file_path}")
            def _display_reply():
                self._log_entry("J.A.R.V.I.S.", reply)
                self._response_finished(reply)
                if not self.config_data.get("silent_mode", False) and not self._speech_interrupted:
                    threading.Thread(target=speak_full, args=(reply,), daemon=True).start()
            self.root.after(0, _display_reply)

        threading.Thread(target=_pipeline, daemon=True).start()

    def _send_text_command(self):
        if self.is_shutting_down:
            return
        text = self.ent_input.get().strip()
        if not text:
            return
        if self.processing_lock:
            return
        self.ent_input.delete(0, tk.END)
        self.ent_input.configure(fg="#C8EDF7")
        self._submit_text(text)

    def _submit_text(self, text):
        if self.is_shutting_down or self.processing_lock:
            return False
        self.config_data = load_config()
        user_name = self.config_data.get("user_name", "Nesplayzzz")
        self._mark_user_activity()
        self._log_entry(user_name, text)

        if text.lower() in ["exit", "quit"]:
            self._trigger_shutdown()
            return True
        self._response_started(text)

        def _pipeline():
            reply = self._process_query(text)
            def _display_reply():
                self._log_entry("J.A.R.V.I.S.", reply)
                self._response_finished(reply)
                if not self.config_data.get("silent_mode", False) and not self._speech_interrupted:
                    threading.Thread(target=speak_full, args=(reply,), daemon=True).start()
            self.root.after(0, _display_reply)

        threading.Thread(target=_pipeline, daemon=True).start()
        return True

def main():
    root = tk.Tk()
    app = JarvisHUD(master=root)
    if platform.system() == "Darwin":
        app._install_menu_bar()
    from jarvis.permissions import request_startup_permissions
    root.after(1000, lambda: request_startup_permissions(
        root, load_config().get("device_permissions", {})
    ))
    root.mainloop()

if __name__ == "__main__":
    main()
