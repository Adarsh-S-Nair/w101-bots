"""Read the Backpack counter from a full frame or two small foreground regions."""
from dataclasses import dataclass
from functools import lru_cache
import re

import cv2 as cv
import numpy as np

from src.utils.garden_reentry import TEMPLATES
from src.utils.pet_reader import _text


FRAME_SHAPE = (1440, 3440, 3)
TITLE = (1615, 165, 210, 39)
COUNTER = (1236, 1165, 328, 65)


@dataclass(frozen=True)
class Backpack:
    used: int
    capacity: int

    def __post_init__(self):
        if (type(self.used) is not int or type(self.capacity) is not int
                or not 0 <= self.used <= 999 or not 10 <= self.capacity <= 999):
            raise ValueError("Invalid backpack count.")

    @property
    def status(self):
        if self.used >= self.capacity:
            return "full"
        return "low" if self.used * 10 >= self.capacity * 9 else "ok"

    def alert(self, previous):
        if self.status == "ok" or (previous and previous.status == self.status):
            return ""
        if self.status == "full":
            return "Backpack full."
        return f"Backpack nearly full · {self.capacity - self.used} free."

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


def _crop(frame, rect):
    x, y, w, h = rect
    return frame[y:y+h, x:x+w]


def _title(pixels):
    return pixels is not None and _matches(cv.inRange(pixels, (0,)*3, (75,)*3), "title")


def backpack_open(frame):
    return frame.shape == FRAME_SHAPE and _title(_crop(frame, TITLE))


def _field(counter):
    if counter is None or not _matches(cv.cvtColor(counter[:, :62], cv.COLOR_BGR2GRAY), "bag"):
        return None
    return cv.inRange(counter[9:61, 82:], (0, 190, 200), (90, 255, 255))


def visible_counter(game):
    if (game.height, game.width, 3) == FRAME_SHAPE and _title(game.capture(TITLE)):
        return _field(game.capture(COUNTER))


def read_backpack(frame):
    if backpack_open(frame):
        return read_count(_field(_crop(frame, COUNTER)))


def read_count(field):
    if field is None:
        return None
    # The page number is on the right. Only accept the yellow fraction
    # beside the bag, with a separate visible glyph for every digit.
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
