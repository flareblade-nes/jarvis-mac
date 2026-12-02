"""Floating command-bar overlay (Spotlight-style) using tkinter."""

import tkinter as tk
from tkinter import ttk
import threading
import logging
from typing import Callable, Optional
from pathlib import Path

from jarvis.config import load_config
from jarvis.brain import get_brain
from jarvis.speaker import speak_full

logger = logging.getLogger(__name__)


class OverlayWindow:
    """Spotlight-style floating command bar."""

    def __init__(
        self,
        on_submit: Optional[Callable[[str, bool], str]] = None,
        hotkey: str = "cmd+/",
    ):
        self.on_submit = on_submit or self._default_submit
        self.hotkey = hotkey
        self.root: Optional[tk.Tk] = None
        self.entry: Optional[ttk.Entry] = None
        self.response_label: Optional[ttk.Label] = None
        self._visible = False
        self._brain = get_brain()

    def _default_submit(self, query: str, include_screen: bool) -> str:
        return self._brain.process(query, include_screen=include_screen)

    def show(self) -> None:
        """Show the overlay window."""
        if self._visible and self.root:
            self._focus_entry()
            return

        self._create_window()
        self._visible = True
        self.root.deiconify()
        self.root.lift()
        self.root.attributes("-topmost", True)
        self._focus_entry()

    def hide(self) -> None:
        """Hide the overlay window."""
        if self.root:
            self.root.withdraw()
        self._visible = False

    def toggle(self) -> None:
        """Toggle overlay visibility."""
        if self._visible:
            self.hide()
        else:
            self.show()

    def _create_window(self) -> None:
        self.root = tk.Tk()
        self.root.title("Jarvis")
        self.root.overrideredirect(True)
        self.root.attributes("-topmost", True)
        self.root.attributes("-alpha", 0.95)

        screen_width = self.root.winfo_screenwidth()
        screen_height = self.root.winfo_screenheight()
        window_width = 700
        window_height = 120
        x = (screen_width - window_width) // 2
        y = int(screen_height * 0.15)
        self.root.geometry(f"{window_width}x{window_height}+{x}+{y}")

        self.root.configure(bg="#1e1e2e")

        style = ttk.Style()
        style.theme_use("clam")
        style.configure("Overlay.TFrame", background="#1e1e2e")
        style.configure("Overlay.TEntry", fieldbackground="#282a36", foreground="#f8f8f2", borderwidth=0, font=("SF Pro Display", 16))
        style.configure("Overlay.TLabel", background="#1e1e2e", foreground="#6272a4", font=("SF Pro Display", 12))

        main_frame = ttk.Frame(self.root, style="Overlay.TFrame", padding=20)
        main_frame.pack(fill=tk.BOTH, expand=True)

        icon_label = ttk.Label(main_frame, text="⌘", style="Overlay.TLabel", font=("SF Pro Display", 20))
        icon_label.pack(side=tk.LEFT, padx=(0, 10))

        self.entry = ttk.Entry(main_frame, style="Overlay.TEntry", font=("SF Pro Display", 16))
        self.entry.pack(side=tk.LEFT, fill=tk.X, expand=True, ipady=8)
        self.entry.bind("<Return>", self._on_submit)
        self.entry.bind("<Escape>", lambda e: self.hide())

        self.response_label = ttk.Label(main_frame, text="", style="Overlay.TLabel", wraplength=600)
        self.response_label.pack(fill=tk.X, pady=(10, 0))

        self.root.bind("<FocusOut>", self._on_focus_out)
        self.root.protocol("WM_DELETE_WINDOW", self.hide)

    def _focus_entry(self) -> None:
        if self.entry:
            self.entry.focus_set()
            self.entry.delete(0, tk.END)
            self.response_label.config(text="")

    def _on_submit(self, event) -> None:
        query = self.entry.get().strip()
        if not query:
            self.hide()
            return

        include_screen = query.lower().startswith("screen")
        if include_screen:
            query = query[6:].strip()

        self.response_label.config(text="Thinking...")
        self.root.update()

        def process_query():
            try:
                response = self.on_submit(query, include_screen)
                self.root.after(0, lambda: self._show_response(response))
                speak_full(response)
            except Exception as e:
                logger.error(f"Query processing failed: {e}")
                self.root.after(0, lambda: self._show_response(f"Error: {e}"))

        threading.Thread(target=process_query, daemon=True).start()

    def _show_response(self, response: str) -> None:
        if self.response_label:
            self.response_label.config(text=response)

    def _on_focus_out(self, event) -> None:
        if self._visible:
            self.root.after(100, self._check_focus)

    def _check_focus(self) -> None:
        if self.root and self.root.winfo_exists():
            focused = self.root.focus_get()
            if focused is None or not str(focused).startswith(str(self.root)):
                self.hide()

    def run(self) -> None:
        """Run the tkinter main loop (blocking)."""
        if self.root:
            self.root.mainloop()


def create_overlay_from_config() -> OverlayWindow:
    """Factory to create overlay from config."""
    config = load_config()
    hotkeys_cfg = config.get("hotkeys", {})
    return OverlayWindow(hotkey=hotkeys_cfg.get("overlay", "cmd+/"))


if __name__ == "__main__":
    logging.basicConfig(level=logging.DEBUG)
    overlay = create_overlay_from_config()
    overlay.show()
    overlay.run()
