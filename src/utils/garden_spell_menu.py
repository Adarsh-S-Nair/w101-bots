"""Shared spellbook input. Primary clicks here are restricted to verified toolbar icons."""
from functools import lru_cache
import logging
import time
import cv2

from src.constants import AssetPaths
from src.utils.game_capture import GameFrame
from src.utils.garden_cursor import InputStop
from src.utils.garden_reader import TEMPLATES


TABS = ("growing_spells", "pest_spells")
# Reuse the live bot's spell artwork, without admitting planting or harvest controls.
SPELLS = {key.lower(): filename for key, filename in vars(AssetPaths.CareSpellTemplates).items()
          if key.isupper()}
NEXT = "gardening_menu_right_arrow"
SEEDS_TAB = "seeds_gardening_menu"
UTILITY_TAB = "utility_gardening_menu"
PLANT_ALL = "plant_all"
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


def control(frame, name, *, planting=False):
    """Require the tab row plus a unique item at the same scale in the lower HUD."""
    if name not in (*TABS, *SPELLS, NEXT, SEEDS_TAB) and not (planting and name in (UTILITY_TAB, PLANT_ALL)):
        raise ValueError("Not a care spell or toolbar control")
    for scale in (1, .75, .5, 1.25, .625, .875):
        utility = locate(frame, UTILITY_TAB, scale)
        if not utility:
            continue
        seeds = locate(frame, SEEDS_TAB, scale)
        if not seeds or seeds[0] >= utility[0] or abs(seeds[1]-utility[1]) > 18*scale:
            continue
        if name == SEEDS_TAB:
            # Only the tab, never a seed in the row underneath it.
            if scale == 1 and abs(seeds[0]-219) <= 5 and abs(seeds[1]-182) <= 5:
                return seeds
            return None
        if name in (UTILITY_TAB, PLANT_ALL):
            if scale != 1 or abs(utility[0]-733) > 5 or abs(utility[1]-182) > 5:
                return None
            if name == UTILITY_TAB:
                return utility
            # Only the spell row below the tabs, never the plot or a popup.
            spell = locate(frame[255:387, :1240], PLANT_ALL, 1)
            if spell and abs(spell[1]-65) <= 8:
                return spell[0], spell[1]+255
            return None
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
    def __init__(self, view, cursor, *, planting=False):
        self.view = view
        self.planting = planting
        self.park, self.move, self.wait = cursor
        self.targeting = False
        self.reentered = False
        x, y, w, h = view.area
        self.bounds = (x, y+2*h//3, x+w, y+h)

    def find(self, name):
        import win32gui
        self.wait(0)
        # Use a new frame on every check so the second match is independent.
        _, _, w, h = self.view.area
        frame = GameFrame(self.view.session, win32gui.GetForegroundWindow(), self.view.area)
        crop = frame.capture((0, 2*h//3, w, h-2*h//3))
        if crop is None:
            raise RuntimeError("Gardening toolbar obscured or game window changed.")
        point = control(cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY), name, planting=self.planting)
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

    def _check_release(self, button):
        # The asynchronous button state can still be down on the first
        # poll after our own UP. Never replay the click or move while held.
        try:
            self.wait(0)
        except InputStop as error:
            if error.control != button:
                raise
            time.sleep(.015)
            self.wait(0)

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
        self.wait(.025)
        verified = self.find(name)
        log.info("Garden toolbar check name=%s first=%s second=%s", name, point, verified)
        if (not verified or verified[1] < self.view.bounds[3]
                or max(abs(a-b) for a, b in zip(point, verified)) > 4):
            raise RuntimeError(f"Couldn’t confirm {name.replace('_', ' ')} twice. Stopped before clicking it.")
        point = verified
        self.move(point, .13)
        self.wait(.025)
        self.check_pointer(point)
        self.targeting = name in SPELLS or name == PLANT_ALL
        try:
            win32api.mouse_event(win32con.MOUSEEVENTF_LEFTDOWN, 0, 0, 0, 0)
        finally:
            win32api.mouse_event(win32con.MOUSEEVENTF_LEFTUP, 0, 0, 0, 0)
        self._check_release(InputStop.LEFT)
        log.info("Garden toolbar click name=%s point=%s", name, point)
        if self.targeting:
            # Preserve the full arming delay and the separate aiming stroke.
            self.wait(.45)
        else:
            # Move off the icon while the page redraws.
            self.wait(.04)
            self.move(self.park, .12)
            self.wait(.04)

    def open_page(self, category, spell):
        """Navigate without arming a spell. The caller checks the plot before selection."""
        if self.find(spell):
            return
        # Reopening a tab returns to its first page. Search for the artwork on each page.
        # Downpour confirms page one of Growing Spells. Go straight to
        # the next page for Flute when the game has kept that page open.
        if (category == "growing_spells" and spell == "flute_ensemble"
                and self.find("downpour") and self.find(NEXT)):
            self.select(NEXT)
        else:
            self.select(category)
        for page in range(4):
            # A slow redraw should never immediately trigger a second click.
            for delay in (0, .08, .15):
                self.wait(delay)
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
        self._check_release(InputStop.RIGHT)
