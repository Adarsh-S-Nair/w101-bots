"""Recognize stable Pets pages without sending input or retaining game frames."""
from hashlib import blake2b

import cv2

from src.utils.pet_menu import find_panel, panel_bounds, portrait_png, read_menu
from src.utils.pet_kiosk import KioskPage, find_comparison
from src.utils.pet_reader import derby_tabs


def visible_menu(width, height, capture):
    # The book and kiosk share a Derby tab. Find one or two in the same
    # strip, then capture only the detected page at its measured scale.
    left = max(0, width // 2 - height // 2)
    right = min(width, width // 2 + height * 56 // 100)
    top = height // 4
    strip = capture((left, top, right - left, height * 30 // 100))
    if strip is None:
        return None
    tabs = []
    for x, y, size in derby_tabs(strip, book=True):
        # A spell card cut off by the top of the strip can look like a tab.
        if x == 0 or y == 0 or x + size == strip.shape[1]:
            continue
        tabs.append((left + x, top + y, size))
    kiosk = find_comparison(tabs, width, height, capture)
    if kiosk:
        return kiosk
    candidates = []
    for tab in tabs:
        x0, y0, x1, y1, _ = panel_bounds(*tab)
        if x0 >= 0 and y0 >= 0 and x1 <= width and y1 <= height:
            candidates.append((x0, y0, x1 - x0, y1 - y0))
    if len(candidates) != 1:
        return None
    panel = capture(candidates[0])
    if panel is not None:
        menu = find_panel(panel)
        if menu and menu.tab == "talents":
            return menu


def signature(menu):
    """Ignore animation in the portrait, XP bars, cursor buttons and spell cards."""
    image = menu.image
    digest = blake2b(digest_size=16)
    expanded = menu.expanded
    fields = [image[71:118, 724:1128], image[157:207, 742:1156], image[222:261, 807:1053],
              image[303:342, 958:1199], image[413:1055 if expanded else 778, 55:490]]
    fields.extend(image[424+i*93:466+i*93, 958:1182] for i in range(5))
    for field in fields:
        digest.update(cv2.cvtColor(field, cv2.COLOR_BGR2GRAY))
    return digest.digest()


class PageReader:
    def __init__(self):
        self.last = None
        self.kiosk = False
        self.attempts = 0
        self.pending = None

    def observe(self, game):
        # OCR can outlast a page change. Recheck the signature on a fresh
        # observer pass before displaying a verdict or writing a pet.
        previous = self.last
        reading = self.sample(game)
        confirmed = self.pending if previous == self.last else None
        self.pending = reading
        return confirmed

    def sample(self, game):
        menu = visible_menu(game.width, game.height, game.capture)
        if menu is None:
            self.last = None
            return None
        self.kiosk = isinstance(menu, KioskPage)
        key = menu.signature() if self.kiosk else signature(menu)
        if self.last != key:
            self.last = key
            self.attempts = 0
            return None
        if self.attempts >= 2:
            return None
        self.attempts += 1
        if self.kiosk:
            pair = menu.read()
            self.attempts = 2
            return pair
        pet = read_menu(menu)
        if not pet.has_xp:
            raise ValueError("Couldn’t verify pet XP.")
        self.attempts = 2
        return pet, portrait_png(menu)
