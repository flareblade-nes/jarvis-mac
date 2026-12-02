import tkinter as tk
import threading
import os
import subprocess
from pathlib import Path
from PIL import Image, ImageTk

from jarvis.config import load_config
from jarvis.settings_ui import open_settings
from jarvis.brain import ask_jarvis
from jarvis.speaker import speak_full
from jarvis.listener import JarvisListener

class JarvisHUD(tk.Tk):
    def __init__(self):
        super().__init__()
        self.config_data = load_config()
        
        self.title("J.A.R.V.I.S.")
        self.geometry("420x520")
        self.configure(bg="#0B131B")
        self.resizable(False, False)

        self.listener = JarvisListener()
        self._is_shutting_down = False
        self._outro_process = None
        self.protocol("WM_DELETE_WINDOW", self._trigger_shutdown)
        self.avatar_img_tk = None

        self._build_ui()
        self._bind_shortcuts()

    def _build_ui(self):
        accent = self.config_data.get("hud_accent_color", "#58A6FF")

        # Top Bar with Title and Settings Button
        top_bar = tk.Frame(self, bg="#0B131B")
        top_bar.pack(fill="x", padx=15, pady=(15, 5))

        self.lbl_title = tk.Label(top_bar, text="J.A.R.V.I.S.", font=("Courier", 14, "bold"), fg=accent, bg="#0B131B")
        self.lbl_title.pack(side="left")

        btn_settings = tk.Button(
            top_bar, text="⚙ SETTINGS", font=("Courier", 9, "bold"),
            bg="#161B22", fg=accent, activebackground="#21262D", activeforeground="#FFFFFF",
            relief="flat", cursor="hand2", command=self._open_settings
        )
        btn_settings.pack(side="right")

        # Avatar Display
        self.avatar_canvas = tk.Canvas(self, width=90, height=90, bg="#161B22", highlightthickness=1, highlightbackground=accent)
        self.avatar_canvas.pack(pady=10)
        self._refresh_avatar()

        # User Greeting
        call_sign = self.config_data.get("call_sign", "sir")
        self.lbl_user = tk.Label(self, text=f"Online - Ready, {call_sign}.", font=("Courier", 10), fg="#8B949E", bg="#0B131B")
        self.lbl_user.pack(pady=2)

        # Status / Response Area
        self.txt_display = tk.Text(self, height=8, width=42, bg="#161B22", fg="#C9D1D9", font=("Courier", 10), wrap="word", relief="flat", padx=10, pady=10)
        self.txt_display.insert("1.0", f"Awaiting command, {call_sign}...\n\n• Hold [SPACE] to talk\n• Press [Cmd + ,] for Settings")
        self.txt_display.configure(state="disabled")
        self.txt_display.pack(pady=15, padx=20)

        # Push to Talk / Status Indicator
        self.btn_talk = tk.Button(
            self, text="HOLD [SPACE] TO TALK", font=("Courier", 11, "bold"),
            bg="#1F6FEB", fg="#FFFFFF", relief="flat", height=2
        )
        self.btn_talk.pack(fill="x", padx=25, pady=(0, 10))

    def _refresh_avatar(self):
        self.avatar_canvas.delete("all")
        path = self.config_data.get("avatar_path", "")
        if path and os.path.exists(path):
            try:
                img = Image.open(path).resize((90, 90), Image.Resampling.LANCZOS)
                self.avatar_img_tk = ImageTk.PhotoImage(img)
                self.avatar_canvas.create_image(45, 45, image=self.avatar_img_tk)
                return
            except Exception:
                pass
        self.avatar_canvas.create_text(45, 45, text="AVATAR", fill=self.config_data.get("hud_accent_color", "#58A6FF"), font=("Courier", 9, "bold"))

    def _bind_shortcuts(self):
        # Settings shortcuts (Cmd+, and Ctrl+,)
        self.bind("<Command-comma>", lambda e: self._open_settings())
        self.bind("<Control-comma>", lambda e: self._open_settings())

        # Hold-to-Talk via Spacebar
        self.bind("<KeyPress-space>", self._on_space_press)
        self.bind("<KeyRelease-space>", self._on_space_release)
        self.bind("<Escape>", self._skip_outro)

    def _trigger_shutdown(self):
        if self._is_shutting_down:
            return
        self._is_shutting_down = True
        if not self.config_data.get("enable_outro", True):
            self.destroy()
            return
        outro_path = Path(__file__).resolve().parent.parent / "outro.mp3"
        if not outro_path.is_file():
            self.destroy()
            return
        try:
            self._outro_process = subprocess.Popen(
                ["afplay", str(outro_path)],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        except OSError:
            self.destroy()
            return
        self._wait_for_outro()

    def _wait_for_outro(self):
        if self._outro_process is None or self._outro_process.poll() is not None:
            self.destroy()
            return
        self.after(100, self._wait_for_outro)

    def _skip_outro(self, event=None):
        if not self._is_shutting_down:
            return
        if self._outro_process is not None and self._outro_process.poll() is None:
            self._outro_process.terminate()
        self.destroy()
        return "break"

    def _open_settings(self):
        open_settings(self, on_save_callback=self._on_settings_saved)

    def _on_settings_saved(self, new_config):
        self.config_data = new_config
        accent = new_config.get("hud_accent_color", "#58A6FF")
        call_sign = new_config.get("call_sign", "sir")
        
        self.lbl_title.configure(fg=accent)
        self.avatar_canvas.configure(highlightbackground=accent)
        self.lbl_user.configure(text=f"Online - Ready, {call_sign}.")
        self._refresh_avatar()

    def _set_status(self, text):
        self.txt_display.configure(state="normal")
        self.txt_display.delete("1.0", tk.END)
        self.txt_display.insert("1.0", text)
        self.txt_display.configure(state="disabled")

    def _set_status_from_worker(self, text):
        """Schedule status changes on Tk's main thread."""
        self.after(0, self._set_status, text)

    def _set_talk_button(self, text, bg=None):
        """Schedule button changes on Tk's main thread."""
        options = {"text": text}
        if bg is not None:
            options["bg"] = bg
        self.after(0, lambda: self.btn_talk.configure(**options))

    def _on_space_press(self, event):
        if not self.listener.is_listening:
            self.btn_talk.configure(bg="#D9383A", text="RECORDING... [RELEASE TO SEND]")
            self.listener.start_listening()

    def _on_space_release(self, event):
        if self.listener.is_listening:
            self.btn_talk.configure(bg="#1F6FEB", text="PROCESSING...")
            
            def _pipeline():
                try:
                    query_text = self.listener.stop_listening()
                    if not query_text:
                        self._set_status_from_worker("No speech detected.")
                        return

                    self._set_status_from_worker(f"You: {query_text}\n\nThinking...")
                    reply = ask_jarvis(query_text)
                    self._set_status_from_worker(f"You: {query_text}\n\nJ.A.R.V.I.S.: {reply}")
                    speak_full(reply)
                except Exception as exc:
                    self._set_status_from_worker(f"Sorry, something went wrong: {exc}")
                finally:
                    self._set_talk_button("HOLD [SPACE] TO TALK", bg="#1F6FEB")

            threading.Thread(target=_pipeline, daemon=True).start()

def main():
    app = JarvisHUD()
    app.mainloop()

if __name__ == "__main__":
    main()
