"""Leave Wizard101 through its own menus, verifying each transition."""
from functools import lru_cache
import logging
from pathlib import Path
import time

import cv2
import numpy as np
from PIL import ImageGrab
import psutil

from src.utils.garden_cursor import guarded_cursor
from src.utils.garden_spell_menu import unique_match
from src.utils.garden_targeting import View, set_gardening

log = logging.getLogger("w101_bot")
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


def _locate(view, action):
    x, y, w, h = view.area
    view.check()
    frame = ImageGrab.grab(bbox=(x, y, x+w, y+h), all_screens=True)
    view.check()
    point = control(cv2.cvtColor(np.asarray(frame), cv2.COLOR_RGB2GRAY), action)
    if point:
        return x + point[0], y + point[1]


def _click(view, cursor, action, timeout):
    import pyautogui
    import win32gui

    _, move, wait = cursor
    deadline = time.monotonic() + timeout
    previous = None
    while time.monotonic() < deadline:
        wait(.12)
        point = _locate(view, action)
        if point and point == previous:
            break
        previous = point
    else:
        raise RuntimeError(f"Could not verify {action}")

    move(point)
    wait(.06)
    if _locate(view, action) != point:
        raise RuntimeError(f"{action} changed before the click")
    wait(0)
    window = win32gui.WindowFromPoint(point)
    if not window or win32gui.GetAncestor(window, 2) != win32gui.GetForegroundWindow():
        raise RuntimeError("Button obscured")
    pyautogui.click(button="left", _pause=False)
    log.info("Garden %s clicked", action)


def exit_after_gardening(session):
    """Pin the original client and stop on any uncertain transition. Never force exit."""
    view = View(session)
    cursor = guarded_cursor(view)
    set_gardening(view, False)
    exit_client(session, view, cursor)


def exit_client(session, view, cursor):
    import pyautogui

    _, _, wait = cursor
    wait(0)
    pyautogui.press("esc")
    _click(view, cursor, "quit", 8)
    _click(view, cursor, "exit", 45)
    deadline = time.monotonic() + 12
    while psutil.pid_exists(session.pid):
        if time.monotonic() >= deadline:
            raise RuntimeError("Client still open after Exit")
        time.sleep(.25)
    log.info("Garden client closed")
