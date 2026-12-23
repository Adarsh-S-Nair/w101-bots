"""Check the Gardening menu and read tooltips inside the foreground game client."""

import cv2
import numpy as np

from src.utils.garden_reader import ScanStats, TEMPLATES, read_plant
from src.utils.game_session import game_area


def _match_icon(gray, name, *, require_active=False):
    icon = cv2.imread(str(TEMPLATES / name), cv2.IMREAD_GRAYSCALE)
    if icon is None:
        return None
    for scale in (1, 0.75, 0.5, 1.25, 0.625, 0.875):
        sample = cv2.resize(icon, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
        sh, sw = sample.shape
        if sh > gray.shape[0] or sw > gray.shape[1]:
            continue
        _, score, _, (px, py) = cv2.minMaxLoc(cv2.matchTemplate(gray, sample, cv2.TM_CCOEFF_NORMED))
        if score >= 0.86:
            # A modal dims the toolbar without changing its normalized match.
            if require_active and gray[py:py+sh, px:px+sw].mean() < .75 * sample.mean():
                raise RuntimeError("Gardening controls are dimmed.")
            return px + sw//2, py + sh//2
    return None


def garden_menu_open(session, area, *, require_active=False):
    """Look for either gardening tab in one client frame, including on secondary displays."""
    from PIL import ImageGrab
    if game_area(session) != area:
        return False
    x, y, width, height = area
    # On the calibrated ultrawide layout both tabs sit in the lower left.
    # Avoid searching the whole scene at six scales when the menu is closed.
    bounds = (x, y, x+width, y+height)
    if (width, height) == (3440, 1440):
        bounds = (x, y+2*height//3, x+width//2, y+height)
    image = ImageGrab.grab(bbox=bounds, all_screens=True)
    if game_area(session) != area:
        return False
    frame = cv2.cvtColor(np.asarray(image), cv2.COLOR_RGB2GRAY)
    return any(_match_icon(frame, f"{tab}_gardening_menu.png", require_active=require_active)
               for tab in ("seeds", "utility"))


def find_seedling(session, area):
    """Use the planted potato artwork as a hover hint. Only a tooltip can confirm it."""
    from PIL import ImageGrab
    if game_area(session) != area:
        return None
    x, y, w, h = area
    left, top = x + w//4, y + h//6
    bounds = (left, top, x + 3*w//4, y + 3*h//4)
    image = ImageGrab.grab(bbox=bounds, all_screens=True)
    if game_area(session) != area:
        return None
    gray = cv2.cvtColor(np.asarray(image), cv2.COLOR_RGB2GRAY)
    point = _match_icon(gray, "planted_couch_potato.png")
    return (left + point[0], top + point[1]) if point else None


def hover_points(area, config, seedling=None):
    """Prefer a visible plant and configured plot locations before a wider search."""
    x, y, width, height = area
    planted = config.get("planted_potato_click") or {}
    spell = config.get("spell_casting") or {}
    positions = [seedling or (None, None), (planted.get("x"), planted.get("y")),
                 (spell.get("target_x"), spell.get("target_y"))]
    positions.extend((x + round(width*fx), y + round(height*fy)) for fx, fy in (
        (0.5, 0.35), (0.5, 0.45), (0.5, 0.5), (0.45, 0.4), (0.55, 0.4),
        (0.4, 0.5), (0.6, 0.5), (0.5, 0.55)))
    seen = set()
    for px, py in positions:
        if not isinstance(px, int) or not isinstance(py, int):
            continue
        if not (x+5 <= px < x+width-5 and y+5 <= py < y+height-5):
            continue
        if (px, py) not in seen:
            seen.add((px, py))
            yield px, py


def hovered_plant(session, stats=None):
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
    # The game can offset the tooltip well away from the pointer on a wide display.
    # Locate panels in the complete client first, then OCR only those rectangles.
    bounds = (x, y, x+width, y+height)
    image = ImageGrab.grab(bbox=bounds, all_screens=True)
    if game_area(session) != area:
        return None
    return read_plant(cv2.cvtColor(np.asarray(image), cv2.COLOR_RGB2BGR),
                      stats=stats if stats is not None else ScanStats())
