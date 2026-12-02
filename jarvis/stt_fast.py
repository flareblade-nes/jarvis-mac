"""
Fast local STT using faster-whisper with tiny.en model
Optimized for low latency (~300-500ms) on macOS CPU
"""

import numpy as np
import logging
import os
from typing import Optional

logger = logging.getLogger(__name__)


class FastWhisperSTT:
    """Fast local STT using faster-whisper (tiny.en model, int8 quantization)"""
    
    def __init__(
        self,
        model_size: str = "tiny.en",
        device: str = "cpu",
        compute_type: str = "int8",
        sample_rate: int = 16000,
        language: str = "en",
    ):
        self.model_size = model_size
        self.device = device
        self.compute_type = compute_type
        self.sample_rate = sample_rate
        self.language = language
        self._model = None
        self._lock = __import__('threading').Lock()
        self.last_error = ""
        
        # DO NOT load model in constructor - lazy load on first use
    
    def _ensure_model_loaded(self) -> None:
        """Lazy-load and warm up the model"""
        if self._model is None:
            with self._lock:
                if self._model is None:
                    # Hugging Face's default download timeouts are long enough
                    # to leave push-to-talk looking hung on restricted networks.
                    os.environ.setdefault("HF_HUB_ETAG_TIMEOUT", "10")
                    os.environ.setdefault("HF_HUB_DOWNLOAD_TIMEOUT", "20")
                    from faster_whisper import WhisperModel
                    logger.info(f"Loading faster-whisper model: {self.model_size} ({self.compute_type})")
                    self._model = WhisperModel(
                        self.model_size,
                        device=self.device,
                        compute_type=self.compute_type,
                    )
                    # Warm up with dummy audio
                    dummy_audio = np.zeros(self.sample_rate, dtype=np.float32)
                    list(self._model.transcribe(dummy_audio, language=self.language, vad_filter=True))
                    logger.info(f"faster-whisper {self.model_size} loaded and warmed up")
    
    def transcribe(self, audio_int16: np.ndarray) -> str:
        """
        Transcribe audio from int16 numpy array
        
        Args:
            audio_int16: Audio data as int16 numpy array (mono, 16kHz)
            
        Returns:
            Transcribed text string
        """
        try:
            self.last_error = ""
            if self._model is None:
                self._ensure_model_loaded()

            if len(audio_int16) == 0:
                return ""

            # Convert int16 to float32 normalized
            audio_float = audio_int16.astype(np.float32) / 32768.0

            # Transcribe with VAD filtering for better endpoint detection
            segments, info = self._model.transcribe(
                audio_float,
                language=self.language,
                # Ambient capture already ends on local silence detection.
                # Running a second VAD pass here adds latency and can trim quiet speech.
                vad_filter=False,
                beam_size=1,  # Fastest decoding
                best_of=1,
                temperature=0.0,
            )
            
            # Combine segments
            text = " ".join([seg.text for seg in segments]).strip()
            return text
            
        except Exception as e:
            self.last_error = str(e)
            logger.error(f"faster-whisper transcription error: {e}")
            return ""
    
    def warmup(self) -> None:
        """Explicitly warm up the model"""
        self._ensure_model_loaded()


# Backward compatibility
WhisperSTT = FastWhisperSTT

def get_stt(config=None):
    """Factory function for backward compatibility"""
    return FastWhisperSTT()
