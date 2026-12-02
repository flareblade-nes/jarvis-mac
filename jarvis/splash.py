import os
import time
import subprocess
import threading
import tkinter as tk
import imageio
from PIL import Image, ImageTk

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ASSETS_DIR = os.path.join(BASE_DIR, "jarvis", "assets")

def find_intro_video():
    candidate_dirs = [ASSETS_DIR, BASE_DIR]
    video_names = ["intro.mp4", "startup.mp4", "intro.mov", "jarvis_intro.mp4"]
    for d in candidate_dirs:
        if not os.path.exists(d):
            continue
        for name in video_names:
            p = os.path.join(d, name)
            if os.path.exists(p):
                return p
    return None

def play_intro_video():
    video_path = find_intro_video()
    if not video_path:
        return

    splash = tk.Tk()
    splash.title("J.A.R.V.I.S.")
    splash.geometry("980x560")
    splash.configure(bg="#000000")
    splash.resizable(False, False)

    lbl_video = tk.Label(splash, bg="#000000")
    lbl_video.pack(fill="both", expand=True)

    try:
        reader = imageio.get_reader(video_path, "ffmpeg")
        fps = reader.get_meta_data().get("fps", 30.0)
    except Exception as e:
        print(f"[SPLASH ERROR] {e}")
        splash.destroy()
        return

    # Start audio process
    audio_proc = subprocess.Popen(["afplay", video_path])

    state = {
        "running": True,
        "start_time": time.time(),
        "frame_idx": 0
    }

    def _close(event=None):
        if state["running"]:
            state["running"] = False
            try:
                audio_proc.terminate()
            except Exception:
                pass
            try:
                reader.close()
            except Exception:
                pass
            splash.destroy()

    # ONLY Escape skips the video. Spacebar, clicks, and keys do NOTHING (cannot pause).
    splash.bind("<Escape>", _close)
    splash.bind("<KeyPress-q>", _close)
    splash.bind("<space>", lambda e: "break")
    splash.bind("<Button-1>", lambda e: "break")

    def _render():
        if not state["running"]:
            return

        elapsed = time.time() - state["start_time"]
        target_frame = int(elapsed * fps)

        try:
            # Advance reader to sync accurately with real elapsed time
            frame = None
            while state["frame_idx"] <= target_frame:
                frame = reader.get_data(state["frame_idx"])
                state["frame_idx"] += 1

            if frame is not None:
                h, w, _ = frame.shape
                scale = min(980 / w, 560 / h)
                nw, nh = max(1, int(w * scale)), max(1, int(h * scale))

                img = Image.fromarray(frame).resize((nw, nh), Image.Resampling.BILINEAR)
                imgtk = ImageTk.PhotoImage(image=img)
                lbl_video.imgtk = imgtk
                lbl_video.configure(image=imgtk)

            splash.after(10, _render)
        except (IndexError, StopIteration):
            _close()
        except Exception:
            _close()

    splash.after(20, _render)
    splash.mainloop()
