import os
import logging
import re
import random
import threading
import queue
import subprocess
import numpy as np
import sounddevice as sd
from jarvis.config import load_config
from jarvis.pipeline import mark

logger = logging.getLogger(__name__)


class PiperStreamingBackend:
    """Piper TTS with true streaming - audio plays while generating."""

    def __init__(self):
        self.model_path = "jarvis_voice.onnx"
        self.config_path = "jarvis_voice.onnx.json"
        self.ready = os.path.exists(self.model_path)
        self._voice = None
        self._lock = threading.Lock()
        self.sample_rate = 22050

    def _get_voice(self):
        if self._voice is None:
            with self._lock:
                if self._voice is None:
                    from piper import PiperVoice
                    self._voice = PiperVoice.load(self.model_path, config_path=self.config_path)
        return self._voice

    def speak(self, text: str) -> None:
        if not text or not text.strip():
            return

        clean_text = re.sub(r'[*_#`-]', '', text).replace('"', '').replace("'", "").strip()
        clean_text = self._casualify(clean_text)

        def _speak():
            try:
                from piper.config import SynthesisConfig
                voice = self._get_voice()
                # Use model defaults with adjustments for clarity:
                # length_scale: 1.15 (model default) -> 1.1 for slightly slower, clearer speech
                # noise_scale: 0.667 (model default) for natural variation
                # noise_w_scale: 0.8 (model default) 
                # sentence_silence: 0.3s pause between sentences for clarity
                config = SynthesisConfig(
                    length_scale=1.1,
                    noise_scale=0.667,
                    noise_w_scale=0.8,
                    sentence_silence=0.3
                )

                audio_queue = queue.Queue(maxsize=20)
                playback_done = threading.Event()
                first_audio_marked = False

                def audio_callback(outdata, frames, time, status):
                    nonlocal first_audio_marked
                    if status:
                        logger.warning(f"Stream status: {status}")
                    try:
                        chunk = audio_queue.get(timeout=0.5)
                        if chunk is None:
                            raise sd.CallbackStop
                        # Pad or truncate to match frames
                        if len(chunk) < frames:
                            outdata[:len(chunk), 0] = chunk
                            outdata[len(chunk):, 0] = 0
                        else:
                            outdata[:, 0] = chunk[:frames]
                            # Put back remainder
                            if len(chunk) > frames:
                                audio_queue.put_nowait(chunk[frames:])
                        if not first_audio_marked:
                            mark("tts_first_audio")
                            first_audio_marked = True
                    except queue.Empty:
                        outdata.fill(0)

                mark("tts_start")
                stream = sd.OutputStream(
                    samplerate=self.sample_rate,
                    channels=1,
                    dtype='float32',
                    callback=audio_callback,
                    blocksize=512,
                    device=1,
                )

                with stream:
                    def generate():
                        try:
                            for chunk in voice.synthesize(clean_text, config):
                                audio_float = np.frombuffer(chunk.audio_int16_bytes, dtype=np.int16).astype(np.float32) / 32768.0
                                audio_queue.put(audio_float)
                        finally:
                            audio_queue.put(None)

                    gen_thread = threading.Thread(target=generate, daemon=True)
                    gen_thread.start()
                    gen_thread.join()

            except Exception as e:
                logger.error(f"TTS streaming error: {e}")

        threading.Thread(target=_speak, daemon=True).start()

    def speak_blocking(self, text: str) -> None:
        if not text or not text.strip():
            return
        clean_text = re.sub(r'[*_#`-]', '', text).replace('"', '').replace("'", "").strip()
        clean_text = self._casualify(clean_text)
        try:
            from piper.config import SynthesisConfig
            voice = self._get_voice()
            config = SynthesisConfig(
                length_scale=1.1,
                noise_scale=0.667,
                noise_w_scale=0.8
            )

            audio_queue = queue.Queue(maxsize=20)

            def audio_callback(outdata, frames, time, status):
                if status:
                    logger.warning(f"Stream status: {status}")
                try:
                    chunk = audio_queue.get(timeout=0.5)
                    if chunk is None:
                        raise sd.CallbackStop
                    if len(chunk) < frames:
                        outdata[:len(chunk), 0] = chunk
                        outdata[len(chunk):, 0] = 0
                    else:
                        outdata[:, 0] = chunk[:frames]
                        if len(chunk) > frames:
                            audio_queue.put_nowait(chunk[frames:])
                except queue.Empty:
                    outdata.fill(0)

            stream = sd.OutputStream(
                samplerate=self.sample_rate,
                channels=1,
                dtype='float32',
                callback=audio_callback,
                blocksize=512,
                device=1,
            )

            with stream:
                def generate():
                    try:
                        for chunk in voice.synthesize(clean_text, config):
                            audio_float = np.frombuffer(chunk.audio_int16_bytes, dtype=np.int16).astype(np.float32) / 32768.0
                            audio_queue.put(audio_float)
                    finally:
                        audio_queue.put(None)

                generate()  # Blocking generation

        except Exception as e:
            logger.error(f"TTS streaming error: {e}")

    def _casualify(self, text: str) -> str:
        contractions = {
            r"\bI am\b": "I'm", r"\bI will\b": "I'll", r"\bI would\b": "I'd", r"\bI have\b": "I've",
            r"\byou are\b": "you're", r"\byou will\b": "you'll", r"\byou would\b": "you'd", r"\byou have\b": "you've",
            r"\bwe are\b": "we're", r"\bwe will\b": "we'll", r"\bwe would\b": "we'd", r"\bwe have\b": "we've",
            r"\bthey are\b": "they're", r"\bthey will\b": "they'll", r"\bthey would\b": "they'd", r"\bthey have\b": "they've",
            r"\bit is\b": "it's", r"\bit will\b": "it'll", r"\bthat is\b": "that's",
            r"\bthere is\b": "there's", r"\bhere is\b": "here's",
            r"\bdo not\b": "don't", r"\bdoes not\b": "doesn't", r"\bdid not\b": "didn't",
            r"\bcannot\b": "can't", r"\bcould not\b": "couldn't", r"\bshould not\b": "shouldn't",
            r"\bwould not\b": "wouldn't", r"\bis not\b": "isn't", r"\bare not\b": "aren't",
            r"\bwas not\b": "wasn't", r"\bwere not\b": "weren't",
        }
        for pattern, repl in contractions.items():
            text = re.sub(pattern, repl, text, flags=re.IGNORECASE)

        if random.random() < 0.1:
            fillers = ["So, ", "Anyway, ", "Right, ", "Okay, ", "Sure, "]
            text = random.choice(fillers) + text

        text = re.sub(r'\b(Sir|Mr\. Stark)[,\.]?\s*', '', text, flags=re.IGNORECASE)
        return text


