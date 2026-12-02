"""
Gradium cloud TTS — J.A.R.V.I.S.'s primary voice.

The low-latency path plays raw PCM chunks from the Gradium WebSocket as they
arrive. A buffered WAV helper remains available as a fallback.

Protocol (per https://docs.gradium.ai/guides/text-to-speech):
    connect  wss://api.gradium.ai/api/speech/tts   header: x-api-key
    send     {"type":"setup","voice_id":...,"model_name":"default","output_format":"pcm"}
    recv     {"type":"ready"}
    send     {"type":"text","text":...}
    send     {"type":"end_of_stream"}
    recv     {"type":"audio","audio":<base64 pcm>} ... until {"type":"end_of_stream"}

The streaming player consumes raw PCM (48 kHz, 16-bit, mono per the Gradium
spec). The buffered fallback wraps concatenated frames in a WAV container.
"""

import io
import os
import json
import wave
import base64
import asyncio
import logging
import queue
import threading

logger = logging.getLogger(__name__)

DEFAULT_ENDPOINT = "wss://api.gradium.ai/api/speech/tts"
DEFAULT_VOICE_ID = "0U4Leyv4TvnMX1fO"
# Gradium raw-PCM spec: 48 kHz, 16-bit signed, mono.
GRADIUM_PCM_RATE = 48000


def _settings():
    """Resolve (api_key, voice_id, endpoint) from env first, then config, then defaults."""
    # Importing config also loads .env (see jarvis/config.py).
    gradium_cfg = {}
    try:
        from jarvis.config import load_config
        gradium_cfg = (load_config().get("tts", {}) or {}).get("gradium", {}) or {}
    except Exception:
        pass

    key_env = gradium_cfg.get("api_key_env", "GRADIUM_API_KEY")
    api_key = (os.environ.get("GRADIUM_API_KEY") or os.environ.get(key_env) or "").strip()
    voice_id = (os.environ.get("GRADIUM_VOICE_ID")
                or gradium_cfg.get("voice_id")
                or DEFAULT_VOICE_ID).strip()
    endpoint = (os.environ.get("GRADIUM_TTS_URL")
                or gradium_cfg.get("api_url")
                or DEFAULT_ENDPOINT).strip()
    return api_key, voice_id, endpoint


def is_configured() -> bool:
    """True if a Gradium API key is available."""
    api_key, _, _ = _settings()
    return bool(api_key)


async def _synthesize_pcm(text: str, api_key: str, voice_id: str, endpoint: str) -> bytes:
    import websockets

    chunks: list[bytes] = []
    async with websockets.connect(
        endpoint,
        additional_headers={"x-api-key": api_key},
        open_timeout=15,
        max_size=None,
    ) as ws:
        await ws.send(json.dumps({
            "type": "setup",
            "voice_id": voice_id,
            "model_name": "default",
            "output_format": "pcm",
        }))

        ready = json.loads(await asyncio.wait_for(ws.recv(), timeout=15))
        if ready.get("type") != "ready":
            raise RuntimeError(f"unexpected setup response: {ready}")

        await ws.send(json.dumps({"type": "text", "text": text}))
        await ws.send(json.dumps({"type": "end_of_stream"}))

        async for message in ws:
            if isinstance(message, (bytes, bytearray)):
                chunks.append(bytes(message))
                continue
            data = json.loads(message)
            mtype = data.get("type")
            if mtype == "audio":
                chunks.append(base64.b64decode(data["audio"]))
            elif mtype == "error":
                raise RuntimeError(f"Gradium error: {data.get('message')}")
            elif mtype == "end_of_stream":
                break
            # "text" (timestamp) messages are ignored.

    return b"".join(chunks)


