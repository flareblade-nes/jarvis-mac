"""
Streaming TTS with sentence-level streaming
Queues LLM tokens, extracts sentences, and streams to TTS for minimal TTFA
"""

import queue
import threading
import logging
import re
import time
import io
import os
import json
from typing import Optional, Callable, Any, Iterator
from dataclasses import dataclass

import numpy as np
import requests
import websockets

from jarvis.pipeline import mark

logger = logging.getLogger(__name__)


@dataclass
class TTSChunk:
    """A chunk of audio data ready for playback"""
    audio_data: np.ndarray
    sample_rate: int
    is_last: bool = False


class StreamingTTS:
    """
    Streaming TTS that processes sentences as they arrive from LLM stream.
    
    Architecture:
    LLM tokens -> Sentence buffer -> TTS worker -> Audio queue -> Playback worker
    """
    
    def __init__(
        self,
        backend: str = "piper",
        sample_rate: int = 22050,
        max_queue_size: int = 50,
    ):
        self.backend = backend
        self.sample_rate = sample_rate
        self.max_queue_size = max_queue_size
        
        # Queues for pipeline
        self._sentence_queue: queue.Queue[str] = queue.Queue(maxsize=max_queue_size)
        self._audio_queue: queue.Queue[Optional[np.ndarray]] = queue.Queue(maxsize=max_queue_size)
        
        # State
        self._sentence_buffer = ""
        self._running = False
        self._flushing = False
        
        # Threads
        self._tts_thread: Optional[threading.Thread] = None
        self._playback_thread: Optional[threading.Thread] = None
        
        # TTS backend
        self._tts_backend = self._get_backend(backend)
        
        # Playback
        self._playback_stream = None
        self._playback_lock = threading.Lock()
        
        # State
        self._running = False
        self._first_audio_played = False
        
        logger.info(f"StreamingTTS initialized with backend: {backend}")
    
    def _get_backend(self, backend: str) -> Callable[[str], np.ndarray]:
        """Get TTS backend function that returns audio array"""
        if backend == "piper":
            return self._piper_synthesize
        elif backend == "say":
            return self._say_synthesize
        elif backend == "vuilabs":
            return self._vuilabs_synthesize
        elif backend == "elevenlabs":
            return self._elevenlabs_synthesize
        elif backend == "gradium":
            return self._gradium_synthesize
        else:
            logger.warning(f"Unknown backend {backend}, falling back to piper")
            return self._piper_synthesize
    
    def _piper_synthesize(self, text: str) -> np.ndarray:
        """Synthesize speech using Piper ONNX model"""
        try:
            from piper import PiperVoice
            from piper.config import SynthesisConfig
            
            voice = PiperVoice.load(
                "jarvis_voice.onnx",
                config_path="jarvis_voice.onnx.json"
            )
            
            config = SynthesisConfig(
                length_scale=1.1,
                noise_scale=0.667,
                noise_w_scale=0.8,
            )
            
            audio_chunks = []
            for chunk in voice.synthesize(text, config):
                audio_float = np.frombuffer(chunk.audio_int16_bytes, dtype=np.int16).astype(np.float32) / 32768.0
                audio_chunks.append(audio_float)
            
            if audio_chunks:
                return np.concatenate(audio_chunks)
            return np.array([], dtype=np.float32)
            
        except Exception as e:
            logger.error(f"Piper synthesis error: {e}")
            return np.array([], dtype=np.float32)
    
    def _say_synthesize(self, text: str) -> np.ndarray:
        """Synthesize speech using macOS say command with temp file (fallback)"""
        import subprocess
        import tempfile
        import soundfile as sf
        import os
        
        try:
            with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tmp:
                tmp_path = tmp.name
            
            result = subprocess.run(
                ["say", "-v", "Daniel", "-r", "185", "-o", tmp_path, "--data-format=LEF32@22050", text],
                capture_output=True,
                check=True,
            )
            
            audio_data, sr = sf.read(tmp_path)
            os.unlink(tmp_path)
            
            if len(audio_data.shape) > 1:
                audio_data = audio_data.mean(axis=1)  # Convert to mono
            
            # Resample if needed
            if sr != self.sample_rate:
                import scipy.signal
                audio_data = scipy.signal.resample(audio_data, int(len(audio_data) * self.sample_rate / sr))
            
            return audio_data.astype(np.float32)
            
        except Exception as e:
            logger.error(f"macOS say synthesis error: {e}")
            return np.array([], dtype=np.float32)
    
    def _vuilabs_synthesize(self, text: str) -> np.ndarray:
        """Synthesize speech using Vuila Labs API"""
        import subprocess
        import os
        import requests
        
        try:
            from jarvis.config import load_config
            config = load_config()
            tts_config = config.get("tts", {})
            vuilabs_config = tts_config.get("vuilabs", {})
            
            api_key = os.getenv(vuilabs_config.get("api_key_env", "VUILABS_API_KEY"))
            voice_id = vuilabs_config.get("voice_id", "cv_37790892c396fca5232af8f9")
            api_url = vuilabs_config.get("api_url", "https://api.vuilabs.com/v1/text-to-speech")
            
            if not api_key:
                logger.error("Vuila Labs API key not found in environment")
                return np.array([], dtype=np.float32)
            
            # Call Vuila Labs API
            headers = {
                "X-API-Key": api_key,
                "Content-Type": "application/json"
            }
            
            payload = {
                "text": text,
                "voice_id": voice_id,
                "output_format": "wav",
                "sample_rate": self.sample_rate
            }
            
            response = requests.post(api_url, json=payload, headers=headers, timeout=30)
            
            if response.status_code != 200:
                logger.error(f"Vuila Labs API error: {response.status_code} - {response.text}")
                return np.array([], dtype=np.float32)
            
            # Parse audio from response
            import io
            import soundfile as sf
            
            audio_data, sr = sf.read(io.BytesIO(response.content))
            
            if len(audio_data.shape) > 1:
                audio_data = audio_data.mean(axis=1)  # Convert to mono
            
            # Resample if needed
            if sr != self.sample_rate:
                import scipy.signal
                audio_data = scipy.signal.resample(audio_data, int(len(audio_data) * self.sample_rate / sr))
            
            return audio_data.astype(np.float32)
            
        except Exception as e:
            logger.error(f"Vuila Labs synthesis error: {e}")
            return np.array([], dtype=np.float32)
    
    def _gradium_synthesize(self, text: str) -> np.ndarray:
        """Synthesize speech using Gradium API with WebSocket streaming for low latency."""
        import os
        import io
        import json
        import ssl
        import asyncio
        import websockets
        import soundfile as sf
        import base64
        
        try:
            from jarvis.config import load_config
            config = load_config()
            tts_config = config.get("tts", {})
            gradium_config = tts_config.get("gradium", {})
            
            api_key = os.getenv(gradium_config.get("api_key_env", "GRADIUM_API_KEY"))
            voice_id = gradium_config.get("voice_id", "0U4Leyv4TvnMX1fO")
            api_url = gradium_config.get("api_url", "wss://eu.api.gradium.ai/api/speech/tts")
            
            if not api_key:
                logger.error("Gradium API key not found in environment")
                return np.array([], dtype=np.float32)
            
            # Use the WebSocket streaming API for low latency
            uri = gradium_config.get("api_url", "wss://eu.api.gradium.ai/api/speech/tts")
            
            audio_chunks = []
            
            async def synthesize():
                # Gradium uses WebSocket for streaming TTS
                ssl_context = ssl.create_default_context()
                additional_headers = {"x-api-key": api_key}
                async with websockets.connect(uri, additional_headers={"x-api-key": api_key}) as websocket:
                    # Send setup message
                    setup = {
                        "type": "setup",
                        "voice_id": voice_id,
                        "model_name": "default",
                        "output_format": "wav",
                    }
                    await websocket.send(json.dumps(setup))
                    
                    # Wait for ready
                    ready = json.loads(await websocket.recv())
                    if ready.get("type") != "ready":
                        logger.error(f"Unexpected response: {ready}")
                        return
                    
                    # Send text
                    await websocket.send(json.dumps({"type": "text", "text": text}))
                    await websocket.send(json.dumps({"type": "end_of_stream"}))
                    
                    # Receive audio chunks
                    audio_chunks = []
                    async for message in websocket:
                        if isinstance(message, bytes):
                            audio_chunks.append(message)
                        elif isinstance(message, str):
                            try:
                                data = json.loads(message)
                                if data.get("type") == "audio":
                                    # Audio is base64 encoded
                                    import base64
                                    audio_chunks.append(base64.b64decode(data["audio"]))
                                elif data.get("type") == "end_of_stream":
                                    break
                            except json.JSONDecodeError:
                                pass
                    
                    return audio_chunks
            
            # Run the async synthesis
            try:
                audio_chunks = asyncio.run(synthesize())
            except RuntimeError:
                # If there's already an event loop running, create a new one
                loop = asyncio.new_event_loop()
                asyncio.set_event_loop(loop)
                audio_chunks = loop.run_until_complete(synthesize())
                loop.close()
            
            if not audio_chunks:
                logger.warning("Gradium returned empty audio")
                return np.array([], dtype=np.float32)
            
            # Combine all chunks
            audio_bytes = b"".join(audio_chunks)
            
            # Parse audio from bytes (Gradium returns WAV format)
            import io
            import soundfile as sf
            audio_data, sr = sf.read(io.BytesIO(b"".join(audio_chunks)))
            
            if len(audio_chunks) > 0 and isinstance(audio_chunks[0], str):
                # Base64 encoded chunks
                import base64
                audio_bytes = b"".join(base64.b64decode(chunk) for chunk in audio_chunks)
                audio_data, sr = sf.read(io.BytesIO(audio_bytes))
            else:
                # Raw PCM chunks
                audio_bytes = b"".join(audio_chunks)
                audio_data = np.frombuffer(b"".join(audio_chunks), dtype=np.int16).astype(np.float32) / 32768.0
                sr = 24000  # Gradium default
            
            if len(audio_data.shape) > 1:
                audio_data = audio_data.mean(axis=1)  # Convert to mono
            
            # Resample if needed
            if sr != self.sample_rate:
                import scipy.signal
                audio_data = scipy.signal.resample(audio_data, int(len(audio_data) * self.sample_rate / sr))
            
            return audio_data.astype(np.float32)
            
        except Exception as e:
            logger.error(f"Gradium synthesis error: {e}")
            return np.array([], dtype=np.float32)
    
    def _elevenlabs_synthesize(self, text: str) -> np.ndarray:
        import os
        import io
        import soundfile as sf
        import scipy.signal
        
        try:
            from jarvis.config import load_config
            config = load_config()
            tts_config = config.get("tts", {})
            elevenlabs_config = tts_config.get("elevenlabs", {})
            
            api_key = os.getenv(elevenlabs_config.get("api_key_env", "ELEVENLABS_API_KEY"))
            voice_id = elevenlabs_config.get("voice_id", "21m00Tcm4TlvDq8ikWAM")  # Default: Rachel
            model_id = elevenlabs_config.get("model_id", "eleven_flash_v2_5")  # Low latency model
            output_format = elevenlabs_config.get("output_format", "pcm_22050")
            
            if not api_key:
                logger.error("ElevenLabs API key not found in environment")
                return np.array([], dtype=np.float32)
            
            from elevenlabs.client import ElevenLabs
            client = ElevenLabs(api_key=api_key)
            
            # Use streaming for low latency
            audio_iterator = client.text_to_speech.stream(
                voice_id=voice_id,
                text=text,
                model_id=model_id,
                output_format="pcm_22050",  # 22.05kHz PCM for low latency
                optimize_streaming_latency=4,  # Maximum streaming latency optimization
            )
            
            # Collect audio chunks from the streaming response
            audio_chunks = []
            for chunk in audio_iterator:
                if chunk:
                    audio_chunks.append(chunk)
            
            if not audio_chunks:
                logger.warning("ElevenLabs returned empty audio")
                return np.array([], dtype=np.float32)
            
            # Combine all chunks
            audio_bytes = b"".join(audio_chunks)
            
            # Parse audio from bytes (ElevenLabs returns raw PCM for pcm_22050 format)
            audio_data = np.frombuffer(b"".join(audio_chunks), dtype=np.int16).astype(np.float32) / 32768.0
            
            # Resample if needed (ElevenLabs outputs at 22050Hz by default for pcm_22050)
            if self.sample_rate != 22050:
                import scipy.signal
                audio_data = scipy.signal.resample(audio_data, int(len(audio_data) * self.sample_rate / 22050))
            
            return audio_data.astype(np.float32)
            
        except Exception as e:
            logger.error(f"ElevenLabs synthesis error: {e}")
            return np.array([], dtype=np.float32)
    
    def start(self) -> None:
        """Start the TTS and playback workers"""
        if self._running:
            return
        
        self._running = True
        self._first_audio_played = False
        
        # Start TTS worker
        self._tts_thread = threading.Thread(target=self._tts_worker, daemon=True)
        self._tts_thread.start()
        
        # Start playback worker
        self._playback_thread = threading.Thread(target=self._playback_worker, daemon=True)
        self._playback_thread.start()
        
        logger.info("StreamingTTS workers started")
    
    def stop(self) -> None:
        """Stop the TTS and playback workers"""
        self._running = False
        
        # Signal workers to stop
        self._sentence_queue.put(None)
        self._audio_queue.put(None)
        
        # Wait for threads
        if self._tts_thread:
            self._tts_thread.join(timeout=2.0)
        if self._playback_thread:
            self._playback_thread.join(timeout=2.0)
        
        logger.info("StreamingTTS workers stopped")
    
    def _clean_text_for_tts(self, text: str) -> str:
        """Clean text for TTS - remove emojis, markdown, special chars"""
        if not text:
            return ""
        
        import re
        
        # Remove emojis
        emoji_pattern = re.compile(
            "["
            "\U0001F600-\U0001F64F"  # emoticons
            "\U0001F300-\U0001F5FF"  # symbols & pictographs
            "\U0001F680-\U0001F6FF"  # transport & map symbols
            "\U0001F1E0-\U0001F1FF"  # flags (iOS)
            "\U00002702-\U000027B0"
            "\U000024C2-\U0001F251"
            "]+", flags=re.UNICODE)
        text = emoji_pattern.sub('', text)
        
        # Remove markdown formatting
        text = re.sub(r'\*\*([^*]+)\*\*', r'\1', text)  # bold
        text = re.sub(r'\*([^*]+)\*', r'\1', text)      # italic
        text = re.sub(r'`([^`]+)`', r'\1', text)        # inline code
        text = re.sub(r'```[\s\S]*?```', '', text)      # code blocks
        text = re.sub(r'\[([^\]]+)\]\([^)]+\)', r'\1', text)  # links
        
        # Remove special characters but keep basic punctuation
        text = re.sub(r'[#@_~`]', '', text)
        
        # Collapse multiple spaces
        text = re.sub(r'\s+', ' ', text).strip()
        
        return text
    
    def feed_text(self, text: str) -> None:
        """
        Feed LLM text tokens, extract sentences, and queue for TTS.
        
        Args:
            text: Text chunk from LLM stream
        """
        if not self._running:
            self.start()
        
        # Clean text for TTS
        text = self._clean_text_for_tts(text)
        
        self._sentence_buffer += text
        
        # Split on sentence boundaries
        # Keep incomplete sentence in buffer
        sentences = re.split(r'(?<=[.!?])\s+', self._sentence_buffer)
        
        # If text doesn't end with punctuation, keep last part in buffer
        if not re.search(r'[.!?]\s*$', self._sentence_buffer):
            self._sentence_buffer = sentences.pop() if sentences else ""
        else:
            self._sentence_buffer = ""
        
        for sent in sentences:
            sent = sent.strip()
            if sent:
                try:
                    self._sentence_queue.put(sent, timeout=1.0)
                except queue.Full:
                    logger.warning("Sentence queue full, dropping sentence")
    
    def flush(self) -> None:
        """Flush remaining text in buffer and wait for completion"""
        self._flushing = True
        
        if self._sentence_buffer.strip():
            try:
                self._sentence_queue.put(self._sentence_buffer.strip(), timeout=1.0)
            except queue.Full:
                pass
        
        self._sentence_buffer = ""
        
        # Wait for queues to drain
        self._sentence_queue.join()
        self._audio_queue.join()
        
        self._flushing = False
    
    def _tts_worker(self) -> None:
        """Worker that synthesizes sentences to audio"""
        while True:
            try:
                sentence = self._sentence_queue.get(timeout=0.5)
                if sentence is None:  # Stop signal
                    self._audio_queue.put(None)
                    break
                
                try:
                    audio = self._tts_backend(sentence)
                    if len(audio) > 0:
                        self._audio_queue.put(audio, timeout=2.0)
                    else:
                        logger.warning(f"TTS produced empty audio for: {sentence[:50]}")
                except Exception as e:
                    logger.error(f"TTS synthesis error: {e}")
                finally:
                    self._sentence_queue.task_done()
            except queue.Empty:
                if not self._running:
                    break
                continue
            except Exception as e:
                logger.error(f"TTS worker error: {e}")
                if not self._running:
                    break
    
    def _playback_worker(self) -> None:
        """Worker that plays audio chunks"""
        import sounddevice as sd
        
        first_chunk = True
        
        while True:
            try:
                audio = self._audio_queue.get(timeout=0.5)
                if audio is None:  # Stop signal
                    break
                
                # Play audio
                try:
                    with self._playback_lock:
                        if first_chunk:
                            mark("tts_first_audio")
                            self._first_audio_played = True
                            first_chunk = False
                        
                        sd.play(audio, samplerate=self.sample_rate, device=1)
                        sd.wait()
                        
                except Exception as e:
                    logger.error(f"Playback error: {e}")
                finally:
                    self._audio_queue.task_done()
                    
            except queue.Empty:
                if not self._running:
                    break
                continue
            except Exception as e:
                logger.error(f"Playback worker error: {e}")
                if not self._running:
                    break
    
    def is_speaking(self) -> bool:
        """Check if currently speaking or has queued audio"""
        return (not self._sentence_queue.empty() or 
                not self._audio_queue.empty())
    
    def wait_until_done(self, timeout: Optional[float] = None) -> bool:
        """Wait until all queued audio has been played"""
        start = time.time()
        while self.is_speaking():
            if timeout and (time.time() - start) > timeout:
                return False
            time.sleep(0.05)
        return True