class SayBackend:
    """macOS built-in `say` command - instant, no generation delay."""

    def __init__(self):
        config = load_config()
        tts_cfg = config.get("tts", {})
        self.voice = tts_cfg.get("voice", "Daniel")
        self.rate = tts_cfg.get("rate", 200)

    def speak(self, text: str) -> None:
        if not text or not text.strip():
            return
        clean_text = re.sub(r'[*_#`-]', '', text).replace('"', '').replace("'", "").strip()
        clean_text = self._casualify(clean_text)
        threading.Thread(
            target=lambda: __import__('subprocess').run(
                ["say", "-v", self.voice, "-r", str(self.rate), clean_text],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
            ),
            daemon=True
        ).start()

    def _casualify(self, text: str) -> str:
        contractions = {
            r"\bI am\b": "I'm", r"\bI will\b": "I'll", r"\bI would\b": "I'd", r"\bI have\b": "I've",
            r"\byou are\b": "you're", r"\byou will\b": "you'll", r"\byou would\b": "you'd", r"\byou have\b": "you've",
            r"\bwe are\b": "we're", r"\bwe will\b": "we'll", r"\bwe would\b": "we'd", r"\bwe have\b": "we've",
            r"\bthey are\b": "they're", r"\bthey will\b": "they'll", r"\bthey would\b": "they'd", r"\bthey have\b": "they've",
            r"\bit is\b": "it's", r"\bit will\b": "it'll", r"\bthat is\b": "that's",
            r"\bthere is\b": "there's", r"\bhere is\b": "here's",
            r"\bdo not\b": "don't", r"\bdoes not\b": "doesn't", r"\bdid not\b": "didn't",
            r"\bcannot\b": "can't", r"\bcould not\b": "couldn't", r"\bshould not\b": "shouldn't",
            r"\bwould not\b": "wouldn't", r"\bis not\b": "isn't", r"\bare not\b": "aren't",
            r"\bwas not\b": "wasn't", r"\bwere not\b": "weren't",
        }
        for pattern, repl in contractions.items():
            text = re.sub(pattern, repl, text, flags=re.IGNORECASE)
        if random.random() < 0.1:
            text = random.choice(["So, ", "Anyway, ", "Right, ", "Okay, ", "Sure, "]) + text
        return re.sub(r'\b(Sir|Mr\. Stark)[,\.]?\s*', '', text, flags=re.IGNORECASE)


ElevenLabsBackend = PiperStreamingBackend
CoquiTTSBackend = PiperStreamingBackend

# Default to macOS built-in `say` - instant startup, clear pronunciation, no model loading
TTS = StreamingTTS

def get_tts(config=None):
    return StreamingTTS(backend='say')