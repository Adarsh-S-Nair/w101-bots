"""Read the Equipment Sets list and the one tooltip visible in a BGR frame."""
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
import re

import cv2 as cv
import numpy as np

from src.navigation.vision import _candidates, _ink, _near
from src.utils.local_ocr import recognize


@dataclass(frozen=True)
class EquipmentPage:
    names: tuple
    equipped: int
    hover: int = 0
    items: tuple = ()


@lru_cache(maxsize=1)
def _templates():
    path = Path(__file__).resolve().parents[2] / "assets/templates/game/equipment.npz"
    with np.load(path, allow_pickle=False) as data:
        return dict(data)


def _gold(image):
    return cv.inRange(image, (0, 170, 200), (120, 255, 255))


def _white(image):
    return cv.inRange(image, (210,)*3, (255,)*3)


def _panel(image):
    # The bottom-right X stays visible even when a lower tooltip covers the
    # Backpack label. Its vertical distance from the title gives the scale.
    h, w = image.shape[:2]
    masks = _templates()
    left = max(0, w//2 - 300)
    ink = _ink(image[:h//2, left:w//2+300])
    for scale, center in _candidates(ink, masks["title"]):
        score, (x, y) = _near(ink, masks["title"], scale, center, 6)
        if score < .65:
            continue
        x += left
        red = cv.inRange(image[h//2:, w//2:], (0, 0, 150), (75, 80, 255))
        score, (_, by) = _near(red, masks["close"], scale,
                               (x+684*scale-w//2, y+1013*scale-h//2), 36)
        if score < .60:
            continue
        scale = (by+h//2-y)/1013
        # In the normalized crop the title center is (800, 19.5).
        ox, oy = x-800*scale, y-19.5*scale
        if x+530*scale > w or y+1019*scale > h:
            continue
        return cv.warpAffine(image, np.float32([[scale, 0, ox], [0, scale, oy]]),
                             (1340, min(1360, round((h-oy)/scale))),
                             flags=cv.INTER_LINEAR | cv.WARP_INVERSE_MAP)


@lru_cache(maxsize=24)
def _read(shape, pixels):
    mask = np.frombuffer(pixels, np.uint8).reshape(shape)
    padded = cv.copyMakeBorder(255-mask, 15, 15, 15, 15, cv.BORDER_CONSTANT, value=255)
    return tuple(" ".join(line.split()).upper().replace("$", "S")
                 for line in recognize(padded, 6).splitlines() if line.strip())


def _lines(mask):
    return _read(mask.shape, mask.tobytes())


def _runs(values):
    return np.flatnonzero(np.diff(np.r_[0, values > 0, 0])).reshape(-1, 2)


def _tooltip(book, slot):
    # Find the cyan shortcut independently of the hovered row's height. Lower
    # tooltips can move up to stay on screen. A stale tooltip must never attach
    # to a different set while the cursor is moving between rows.
    cyan = cv.inRange(book[200:, 200:810], (165, 170, 0), (255, 255, 100))
    x, y, w, h = cv.boundingRect(cyan)
    if not (130 <= w <= 205 and 24 <= h <= 40):
        return ()
    label = "".join(_lines(cyan[y:y+h, x:x+w])).replace(" ", "")
    if label != f"CTRL+{slot}":
        return ()
    # The tooltip expands leftwards from the list. The shortcut is centered
    # over its contents, so longer gear names get a wider crop.
    left = max(0, 2*(200+x)+w-840)
    top = 200+y+h+7
    mask = _gold(book[top:top+399, left:819])
    rows = []
    for a, b in _runs(mask.max(axis=1)):
        if b-a < 5:
            continue
        if not 23 <= b-a <= 38:
            return ()
        row = mask[a:b]
        # Widen word spaces in the game's tightly spaced display font.
        spans = _runs(row.max(axis=0))
        gaps = spans[1:, 0]-spans[:-1, 1]
        rows.append(np.insert(row, np.repeat(spans[1:, 0][gaps >= 8], 7), 0, axis=1))
    if len(rows) != 9:
        return ()
    width = max(row.shape[1] for row in rows)
    block = np.vstack([np.pad(row, ((7, 7), ((width-row.shape[1])//2, (width-row.shape[1]+1)//2)))
                       for row in rows])
    items = _lines(block)
    if len(items) != 9 or any(not 2 <= len(item) <= 80 for item in items):
        return ()
    return (*items[:-1], re.sub(r" DEK$", " DECK", items[-1]))


def read_equipment(image):
    book = _panel(image)
    if book is None:
        return None
    rows = []
    equipped = hover = 0
    for slot in range(1, 10):
        y = round(286 + (slot-1)*78.2)
        row = book[y-17:y+17, 875:1308]
        white = _white(row)
        letters = _gold(row) | white
        # Only the blue row with the fist denotes equipped gear. The salmon
        # selection highlight and white hover text are independent states.
        blue, green, red = cv.mean(row, mask=255-letters)[:3]
        if cv.countNonZero(letters) < 150:
            if not (65 < blue < 130 and 85 < green < 145 and 105 < red < 155):
                return None
            continue
        if len(rows) != slot-1:
            return None
        if blue > red+30:
            if equipped:
                return None
            equipped = slot
        if cv.countNonZero(white) > 150:
            if hover:
                return None
            hover = slot
        rows.append(np.pad(letters, ((6, 6), (0, 0))))
    if not rows:
        return EquipmentPage((), 0)
    names = _lines(np.vstack(rows))
    if len(names) != len(rows) or any(not 2 <= len(name) <= 50 for name in names):
        return None
    return EquipmentPage(names, equipped, hover, _tooltip(book, hover) if hover else ())


def observe_equipment(frame):
    width = min(frame.width, round(frame.height*1.5))
    image = frame.capture(((frame.width-width)//2, 0, width, frame.height))
    return read_equipment(image) if image is not None else None
