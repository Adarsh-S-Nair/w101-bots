"""Locate the kiosk's three screens and expose only verified browsing controls."""
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import cv2 as cv
import numpy as np

from src.navigation.vision import _candidates, _ink, _near
from src.utils.pet_kiosk import find_comparison
from src.utils.pet_menu import Unreadable
from src.utils.pet_reader import derby_tabs


@lru_cache(maxsize=1)
def masks():
    path = Path(__file__).resolve().parents[2] / "assets/templates/game/kiosk.npz"
    with np.load(path, allow_pickle=False) as data:
        return dict(data)


def _gray(frame):
    return cv.cvtColor(frame, cv.COLOR_BGR2GRAY)


def _button_text(frame):
    # The same glyphs change from yellow to white as the pointer arrives.
    gold = cv.inRange(frame, (0, 182, 210), (150, 255, 255))
    white = cv.inRange(frame, (205,)*3, (255,)*3)
    return cv.bitwise_or(gold, white)


def _has(field, name, x, y, threshold=.70, radius=6):
    return _near(field, masks()[name], 1, (x, y), radius)[0] >= threshold


def _box(frame, origin, scale, size):
    x, y = origin
    w, h = size
    # Small screenshot crops can cut the top few pixels off a header.
    if x < -8 or y < -10 or x+w*scale > frame.shape[1]+10 or y+h*scale > frame.shape[0]+10:
        return None
    return cv.warpAffine(frame, np.float32([[scale, 0, x], [0, scale, y]]),
                         size, flags=cv.INTER_LINEAR | cv.WARP_INVERSE_MAP)


@dataclass
class Page:
    origin: tuple
    scale: float
    controls: dict
    state: object
    comparison: object = None
    tooltip: str = ""

    def target(self, action):
        if action not in self.controls:
            raise Unreadable(f"Couldn’t confirm the {action} control.")
        return tuple(round(o + v*self.scale) for o, v in zip(self.origin, self.controls[action]))


def home(frame):
    ink = _ink(frame)
    for s, center in _candidates(ink, masks()["home"]):
        score, (x, y) = _near(ink, masks()["home"], s, center, 6)
        if score < .62:
            continue
        origin = x-448*s, y-23*s
        image = _box(frame, origin, s, (880, 450))
        if image is None:
            continue
        text = _button_text(image)
        # The Browse Pets tooltip covers Offer Pets, leaving Manage Pets visible.
        if (_has(text, "browse", 448, 199, .63)
                and (_has(text, "offer", 448, 306, .63) or _has(text, "manage", 448, 414, .63))):
            return Page(origin, s, {"Browse Pets": (448, 200)}, "home")


def _red_arrow(image, x, y, direction):
    patch = image[y-28:y+28, x-28:x+28]
    if patch.shape[:2] != (56, 56) or cv.inRange(patch, (0, 0, 133), (120, 152, 255)).mean() < 50:
        return False
    gray = _gray(patch)
    # The button grows slightly on hover.
    return any(_near(gray, masks()[direction][10:50, 10:50], s, (28, 28), 4)[0] > .58
               for s in (1., 1.12, 1.22))


def catalog(frame):
    ink = _ink(frame)
    for s, center in _candidates(ink, masks()["title"]):
        score, (x, y) = _near(ink, masks()["title"], s, center, 6)
        if score < .53:
            continue
        score, (u, v) = _near(ink, masks()["tome"], s, (x-418*s, y+713*s), 48*s)
        scale = (v-y)/713
        if score < .6 or abs(scale-s) > .06*s or abs(x-u-418*scale) > 7:
            continue
        origin = x-724*scale, y-21*scale
        image = _box(frame, origin, scale, (1435, 1045))
        if image is None:
            continue
        gray, dark, text = _gray(image), _ink(image), _button_text(image)
        if not (_has(dark, "school", 305, 633) and _has(text, "by_type", 1085, 1001, .62)):
            continue
        # Hover enlarges the egg by 25% around the same center. The tooltip
        # covers the first listing, so use the icon itself to confirm the tab.
        if not (_has(gray, "egg", 852, 115, .66)
                or _near(gray, masks()["egg"], 1.25, (852, 115), 4)[0] >= .80):
            continue
        # A raised tab has a light parchment panel on both sides of the egg.
        exclusive = _has(gray, "tab", 852, 114, .82) and gray[71:84, 812:826].mean() > 150
        controls = {"Exclusive Pets": (852, 115)}
        selected = _has(dark, "elf", 400, 210)
        eligible = _has(dark, "no", 618, 734)
        if exclusive:
            for i in range(8):
                cy = 228 + round(83.7*i)
                if _has(text, "row", 1089, cy, .68, 13):
                    controls["Sparkling Elf"] = (1080, cy)
                    if selected and eligible:
                        controls["Browse by Type"] = (1080, 1000)
                    break
            for name, x, direction in (("next page", 1242, "right"), ("previous page", 919, "left")):
                if _red_arrow(image, x, 913, direction):
                    controls[name] = (x, 913)
        # Ignore highlighting, animation and the selected pet on the left.
        labels = cv.resize(text[200:835, 860:1300], (44, 64), interpolation=cv.INTER_AREA)
        return Page(origin, scale, controls, (exclusive, selected, eligible, (labels > 48).tobytes()))


def _back_to_browse(frame, page):
    # The double-left arrow is outside the two panels, below My Pet.
    x, y = page.origin
    origin = x - 135*page.scale, y + 1022*page.scale
    button = _box(frame, origin, page.scale, (80, 80))
    if button is None or cv.inRange(button, (0, 0, 133), (120, 152, 255)).mean() < 50:
        return False
    gray = _gray(button)
    arrow = masks()["left"][10:50, 10:50]
    return all(_near(gray, arrow, .8, (cx, 40), 5)[0] > .60 for cx in (25, 48))


def comparison(frame):
    def capture(box):
        x, y, w, h = box
        return frame[y:y+h, x:x+w]

    page = find_comparison(list(derby_tabs(frame, book=True)), *frame.shape[1::-1], capture)
    if not page:
        return
    image = _box(frame, page.origin, page.scale, (1192, 315))
    if image is None:
        return
    white = cv.inRange(image, (210,)*3, (255,)*3)
    if not (_has(white, "mine", 73, 272, .59) and _has(white, "theirs", 1113, 272, .56)):
        return
    controls = {}
    tooltip = ""
    for name, x, direction in (("next parent", 514, "right"), ("next donor", 1154, "right"),
                               ("previous donor", 662, "left")):
        if _red_arrow(image, x, 32, direction):
            controls[name] = (x, 32)
            # A white tooltip under this arrow covers part of the type banner.
            if white[95:140, x-15:x+25].mean() > 128:
                tooltip = name
    if _back_to_browse(frame, page):
        controls["back to Browse Pets"] = (-95, 1062)
    return Page(page.origin, page.scale, controls, page.signature(), page, tooltip)
