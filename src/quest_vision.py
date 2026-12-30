"""Small, frame-bound drawing hints from the quest worker. No input or extra inference."""
import json
import os
import threading
import time
import weakref

PREFIX = "[W101:VISION]"
_view = threading.local()


def bind(game):
    if os.getenv("W101_QUEST_VISION") == "1":
        _view.client = (game.window, game.session.pid)
        _view.last = None


def _seen(frame):
    # OCR can run in another thread on an older image. Only use observations
    # made by the navigator, on the very frame behind this decision.
    if not getattr(_view, "client", None) or frame is None:
        return False
    if not hasattr(_view, "frame") or _view.frame() is not frame:
        _view.frame = weakref.ref(frame)
        _view.boxes = {}
        _view.risk = None
        _view.votes = None
        _view.banks = []
    return True


def rank(frame, x, y, w, h):
    if _seen(frame):
        _view.boxes[int(x)] = (int(y), int(w), int(h))


def terrain(frame, votes):
    if _seen(frame):
        _view.votes = votes


def bank(frame, side, line, rows):
    if _seen(frame):
        # Invert the fitted inverse-depth crop back into client pixels.
        _view.banks.append([[round(1720 + side*(224-line[0]*y-line[1])*2016/298),
                             round(y*1200/182)] for y in (rows[0], rows[-1])])


def blocked_by(x):
    if getattr(_view, "client", None):
        _view.risk = int(x)


def _contours(votes):
    if votes is None:
        return []
    import cv2
    import numpy as np
    from src.navigation.terrain import GRASS, PATH
    mask = (np.maximum(votes[:, :, PATH], votes[:, :, GRASS]) >= .68).astype(np.uint8)
    shapes, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    return [(cv2.approxPolyDP(shape, 1.8, True)[:64, 0] * 8).tolist()
            for shape in sorted(shapes, key=cv2.contourArea, reverse=True)[:5]
            if cv2.contourArea(shape) >= 150]


def report(frame, action, heading=None, steer=None, *, lane=None, target=None):
    if not _seen(frame):
        return
    now = time.monotonic()
    if _view.last and _view.last[0] == action and now-_view.last[1] < .10:
        return
    _view.last = action, now
    try:
        sample = dict(client=_view.client, at=now, action=action,
                      goal=None if heading is None else round(heading),
                      steer=None if steer is None else round(steer),
                      target=None if target is None else round(target),
                      boxes=[(x, *box, x == _view.risk) for x, box in _view.boxes.items()][:16],
                      banks=_view.banks, lane=lane, terrain=_contours(_view.votes))
        print(PREFIX + json.dumps(sample, default=int, separators=(",", ":")), flush=True)
    except (OSError, ValueError, TypeError, OverflowError):
        # Display problems must never hold up a key release.
        _view.client = None


def route(frame, heading, angle, pivot, strip=None):
    if not _seen(frame):
        return
    lane = None if strip is None else [strip.offset, strip.aim]
    if angle is None and _view.risk is not None:
        action = "Avoiding patrol"
    elif pivot:
        action = "Checking turn"
    elif angle is None:
        action = "Checking route"
    elif lane or _view.banks:
        action = "Following edge"
    else:
        action = "Following quest"
    report(frame, action, heading, pivot or angle, lane=lane)