async def _stream_and_play(text: str, api_key: str, voice_id: str, endpoint: str, stop_event) -> bool:
    """Play Gradium PCM chunks as they arrive. False means buffered fallback is safe."""
    import websockets
    import sounddevice as sd

    audio_queue: queue.Queue[bytes | None] = queue.Queue(maxsize=24)
    ready = threading.Event()
    playback_errors: list[Exception] = []
    audio_seen = False

    def playback_worker():
        try:
            with sd.RawOutputStream(
                samplerate=GRADIUM_PCM_RATE,
                channels=1,
                dtype="int16",
                latency="low",
            ) as stream:
                ready.set()
                while True:
                    chunk = audio_queue.get()
                    if chunk is None:
                        return
                    if stop_event.is_set():
                        continue
                    stream.write(chunk)
        except Exception as exc:
            playback_errors.append(exc)
            ready.set()

    async def enqueue(chunk: bytes) -> bool:
        while not stop_event.is_set():
            if playback_errors:
                return False
            try:
                audio_queue.put_nowait(chunk)
                return True
            except queue.Full:
                await asyncio.sleep(0.01)
        return False

    player = None
    request_started = False
    try:
        async with websockets.connect(
            endpoint,
            additional_headers={"x-api-key": api_key},
            open_timeout=15,
            max_size=None,
        ) as ws:
            await ws.send(json.dumps({
                "type": "setup",
                "voice_id": voice_id,
                "model_name": "default",
                "output_format": "pcm",
            }))
            ready_message = json.loads(await asyncio.wait_for(ws.recv(), timeout=15))
            if ready_message.get("type") != "ready":
                raise RuntimeError(f"unexpected setup response: {ready_message}")

            player = threading.Thread(target=playback_worker, daemon=True)
            player.start()
            await asyncio.to_thread(ready.wait, 5)
            if not ready.is_set() or playback_errors:
                logger.warning("Gradium streaming playback unavailable; using buffered playback.")
                return False

            if stop_event.is_set():
                return True

            await ws.send(json.dumps({"type": "text", "text": text}))
            await ws.send(json.dumps({"type": "end_of_stream"}))
            request_started = True

            while not stop_event.is_set():
                try:
                    message = await asyncio.wait_for(ws.recv(), timeout=0.1)
                except asyncio.TimeoutError:
                    if playback_errors:
                        break
                    continue

                if isinstance(message, (bytes, bytearray)):
                    chunk = bytes(message)
                else:
                    data = json.loads(message)
                    kind = data.get("type")
                    if kind == "audio":
                        chunk = base64.b64decode(data["audio"])
                    elif kind == "error":
                        raise RuntimeError(f"Gradium error: {data.get('message')}")
                    elif kind == "end_of_stream":
                        break
                    else:
                        continue

                if chunk:
                    audio_seen = True
                    if not await enqueue(chunk):
                        break

        if request_started and audio_seen and not stop_event.is_set() and not playback_errors:
            while not stop_event.is_set():
                try:
                    audio_queue.put_nowait(None)
                    break
                except queue.Full:
                    if playback_errors:
                        break
                    await asyncio.sleep(0.01)

        if player is not None:
            await asyncio.to_thread(player.join, 5)

        if playback_errors:
            logger.error("Gradium audio playback failed: %s", playback_errors[0])
            # Tell the caller to retry with buffered Gradium audio and afplay.
            return False
        return bool(request_started and (audio_seen or stop_event.is_set()))
    except Exception as exc:
        logger.warning("Gradium streaming playback failed: %s", exc)
        return bool(request_started and audio_seen)
    finally:
        if player is not None and player.is_alive():
            try:
                audio_queue.put_nowait(None)
            except queue.Full:
                pass
            await asyncio.to_thread(player.join, 1)


def stream_and_play(text: str, stop_event) -> bool:
    """Stream Gradium speech directly to the audio device when possible."""
    if not text or not text.strip():
        return True
    api_key, voice_id, endpoint = _settings()
    if not api_key:
        return False
    return _run_async(_stream_and_play(text, api_key, voice_id, endpoint, stop_event))


def _run_async(coro):
    """Run a coroutine to completion whether or not this thread has a loop."""
    try:
        return asyncio.run(coro)
    except RuntimeError:
        # A loop is already running in this thread — use a fresh one.
        loop = asyncio.new_event_loop()
        try:
            return loop.run_until_complete(coro)
        finally:
            loop.close()


def synthesize_wav(text: str) -> bytes | None:
    """
    Synthesize `text` with the Gradium voice.

    Returns complete WAV bytes, or None if Gradium is not configured or the
    request fails (callers should fall back to a local voice).
    """
    if not text or not text.strip():
        return None

    api_key, voice_id, endpoint = _settings()
    if not api_key:
        logger.warning("Gradium API key not set (GRADIUM_API_KEY) — skipping cloud voice.")
        return None

    try:
        pcm = _run_async(_synthesize_pcm(text, api_key, voice_id, endpoint))
    except Exception as e:
        logger.error(f"Gradium synthesis failed: {e}")
        return None

    if not pcm:
        logger.warning("Gradium returned no audio.")
        return None

    # If Gradium ever hands back a full WAV container, pass it straight through.
    try:
        with wave.open(io.BytesIO(pcm)):
            return pcm
    except Exception:
        pass

    # Otherwise wrap the raw 48 kHz / 16-bit / mono PCM in a WAV container.
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wav_file:
        wav_file.setnchannels(1)
        wav_file.setsampwidth(2)
        wav_file.setframerate(GRADIUM_PCM_RATE)
        wav_file.writeframes(pcm)
    return buf.getvalue()
