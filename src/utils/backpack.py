"""Read only the Backpack controls and item counter on the calibrated farm layout."""
from dataclasses import dataclass
from functools import lru_cache
import re

import cv2 as cv
import numpy as np

from src.utils.garden_reentry import TEMPLATES
from src.utils.pet_reader import _text


FRAME_SHAPE = (1440, 3440, 3)


@dataclass(frozen=True)
class Backpack:
    used: int
    capacity: int

    @property
    def status(self):
        if self.used >= self.capacity:
            return "full"
        return "low" if self.used * 10 >= self.capacity * 9 else "ok"

    def shortfall(self, slots):
        # A membership expiry can leave the wizard over capacity.
        return max(0, self.used + slots - self.capacity)


@lru_cache(maxsize=1)
def _references():
    with np.load(TEMPLATES / "backpack.npz", allow_pickle=False) as data:
        return dict(data)


def _matches(sample, name):
    template = _references()[name]
    return (sample.shape == template.shape
            and cv.matchTemplate(sample, template, cv.TM_CCOEFF_NORMED)[0, 0] >= .93
            and cv.absdiff(sample, template).mean() < 15)


def backpack_open(frame):
    if frame.shape != FRAME_SHAPE:
        return False
    return _matches(cv.inRange(frame[165:204, 1615:1825], (0,)*3, (75,)*3), "title")


def read_backpack(frame):
    if not backpack_open(frame):
        return None
    if not _matches(cv.cvtColor(frame[1165:1230, 1236:1298], cv.COLOR_BGR2GRAY), "bag"):
        return None
    # The page number is on the right. Only accept the yellow fraction
    # beside the bag, with a separate visible glyph for every digit.
    field = cv.inRange(frame[1174:1226, 1318:1564], (0, 190, 200), (90, 255, 255))
    glyphs = sorted((int(x), int(w), int(h)) for x, y, w, h, size
                    in cv.connectedComponentsWithStats(field)[2][1:] if size > 8)
    if not 3 <= len(glyphs) <= 7 or any(not 32 <= h <= 46 for _, _, h in glyphs):
        return None
    text = _text(field).replace(" ", "")
    pair = re.fullmatch(r"(0|[1-9][0-9]{0,2})/([1-9][0-9]{1,2})", text)
    if not pair or len(text) != len(glyphs):
        return None
    # A cropped leading digit could falsely authorize a harvest.
    left = glyphs[0][0]
    right = glyphs[-1][0] + glyphs[-1][1]
    if abs((left + right)/2 - 126) > 7:
        return None
    return Backpack(int(pair[1]), int(pair[2]))
