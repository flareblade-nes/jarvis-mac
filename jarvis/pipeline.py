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
        self._ambient_voice_setup_callback = None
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
        on_voice_setup=None,
    ) -> None:
        """Listen for speech or a wake word on the existing mic stream."""
        if self._ambient_enabled:
            return
        self._ambient_callback = on_transcript
        self._ambient_wake_callback = on_wake
        self._ambient_speech_callback = on_speech_activity
        self._ambient_ready_callback = on_ready
        self._ambient_voice_setup_callback = on_voice_setup
        # Wake once, then use the enrolled voice for the rest of this app session.
        self._ambient_enabled = True
        self._ambient_stop.clear()
        self._ambient_stt_executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="jarvis-wake-stt")
        self._ambient_thread = threading.Thread(target=self._ambient_loop, daemon=True)
        self._ambient_thread.start()

    def _ambient_loop(self) -> None:
        detector = None
        try:
            from openwakeword.vad import VAD
            from jarvis.speaker_verification import SpeakerVerifier
            from jarvis.wakeword import WakeWordDetector

            speech_vad = VAD(n_threads=1)
            detector = WakeWordDetector(vad_threshold=0.5)
            speaker = SpeakerVerifier()
            if self._ambient_voice_setup_callback:
                self._ambient_voice_setup_callback("loading")
            speaker.load()
        except Exception as exc:
            self._ambient_enabled = False
            logger.exception("Voice verification setup failed: %s", exc)
            if self._ambient_voice_setup_callback:
                self._ambient_voice_setup_callback("unavailable")
            return

        def warm_stt():
            try:
                self._stt.warmup()
                logger.info("Speech recognizer warmed and ready")
            except Exception:
                logger.exception("Could not warm the speech recognizer")

        threading.Thread(target=warm_stt, name="jarvis-stt-warmup", daemon=True).start()
        logger.info("Voice verification ready; waiting for enrollment speech")
        if self._ambient_ready_callback:
            self._ambient_ready_callback()
        if self._ambient_voice_setup_callback:
            self._ambient_voice_setup_callback("prompt")

        frame_buffer = np.empty(0, dtype=np.int16)
        phase = "enrolling"
        enrollment_audio = []
        enrollment_last_speech = 0.0
        enrollment_future = None
        candidate_audio = []
        candidate_started = False
        candidate_last_speech = 0.0
        candidate_future = None
        candidate_future_audio = None
        verification_future = None
        verification_kind = None
        verification_command = ""
        capture = []
        recording = False
        speech_active = False
        last_speech_at = 0.0
        capture_started_at = 0.0
        first_command_deadline = 0.0
        recent_chunks = deque(maxlen=12)
        def verify_and_transcribe(audio):
            if not speaker.verify(audio):
                return False, ""
            return True, self._stt.transcribe(audio) or ""

        while not self._ambient_stop.is_set():
            try:
                frame = self._ambient_audio_queue.get(timeout=0.1).reshape(-1).astype(np.int16, copy=False)
            except queue.Empty:
                continue
            frame_buffer = np.concatenate((frame_buffer, frame))

            while len(frame_buffer) >= 1280:
                chunk, frame_buffer = frame_buffer[:1280], frame_buffer[1280:]
                now = time.monotonic()
                rms = float(np.sqrt(np.mean(chunk.astype(np.float32) ** 2)))
                try:
                    speech_score = float(speech_vad.predict(chunk, frame_size=320))
                except Exception:
                    logger.exception("On-device speech detection failed")
                    speech_score = 0.0
                clear_speech = speech_score >= 0.45 and rms >= 55.0
                if clear_speech:
                    recent_chunks.append(chunk.copy())
                elif phase == "wake":
                    recent_chunks.clear()

                if phase == "enrolling":
                    if clear_speech:
                        if enrollment_audio and now - enrollment_last_speech > 1.2:
                            enrollment_audio = []
                        enrollment_audio.append(chunk.copy())
                        enrollment_last_speech = now
                        if sum(len(part) for part in enrollment_audio) >= int(self.sample_rate * 3.2):
                            sample = np.concatenate(enrollment_audio)
                            enrollment_audio = []
                            phase = "enrollment_processing"
                            if self._ambient_voice_setup_callback:
                                self._ambient_voice_setup_callback("processing")
                            enrollment_future = self._ambient_stt_executor.submit(speaker.enroll, sample)
                    elif enrollment_audio and now - enrollment_last_speech > 1.2:
                        enrollment_audio = []

                if enrollment_future is not None and enrollment_future.done():
                    try:
                        enrolled = bool(enrollment_future.result())
                    except Exception:
                        logger.exception("Voice enrollment failed")
                        enrolled = False
                    enrollment_future = None
                    if enrolled:
                        phase = "wake"
                        speech_vad.reset_states()
                        detector.reset()
                        logger.info("Voice enrolled for this session")
                        if self._ambient_voice_setup_callback:
                            self._ambient_voice_setup_callback("ready")
                    else:
                        phase = "enrolling"
                        if self._ambient_voice_setup_callback:
                            self._ambient_voice_setup_callback("prompt")

                if candidate_future is not None and candidate_future.done():
                    try:
                        heard = (candidate_future.result() or "").strip()
                    except Exception:
                        logger.exception("Single-word wake recognition failed")
                        heard = ""
                    candidate_future = None
                    match = re.match(r"^(?:hey\s+)?jarvis\b[\s,.:;!?-]*(.*)$", heard, re.I)
                    if phase == "wake" and match:
                        verification_command = match.group(1).strip()
                        if self._ambient_wake_callback:
                            self._ambient_wake_callback()
                        first_command_deadline = now + 5.0
                        phase = "first_command"
                        if verification_command and candidate_future_audio is not None:
                            verification_future = self._ambient_stt_executor.submit(
                                speaker.verify, candidate_future_audio
                            )
                            verification_kind = "wake_candidate"
                        candidate_future_audio = None
                        logger.info("Wake word recognized; awaiting verified voice")

                if verification_future is not None and verification_future.done():
                    try:
                        accepted = bool(verification_future.result())
                        transcript = verification_command if verification_kind == "wake_candidate" else ""
                        if verification_kind in {"first", "active"}:
                            accepted, transcript = verification_future.result()
                    except Exception:
                        logger.exception("Speaker verification failed")
                        accepted, transcript = False, ""
                    kind = verification_kind
                    verification_future = None
                    verification_kind = None
                    verification_command = ""
                    if accepted:
                        phase = "active"
                        if self._ambient_voice_setup_callback:
                            self._ambient_voice_setup_callback("session_active")
                        if transcript:
                            transcript = re.sub(
                                r"^(?:hey\s+)?jarvis\b[\s,.:;!?-]*", "", transcript,
                                flags=re.I,
                            ).strip()
                            if transcript and self._ambient_callback:
                                self._ambient_callback(transcript)
                    elif kind == "active":
                        phase = "active"
                        if self._ambient_voice_setup_callback:
                            self._ambient_voice_setup_callback("not_recognized")
                    elif now >= first_command_deadline:
                        phase = "wake"
                        detector.reset()
                        if self._ambient_voice_setup_callback:
                            self._ambient_voice_setup_callback("ready")
                    else:
                        phase = "first_command"

                if phase == "first_command" and now >= first_command_deadline and not recording:
                    phase = "wake"
                    detector.reset()
                    if self._ambient_voice_setup_callback:
                        self._ambient_voice_setup_callback("ready")

                if phase == "wake":
                    if candidate_started:
                        if clear_speech:
                            candidate_audio.append(chunk.copy())
                            candidate_last_speech = now
                        elif candidate_audio:
                            candidate_audio.append(chunk.copy())
                            if now - candidate_last_speech >= 0.35 and candidate_future is None:
                                candidate_future_audio = np.concatenate(candidate_audio)
                                candidate_future = self._ambient_stt_executor.submit(
                                    self._stt.transcribe, candidate_future_audio
                                )
                                candidate_audio = []
                                candidate_started = False
                    elif clear_speech:
                        candidate_started = True
                        candidate_audio = [chunk.copy()]
                        candidate_last_speech = now

                    try:
                        if detector.detect(chunk):
                            phase = "first_command"
                            first_command_deadline = now + 5.0
                            if candidate_future is not None:
                                candidate_future.cancel()
                                candidate_future = None
                            candidate_audio = []
                            candidate_started = False
                            capture = list(recent_chunks)
                            recording = bool(capture)
                            last_speech_at = now
                            capture_started_at = now
                            speech_active = recording
                            speech_vad.reset_states()
                            detector.reset()
                            logger.info("Wake phrase detected; verifying speaker")
                            if self._ambient_wake_callback:
                                self._ambient_wake_callback()
                    except Exception:
                        logger.exception("Wake-word inference failed")
                    continue

                if phase in {"first_command", "active"}:
                    if clear_speech:
                        if not recording:
                            recording = True
                            capture = list(recent_chunks)
                            capture_started_at = now
                            speech_active = True
                            if self._ambient_speech_callback:
                                self._ambient_speech_callback(True)
                        capture.append(chunk.copy())
                        last_speech_at = now
                    elif recording:
                        capture.append(chunk.copy())

                    if phase == "first_command" and not recording and now >= first_command_deadline:
                        phase = "wake"
                        detector.reset()
                        if self._ambient_voice_setup_callback:
                            self._ambient_voice_setup_callback("ready")
                    if recording and ((now - last_speech_at >= 0.32) or now - capture_started_at >= 12):
                        audio = np.concatenate(capture) if capture else np.empty(0, dtype=np.int16)
                        recording = False
                        capture = []
                        if speech_active and self._ambient_speech_callback:
                            self._ambient_speech_callback(False)
                        speech_active = False
                        kind = "first" if phase == "first_command" else "active"
                        if len(audio) >= self.sample_rate // 2:
                            verification_kind = kind
                            verification_future = self._ambient_stt_executor.submit(
                                verify_and_transcribe, audio
                            )
                            phase = "verifying"
                        elif kind == "first":
                            phase = "first_command"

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
