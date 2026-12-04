"""
Unified Voice Pipeline with Latency Profiling
Optimized for minimal Time-to-First-Audio (TTFA)
"""

import time
import threading
import queue
from concurrent.futures import ThreadPoolExecutor
import logging
import re
import numpy as np
from dataclasses import dataclass, field
from typing import Optional, Generator, Callable, Any
from collections import deque

logger = logging.getLogger(__name__)

AMBIENT_MIN_SPEECH_RMS = 35


@dataclass
class LatencyReport:
    """Latency measurements for one interaction"""
    mic_stop_to_transcript: float = 0.0
    transcript_to_llm_request: float = 0.0
    llm_request_to_first_token: float = 0.0
    first_token_to_tts_start: float = 0.0
    tts_start_to_first_audio: float = 0.0
    total_stop_to_first_audio: float = 0.0
    total_stop_to_complete: float = 0.0
    
    # Raw timestamps for debugging
    timestamps: dict = field(default_factory=dict)


class LatencyTracker:
    """High-resolution latency tracker for voice pipeline"""
    
    def __init__(self):
        self._marks: dict[str, float] = {}
        self._lock = threading.Lock()
        self._current_report: Optional[LatencyReport] = None
        self._history: deque[LatencyReport] = deque(maxlen=100)
    
    def start_interaction(self) -> None:
        """Start tracking a new interaction"""
        with self._lock:
            self._current_report = LatencyReport()
            self._marks.clear()
    
    def mark(self, name: str) -> None:
        """Record a timestamp with the given name"""
        with self._lock:
            self._marks[name] = time.perf_counter()
            if self._current_report:
                self._current_report.timestamps[name] = self._marks[name]
    
    def elapsed(self, start: str, end: str) -> float:
        """Get elapsed milliseconds between two marks"""
        with self._lock:
            if start in self._marks and end in self._marks:
                return (self._marks[end] - self._marks[start]) * 1000
            return 0.0
    
    def finalize(self) -> LatencyReport:
        """Compute final latency report and store in history"""
        with self._lock:
            if not self._current_report:
                return LatencyReport()
            
            report = self._current_report
            m = self._marks
            
            # Compute standard intervals
            if "mic_stop" in m and "stt_end" in m:
                report.mic_stop_to_transcript = (m["stt_end"] - m["mic_stop"]) * 1000
            if "stt_end" in m and "llm_request" in m:
                report.transcript_to_llm_request = (m["llm_request"] - m["stt_end"]) * 1000
            if "llm_request" in m and "llm_first_token" in m:
                report.llm_request_to_first_token = (m["llm_first_token"] - m["llm_request"]) * 1000
            if "llm_first_token" in m and "tts_start" in m:
                report.first_token_to_tts_start = (m["tts_start"] - m["llm_first_token"]) * 1000
            if "tts_start" in m and "tts_first_audio" in m:
                report.tts_start_to_first_audio = (m["tts_first_audio"] - m["tts_start"]) * 1000
            if "mic_stop" in m and "tts_first_audio" in m:
                report.total_stop_to_first_audio = (m["tts_first_audio"] - m["mic_stop"]) * 1000
            if "mic_stop" in m and "playback_done" in m:
                report.total_stop_to_complete = (m["playback_done"] - m["mic_stop"]) * 1000
            
            # Store in history
            self._history.append(report)
            self._current_report = None
            self._marks.clear()
            
            return report
    
    def get_history(self) -> list[LatencyReport]:
        with self._lock:
            return list(self._history)
    
    def get_averages(self) -> dict[str, float]:
        """Get average latencies across history"""
        with self._lock:
            if not self._history:
                return {}
            
            totals = {
                "mic_stop_to_transcript": 0.0,
                "transcript_to_llm_request": 0.0,
                "llm_request_to_first_token": 0.0,
                "first_token_to_tts_start": 0.0,
                "tts_start_to_first_audio": 0.0,
                "total_stop_to_first_audio": 0.0,
                "total_stop_to_complete": 0.0,
            }
            
            count = len(self._history)
            for report in self._history:
                for key in totals:
                    totals[key] += getattr(report, key, 0.0)
            
            return {k: v / count for k, v in totals.items()}
    
    def print_report(self, report: LatencyReport) -> None:
        """Print formatted latency report"""
        print("\n" + "=" * 50)
        print("LATENCY REPORT")
        print("=" * 50)
        print(f"MIC_STOP -> TRANSCRIPT:        {report.mic_stop_to_transcript:>7.0f}ms")
        print(f"TRANSCRIPT -> LLM REQUEST:     {report.transcript_to_llm_request:>7.0f}ms")
        print(f"LLM REQUEST -> FIRST TOKEN:    {report.llm_request_to_first_token:>7.0f}ms")
        print(f"FIRST TOKEN -> TTS START:      {report.first_token_to_tts_start:>7.0f}ms")
        print(f"TTS START -> FIRST AUDIO:      {report.tts_start_to_first_audio:>7.0f}ms")
        print(f"TOTAL STOP -> FIRST AUDIO:     {report.total_stop_to_first_audio:>7.0f}ms")
        print(f"TOTAL STOP -> COMPLETE:        {report.total_stop_to_complete:>7.0f}ms")
        print("=" * 50 + "\n")


