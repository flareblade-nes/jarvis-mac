"""Jarvis application entry point."""

import shutil
import subprocess
from pathlib import Path


INTRO_PATH = Path(__file__).resolve().parent / "assets" / "intro.mp4"


def play_intro():
    """Play the optional startup video before initializing Tkinter."""
    from jarvis.config import load_config

    config = load_config()
    if not config.get("enable_intro", True):
        return

    ffplay = shutil.which("ffplay")
    if not INTRO_PATH.is_file() or not ffplay:
        return

    try:
        subprocess.run(
            [ffplay, "-autoexit", "-fs", "-noborder", "-loglevel", "quiet", str(INTRO_PATH)],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )
    except OSError:
        # Keep the HUD available if the video player cannot launch.
        pass


def main():
    play_intro()
    from jarvis.gui import main as start_gui

    start_gui()


if __name__ == "__main__":
    main()
