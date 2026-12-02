#!/usr/bin/env python3
"""
Standalone check for J.A.R.V.I.S.'s primary (Gradium) voice.

Run this on your own machine (where api.gradium.ai is reachable) to confirm the
cloud voice works end-to-end, independent of the GUI:

    python3 tools/voice_check.py
    python3 tools/voice_check.py "Good evening. All systems are online."

It exercises the exact production path (jarvis.gradium_tts.synthesize_wav),
writes the result to a temp .wav, and plays it with afplay. If Gradium is
unreachable or the key is rejected, it says so clearly and (optionally) falls
back to the local voice so you can still hear *something*.
"""

import os
import sys
import tempfile
import subprocess

# Ensure the repo root is importable when run from anywhere.
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from jarvis.gradium_tts import synthesize_wav, is_configured, _settings  # noqa: E402


def main() -> int:
    text = sys.argv[1] if len(sys.argv) > 1 else "JARVIS online. Voice check complete."

    api_key, voice_id, endpoint = _settings()
    print("── Gradium voice check ─────────────────────────────")
    print(f"  configured : {is_configured()}")
    print(f"  key length : {len(api_key)}")
    print(f"  voice_id   : {voice_id}")
    print(f"  endpoint   : {endpoint}")
    print(f"  text       : {text!r}")
    print("────────────────────────────────────────────────────")

    if not is_configured():
        print("✗ No GRADIUM_API_KEY found. Put it in .env or the environment.")
        return 2

    print("Synthesizing via Gradium…")
    wav = synthesize_wav(text)

    if not wav:
        print("✗ Gradium returned no audio (unreachable, or key/voice rejected).")
        print("  In the app this silently falls back to the local Piper/say voice.")
        return 1

    tmp = tempfile.NamedTemporaryFile(delete=False, suffix=".wav").name
    with open(tmp, "wb") as f:
        f.write(wav)
    print(f"✓ Got {len(wav)} WAV bytes → {tmp}")
    print("Playing (afplay)…")
    try:
        subprocess.run(["afplay", tmp], check=True)
        print("✓ Playback finished. That is Jarvis's Gradium voice.")
    finally:
        try:
            os.remove(tmp)
        except OSError:
            pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
