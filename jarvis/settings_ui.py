import os
import re
import platform
import tkinter as tk
from tkinter import colorchooser, filedialog, messagebox, ttk
from jarvis.config import load_config, save_config

MODEL_PRESETS = {
    "qwen/qwen3.8-27b": {"reasoning_effort": "medium"},
    "openai/gpt-oss-120b": {"reasoning_effort": "medium"},
}
VALID_MODELS = list(MODEL_PRESETS.keys())
MODEL_LABELS = {
    "qwen/qwen3.8-27b": "Qwen 3.8 27B (reasoning · preview)",
    "openai/gpt-oss-120b": "GPT-OSS 120B (deeper reasoning)",
}

def open_settings(parent_root, on_save_callback=None, on_checkup=None):
    config = load_config()

    settings_win = tk.Toplevel(parent_root)
    settings_win.title("Jarvis Settings")
    settings_win.geometry("620x760")
    settings_win.configure(bg="#101720")
    settings_win.resizable(False, True)
    style = ttk.Style(settings_win)
    try:
        style.theme_use("clam")
    except tk.TclError:
        pass
    style.configure(
        "TCombobox", fieldbackground="#0B1118", background="#202A35",
        foreground="#E4EDF2", arrowcolor="#72C8D2", bordercolor="#344654",
        lightcolor="#344654", darkcolor="#344654", padding=7,
    )
    style.map(
        "TCombobox", fieldbackground=[("readonly", "#0B1118")],
        foreground=[("readonly", "#E4EDF2")], selectbackground=[("readonly", "#202A35")],
        selectforeground=[("readonly", "#E4EDF2")],
    )

    # Make modal and focus
    settings_win.transient(parent_root)
    settings_win.grab_set()
    settings_win.focus_force()

    def _close_window(event=None):
        settings_win.grab_release()
        settings_win.destroy()

    # Keyboard shortcuts to return to HUD
    settings_win.bind("<Escape>", _close_window)
    settings_win.bind("<Command-w>", _close_window)
    settings_win.bind("<Control-w>", _close_window)

    # Header Bar
    header = tk.Frame(settings_win, bg="#151F2A", height=40)
    header.pack(fill="x")
    header.pack_propagate(False)

    tk.Label(
        header, text="Settings", font=("Helvetica Neue", 14, "bold"),
        fg="#72C8D2", bg="#151F2A"
    ).pack(side="left", padx=16)

    btn_top_close = tk.Button(
        header, text="✕", font=("Helvetica Neue", 12, "bold"),
        bg="#151F2A", fg="#8FA2B4", activebackground="#2B3641", activeforeground="#FFFFFF",
        relief="flat", cursor="hand2", bd=0, command=_close_window
    )
    btn_top_close.pack(side="right", padx=12)

    # Scrollable settings area keeps the appearance controls accessible on
    # smaller displays while leaving Save/Cancel anchored at the bottom.
    scroll_host = tk.Frame(settings_win, bg="#101720")
    scroll_host.pack(fill="both", expand=True)
    scroll_canvas = tk.Canvas(scroll_host, bg="#101720", highlightthickness=0, bd=0)
    scroll_bar = tk.Scrollbar(scroll_host, orient="vertical", command=scroll_canvas.yview)
    scroll_canvas.configure(yscrollcommand=scroll_bar.set)
    scroll_canvas.pack(side="left", fill="both", expand=True)
    scroll_bar.pack(side="right", fill="y")
    content = tk.Frame(scroll_canvas, bg="#101720", padx=24, pady=16)
    content_window = scroll_canvas.create_window((0, 0), window=content, anchor="nw")
    content.bind("<Configure>", lambda event: scroll_canvas.configure(scrollregion=scroll_canvas.bbox("all")))
    scroll_canvas.bind("<Configure>", lambda event: scroll_canvas.itemconfigure(content_window, width=event.width))

    # Field 1: User Identity
    tk.Label(content, text="Your profile", font=("Helvetica Neue", 15, "bold"), fg="#E4EDF2", bg="#101720").pack(anchor="w", pady=(0, 12))
    tk.Label(content, text="Name", font=("Helvetica Neue", 9, "bold"), fg="#A7B5C0", bg="#101720").pack(anchor="w", pady=(0, 4))
    ent_user = tk.Entry(content, bg="#0B1118", fg="#FFFFFF", font=("Helvetica Neue", 11), relief="flat", highlightthickness=1, highlightbackground="#344654", insertbackground="#72C8D2")
    ent_user.pack(fill="x", pady=(0, 14), ipady=4)
    ent_user.insert(0, config.get("user_name", "Nesplayzzz"))

    # Field 2: Call Sign / Honorific
    tk.Label(content, text="How Jarvis addresses you", font=("Helvetica Neue", 9, "bold"), fg="#A7B5C0", bg="#101720").pack(anchor="w", pady=(0, 4))
    ent_callsign = tk.Entry(content, bg="#0B1118", fg="#FFFFFF", font=("Helvetica Neue", 11), relief="flat", highlightthickness=1, highlightbackground="#344654", insertbackground="#72C8D2")
    ent_callsign.pack(fill="x", pady=(0, 14), ipady=4)
    ent_callsign.insert(0, config.get("call_sign", "sir"))

    tk.Label(content, text="Assistant persona", font=("Helvetica Neue", 9, "bold"), fg="#A7B5C0", bg="#101720").pack(anchor="w", pady=(0, 4))
    persona_var = tk.StringVar(value="IRL" if config.get("assistant_persona", "mcu") == "irl" else "MCU")
    persona_menu = ttk.Combobox(
        content, textvariable=persona_var, values=("MCU", "IRL"), state="readonly",
        font=("Helvetica Neue", 10),
    )
    persona_menu.pack(fill="x", pady=(0, 14))

    # Field 3: HUD Accent Hex Color
    tk.Label(content, text="Accent color", font=("Helvetica Neue", 9, "bold"), fg="#A7B5C0", bg="#101720").pack(anchor="w", pady=(0, 4))
    ent_accent = tk.Entry(content, bg="#0B1118", fg="#FFFFFF", font=("Helvetica Neue", 11), relief="flat", highlightthickness=1, highlightbackground="#344654", insertbackground="#72C8D2")
    ent_accent.pack(fill="x", pady=(0, 14), ipady=4)
    ent_accent.insert(0, config.get("hud_accent_color", "#589BBF"))

    # Preset palettes and a custom color picker make the accent easy to tune.
    tk.Label(content, text="Color preset", font=("Helvetica Neue", 9, "bold"), fg="#A7B5C0", bg="#101720").pack(anchor="w", pady=(0, 4))
    palette_colors = {
        "Reactor Cyan": "#5CE1E6",
        "Arc Blue": "#4EC5ED",
        "Stark Gold": "#FFB140",
        "Violet Pulse": "#B58CFF",
        "Custom": "",
    }
    palette_var = tk.StringVar(value="Custom")
    for label, color in palette_colors.items():
        if color and color.lower() == ent_accent.get().strip().lower():
            palette_var.set(label)
            break
    palette_row = tk.Frame(content, bg="#101720")
    palette_row.pack(fill="x", pady=(0, 14))
    palette_menu = ttk.Combobox(palette_row, textvariable=palette_var, values=list(palette_colors),
                                state="readonly", font=("Helvetica Neue", 10), width=22)
    palette_menu.pack(side="left", fill="x", expand=True)

    def _apply_palette(event=None):
        color = palette_colors.get(palette_var.get())
        if color:
            ent_accent.delete(0, tk.END)
            ent_accent.insert(0, color)

    palette_menu.bind("<<ComboboxSelected>>", _apply_palette)

    def _choose_accent():
        chosen = colorchooser.askcolor(color=ent_accent.get().strip() or "#5CE1E6",
                                       parent=settings_win, title="Choose Jarvis accent color")[1]
        if chosen:
            ent_accent.delete(0, tk.END)
            ent_accent.insert(0, chosen.upper())
            palette_var.set("Custom")

    tk.Button(palette_row, text="Choose color…", command=_choose_accent,
              font=("Helvetica Neue", 9), bg="#344654", fg="#72C8D2", relief="flat",
              activebackground="#435766", cursor="hand2").pack(side="left", padx=(8, 0), ipady=4)

    # Field 4: Avatar Profile Picture Path
    tk.Label(content, text="Profile image", font=("Helvetica Neue", 9, "bold"), fg="#A7B5C0", bg="#101720").pack(anchor="w", pady=(0, 4))
    avatar_frame = tk.Frame(content, bg="#101720")
    avatar_frame.pack(fill="x", pady=(0, 20))

    ent_avatar = tk.Entry(avatar_frame, bg="#0B1118", fg="#FFFFFF", font=("Helvetica Neue", 10), relief="flat", highlightthickness=1, highlightbackground="#344654", insertbackground="#72C8D2")
    ent_avatar.pack(side="left", fill="x", expand=True, ipady=4)
    ent_avatar.insert(0, config.get("avatar_path", ""))

    def _browse_avatar():
        chosen = filedialog.askopenfilename(
            parent=settings_win,
            title="Select Profile Avatar",
            filetypes=[("Image Files", "*.png *.jpg *.jpeg *.gif")]
        )
        if chosen:
            ent_avatar.delete(0, tk.END)
            ent_avatar.insert(0, chosen)

    btn_browse = tk.Button(
        avatar_frame, text="BROWSE...", font=("Helvetica Neue", 9, "bold"),
        bg="#344654", fg="#72C8D2", activebackground="#435766", activeforeground="#FFFFFF",
        relief="flat", cursor="hand2", padx=10, command=_browse_avatar
    )
    btn_browse.pack(side="right", padx=(8, 0))

    # Chat typography controls affect only typed messages and response text.
    tk.Label(content, text="Chat appearance", font=("Helvetica Neue", 15, "bold"), fg="#E4EDF2", bg="#101720").pack(anchor="w", pady=(0, 12))
    tk.Label(content, text="Typeface", font=("Helvetica Neue", 9, "bold"), fg="#A7B5C0", bg="#101720").pack(anchor="w", pady=(0, 4))
    available_families = sorted(str(name) for name in settings_win.tk.call("font", "families")) or ["Georgia"]
    requested_chat_font = str(config.get("chat_font_family", "Georgia"))
    matched_chat_font = next((name for name in available_families if name.casefold() == requested_chat_font.casefold()),
                             next((name for name in available_families if name.casefold() == "georgia"), available_families[0]))
    chat_font_var = tk.StringVar(value=matched_chat_font)
    font_row = tk.Frame(content, bg="#101720")
    font_row.pack(fill="x", pady=(0, 10))
    font_menu = ttk.Combobox(font_row, textvariable=chat_font_var,
                             values=available_families, state="readonly", font=("Helvetica Neue", 10))
    font_menu.pack(fill="x")
    chat_size_var = tk.IntVar(value=int(config.get("chat_font_size", 12)))
    size_row = tk.Frame(content, bg="#101720")
    size_row.pack(fill="x", pady=(0, 16))
    tk.Label(size_row, text="Chat text size", font=("Helvetica Neue", 9), fg="#8FA2B4", bg="#101720").pack(side="left")
    size_value = tk.Label(size_row, text=str(chat_size_var.get()), font=("Helvetica Neue", 9, "bold"), fg="#72C8D2", bg="#101720", width=3)
    size_value.pack(side="right")
    tk.Scale(size_row, from_=10, to=20, orient="horizontal", variable=chat_size_var,
             showvalue=False, resolution=1, bg="#101720", fg="#FFFFFF", troughcolor="#344654",
             activebackground="#72C8D2", highlightthickness=0,
             command=lambda value: size_value.configure(text=str(int(float(value))))).pack(side="right", fill="x", expand=True, padx=12)

    silent_mode_var = tk.BooleanVar(value=bool(config.get("silent_mode", False)))
    tk.Checkbutton(content, text="Silent mode (show replies without speaking)", variable=silent_mode_var,
                   font=("Helvetica Neue", 10), fg="#E4EDF2", bg="#101720",
                   selectcolor="#0B1118", activebackground="#101720", activeforeground="#72C8D2",
                   highlightthickness=0).pack(anchor="w", pady=(0, 6))

    idle_checkins_var = tk.BooleanVar(value=bool(config.get("idle_checkins_enabled", True)))
    tk.Checkbutton(content, text="Friendly idle check-ins every 10 minutes", variable=idle_checkins_var,
                   font=("Helvetica Neue", 10), fg="#E4EDF2", bg="#101720",
                   selectcolor="#0B1118", activebackground="#101720", activeforeground="#72C8D2",
                   highlightthickness=0).pack(anchor="w", pady=(0, 6))

    from jarvis.composio_reader import READ_OPERATIONS
    enabled_apps = config.get("composio_enabled_apps", list(READ_OPERATIONS))
    connector_vars = {app: tk.BooleanVar(value=app in enabled_apps) for app in READ_OPERATIONS}

    def _open_connectors():
        from jarvis.connector_settings import open_connector_settings
        open_connector_settings(settings_win, connector_vars)

    tk.Label(content, text="Connectors", font=("Helvetica Neue", 15, "bold"),
             fg="#E4EDF2", bg="#101720").pack(anchor="w", pady=(14, 5))
    tk.Button(content, text="Manage connectors", command=_open_connectors,
              font=("Helvetica Neue", 10, "bold"), bg="#243340", fg="#72C8D2",
              relief="flat", padx=12, pady=7, cursor="hand2").pack(anchor="w", pady=(0, 8))

    permission_defaults = {
        "microphone": True, "accessibility": True, "screen_recording": True,
        "camera": True, "files": True, "automation": True, "gmail": True,
    }
    permission_labels = (
        ("microphone", "Microphone and voice input"),
        ("accessibility", "Control apps with Accessibility"),
        ("automation", "Automate apps"),
        ("screen_recording", "Screen recording and screenshots"),
        ("camera", "Camera"),
        ("files", "Files and folders (Full Disk Access)"),
        ("gmail", "Gmail account access (read, send, move to Trash)"),
    )
    saved_permissions = {**permission_defaults, **config.get("device_permissions", {})}
    permission_vars = {
        key: tk.BooleanVar(value=bool(saved_permissions.get(key, True)))
        for key, _ in permission_labels
    }
    tk.Label(content, text="Device permissions", font=("Helvetica Neue", 15, "bold"),
             fg="#E4EDF2", bg="#101720").pack(anchor="w", pady=(14, 5))
    if on_checkup:
        tk.Button(content, text="Service and permission checkup / microphone test", command=on_checkup,
                  bg="#243340", fg="#72C8D2", relief="flat", padx=10, pady=6,
                  cursor="hand2").pack(anchor="w", pady=(0, 8))
    tk.Label(content, text="Jarvis requests enabled permissions on first launch only. Use Open macOS Settings to review or change access later.",
             wraplength=520, justify="left", font=("Helvetica Neue", 9),
             fg="#8FA2B4", bg="#101720").pack(anchor="w", pady=(0, 7))
    for key, label in permission_labels:
        tk.Checkbutton(content, text=label, variable=permission_vars[key],
                       font=("Helvetica Neue", 10), fg="#E4EDF2", bg="#101720",
                       selectcolor="#0B1118", activebackground="#101720",
                       activeforeground="#72C8D2", highlightthickness=0).pack(anchor="w", pady=2)
    privacy_name_to_key = {label: key for key, label in permission_labels}
    privacy_choice = tk.StringVar(value=permission_labels[0][1])
    privacy_row = tk.Frame(content, bg="#101720")
    privacy_row.pack(fill="x", pady=(8, 14))
    ttk.Combobox(privacy_row, textvariable=privacy_choice,
                 values=[label for _, label in permission_labels], state="readonly",
                 font=("Helvetica Neue", 9)).pack(side="left", fill="x", expand=True)

    def _open_privacy_choice():
        from jarvis.permissions import open_privacy_settings
        open_privacy_settings(privacy_name_to_key[privacy_choice.get()])

    tk.Button(privacy_row, text="Open macOS Settings", command=_open_privacy_choice,
              font=("Helvetica Neue", 9, "bold"), bg="#1A2733", fg="#72C8D2",
              activebackground="#293A48", relief="flat", padx=10, pady=5,
              cursor="hand2").pack(side="left", padx=(8, 0))

    tk.Label(content, text="Jarvis listens for ‘Jarvis’ or ‘Hey Jarvis’. After the wake phrase is recognized once, it listens for your requests for the rest of the app session. Speech transcription is English-only.",
             font=("Helvetica Neue", 10), fg="#E4EDF2", bg="#101720",
             wraplength=520, justify="left").pack(anchor="w", pady=(0, 6))

    intro_var = tk.BooleanVar(value=bool(config.get("enable_intro", True)))
    tk.Checkbutton(content, text="Play intro video on startup", variable=intro_var,
                   font=("Helvetica Neue", 10), fg="#E4EDF2", bg="#101720",
                   selectcolor="#0B1118", activebackground="#101720", activeforeground="#72C8D2",
                   highlightthickness=0).pack(anchor="w", pady=(0, 6))

    outro_var = tk.BooleanVar(value=bool(config.get("enable_outro", True)))
    tk.Checkbutton(content, text="Play outro audio on shutdown", variable=outro_var,
                   font=("Helvetica Neue", 10), fg="#E4EDF2", bg="#101720",
                   selectcolor="#0B1118", activebackground="#101720", activeforeground="#72C8D2",
                   highlightthickness=0).pack(anchor="w", pady=(0, 16))

    # Let users tune the four main dashboard regions independently.
    tk.Label(content, text="Dashboard layout", font=("Helvetica Neue", 15, "bold"), fg="#E4EDF2", bg="#101720").pack(anchor="w", pady=(0, 8))
    tk.Label(content, text="Target width in pixels; extra window space is shared by Home and Chat.",
             font=("Helvetica Neue", 8), fg="#647F90", bg="#101720").pack(anchor="w", pady=(0, 5))
    panel_size_vars = {}
    panel_size_options = (
        ("Navigation rail", "nav_panel_width", 100, 220, 132),
        ("Information panel", "info_panel_width", 220, 440, 278),
        ("Home / reactor panel", "home_panel_width", 360, 760, 475),
        ("Chat panel", "chat_panel_width", 320, 760, 390),
    )
    for label, key, minimum, maximum, default in panel_size_options:
        row = tk.Frame(content, bg="#101720")
        row.pack(fill="x", pady=2)
        value = tk.IntVar(value=max(minimum, min(maximum, int(config.get(key, default)))))
        panel_size_vars[key] = value
        tk.Label(row, text=label, font=("Helvetica Neue", 9), fg="#AFC2D1", bg="#101720", width=23, anchor="w").pack(side="left")
        value_label = tk.Label(row, text=str(value.get()), font=("Helvetica Neue", 9, "bold"), fg="#72C8D2", bg="#101720", width=4)
        value_label.pack(side="right")
        tk.Scale(row, from_=minimum, to=maximum, orient="horizontal", variable=value,
                 showvalue=False, resolution=10, bg="#101720", fg="#FFFFFF", troughcolor="#344654",
                 activebackground="#72C8D2", highlightthickness=0,
                 command=lambda selected, target=value_label: target.configure(text=str(int(float(selected))))
                 ).pack(side="right", fill="x", expand=True, padx=8)

    # Field 5: Reasoning Engine Selection
    tk.Label(content, text="AI model", font=("Helvetica Neue", 15, "bold"), fg="#E4EDF2", bg="#101720").pack(anchor="w", pady=(0, 8))
    model_var = tk.StringVar(value=config.get("model", "qwen/qwen3.8-27b"))
    model_frame = tk.Frame(content, bg="#101720")
    model_frame.pack(fill="x", pady=(0, 20))
    for model_id in VALID_MODELS:
        rb = tk.Radiobutton(
            model_frame,
            text=MODEL_LABELS[model_id],
            variable=model_var,
            value=model_id,
            font=("Helvetica Neue", 10),
            fg="#FFFFFF", bg="#101720",
            selectcolor="#0B1118",
            activebackground="#101720",
            activeforeground="#72C8D2",
            highlightthickness=0,
            anchor="w",
            padx=8, pady=2
        )
        rb.pack(fill="x")

    # Action Buttons: [ RETURN / CANCEL ] and [ SAVE PROTOCOLS ]
    btn_row = tk.Frame(settings_win, bg="#101720", padx=24, pady=12)
    btn_row.pack(fill="x", side="bottom")

    def _save():
        selected_model = model_var.get()
        accent_color = ent_accent.get().strip() or "#5CE1E6"
        if not re.fullmatch(r"#[0-9a-fA-F]{6}", accent_color):
            messagebox.showerror("Invalid accent color", "Enter a hex color such as #5CE1E6.", parent=settings_win)
            return
        new_conf = {
            **config,
            "user_name": ent_user.get().strip() or "Nesplayzzz",
            "call_sign": ent_callsign.get().strip() or "sir",
            "assistant_persona": persona_var.get().casefold(),
            "hud_accent_color": accent_color.upper(),
            "avatar_path": ent_avatar.get().strip(),
            "chat_font_family": chat_font_var.get().strip() or "Georgia",
            "chat_font_size": max(10, min(20, chat_size_var.get())),
            "silent_mode": silent_mode_var.get(),
            "idle_checkins_enabled": idle_checkins_var.get(),
            "composio_enabled_apps": [app for app, variable in connector_vars.items() if variable.get()],
            "continuous_listening": False,
            "device_permissions": {key: variable.get() for key, variable in permission_vars.items()},
            "enable_intro": intro_var.get(),
            "enable_outro": outro_var.get(),
            **{key: variable.get() for key, variable in panel_size_vars.items()},
            "model": selected_model,
            "reasoning_effort": MODEL_PRESETS.get(selected_model, {}).get("reasoning_effort", "medium")
        }
        save_config(new_conf)
        if on_save_callback:
            on_save_callback(new_conf)
        _close_window()

    def _scroll_settings(event):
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
        scroll_canvas.yview_scroll(amount, "units")
        return "break"

    def _bind_settings_scroll(widget):
        for sequence in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
            widget.bind(sequence, _scroll_settings, add="+")
        for child in widget.winfo_children():
            _bind_settings_scroll(child)

    _bind_settings_scroll(scroll_host)

    btn_cancel = tk.Button(
        btn_row, text="Cancel", font=("Helvetica Neue", 10, "bold"),
        bg="#202A35", fg="#8FA2B4", activebackground="#2B3641", activeforeground="#FFFFFF",
        relief="flat", cursor="hand2", padx=14, pady=8, command=_close_window
    )
    btn_cancel.pack(side="left")

    btn_save = tk.Button(
        btn_row, text="Save changes", font=("Helvetica Neue", 10, "bold"),
        bg="#344654", fg="#72C8D2", activebackground="#344654", activeforeground="#FFFFFF",
        relief="flat", cursor="hand2", padx=14, pady=8, command=_save
    )
    btn_save.pack(side="right")
