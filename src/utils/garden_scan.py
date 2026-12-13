"""Capture only near the pointer in the foreground Wizard101 game client."""
import time

import cv2
import numpy as np

from src.garden_status import save_reading
from src.utils.game_session import detect_game
from src.utils.garden_reader import read_plant


def game_area(session):
    import win32gui
    if session.kind != "client" or not session.in_front():
        return None
    handle = win32gui.GetForegroundWindow()
    if not handle or win32gui.IsIconic(handle) or not session.in_front():
        return None
    _, _, width, height = win32gui.GetClientRect(handle)
    x, y = win32gui.ClientToScreen(handle, (0, 0))
    return x, y, width, height


def hovered_plant(session):
    import win32gui
    from PIL import ImageGrab
    area = game_area(session)
    if not area:
        return None
    x, y, width, height = area
    px, py = win32gui.GetCursorPos()
    if not (x <= px < x + width and y <= py < y + height):
        return None
    if win32gui.GetAncestor(win32gui.WindowFromPoint((px, py)), 2) != win32gui.GetForegroundWindow():
        return None
    bounds = (max(x, px-720), max(y, py-750), min(x+width, px+720), min(y+height, py+750))
    image = ImageGrab.grab(bbox=bounds, all_screens=True)
    if game_area(session) != area:
        return None
    return read_plant(cv2.cvtColor(np.asarray(image), cv2.COLOR_RGB2BGR))


def scan_hover(timeout=30):
    """Manual read-only scan. No game launch, navigation, keyboard or mouse input."""
    session = detect_game()
    if session.kind != "client":
        return "game"
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        reading = hovered_plant(session)
        if reading:
            save_reading(reading)
            return "saved"
        time.sleep(0.45)
    return "unreadable"