# Global instance for backward compatibility
_streaming_tts: Optional[StreamingTTS] = None
_tts_lock = threading.Lock()


def get_streaming_tts(backend: str = "piper") -> StreamingTTS:
    """Get or create global StreamingTTS instance"""
    global _streaming_tts
    with _tts_lock:
        if _streaming_tts is None:
            _streaming_tts = StreamingTTS(backend=backend)
        return _streaming_tts


def speak_streaming(text: str, backend: str = "piper") -> None:
    """Convenience function for streaming speech"""
    tts = get_streaming_tts(backend)
    tts.feed_text(text)
    tts.flush()


# Legacy compatibility
class SayBackend:
    """macOS built-in `say` command"""
    
    def __init__(self):
        from jarvis.config import load_config
        config = load_config()
        tts_cfg = config.get("tts", {})
        self.voice = tts_cfg.get("voice", "Daniel")
        self.rate = tts_cfg.get("rate", 200)
    
    def speak(self, text: str) -> None:
        if not text or not text.strip():
            return
        clean_text = text.replace('"', '').replace("'", "").strip()
        import subprocess
        import threading
        threading.Thread(
            target=lambda: subprocess.run(
                ["say", "-v", self.voice, "-r", str(self.rate), clean_text],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
            ),
            daemon=True
        ).start()


# Default TTS for backward compatibility
TTS = StreamingTTS


def get_tts(config=None):
    return StreamingTTS(backend="elevenlabs")
