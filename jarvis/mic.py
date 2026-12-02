import io
import os
import sys
import wave
import subprocess
import tempfile
import numpy as np
import sounddevice as sd
from pynput import keyboard
from groq import Groq
from jarvis.brain import get_brain

# Audio Configuration
SAMPLE_RATE = 16000
CHANNELS = 1
DTYPE = np.int16

# Paths to your virtualenv piper and custom jarvis_voice.onnx
BASE_DIR = os.path.expanduser("~/jarvis-mac")
PIPER_BIN = os.path.join(sys.prefix, "bin", "piper")
PIPER_MODEL = os.path.join(BASE_DIR, "jarvis_voice.onnx")

# Fallback path if jarvis_voice.onnx is moved
if not os.path.exists(PIPER_MODEL):
    PIPER_MODEL = os.path.expanduser(
        "~/.cache/huggingface/hub/models--jgkawell--jarvis/snapshots/37f8763122312665f091d1fc760abaf1f79b02cc/en/en_GB/jarvis/medium/jarvis-medium.onnx"
    )

client = Groq(api_key=os.getenv("GROQ_API_KEY"))
brain = get_brain()

audio_frames = []
is_recording = False
stream = None

def speak_with_piper(text: str):
    """Synthesizes text using Piper TTS and plays via macOS afplay."""
    if os.path.exists(PIPER_BIN) and os.path.exists(PIPER_MODEL):
        try:
            with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tmp_wav:
                tmp_wav_path = tmp_wav.name

            # Run Piper to generate the WAV file
            proc = subprocess.Popen(
                [PIPER_BIN, "--model", PIPER_MODEL, "--output_file", tmp_wav_path],
                stdin=subprocess.PIPE,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL
            )
            proc.communicate(input=text.encode("utf-8"))

            # Play WAV via native macOS afplay
            subprocess.run(["afplay", tmp_wav_path])
            
            if os.path.exists(tmp_wav_path):
                os.remove(tmp_wav_path)
            return
        except Exception as e:
            print(f"[Piper error: {e}, falling back to system speech]")

    # Fallback to macOS speech if Piper isn't configured
    safe_text = text.replace('"', '\\"')
    subprocess.run(["say", "-v", "Daniel", safe_text])

def audio_callback(indata, frames, time_info, status):
    if is_recording:
        audio_frames.append(indata.copy())

def start_recording():
    global is_recording, audio_frames, stream
    if not is_recording:
        audio_frames = []
        is_recording = True
        print("\n[🎙️ Listening: Hold Ctrl and speak...]")
        stream = sd.InputStream(
            samplerate=SAMPLE_RATE,
            channels=CHANNELS,
            dtype=DTYPE,
            callback=audio_callback
        )
        stream.start()

def stop_recording():
    global is_recording, stream, audio_frames
    if is_recording:
        is_recording = False
        if stream:
            stream.stop()
            stream.close()
        print("[🛑 Processing audio...]")
        
        if not audio_frames:
            print("[No audio detected]")
            return

        audio_data = np.concatenate(audio_frames, axis=0)
        
        if len(audio_data) < SAMPLE_RATE * 0.5:
            print("[Audio snippet too short, ignored]")
            return

        wav_buffer = io.BytesIO()
        with wave.open(wav_buffer, "wb") as wf:
            wf.setnchannels(CHANNELS)
            wf.setsampwidth(2)
            wf.setframerate(SAMPLE_RATE)
            wf.writeframes(audio_data.tobytes())
        wav_buffer.seek(0)
        wav_buffer.name = "audio.wav"

        try:
            transcription = client.audio.transcriptions.create(
                file=wav_buffer,
                model="whisper-large-v3-turbo",
                language="en",
                response_format="json"
            )
            user_text = transcription.text.strip()
            if not user_text:
                print("[No speech detected in audio]")
                return

            print(f"\nTony Stark: {user_text}")
            
            response = brain.ask(user_text)
            print(f"JARVIS: {response}\n")

            speak_with_piper(response)

        except Exception as e:
            print(f"[Transcription / Brain Error: {e}]")

def on_press(key):
    if key in (keyboard.Key.ctrl, keyboard.Key.ctrl_l, keyboard.Key.ctrl_r):
        start_recording()

def on_release(key):
    if key in (keyboard.Key.ctrl, keyboard.Key.ctrl_l, keyboard.Key.ctrl_r):
        stop_recording()

def main():
    print("==================================================")
    print("  J.A.R.V.I.S. Push-to-Talk Initialized           ")
    print(f"  Voice Model: {os.path.basename(PIPER_MODEL)}")
    print("  Hold [Ctrl] to speak, release to process.       ")
    print("==================================================")
    with keyboard.Listener(on_press=on_press, on_release=on_release) as listener:
        listener.join()

if __name__ == "__main__":
    main()
