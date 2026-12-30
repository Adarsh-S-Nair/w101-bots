"""Read the default-scale character book and the 14-slot Starter Deck."""
from dataclasses import replace
from difflib import SequenceMatcher
from functools import lru_cache
import os
import re

import cv2
import numpy as np

from src.quest_pve import Deck, Stats, WAND
from src.utils.character_stats import BOOK
from src.utils.local_ocr import recognize
from src.utils.pet_reader import _text
from src.utils.wizard_reader import _book_fields, _parse
from src.wizard_profiles import EXPECTED_ENV


COLUMNS = (1112, 1185, 1258, 1331, 1403, 1476, 1548, 1620)
# Average hashes and mean BGR of the eight starter wand thumbnails, in slot
# order. Require BOTH the art and slot to match. Never infer an active card
# from an empty slot, artistically similar icon or crossed-out thumbnail.
ICONS = (
    ("Frost Beetle", 0x9f3e54303414e33f, (160, 147, 102)),
    ("Imp",          0xfb333001a321cd8d, (78, 125, 100)),
    ("Heartbeat",    0x32b1d040d4e4fe5d, (65, 115, 192)),
    ("Fire Cat",     0xff71e130639e833c, (45, 117, 190)),
    ("Blood Bat",    0xaf27afe7090303bf, (70, 103, 139)),
    ("Dark Sprite",  0xefe6443e381c0801, (62, 64, 116)),
    ("Thunder Snake", 0x821802073f9f1f3f, (70, 154, 163)),
    ("Scarab",       0xc7d3b8989818f1e1, (46, 88, 122)),
)


def book_open(frame):
    ribbons = frame[270:412, 1250:1630]
    return (cv2.inRange(ribbons, (0, 0, 60), (50, 45, 180)).mean() > 95
            and BOOK.locate(frame) is not None)


def _pool(mask):
    # A slash can touch the next digit at the native book scale. Read
    # the whole numeric line at higher resolution without the surrounding UI.
    x, y, w, h = cv2.boundingRect(mask)
    if not w or not h:
        raise ValueError("Unreadable pool")
    line = cv2.resize(mask[y:y+h, x:x+w], None, fx=3, fy=3, interpolation=cv2.INTER_CUBIC)
    page = cv2.copyMakeBorder(255-line, 20, 20, 20, 20, cv2.BORDER_CONSTANT, value=255)
    text = recognize(page, 7).strip().replace(",", "").replace(" ", "")
    match = re.fullmatch(r"(\d{1,5})/(\d{1,5})", text)
    if not match or int(match[1]) > int(match[2]) or not int(match[2]):
        raise ValueError("Unreadable pool")
    return int(match[1])


def _row(mask, y, maximum):
    cells = [mask[y-18:y+19, 1724+x*70:1791+x*70] for x in range(8)]
    occupied = [cv2.countNonZero(c) >= 20 for c in cells]
    if not any(occupied):
        return (0,) * 8
    page = np.vstack([np.pad(c, ((4, 4), (6, 6))) for c, full in zip(cells, occupied) if full])
    lines = _text(page).splitlines()
    if len(lines) != sum(occupied) or not all(n.isdigit() and int(n) <= maximum for n in lines):
        raise ValueError("Unreadable school modifiers")
    values = iter(map(int, lines))
    return tuple(next(values) if full else 0 for full in occupied)


def character_identity(frame):
    """Verify the book header independently of tooltips over the stats grid."""
    if not book_open(frame):
        return None
    x = frame.shape[1]//2 - 720
    wizard = _parse(_book_fields(frame[165:440, x:x+1120]), True)
    if wizard and wizard.key == os.getenv(EXPECTED_ENV, wizard.key):
        return wizard


def character(frame):
    wizard = character_identity(frame)
    if not wizard:
        return None
    mask = cv2.inRange(frame, (0,)*3, (90,)*3)
    try:
        # Both values share a baseline. The mana icon extends to y=527.
        pools = mask[535:576]
        return wizard, Stats(_pool(pools[:, 1147:1373]), _pool(pools[:, 1410:1649]),
                             _row(mask, 560, 250), _row(mask, 862, 100), _row(mask, 1183, 100))
    except ValueError:
        return None


@lru_cache(maxsize=4)
def _label(shape, pixels):
    # The two static headings are checked on every frame. Only rerun
    # Tesseract if their actual foreground masks change.
    return _text(np.frombuffer(pixels, np.uint8).reshape(shape))


def _heading(patch):
    mask = cv2.inRange(patch, (0,)*3, (70,)*3)
    return _label(mask.shape, mask.tobytes())


def deck_open(frame):
    b, g, r = frame[362:367, 1160:1540].mean(axis=(0, 1))
    return b > 110 and b > g+50 and g > r and _heading(frame[172:214, 1520:1900]) == "SPELL DECK"


