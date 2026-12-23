"""Detect and verify in-game menu controls for Save & Exit."""
from functools import lru_cache
from pathlib import Path

import cv2
import numpy as np
from PIL import ImageGrab

from src.utils.garden_cursor import guarded_cursor
from src.utils.garden_spell_menu import unique_match
from src.utils.garden_targeting import View, set_gardening

TEMPLATES = Path(__file__).resolve().parents[2] / "assets/templates/game"


@lru_cache(maxsize=32)
def label(name, scale):
    image = cv2.imread(str(TEMPLATES / f"{name}_label.png"), cv2.IMREAD_GRAYSCALE)
    if image is None:
        raise RuntimeError(f"Missing {name} reference")
    return cv2.resize(image, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)


def control(gray, action):
    """Require both the button and a second control specific to this screen."""
    anchor = {"quit": "idle", "exit": "play"}[action]
    for scale in (1, .75, .5, 1.25, .625, .875):
        template = label(action, scale)
        point = unique_match(gray, template)
        if not point:
            continue
        other = unique_match(gray, label(anchor, scale))
        if not other:
            return None
        # Idle sits next to Quit. Options separates Exit and Play.
        height, width = template.shape
        gap = (other[0] - point[0]) / width
        low, high = (1.5, 3) if action == "quit" else (3, 7)
        if abs(other[1] - point[1]) > height / 3 or not low < gap < high:
            return None
        return point
    return None


def locate_control(view, action):
    x, y, w, h = view.area
    view.check()
    frame = ImageGrab.grab(bbox=(x, y, x+w, y+h), all_screens=True)
    view.check()
    point = control(cv2.cvtColor(np.asarray(frame), cv2.COLOR_RGB2GRAY), action)
    if point:
        return x + point[0], y + point[1]


def close_gardening_menu(session):
    """Close the toolbar once, including when the game will stay open."""
    view = View(session)
    _, _, wait = guarded_cursor(view)
    set_gardening(view, False, wait=wait)
