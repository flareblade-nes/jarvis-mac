import threading
import numpy as np
import pyaudio
import openwakeword.utils
from openwakeword.model import Model


class WakeWordDetector:
    """On-device detector that consumes frames from the shared mic stream."""

    def __init__(self, model_name="hey_jarvis", threshold=0.4, vad_threshold=0.5):
        self.model_name = model_name
        self.threshold = threshold
        self.vad_threshold = vad_threshold
        self.last_confidence = 0.0
        openwakeword.utils.download_models()
        self.model = Model(
            wakeword_models=[model_name], vad_threshold=vad_threshold,
            inference_framework="onnx",
        )

    def detect(self, audio_int16):
        self.model.predict(audio_int16)
        self.last_confidence = max(
            (float(scores[-1]) for scores in self.model.prediction_buffer.values() if len(scores)),
            default=0.0,
        )
        return self.last_confidence >= self.threshold

    def reset(self):
        self.model.reset()

class WakeWordListener:
    def __init__(self, on_wake_detected, model_name="hey_jarvis", threshold=0.5):
        self.on_wake_detected = on_wake_detected
        self.model_name = model_name
        self.threshold = threshold
        self.is_running = False
        self.thread = None

        # 16kHz, 16-bit mono audio is required by openwakeword
        self.FORMAT = pyaudio.paInt16
        self.CHANNELS = 1
        self.RATE = 16000
        self.CHUNK = 1280  # 80ms chunk

        # Auto-download models if missing
        try:
            openwakeword.utils.download_models()
        except Exception as e:
            print(f"[JARVIS WakeWord] Model check: {e}")

        # Initialize model
        self.oww_model = Model(
            wakeword_models=[self.model_name], vad_threshold=0.5,
            inference_framework="onnx",
        )

    def _listen_loop(self):
        audio = pyaudio.PyAudio()
        try:
            stream = audio.open(
                format=self.FORMAT,
                channels=self.CHANNELS,
                rate=self.RATE,
                input=True,
                frames_per_buffer=self.CHUNK
            )
        except Exception as e:
            print(f"[JARVIS WakeWord] Microphone stream error: {e}")
            audio.terminate()
            return

        print("[JARVIS WakeWord] Active listening for 'Hey JARVIS'...")

        while self.is_running:
            try:
                raw_data = stream.read(self.CHUNK, exception_on_overflow=False)
                audio_data = np.frombuffer(raw_data, dtype=np.int16)

                # Feed audio chunk into wake-word engine
                prediction = self.oww_model.predict(audio_data)

                # Check confidence score
                for key, score in self.oww_model.prediction_buffer.items():
                    if score[-1] >= self.threshold:
                        print(f"[JARVIS WakeWord] Triggered! ({key}: {score[-1]:.2f})")
                        self.oww_model.reset()
                        self.on_wake_detected()
            except Exception as e:
                print(f"[JARVIS WakeWord] Error during capture: {e}")
                break

        stream.stop_stream()
        stream.close()
        audio.terminate()

    def start(self):
        if not self.is_running:
            self.is_running = True
            self.thread = threading.Thread(target=self._listen_loop, daemon=True)
            self.thread.start()

    def stop(self):
        self.is_running = False
        if self.thread and self.thread.is_alive():
            self.thread.join(timeout=1.0)
