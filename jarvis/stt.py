"""
Speech-to-Text with profiling support
Uses faster-whisper (tiny.en) for low latency local transcription
"""

import logging
import sounddevice as sd
import numpy as np
from jarvis.pipeline import mark
from jarvis.stt_fast import FastWhisperSTT

logger = logging.getLogger(__name__)


class WhisperSTT:
    """Wrapper for FastWhisperSTT with sounddevice recording and profiling"""
    
    def __init__(self, sample_rate=16000):
        self.sample_rate = sample_rate
        self.stt = FastWhisperSTT(sample_rate=sample_rate)
        self.audio_frames = []
        self.is_recording = False
        self.stream = None
    
    def _audio_callback(self, indata, frames, time_info, status):
        if self.is_recording:
            self.audio_frames.append(indata.copy())
    
    def start_recording(self):
        try:
            self.audio_frames = []
            self.is_recording = True
            self.stream = sd.InputStream(
                samplerate=self.sample_rate,
                channels=1,
                dtype='int16',
                callback=self._audio_callback
            )
            self.stream.start()
        except Exception as e:
            logging.getLogger(__name__).error(f"Error starting recording stream: {e}")
    
    def stop_recording_and_transcribe(self) -> str:
        self.is_recording = False
        mark("mic_stop")
        if self.stream:
            try:
                self.stream.stop()
                self.stream.close()
            except Exception as e:
                pass
            self.stream = None

        if not self.audio_frames:
            return ""

        audio_data = np.concatenate(self.audio_frames, axis=0)
        
        if len(audio_data) < self.sample_rate * 0.3:  # Ignore short accidental clicks (<0.3s)
            return ""

        # Convert int16 to float32 for faster-whisper
        audio_float = audio_data.astype(np.float32) / 32768.0
        
        try:
            mark("stt_start")
            result = self.stt.transcribe(audio_float)
            mark("stt_end")
            return result
        except Exception as e:
            logging.getLogger(__name__).error(f"STT error: {e}")
            return ""


# Backward compatibility
STT = WhisperSTT

def get_stt(config=None):
    return WhisperSTT()