"""Read the Pet Snacks book on the calibrated farm layout, without selecting cards."""
from functools import lru_cache

import cv2 as cv
import numpy as np

from src.mega_snacks import SNACK_XP
from src.utils.garden_reentry import TEMPLATES
from src.utils.pet_menu import Unreadable, find_panel
from src.utils.pet_reader import _text
from src.utils.pet_snacks import _count


@lru_cache(maxsize=1)
def references():
    with np.load(TEMPLATES / "snack_book.npz", allow_pickle=False) as data:
        return dict(data)


def _dark(area):
    return cv.inRange(area, (0,)*3, (75,)*3)


def _match(area, key):
    template = references()[key]
    if area.ndim == 3:
        area = cv.cvtColor(area, cv.COLOR_BGR2GRAY)
    return cv.matchTemplate(area, template, cv.TM_CCOEFF_NORMED).max()


def pets_open(frame):
    return (frame.shape == (1440, 3440, 3) and _match(frame[1195:1247, 1898:1950], "cracker") > .89
            and find_panel(frame) is not None)


def snacks_open(frame):
    return frame.shape == (1440, 3440, 3) and _match(_dark(frame[164:205, 1604:1832]), "title") > .92


def can_close(frame):
    return _match(frame[1172:1222, 2374:2424], "close") > .92


def can_turn(frame, direction):
    x = 1161 if direction == "previous" else 1585
    button = frame[1167:1215, x-24:x+24]
    if _match(button, direction) > .88 and cv.inRange(button, (0, 0, 110), (110, 115, 255)).mean() > 100:
        return True
    if cv.cvtColor(button, cv.COLOR_BGR2HSV)[:, :, 1].mean() < 25 and button.std() > 15:
        return False
    raise Unreadable("Could not verify the snack page arrow.")


def page_mark(frame):
    """Compare the printed page fraction directly, including narrow or repeated digits."""
    return _dark(frame[1154:1220, 1220:1518]).tobytes()


def read_cards(frame):
    if not snacks_open(frame):
        raise Unreadable("Pet Snacks is not open.")
    found = {}
    for x in (1218, 1524, 1831, 2137):
        for y in (431, 808):
            label = cv.inRange(frame[y-15:y+15, x-92:x+92], (185,)*3, (255,)*3)
            score, name = max((_match(label, key), key) for key in SNACK_XP)
            if score < .78:
                continue
            badge = frame[y+267:y+301, x+108:x+154]
            if name in found or cv.inRange(badge, (0, 160, 170), (125, 255, 255)).mean() < 70:
                raise Unreadable("Ambiguous mega snack card.")
            ink = _dark(badge)
            # Remove tiny fragments of the rim and check the digit count independently.
            _, labels, stats, _ = cv.connectedComponentsWithStats(ink)
            digits = [i for i, (left, top, w, h, _) in enumerate(stats[1:], 1)
                      if 12 <= h <= 28 and abs(top + h/2 - 17) < 5]
            if not 1 <= len(digits) <= 3:
                raise Unreadable("Could not verify the snack badge.")
            clean = np.isin(labels, digits).astype(np.uint8) * 255
            field = cv.resize(clean, None, fx=2, fy=2)
            value = _count(_text(field), field)
            if len(str(value)) != len(digits):
                raise Unreadable("Snack quantity does not match the visible digits.")
            found[name] = value
    return found
