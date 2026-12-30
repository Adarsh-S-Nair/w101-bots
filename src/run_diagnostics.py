"""Local, bounded game-only screenshots for troubleshooting launcher failures."""
from datetime import datetime, timezone
import json
import re

import cv2

from src.utils.game_capture import observe_window


def _cursor(frame):
    """Use the same desktop coordinates and client origin as GameFrame."""
    try:
        import win32gui
        x, y = win32gui.GetCursorPos()
        left, top, width, height = frame.area
        dx, dy = x - left, y - top
        return dict(screen=[x, y], image=[dx, dy], inside=0 <= dx < width and 0 <= dy < height)
    except Exception:
        return None


def capture_failure(folder, task, code="failed", *, session=None):
    """Never activate a window, capture a browser/patcher, or interrupt cleanup."""
    if not folder or task not in ("questing", "gardening", "pets", "gear", "exit", "home", "deletion", "creation"):
        return None
    try:
        status, frame = observe_window()
        if status != "focused" or not frame or frame.session.kind != "client":
            return None
        if session is not None and session != frame.session:
            return None
        before = _cursor(frame)
        pixels = frame.capture((0, 0, frame.width, frame.height))
        after = _cursor(frame)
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
        if before or after:
            # Keep the original image clean for replay and computer vision tests.
            metadata = dict(width=frame.width, height=frame.height, cursorBefore=before, cursorAfter=after)
            try:
                path.with_suffix(".json").write_text(json.dumps(metadata, indent=2), encoding="utf-8")
            except OSError:
                pass
        for old in sorted(directory.glob("run-*.png"))[:-3]:
            if re.fullmatch(r"run-\d{8}T\d{12}Z-[a-z][a-z0-9_.]{0,47}\.png", old.name):
                old.with_suffix(".json").unlink(missing_ok=True)
                old.unlink(missing_ok=True)
        return path
    except Exception:
        # Foreground capture and storage are both best effort. Preserve the
        # original failure even if the game closed or the disk is unavailable.
        return None
