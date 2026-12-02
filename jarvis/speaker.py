import os
import re
import wave
import queue
import tempfile
import threading
import subprocess
import logging
import unicodedata

try:
    from piper.voice import PiperVoice
except ImportError:
    PiperVoice = None

logger = logging.getLogger(__name__)

MODEL_PATH = os.path.expanduser("~/.jarvis/models/jarvis.onnx")
CONFIG_PATH = os.path.expanduser("~/.jarvis/models/jarvis.onnx.json")

_voice = None
_voice_lock = threading.Lock()
_audio_queue = queue.Queue()
_stop_event = threading.Event()

def _get_voice():
    global _voice
    with _voice_lock:
        if _voice is None and os.path.exists(MODEL_PATH) and PiperVoice is not None:
            try:
                _voice = PiperVoice.load(MODEL_PATH, config_path=CONFIG_PATH)
            except Exception:
                _voice = None
        return _voice

def clean_for_speech(text):
    """Return readable prose for TTS, excluding Markdown and decorative symbols."""
    if not text:
        return ""

    # Expand common acronyms & tech terms phonetically
    text = re.sub(r'J\.A\.R\.V\.I\.S\.', 'Jarvis', text, flags=re.IGNORECASE)
    text = re.sub(r'INIT\s*//', '', text)
    text = re.sub(r'AUTH\s*//', '', text)
    text = re.sub(r'(?:^|\n)\s*Sources:\s*\n.*$', '', text, flags=re.IGNORECASE | re.DOTALL)
    
    # Drop code fences and links while keeping link labels and code text.
    text = re.sub(r'```[^\n]*\n?', '', text)
    text = re.sub(r'!?\[([^\]]*)\]\([^)]*\)', r'\1', text)
    text = re.sub(r'https?://\S+', '', text)
    text = re.sub(r'^\s{0,3}#{1,6}\s*', '', text, flags=re.M)
    text = re.sub(r'^\s*[-*+]\s+', '', text, flags=re.M)
    text = re.sub(r'^\s*\d+[.)]\s+', '', text, flags=re.M)
    # Table separators become pauses; formatting pipes and divider rows vanish.
    text = re.sub(r'^\s*\|?\s*:?-{3,}.*$', '', text, flags=re.M)
    text = text.replace('|', ', ')
    text = re.sub(r'\*\*(.*?)\*\*|__(.*?)__|\*(.*?)\*|_(.*?)_', lambda m: next(g for g in m.groups() if g is not None), text)
    text = text.replace('`', '')
    # Strip brackets & HUD artifacts
    text = re.sub(r'\[.*?\]', '', text)
    text = text.replace("SENDER:", "Sender:").replace("SUBJECT:", "Subject:").replace("BRIEF:", "Preview:")
    
    # Handle email addresses (e.g. user@gmail.com -> user at gmail dot com)
    text = re.sub(r'(\w+)@(\w+)\.com', r'\1 at \2 dot com', text)
    
    # Speak common operators as words, then remove non-text Unicode symbols.
    for symbol, word in (("&", " and "), ("+", " plus "), ("=", " equals "), ("%", " percent "), ("/", " divided by "), ("×", " times "), ("÷", " divided by ")):
        text = text.replace(symbol, word)
    text = re.sub(r'(?<!\w)-(?!\w)', ' ', text)
    text = ''.join(ch if unicodedata.category(ch)[0] != 'S' else ' ' for ch in text)
    text = re.sub(r'[^\w\s.,?!;:\'’()]', ' ', text, flags=re.UNICODE)

    # Collapse multiple punctuation and whitespace
    text = re.sub(r'[.]{2,}', '.', text)
    text = re.sub(r'\s+', ' ', text).strip()
    return text

def _playback_worker():
    while True:
        audio_path = _audio_queue.get()
        if audio_path is None:
            break
        
        if not _stop_event.is_set() and os.path.exists(audio_path):
            try:
                proc = subprocess.Popen(["afplay", audio_path])
                while proc.poll() is None:
                    if _stop_event.is_set():
                        proc.terminate()
                        break
                    subprocess.run(["sleep", "0.02"])
            except Exception:
                pass
            finally:
                if os.path.exists(audio_path):
                    try:
                        os.remove(audio_path)
                    except Exception:
                        pass

        _audio_queue.task_done()

threading.Thread(target=_playback_worker, daemon=True).start()

def stop_speaking():
    _stop_event.set()
    with _audio_queue.mutex:
        _audio_queue.queue.clear()

def _use_daniel(text):
    """Use Daniel when the spoken text contains at least 800 words."""
    return len(text.split()) >= 800

def speak_full(text):
    """Use Gradium for regular replies and Daniel for long replies."""
    cleaned = clean_for_speech(text)
    if not cleaned:
        return

    _stop_event.clear()
    use_daniel = _use_daniel(cleaned)
    word_count = len(cleaned.split())
    logger.info("Speech voice selected: %s (%d words)", "Daniel" if use_daniel else "Gradium", word_count)

    def _producer():
        tmp_wav = tempfile.NamedTemporaryFile(delete=False, suffix=".wav").name
        success = False
        if not use_daniel:
            # Prefer Gradium's streaming voice for concise, one-paragraph replies.
            try:
                from jarvis.gradium_tts import stream_and_play
                if stream_and_play(cleaned, _stop_event):
                    return
            except Exception as e:
                logger.warning("Gradium streaming voice unavailable: %s", e)

            # Buffered Gradium keeps the same voice if live audio playback is unavailable.
            try:
                from jarvis.gradium_tts import synthesize_wav
                wav_bytes = synthesize_wav(cleaned)
                if wav_bytes and not _stop_event.is_set():
                    with open(tmp_wav, "wb") as audio_file:
                        audio_file.write(wav_bytes)
                    success = True
            except Exception as e:
                logger.warning("Gradium synthesis unavailable for this short reply: %s", e)

        if use_daniel and not _stop_event.is_set():
            try:
                subprocess.run(
                    ["say", "-v", "Daniel", "-r", "185", "-o", tmp_wav, "--data-format=LEF32@22050", cleaned],
                    check=True,
                )
                success = True
            except Exception as e:
                logger.error("macOS Daniel speech synthesis failed: %s", e)

        if success and not _stop_event.is_set():
            _audio_queue.put(tmp_wav)
        elif os.path.exists(tmp_wav):
            try:
                os.remove(tmp_wav)
            except Exception:
                pass

    threading.Thread(target=_producer, daemon=True).start()
