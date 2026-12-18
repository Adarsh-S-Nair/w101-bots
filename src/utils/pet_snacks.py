"""Read the Grumpy Gobblers snack tray and reward dialog in game UI units."""
from dataclasses import dataclass
from pathlib import Path
import re

import cv2 as cv
import numpy as np

from src.navigation.vision import MapReference, _near
from src.utils.pet_menu import Unreadable, _lines, _read_number


_MASKS = Path(__file__).resolve().parents[2] / "assets/templates/game/pet_snacks.npz"
# Label masks only. Locate each dialog independently of the window and screen size.
_REGION = (1160, 200, 2280, 1240)
_ANCHORS = (("xp", 1304, 852.5), ("strength", 1871, 361.5))
FEED = MapReference("Feed Your Pet", _MASKS, (("feed", 1718, 245), *_ANCHORS), _REGION)
REWARD = MapReference("Feeding Reward", _MASKS, (("reward", 1718, 245), *_ANCHORS), _REGION)
SNACKS = {"Fancy Yogurt": 50, "Captain Canteloupe": 45, "Golden Wheat Bread": 40}
_SLOTS = (132, 341, 556, 767, 980)


@dataclass(frozen=True)
class Snack:
    name: str
    x: int
    count: int
    selected: bool


def choose(snacks):
    if len(snacks) != len(SNACKS) or {s.name for s in snacks} != SNACKS.keys() or any(s.count < 1 for s in snacks):
        raise Unreadable("Couldn’t verify all three mega snacks and their counts.")
    return max(snacks, key=lambda s: (s.count, -s.x))


@dataclass
class Panel:
    image: np.ndarray
    left: float
    top: float
    scale: float

    def point(self, x, y):
        return round(self.left + x*self.scale), round(self.top + y*self.scale)

    def button(self, name):
        x = {"feed_pet": 979, "again": 563, "finish": 145}[name]
        # Both white hover and yellow idle text qualify. Disabled text is gray.
        ink = cv.inRange(self.image[980:1030], (0, 205, 205), (255, 255, 255))
        if _near(ink, FEED.masks[name], 1, (x, 25), 5)[0] >= .76:
            return self.point(x, 1005)
        return None

    def xp(self):
        field = cv.inRange(self.image[630:668, 250:498], (0,)*3, (75,)*3)
        return _read_number("XP", _lines([field])[0], field)

    def snacks(self):
        white = cv.inRange(self.image, (185,)*3, (255,)*3)
        cards, fields = [], []
        for x in _SLOTS:
            # The enlarged card has a higher title and a lower count badge.
            score, name, hover = max(
                (_near(white, FEED.masks[name], scale, (x, y), 5)[0], name, hover)
                for name in SNACKS for hover, scale, y in ((False, 1, 733), (True, 1.25, 711)))
            if score < .69:
                continue
            border = 687 if hover else 712
            selected = white[border-4:border+5, x-62:x+62].mean(axis=1).max() > 225
            cards.append((name, x, bool(selected)))
            cx, cy = (x+84, 931) if hover else (x+66, 913)
            badge = self.image[cy-17:cy+17, cx-23:cx+23]
            if cv.inRange(badge, (0, 190, 180), (170, 255, 255)).mean() < 70:
                raise Unreadable("Couldn’t see a mega snack count badge.")
            digits = cv.inRange(badge, (0,)*3, (75,)*3)
            fields.append(cv.resize(digits, None, fx=2, fy=2))
        counts = _lines(fields)
        if not all(re.fullmatch("[1-9][0-9]{0,2}", n) for n in counts):
            raise Unreadable("Couldn’t read the mega snack quantities.")
        return tuple(Snack(name, x, int(n), selected)
                     for (name, x, selected), n in zip(cards, counts))


def locate(frame, reference):
    box = reference.locate(frame)
    if box is None:
        return None
    x, y, right, bottom = reference.region
    left, top = box.point(x, y)
    u, v = box.point(right, bottom)
    if min(left, top) < 0 or u > frame.shape[1] or v > frame.shape[0]:
        return None
    matrix = np.float32([[box.scale, 0, left], [0, box.scale, top]])
    image = cv.warpAffine(frame, matrix, (right-x, bottom-y), flags=cv.WARP_INVERSE_MAP | cv.INTER_LINEAR)
    return Panel(image, left, top, box.scale)
