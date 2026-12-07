"""Small animated, always-on-top Jarvis desktop orb."""

import math
import tkinter as tk


class FloatingJarvisIcon:
    def __init__(self, root, on_click):
        self.root = root
        self.on_click = on_click
        self.phase = 0.0
        self.window = tk.Toplevel(root)
        self.window.title("J.A.R.V.I.S. Orb")
        self.window.overrideredirect(True)
        self.window.attributes("-topmost", True)
        self.window.configure(bg="#071522")
        size = 78
        x = max(0, self.window.winfo_screenwidth() - size - 24)
        self.window.geometry(f"{size}x{size}+{x}+140")
        self.canvas = tk.Canvas(self.window, width=size, height=size, bg="#071522", highlightthickness=0, cursor="hand2")
        self.canvas.pack()
        self.canvas.bind("<Button-1>", lambda _event: self.on_click())
        self.window.bind("<Button-1>", lambda _event: self.on_click())
        self._join_spaces()
        self._animate()

    def _join_spaces(self):
        try:
            from AppKit import (
                NSApp,
                NSFloatingWindowLevel,
                NSWindowCollectionBehaviorCanJoinAllSpaces,
                NSWindowCollectionBehaviorFullScreenAuxiliary,
            )

            def apply_behavior():
                for native_window in NSApp.windows():
                    if native_window.title() == "J.A.R.V.I.S. Orb":
                        native_window.setLevel_(NSFloatingWindowLevel)
                        native_window.setCollectionBehavior_(
                            NSWindowCollectionBehaviorCanJoinAllSpaces | NSWindowCollectionBehaviorFullScreenAuxiliary
                        )

            self.root.after(400, apply_behavior)
        except Exception:
            pass

    def _animate(self):
        if not self.window.winfo_exists():
            return
        canvas = self.canvas
        canvas.delete("all")
        cx = cy = 39
        pulse = 1.5 * math.sin(self.phase)
        canvas.create_oval(3, 3, 75, 75, fill="#0B1D2C", outline="#163D55", width=1)
        canvas.create_oval(9, 9, 69, 69, outline="#1A6682", width=2)
        canvas.create_arc(10, 10, 68, 68, start=(self.phase * 25) % 360, extent=105, style="arc", outline="#5CE1E6", width=3)
        canvas.create_arc(15, 15, 63, 63, start=(-self.phase * 37) % 360, extent=75, style="arc", outline="#F9B642", width=2)
        radius = 19 + pulse
        canvas.create_oval(cx-radius, cy-radius, cx+radius, cy+radius, fill="#103248", outline="#65EAF2", width=2)
        canvas.create_oval(31, 33, 34, 37, fill="#E9FDFF", outline="")
        canvas.create_oval(43, 33, 46, 37, fill="#E9FDFF", outline="")
        canvas.create_arc(33, 35, 45, 46, start=205, extent=130, style="arc", outline="#B4F9FF", width=2)
        glint_x = cx + math.cos(self.phase) * 27
        glint_y = cy + math.sin(self.phase) * 27
        canvas.create_oval(glint_x-2, glint_y-2, glint_x+2, glint_y+2, fill="#FFF1A8", outline="")
        self.phase += 0.12
        self.window.after(60, self._animate)

    def toggle(self):
        if self.window.state() == "withdrawn":
            self.window.deiconify()
            self.window.attributes("-topmost", True)
        else:
            self.window.withdraw()

    def close(self):
        if self.window.winfo_exists():
            self.window.destroy()