def tooltip(frame, slot, expected):
    """Read a one-pip direct item hit from the large purple hover card."""
    x = COLUMNS[slot] - 40
    panel = frame[673:1039, x:x+240]
    b, g, r = panel[6:44, 6:234].mean(axis=(0, 1))
    if not (b > 150 and b > max(g, r) + 35):
        return None
    fields = (cv2.inRange(panel[12:44, 6:234], (200,)*3, (255,)*3),
              cv2.inRange(panel[54:88, 22:46], (0, 195, 195), (80, 255, 255)),
              cv2.inRange(panel[194:226, 4:59], (0, 195, 195), (80, 255, 255)),
              cv2.inRange(panel[245:282, 20:120], (0,)*3, (70,)*3))
    page = np.vstack([np.pad(m, ((6, 6), (0, 228-m.shape[1]))) for m in fields])
    lines = [line for line in _text(page).splitlines() if line]
    if len(lines) != 4 or lines[1] != "1" or not re.fullmatch(r"\d\d%", lines[2]):
        return None
    name = lines[0].replace(" ", "").lower()
    if SequenceMatcher(None, name, expected.lower().replace(" ", "")).ratio() < .8:
        return None
    accuracy = int(lines[2][:-1])
    if expected == "Heartbeat":
        return (accuracy, int(lines[3])) if lines[3].isdigit() else None
    match = re.fullmatch(r"(\d{2,3})-(\d{2,3})", lines[3])
    if match and 60 <= accuracy <= 95:
        low, high = map(int, match.groups())
        if 30 <= low <= high <= 170 and high-low == 40:
            return replace(WAND[expected], accuracy=accuracy, damage=tuple(range(low, high+1, 10)))


# Score both diagonals over a band so a few pixels of movement or hover
# scaling cannot hide a cross. Reject solid red patches and red card art.
_y, _x = np.indices((52, 52)) - 25.5
_diagonal = np.abs(np.abs(_x) - np.abs(_y))
_ARMS = tuple((_diagonal < 8) & (_x * sx > 3) & (_y * sy > 3)
              for sx in (-1, 1) for sy in (-1, 1))
_GAPS = _diagonal > 15


def _crossed(patch):
    red = cv2.inRange(patch, (0, 0, 110), (55, 75, 255))
    return (red[20:32, 20:32].mean() > 128 and red[_GAPS].mean() < 90
            and all(red[arm].mean() > 72 for arm in _ARMS))


def _matches(patch, signature, color):
    if np.max(np.abs(patch.mean(axis=(0, 1)) - color)) > 13:
        return False
    small = cv2.resize(patch, (8, 8), interpolation=cv2.INTER_AREA)
    gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
    bits = int.from_bytes(np.packbits(gray > gray.mean()).tobytes(), "big")
    return bin(bits ^ signature).count("1") <= 15


def _empty(patch, color):
    return (np.max(np.abs(patch.mean(axis=(0, 1)) - color)) < 12
            and cv2.Laplacian(patch, cv2.CV_32F).std() < 18)


def thumbnails(frame, deck):
    """Keep only grayscale card centers in memory for this duel."""
    def crop(x, y):
        return cv2.cvtColor(frame[y-26:y+26, x-26:x+26], cv2.COLOR_BGR2GRAY)
    images = {name: crop(x, 1080) for x, name in zip(COLUMNS, deck.items) if name}
    for y, count in ((487, 8), (559, 6)):
        for x in COLUMNS[:count]:
            if _matches(frame[y-26:y+26, x-26:x+26], 0x9f3e5c107414204f, (161, 147, 102)):
                images["Frost Beetle"] = crop(x, y)
                return images
    return images


def starter(frame):
    if not deck_open(frame) or _heading(frame[400:443, 1175:1555]) != "STARTER DECK":
        return None

    def patch(x, y):
        return frame[y-26:y+26, x-26:x+26]

    trained = []
    for y, count in ((487, 8), (559, 6)):
        for x in COLUMNS[:count]:
            card = patch(x, y)
            if _empty(card, (83, 129, 157)):
                continue
            if not _matches(card, 0x9f3e5c107414204f, (161, 147, 102)):
                return None
            trained.append("Frost Beetle")
    items = []
    for x, (name, signature, color) in zip(COLUMNS, ICONS):
        if not _empty(patch(x, 1150), (72, 115, 144)):
            return None
        card = patch(x, 1080)
        if _crossed(card):
            items.append(None)
        elif (_matches(card, signature, color) or
              _matches(frame[1051:1109, x-29:x+29], signature, color)):  # Enlarged on hover
            items.append(name)
        else:
            return None
    return Deck(tuple(trained), tuple(items))
