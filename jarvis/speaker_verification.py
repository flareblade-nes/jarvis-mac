"""Local, session-only speaker verification using ECAPA-TDNN and ONNX Runtime."""

import os
from pathlib import Path

import numpy as np
import onnxruntime as ort
import requests


MODEL_URL = (
    "https://huggingface.co/kenrunio/transcriber-speaker-onnx/resolve/main/"
    "ecapa-any-length.onnx"
)
MODEL_PATH = Path.home() / ".jarvis" / "models" / "ecapa-any-length.onnx"
SAMPLE_RATE = 16000
MIN_VERIFY_SAMPLES = SAMPLE_RATE // 2
MIN_ENROLL_SAMPLES = SAMPLE_RATE * 3
SIMILARITY_THRESHOLD = 0.55


class SpeakerVerifier:
    """Enroll one voice in memory and compare later utterances to it."""

    def __init__(self):
        self.session = None
        self.template = None

    def load(self):
        if not MODEL_PATH.is_file() or MODEL_PATH.stat().st_size < 10_000_000:
            MODEL_PATH.parent.mkdir(parents=True, exist_ok=True)
            partial_path = MODEL_PATH.with_suffix(".onnx.part")
            try:
                with requests.get(MODEL_URL, stream=True, timeout=(15, 180)) as response:
                    response.raise_for_status()
                    with partial_path.open("wb") as model_file:
                        for block in response.iter_content(1024 * 1024):
                            if block:
                                model_file.write(block)
                os.replace(partial_path, MODEL_PATH)
            except Exception:
                if partial_path.exists():
                    partial_path.unlink()
                raise

        options = ort.SessionOptions()
        options.intra_op_num_threads = 2
        options.inter_op_num_threads = 1
        self.session = ort.InferenceSession(
            str(MODEL_PATH), sess_options=options, providers=["CPUExecutionProvider"]
        )

    def _embedding(self, audio: np.ndarray) -> np.ndarray:
        samples = np.asarray(audio, dtype=np.int16).reshape(-1)
        if len(samples) < MIN_VERIFY_SAMPLES:
            raise ValueError("Need at least one second of clear speech to verify a voice.")
        waveform = (samples.astype(np.float32) / 32768.0)[None, :]
        length = np.ones(1, dtype=np.float32)
        embedding = self.session.run(
            None, {"wav": waveform, "lens": length}
        )[0].reshape(-1).astype(np.float32)
        norm = float(np.linalg.norm(embedding))
        if norm < 1e-8:
            raise ValueError("Could not extract a voice sample.")
        return embedding / norm

    def enroll(self, audio: np.ndarray) -> bool:
        samples = np.asarray(audio, dtype=np.int16).reshape(-1)
        if len(samples) < MIN_ENROLL_SAMPLES:
            return False
        self.template = self._embedding(samples)
        return True

    def verify(self, audio: np.ndarray) -> bool:
        if self.template is None:
            return False
        try:
            candidate = self._embedding(audio)
        except ValueError:
            return False
        similarity = float(np.dot(self.template, candidate))
        threshold = SIMILARITY_THRESHOLD if len(audio) >= SAMPLE_RATE * 1.5 else 0.65
        return similarity >= threshold