# Global tracker instance
_tracker = LatencyTracker()


def get_tracker() -> LatencyTracker:
    """Get the global latency tracker"""
    return _tracker


def mark(name: str) -> None:
    """Convenience function to mark a timestamp"""
    _tracker.mark(name)


def get_elapsed(start: str, end: str) -> float:
    """Get elapsed time between two marks"""
    return _tracker.elapsed(start, end)


# =============================================================================
# Voice Pipeline Components
# =============================================================================

from jarvis.stt_fast import FastWhisperSTT
from jarvis.vad import SileroVAD
from jarvis.tts_streaming import StreamingTTS
from jarvis.config import load_config

# Lazy import for brain to avoid circular import
def _get_brain():
    from jarvis.brain import get_brain
    return get_brain()


class VoicePipeline:
    """
    Unified voice pipeline with profiling and streaming.
    
    Pipeline stages:
    1. Audio input (sounddevice) -> VAD
    2. VAD -> STT (faster-whisper tiny.en)
    3. STT -> LLM Streaming (Groq)
    4. LLM -> Sentence buffer -> TTS (Piper streaming)
    5. TTS -> Audio playback (sounddevice)
    """
    
    def __init__(
        self,
        stt_model: str = "tiny.en",
        vad_threshold: float = 0.5,
        vad_silence_ms: int = 400,
        tts_backend: str = "piper",
        use_vad: bool = True,
        sample_rate: int = 16000,
    ):
        self.sample_rate = sample_rate
        self.use_vad = use_vad
        
        # Initialize components
        self._stt = FastWhisperSTT(model_size=stt_model, sample_rate=sample_rate)
        # VAD is only needed for automatic endpointing; skip the (torch.hub)
        # model load entirely for pure push-to-talk.
        self._vad = None
        if use_vad:
            self._vad = SileroVAD(
                threshold=vad_threshold,
                min_silence_ms=vad_silence_ms,
                min_speech_ms=200,
                sample_rate=sample_rate,
            )
        self.tts_backend = tts_backend
        self._tts = StreamingTTS(backend=tts_backend, sample_rate=22050)
        self._brain = _get_brain()
        self._latency = LatencyTracker()
        
        # Audio I/O
        self._audio_stream = None
        self._audio_buffer = []
        self._is_recording = False
        self._processing = False
        self._speech_interrupted = threading.Event()
        self.audio_error = ""
        self._ambient_enabled = False
        # Bound backlog tightly so wake detection always processes fresh audio.
        self._ambient_audio_queue = queue.Queue(maxsize=8)
        self._ambient_callback = None
        self._ambient_wake_callback = None
        self._ambient_speech_callback = None
        self._ambient_ready_callback = None
        self._ambient_thread = None
        self._ambient_stop = threading.Event()
        self._ambient_stt_executor = None
        
        # State
        self._running = False
        self._vad_active = use_vad
        
        logger.info("VoicePipeline initialized (lazy loading enabled)")
    
    def _warmup(self) -> None:
        """Warm up all models on startup - now just logs, actual loading is lazy"""
        logger.info("Warming up models (lazy)...")
        # TTS is lazy-loaded
        logger.info("Models ready (lazy loading enabled)")
    
    def start(self) -> None:
        """Start the audio input stream"""
        if self._running:
            return
        
        self._running = True
        self._audio_buffer = []
        
        def audio_callback(indata, frames, time_info, status):
            if self._ambient_enabled:
                try:
                    self._ambient_audio_queue.put_nowait(indata.copy())
                except queue.Full:
                    try:
                        self._ambient_audio_queue.get_nowait()
                        self._ambient_audio_queue.put_nowait(indata.copy())
                    except queue.Empty:
                        pass
            if self._is_recording:
                self._audio_buffer.append(indata.copy())
                # Process through VAD for auto-endpointing
                if self._vad_active and self._vad is not None:
                    if self._vad.process_chunk(indata.copy()):
                        # Speech ended, process utterance
                        self._process_utterance()
        
        try:
            import sounddevice as sd
            self._audio_stream = sd.InputStream(
                samplerate=self.sample_rate,
                channels=1,
                dtype='int16',
                callback=audio_callback,
                blocksize=512,
            )
            self._audio_stream.start()
            self.audio_error = ""
            logger.info("Audio input stream started")
        except Exception as e:
            self.audio_error = str(e)
            self._running = False
            logger.error(f"Failed to start audio stream: {e}")

    def start_ambient(
        self,
        on_transcript: Callable[[str], None],
        on_wake=None,
        on_speech_activity=None,
        on_ready=None,
        continuous=True,
    ) -> None:
        """Listen for speech or a wake word on the existing mic stream."""
        if self._ambient_enabled:
            return
        self._ambient_callback = on_transcript
        self._ambient_wake_callback = on_wake
        self._ambient_speech_callback = on_speech_activity
        self._ambient_ready_callback = on_ready
        self._ambient_continuous = bool(continuous)
        self._ambient_enabled = True
        self._ambient_stop.clear()
        self._ambient_stt_executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="jarvis-wake-stt")
        self._ambient_thread = threading.Thread(target=self._ambient_loop, daemon=True)
        self._ambient_thread.start()

    def _ambient_loop(self) -> None:
        detector = None
        if not self._ambient_continuous:
            try:
                from jarvis.wakeword import WakeWordDetector
                detector = WakeWordDetector()
            except Exception as exc:
                self._ambient_enabled = False
                logger.exception("Ambient wake-word setup failed: %s", exc)
                return

        logger.info("Ambient listening active (%s)", "continuous speech" if self._ambient_continuous else "wake word")
        # Wake detection starts immediately; warm Whisper independently so its
        # model load never blocks microphone frames or wake-word inference.
        def warm_stt():
            try:
                self._stt.warmup()
                logger.info("Speech recognizer warmed and ready")
            except Exception:
                logger.exception("Could not warm the speech recognizer")

        threading.Thread(target=warm_stt, name="jarvis-stt-warmup", daemon=True).start()
        if self._ambient_ready_callback:
            self._ambient_ready_callback()
        frame_buffer = np.empty(0, dtype=np.int16)
        capture = []
        capture_started = False
        last_speech_at = 0.0
        capture_started_at = 0.0
        recording = False
        speech_active = False
        idle_candidate = []
        idle_last_speech = 0.0
        idle_candidate_started = False
        candidate_future = None
        speech_candidate = []
        noise_floor_rms = 18.0
        while not self._ambient_stop.is_set():
            try:
                frame = self._ambient_audio_queue.get(timeout=0.1).reshape(-1).astype(np.int16, copy=False)
            except queue.Empty:
                continue
            frame_buffer = np.concatenate((frame_buffer, frame))

            while len(frame_buffer) >= 1280:
                chunk, frame_buffer = frame_buffer[:1280], frame_buffer[1280:]
                now = time.monotonic()
                if not recording:
                    rms = float(np.sqrt(np.mean(chunk.astype(np.float32) ** 2)))
                    speech_threshold = max(AMBIENT_MIN_SPEECH_RMS, noise_floor_rms * 2.5)
                    if rms < speech_threshold:
                        noise_floor_rms = (noise_floor_rms * 0.96) + (rms * 0.04)
                    if self._ambient_continuous:
                        if rms >= speech_threshold:
                            speech_candidate.append(chunk.copy())
                            if len(speech_candidate) >= 2:
                                recording = True
                                capture = speech_candidate
                                speech_candidate = []
                                capture_started = True
                                capture_started_at = now
                                last_speech_at = now
                                speech_active = True
                                if self._ambient_speech_callback:
                                    self._ambient_speech_callback(True)
                        else:
                            speech_candidate = []
                        continue

                    if candidate_future is not None and candidate_future.done():
                        try:
                            heard = (candidate_future.result() or "").strip()
                        except Exception:
                            logger.exception("Single-word wake recognition failed")
                            heard = ""
                        candidate_future = None
                        post_candidate_audio = idle_candidate
                        idle_candidate = []
                        idle_candidate_started = False
                        match = re.match(r"^jarvis\b[\s,.:;!?-]*(.*)$", heard, re.I)
                        if match:
                            command = match.group(1).strip()
                            detector.reset()
                            logger.info("Bare Jarvis wake word recognized")
                            if self._ambient_wake_callback:
                                self._ambient_wake_callback()
                            if command:
                                if self._ambient_callback:
                                    self._ambient_callback(command)
                            else:
                                recording = True
                                capture = post_candidate_audio
                                capture_started = bool(capture)
                                capture_started_at = now - len(capture) * 1280 / self.sample_rate
                                last_speech_at = now
                                speech_active = capture_started
                                if speech_active and self._ambient_speech_callback:
                                    self._ambient_speech_callback(True)

                    rms = float(np.sqrt(np.mean(chunk.astype(np.float32) ** 2)))
                    speech_threshold = max(AMBIENT_MIN_SPEECH_RMS, noise_floor_rms * 2.5)
                    if rms < speech_threshold:
                        noise_floor_rms = (noise_floor_rms * 0.96) + (rms * 0.04)
                    try:
                        if not recording and detector is not None and detector.detect(chunk):
                            recording = True
                            capture = []
                            idle_candidate = []
                            idle_candidate_started = False
                            if candidate_future is not None:
                                candidate_future.cancel()
                                candidate_future = None
                            capture_started = False
                            last_speech_at = now
                            capture_started_at = now
                            speech_active = False
                            detector.reset()
                            logger.info("Wake word detected (confidence %.2f); capturing request", detector.last_confidence)
                            if self._ambient_wake_callback:
                                self._ambient_wake_callback()
                    except Exception:
                        logger.exception("Wake-word inference failed")

                    # The public openwakeword model is trained for "Hey Jarvis".
                    # Use local STT only on speech candidates to also accept "Jarvis".
                    if not recording and rms >= speech_threshold:
                        idle_candidate_started = True
                        idle_last_speech = now
                        idle_candidate.append(chunk.copy())
                    elif not recording and idle_candidate_started:
                        idle_candidate.append(chunk.copy())
                        if now - idle_last_speech >= 0.35 and candidate_future is None:
                            candidate = np.concatenate(idle_candidate)
                            idle_candidate = []
                            idle_candidate_started = False
                            if self._ambient_stt_executor is not None:
                                candidate_future = self._ambient_stt_executor.submit(self._stt.transcribe, candidate)
                    continue

                capture.append(chunk.copy())
                rms = float(np.sqrt(np.mean(chunk.astype(np.float32) ** 2)))
                speech_threshold = max(AMBIENT_MIN_SPEECH_RMS, noise_floor_rms * 2.5)
                if rms >= speech_threshold:
                    capture_started = True
                    last_speech_at = now
                    if not speech_active:
                        speech_active = True
                        if self._ambient_speech_callback:
                            self._ambient_speech_callback(True)
                if not capture_started and now - capture_started_at >= 5:
                    # Wake word was heard, but no clear request followed.
                    # Return to wake listening without sending silence to STT.
                    recording = False
                    capture = []
                    detector.reset()
                    if speech_active and self._ambient_speech_callback:
                        self._ambient_speech_callback(False)
                    speech_active = False
                    logger.info("Ambient listen window expired without speech; rearming wake word")
                    continue

                if (capture_started and now - last_speech_at >= 0.32) or now - capture_started_at >= 12:
                    audio = np.concatenate(capture) if capture else np.empty(0, dtype=np.int16)
                    recording = False
                    capture = []
                    if speech_active and self._ambient_speech_callback:
                        self._ambient_speech_callback(False)
                    speech_active = False
                    if len(audio) >= int(self.sample_rate * 0.35):
                        stt_started = time.perf_counter()
                        future = self._ambient_stt_executor.submit(self._stt.transcribe, audio)
                        future.add_done_callback(
                            lambda result, started=stt_started: self._ambient_transcription_finished(result, started)
                        )

    def _ambient_transcription_finished(self, future, started_at):
        try:
            transcript = future.result() or ""
            logger.info("Ambient request transcription took %.0f ms", (time.perf_counter() - started_at) * 1000)
            if transcript and self._ambient_callback:
                self._ambient_callback(transcript)
        except Exception:
            logger.exception("Ambient speech transcription failed")

    def stop_ambient(self) -> None:
        self._ambient_enabled = False
        self._ambient_stop.set()
        if self._ambient_thread is not None and self._ambient_thread is not threading.current_thread():
            self._ambient_thread.join(timeout=0.5)
        self._ambient_thread = None
        if self._ambient_stt_executor is not None:
            self._ambient_stt_executor.shutdown(wait=False, cancel_futures=True)
            self._ambient_stt_executor = None
    
    def stop(self) -> None:
        """Stop the audio input stream"""
        if self._audio_stream:
            self._audio_stream.stop()
            self._audio_stream.close()
            self._audio_stream = None
        self._running = False
    
    def push_to_talk_start(self) -> None:
        """Start recording (push-to-talk)"""
        if self._is_recording:
            return
        
        self._is_recording = True
        self._audio_buffer = []
        logger.info("Push-to-talk started")
    
    def push_to_talk_stop(self) -> str:
        """Stop recording and return the transcript (STT only).

        LLM reasoning and speech are handled by the caller (see gui.py) so the
        voice path and the text path share one brain and one voice.
        """
        if not self._is_recording:
            return ""

        self._is_recording = False
        return self._transcribe_utterance()

    def _transcribe_utterance(self) -> str:
        """Transcribe the recorded push-to-talk audio (no LLM/TTS)."""
        if not self._audio_buffer:
            return ""

        audio_data = np.concatenate(self._audio_buffer, axis=0)
        self._audio_buffer = []

        if len(audio_data) < self.sample_rate * 0.3:
            logger.debug("Audio too short, ignoring")
            return ""

        try:
            return self._stt.transcribe(audio_data.reshape(-1)) or ""
        except Exception as e:
            logger.error(f"STT failed: {e}")
            return ""
    
    def _process_utterance(self) -> str:
        """Process recorded audio through full pipeline"""
        if not self._audio_buffer:
            return ""
        
        # Concatenate audio
        audio_data = np.concatenate(self._audio_buffer, axis=0)
        self._audio_buffer = []
        
        if len(audio_data) < self.sample_rate * 0.3:
            logger.debug("Audio too short, ignoring")
            return ""
        
        # Process through full pipeline
        reply = self._run_pipeline(audio_data)
        return reply
    
    def _run_pipeline(self, audio_int16: np.ndarray) -> str:
        """Run full pipeline: STT -> LLM -> TTS -> Playback"""
        tracker = get_tracker()
        tracker.start_interaction()
        
        # STT
        mark("stt_start")
        transcript = self._stt.transcribe(audio_int16)
        mark("stt_end")
        
        if not transcript:
            logger.debug("No transcript from STT")
            return ""
        
        logger.info(f"Transcript: {transcript}")
        
        # LLM Streaming
        mark("llm_request")
        
        full_reply = ""
        silent_mode = bool(load_config().get("silent_mode", False))
        self._speech_interrupted.clear()
        
        for token, is_complete in self._brain.ask_stream(transcript):
            if token:
                full_reply += token

        # Select Gradium or Daniel once the full reply length is known.
        if full_reply and not silent_mode and not self._speech_interrupted.is_set():
            from jarvis.speaker import speak_full
            threading.Thread(target=speak_full, args=(full_reply,), daemon=True).start()
            mark("playback_done")

        # Finalize and print report
        report = self._latency.finalize()
        self._latency.print_report(report)

        return transcript  # reply is played via streaming TTS

    def stop_speech(self) -> None:
        """Stop speech playback while allowing response generation to continue."""
        self._speech_interrupted.set()
        from jarvis.speaker import stop_speaking
        stop_speaking()
    
    @property
    def _is_recording(self) -> bool:
        return getattr(self, '_recording', False)
    
    @_is_recording.setter
    def _is_recording(self, value: bool) -> None:
        self._recording = value
    
    def set_vad_active(self, active: bool) -> None:
        """Enable/disable automatic VAD endpointing"""
        if active and self._vad is None:
            self._vad = SileroVAD(sample_rate=self.sample_rate)
        self._vad_active = active
        if active and self._vad is not None:
            self._vad.reset()
        logger.info(f"VAD {'activated' if active else 'deactivated'}")
    
    def shutdown(self) -> None:
        """Shutdown pipeline and cleanup"""
        self.stop_ambient()
        self.stop()
        if hasattr(self, '_tts') and self._tts:
            self._tts.stop()
        logger.info("VoicePipeline shutdown complete")


def get_pipeline(config=None) -> VoicePipeline:
    """Factory function to get or create VoicePipeline"""
    # Could implement singleton here if needed
    return VoicePipeline()


if __name__ == "__main__":
    # Quick test
    logging.basicConfig(level=logging.INFO)
    pipeline = VoicePipeline()
    pipeline.start()
    print("Pipeline running. Press Ctrl+C to stop.")
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        pipeline.shutdown()
