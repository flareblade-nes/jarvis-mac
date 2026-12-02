import io
import wave
import threading
import pyaudio
import speech_recognition as sr
import logging

logger = logging.getLogger(__name__)

class JarvisListener:
    def __init__(self):
        self.is_listening = False
        self.audio_frames = []
        self.rate = 16000
        self.channels = 1
        self.chunk = 1024
        self.format = pyaudio.paInt16
        self.p = None
        self.stream = None
        self.recognizer = sr.Recognizer()
        self._thread = None

    def _record_worker(self):
        try:
            self.p = pyaudio.PyAudio()
            self.stream = self.p.open(
                format=self.format,
                channels=self.channels,
                rate=self.rate,
                input=True,
                frames_per_buffer=self.chunk
            )
            while self.is_listening:
                data = self.stream.read(self.chunk, exception_on_overflow=False)
                self.audio_frames.append(data)
        except Exception as e:
            print(f"[Listener Error] {e}")
        finally:
            if self.stream:
                try:
                    self.stream.stop_stream()
                    self.stream.close()
                except Exception:
                    pass
            if self.p:
                try:
                    self.p.terminate()
                except Exception:
                    pass

    def start_listening(self):
        if self.is_listening:
            return
        self.is_listening = True
        self.audio_frames = []
        self._thread = threading.Thread(target=self._record_worker, daemon=True)
        self._thread.start()

    def stop_listening(self):
        if not self.is_listening:
            return ""
        self.is_listening = False
        if self._thread:
            self._thread.join(timeout=1.0)

        if not self.audio_frames:
            return ""

        raw_data = b''.join(self.audio_frames)
        wav_io = io.BytesIO()
        with wave.open(wav_io, 'wb') as wf:
            wf.setnchannels(self.channels)
            wf.setsampwidth(2)
            wf.setframerate(self.rate)
            wf.writeframes(raw_data)
        
        wav_io.seek(0)
        try:
            with sr.AudioFile(wav_io) as source:
                audio_data = self.recognizer.record(source)
                text = self.recognizer.recognize_google(audio_data)
                logger.debug(f"STT result: {text}")
                return text
        except Exception:
            return ""
