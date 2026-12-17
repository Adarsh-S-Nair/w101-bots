"""Shared spellbook input. Primary clicks here are restricted to verified toolbar icons."""
from functools import lru_cache
import logging
import cv2
import numpy as np

from src.constants import AssetPaths
from src.utils.garden_reader import TEMPLATES


TABS = ("growing_spells", "pest_spells")
# Reuse the live bot's spell artwork, without admitting planting or harvest controls.
SPELLS = {key.lower(): filename for key, filename in vars(AssetPaths.CareSpellTemplates).items()
          if key.isupper()}
NEXT = "gardening_menu_right_arrow"
log = logging.getLogger("w101_bot")


@lru_cache(maxsize=64)
def icon(name, scale):
    template = cv2.imread(str(TEMPLATES / SPELLS.get(name, name + ".png")), cv2.IMREAD_GRAYSCALE)
    if template is None:
        raise RuntimeError("Missing gardening menu artwork.")
    return cv2.resize(template, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)


def locate(frame, name, scale):
    return unique_match(frame, icon(name, scale))


def unique_match(frame, sample):
    """Return the center only when a single strong match is present."""
    h, w = sample.shape
    if h > frame.shape[0] or w > frame.shape[1]:
        return None
    scores = cv2.matchTemplate(frame, sample, cv2.TM_CCOEFF_NORMED)
    _, score, _, (x, y) = cv2.minMaxLoc(scores)
    if score < .89:
        return None
    scores[max(0, y-h//2):y+h//2+1, max(0, x-w//2):x+w//2+1] = 0
    if scores.max() > .87:
        return None
    return x+w//2, y+h//2


def control(frame, name):
    """Require the tab row plus a unique item at the same scale in the lower HUD."""
    if name not in (*TABS, *SPELLS, NEXT):
        raise ValueError("Not a care spell or toolbar control")
    for scale in (1, .75, .5, 1.25, .625, .875):
        utility = locate(frame, "utility_gardening_menu", scale)
        if not utility:
            continue
        seeds = locate(frame, "seeds_gardening_menu", scale)
        if not seeds or seeds[0] >= utility[0] or abs(seeds[1]-utility[1]) > 18*scale:
            continue
        point = locate(frame, name, scale)
        if not point:
            return None
        x, y = point
        if name in TABS:
            if seeds[0] < x < utility[0] and abs(y-utility[1]) < 20*scale:
                return point
        elif y > utility[1] + 45*scale:
            return point
        return None
    return None


class SpellMenu:
    def __init__(self, view, cursor):
        self.view = view
        self.park, self.move, self.wait = cursor
        self.targeting = False
        self.reentered = False
        x, y, w, h = view.area
        self.bounds = (x, y+2*h//3, x+w, y+h)

    def find(self, name):
        from PIL import ImageGrab
        self.wait(0)
        crop = ImageGrab.grab(bbox=self.bounds, all_screens=True)
        point = control(cv2.cvtColor(np.asarray(crop), cv2.COLOR_RGB2GRAY), name)
        self.wait(0)
        if point:
            return self.bounds[0]+point[0], self.bounds[1]+point[1]
        return None

    def check_pointer(self, point):
        import win32api
        import win32con
        import win32gui
        self.wait(0)
        window = win32gui.WindowFromPoint(point)
        if (not window or win32gui.GetAncestor(window, 2) != win32gui.GetForegroundWindow()
                or win32gui.GetCursorPos() != point or win32api.GetSystemMetrics(win32con.SM_SWAPBUTTON)):
            raise RuntimeError("Mouse position, game focus or button mapping changed.")

    def select(self, name):
        import win32api
        import win32con
        if self.targeting:
            raise RuntimeError("A spell may still be selected. Stopping before any menu click.")
        point = self.find(name)
        # No left action can be issued inside or above the plot capture.
        if not point or point[1] < self.view.bounds[3]:
            raise RuntimeError(f"Couldn’t verify {name.replace('_', ' ')} in the lower toolbar.")
        # The hover highlight and tooltip can hide the artwork. Verify two
        # fresh, unhovered frames at rest, then make one guarded approach.
        self.wait(.12)
        verified = self.find(name)
        log.info("Garden toolbar check name=%s first=%s second=%s", name, point, verified)
        if (not verified or verified[1] < self.view.bounds[3]
                or max(abs(a-b) for a, b in zip(point, verified)) > 4):
            raise RuntimeError(f"Couldn’t confirm {name.replace('_', ' ')} twice. Stopped before clicking it.")
        point = verified
        self.move(point, None)
        self.wait(.06)
        self.check_pointer(point)
        self.targeting = name in SPELLS
        try:
            win32api.mouse_event(win32con.MOUSEEVENTF_LEFTDOWN, 0, 0, 0, 0)
        finally:
            win32api.mouse_event(win32con.MOUSEEVENTF_LEFTUP, 0, 0, 0, 0)
        log.info("Garden toolbar click name=%s point=%s", name, point)
        self.wait(.45)
        if not self.targeting:
            # Clear tab/page tooltips before reading the next control.
            self.move(self.park, None)
            self.wait(.35)

    def open_page(self, category, spell):
        """Navigate without arming a spell. The caller checks the plot before selection."""
        if self.find(spell):
            return
        # Reopening a tab returns to its first page. Search for the artwork on each page.
        self.select(category)
        for page in range(4):
            if self.find(spell):
                return
            if page == 3 or not self.find(NEXT):
                break
            self.select(NEXT)
        raise RuntimeError(f"Couldn’t find {spell.replace('_', ' ')} in the spellbook.")

    def check_bed_pointer(self, bed):
        import win32gui
        point = win32gui.GetCursorPos()
        x, y, right, bottom = self.view.bounds
        if (not self.targeting or not (x <= point[0] < right and y <= point[1] < bottom)
                or abs(point[0]-x-bed.center[0]) > .13*bed.width
                or abs(point[1]-y-bed.center[1]) > 2):
            raise RuntimeError("Pointer left the bed. Cancel the spell manually.")
        self.check_pointer(point)

    def cancel(self, bed):
        """Right-click only over the bed while the pointer is still at the preview."""
        import win32api
        import win32con
        self.check_bed_pointer(bed)
        try:
            win32api.mouse_event(win32con.MOUSEEVENTF_RIGHTDOWN, 0, 0, 0, 0)
        finally:
            win32api.mouse_event(win32con.MOUSEEVENTF_RIGHTUP, 0, 0, 0, 0)
