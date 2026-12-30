"""Local, bounded game-only screenshots for troubleshooting launcher failures."""
from datetime import datetime, timezone
import re

import cv2

from src.utils.game_capture import observe_window


def capture_failure(folder, task, code="failed"):
    """Never activate a window, capture a browser/patcher, or interrupt cleanup."""
    if not folder or task not in ("questing", "gardening", "pets", "gear", "exit", "home"):
        return None
    try:
        status, frame = observe_window()
        if status != "focused" or not frame or frame.session.kind != "client":
            return None
        pixels = frame.capture((0, 0, frame.width, frame.height))
        if pixels is None or not frame.current():
            return None
        # Use only a launcher event identifier. Never include error text,
        # account names or raw OCR in the filename.
        if not isinstance(code, str) or not re.fullmatch(r"[a-z][a-z0-9_.]{0,47}", code):
            code = "failed"
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
        directory = folder / "failures" / task
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / f"run-{stamp}-{code}.png"
        ok, encoded = cv2.imencode(".png", pixels, [cv2.IMWRITE_PNG_COMPRESSION, 1])
        if not ok:
            return None
        temp = path.with_suffix(".tmp")
        try:
            temp.write_bytes(encoded.tobytes())
            temp.replace(path)
        finally:
            temp.unlink(missing_ok=True)
        for old in sorted(directory.glob("run-*.png"))[:-3]:
            if re.fullmatch(r"run-\d{8}T\d{12}Z-[a-z][a-z0-9_.]{0,47}\.png", old.name):
                old.unlink(missing_ok=True)
        return path
    except Exception:
        # Foreground capture and storage are both best effort. Preserve the
        # original failure even if the game closed or the disk is unavailable.
        return None
