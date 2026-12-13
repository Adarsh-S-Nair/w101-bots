"""Check the Gardening menu and read tooltips inside the foreground game client."""

import cv2
import numpy as np

from src.utils.garden_reader import TEMPLATES, read_plant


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


def garden_menu_open(session, area):
    """Look for either gardening tab in one client frame, including on secondary displays."""
    from PIL import ImageGrab
    if game_area(session) != area:
        return False
    x, y, width, height = area
    image = ImageGrab.grab(bbox=(x, y, x+width, y+height), all_screens=True)
    if game_area(session) != area:
        return False
    frame = cv2.cvtColor(np.asarray(image), cv2.COLOR_RGB2GRAY)
    for tab in ("seeds", "utility"):
        icon = cv2.imread(str(TEMPLATES / f"{tab}_gardening_menu.png"), cv2.IMREAD_GRAYSCALE)
        if icon is None:
            continue
        for scale in (1, 0.75, 0.5, 1.25, 0.625, 0.875):
            sample = cv2.resize(icon, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
            if sample.shape[0] > frame.shape[0] or sample.shape[1] > frame.shape[1]:
                continue
            if cv2.matchTemplate(frame, sample, cv2.TM_CCOEFF_NORMED).max() >= 0.86:
                return True
    return False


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
