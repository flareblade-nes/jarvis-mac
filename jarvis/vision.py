"""Screen capture and base64 encoding for vision-aware queries."""

import subprocess
import base64
import tempfile
import logging
from pathlib import Path
from typing import Optional

from jarvis.config import load_config

logger = logging.getLogger(__name__)


def capture_screen(save_path: Optional[Path] = None) -> Optional[Path]:
    """Capture screen using macOS screencapture command."""
    config = load_config()
    vision_cfg = config.get("vision", {})
    fmt = vision_cfg.get("screenshot_format", "png")

    if save_path is None:
        save_path = Path(tempfile.mktemp(suffix=f".{fmt}"))

    cmd = ["screencapture", "-x", str(save_path)]

    try:
        subprocess.run(cmd, check=True, capture_output=True, timeout=10)
        if save_path.exists() and save_path.stat().st_size > 0:
            logger.debug(f"Screenshot saved to {save_path}")
            return save_path
        else:
            logger.error("Screenshot file is empty or missing")
            return None
    except subprocess.CalledProcessError as e:
        logger.error(f"screencapture failed: {e.stderr.decode()}")
        return None
    except subprocess.TimeoutExpired:
        logger.error("screencapture timed out")
        return None
    except Exception as e:
        logger.error(f"Screenshot capture failed: {e}")
        return None


def capture_screen_base64() -> Optional[str]:
    """Capture screen and return as base64-encoded string."""
    path = capture_screen()
    if not path:
        return None

    try:
        with open(path, "rb") as f:
            encoded = base64.b64encode(f.read()).decode("utf-8")
        path.unlink(missing_ok=True)
        return encoded
    except Exception as e:
        logger.error(f"Failed to encode screenshot: {e}")
        path.unlink(missing_ok=True)
        return None


def capture_screen_to_bytes() -> Optional[bytes]:
    """Capture screen and return raw bytes."""
    path = capture_screen()
    if not path:
        return None

    try:
        with open(path, "rb") as f:
            data = f.read()
        path.unlink(missing_ok=True)
        return data
    except Exception as e:
        logger.error(f"Failed to read screenshot: {e}")
        path.unlink(missing_ok=True)
        return None


if __name__ == "__main__":
    logging.basicConfig(level=logging.DEBUG)
    b64 = capture_screen_base64()
    if b64:
        print(f"Screenshot captured: {len(b64)} chars base64")
    else:
        print("Failed to capture screen")