"""
Silero VAD (Voice Activity Detection) for automatic speech endpointing
Optimized for low latency (~300-500ms trailing silence detection)
Gracefully falls back to energy-based VAD if Silero fails to load
"""

import numpy as np
import threading
import logging
from typing import Optional

logger = logging.getLogger(__name__)

# Try to import torch and Silero, but don't fail if not available
try:
    import torch
    TORCH_AVAILABLE = True
except ImportError:
    TORCH_AVAILABLE = False
    logger.warning("PyTorch not available, Silero VAD unavailable")


class SileroVAD:
    """
    Silero VAD for automatic speech endpointing.
    Uses the Silero VAD model from torch.hub.
    Falls back to energy-based VAD if Silero fails to load.
    """
    
    def __init__(
        self,
        threshold: float = 0.5,
        min_silence_ms: int = 400,
        min_speech_ms: int = 250,
        sample_rate: int = 16000,
    ):
        self.threshold = threshold
        self.min_silence_samples = int(sample_rate * min_silence_ms / 1000)
        self.min_speech_samples = int(sample_rate * min_speech_ms / 1000)
        self.sample_rate = sample_rate
        
        self._model = None
        self._lock = __import__('threading').Lock()
        self._load_failed = False
        
        # State tracking
        self._silence_count = 0
        self._speech_count = 0
        self._triggered = False
        self._audio_buffer = []
        
        # Energy-based VAD fallback parameters
        self._energy_threshold = 0.01  # RMS energy threshold
        
        # Try to load model lazily
        self._load_model()
    
    def _load_model(self) -> None:
        """Load Silero VAD model from torch.hub, with fallback"""
        if self._model is not None or self._load_failed:
            return
        
        if not TORCH_AVAILABLE:
            logger.warning("PyTorch not available, using energy-based VAD fallback")
            self._load_failed = True
            return
        
        with self._lock:
            if self._model is None and not self._load_failed:
                try:
                    logger.info("Loading Silero VAD model...")
                    import torch
                    self._model, _ = torch.hub.load(
                        'snakers4/silero-vad',
                        'silero_vad',
                        force_reload=False,
                        trust_repo=True,
                    )
                    self._model.eval()
                    logger.info("Silero VAD model loaded successfully")
                except Exception as e:
                    logger.warning(f"Failed to load Silero VAD: {e}. Falling back to energy-based VAD.")
                    self._load_failed = True
                    self._model = None
    
    def reset(self) -> None:
        """Reset VAD state for new utterance"""
        self._silence_count = 0
        self._speech_count = 0
        self._triggered = False
        self._audio_buffer = []
    
    def _energy_vad(self, chunk_int16: np.ndarray) -> float:
        """Simple energy-based VAD fallback"""
        audio_float = chunk_int16.astype(np.float32) / 32768.0
        energy = np.sqrt(np.mean(audio_float ** 2))
        return energy
    
    def process_chunk(self, chunk_int16: np.ndarray) -> bool:
        """
        Process an audio chunk and return True if speech has ended.
        
        Args:
            chunk_int16: Audio chunk as int16 numpy array (mono, 16kHz)
            
        Returns:
            True if speech has ended (ready to transcribe), False otherwise
        """
        if len(chunk_int16) == 0:
            return False
        
        # Try Silero VAD first
        if self._model is not None and not self._load_failed:
            try:
                return self._process_chunk_silero(chunk_int16)
            except Exception as e:
                logger.warning(f"Silero VAD error: {e}, falling back to energy VAD")
                self._load_failed = True
                self._model = None
        
        # Fallback to energy-based VAD
        return self._process_chunk_energy(chunk_int16)
    
    def _process_chunk_silero(self, chunk_int16: np.ndarray) -> bool:
        """Process chunk using Silero VAD model"""
        import torch
        
        if len(chunk_int16) == 0:
            return False
        
        audio_float = chunk_int16.astype(np.float32) / 32768.0
        audio_tensor = torch.from_numpy(audio_float).unsqueeze(0)
        
        with torch.no_grad():
            speech_prob = self._model(audio_tensor, self.sample_rate).item()
        
        chunk_samples = len(chunk_int16)
        
        if speech_prob >= self.threshold:
            self._speech_count += chunk_samples
            self._silence_count = 0
            self._triggered = True
            return False
        elif self._triggered:
            self._silence_count += chunk_samples
            if (self._silence_count >= self.min_silence_samples and 
                self._speech_count >= self.min_speech_samples):
                self.reset()
                return True
        return False
    
    def _process_chunk_energy(self, chunk_int16: np.ndarray) -> bool:
        """Energy-based VAD fallback"""
        energy = self._energy_vad(chunk_int16)
        chunk_samples = len(chunk_int16)
        
        if energy >= self._energy_threshold:
            self._speech_count += chunk_samples
            self._silence_count = 0
            self._triggered = True
            return False
        elif self._triggered:
            self._silence_count += chunk_samples
            if (self._silence_count >= self.min_silence_samples and 
                self._speech_count >= self.min_speech_samples):
                self.reset()
                return True
        return False
    
    def add_audio(self, chunk_int16: np.ndarray) -> None:
        """Add audio to internal buffer (for later retrieval)"""
        self._audio_buffer.append(chunk_int16.copy())
    
    def get_audio(self) -> Optional[np.ndarray]:
        """Get buffered audio and clear buffer"""
        if not self._audio_buffer:
            return None
        audio = np.concatenate(self._audio_buffer, axis=0)
        self._audio_buffer = []
        return audio
    
    def has_speech(self) -> bool:
        """Check if any speech was detected"""
        return self._triggered
    
    def warmup(self) -> None:
        """Warm up the model"""
        self._load_model()
        # Warm up with dummy audio
        dummy = np.zeros(512, dtype=np.int16)
        self.process_chunk(dummy)


def get_vad(config=None):
    """Factory function for VAD"""
    return SileroVAD()