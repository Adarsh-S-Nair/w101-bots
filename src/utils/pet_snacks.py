"""Read the Grumpy Gobblers snack tray and reward dialog in game UI units."""
from dataclasses import dataclass
from pathlib import Path
import re

import cv2 as cv
import numpy as np

from src.mega_snacks import SNACK_XP as SNACKS
from src.navigation.vision import MapReference, _near
from src.pet_collection import AGES, RARITIES
from src.utils.pet_menu import Unreadable, _lines, _read_number, _talent
from src.utils.pet_reader import _text


_MASKS = Path(__file__).resolve().parents[2] / "assets/templates/game/pet_snacks.npz"
# Label and digit masks. Locate each dialog independently of the window and screen size.
_REGION = (1160, 200, 2280, 1240)
_ANCHORS = (("xp", 1304, 852.5), ("strength", 1871, 361.5))
FEED = MapReference("Feed Your Pet", _MASKS, (("feed", 1718, 245), *_ANCHORS), _REGION)
REWARD = MapReference("Feeding Reward", _MASKS, (("reward", 1718, 245), *_ANCHORS), _REGION)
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


def _center_digit(crop):
    # The short top and bottom strokes can extend a pixel farther on
    # either side. Align the ink, not the edge of the bounding box.
    glyph = cv.resize(crop, (16, 32), interpolation=cv.INTER_AREA)
    moments = cv.moments(glyph)
    shift = 10 - moments["m10"] / moments["m00"]
    return cv.warpAffine(glyph, np.float32([[1, 0, shift], [0, 1, 0]]), (21, 32))


def _count(text, field):
    if not re.fullmatch("[1-9][0-9]{0,2}", text) and cv.countNonZero(field):
        # A grouped read can turn e.g. 86 into "8&6". Read the badge alone
        # instead of guessing which characters to discard.
        text = _text(field)
    if not re.fullmatch("[1-9][0-9]{0,2}", text):
        raise Unreadable("Couldn’t read the mega snack quantities.")
    # OCR can collapse a row of narrow 1s. Count the actual matching glyphs
    # on the badge, including on the first feed of a new session.
    if text in ("1", "11", "111"):
        height, width = field.shape
        # Linear upscaling for OCR leaves faint pixels in one-pixel gaps.
        # Connected components treats *any* nonzero pixel as a connection.
        ink = cv.threshold(field, 127, 255, cv.THRESH_BINARY)[1]
        glyphs = []
        for x, y, w, h, _ in cv.connectedComponentsWithStats(ink)[2][1:]:
            if h < height * .32 or abs(y + h/2 - height/2) > height * .18:
                continue
            if x == 0 or x+w == width or y == 0 or y+h == height:
                continue  # Fragments of the badge outline.
            glyphs.append((x, y, w, h))
        if len(glyphs) < len(text) or len(glyphs) > 3 or any(w > .65*h for x, y, w, h in glyphs):
            raise Unreadable("The mega snack digits don’t match the count.")
        if len(glyphs) > 1:
            shapes = [_center_digit(field[y:y+h, x:x+w]) for x, y, w, h in sorted(glyphs)]
            if any(cv.absdiff(shapes[0], other).mean() > 34 for other in shapes[1:]):
                raise Unreadable("The mega snack digits don’t match the count.")
        return int("1" * len(glyphs))
    return int(text)


def _badge_digits(field):
    """Read separated glyphs left to right, leaving uncertain digits for OCR."""
    height, width = field.shape
    ink = cv.threshold(field, 127, 255, cv.THRESH_BINARY)[1]
    _, labels, stats, _ = cv.connectedComponentsWithStats(ink)
    parts = sorted((x, y, w, h, i) for i, (x, y, w, h, _) in enumerate(stats[1:], 1)
                   if h >= .32*height and abs(y + h/2 - height/2) <= .18*height)
    if not 1 <= len(parts) <= 3:
        return ()
    left = parts[0][0]
    right = parts[-1][0] + parts[-1][2]
    if abs((left + right - width)/2) > .1*width:
        return ()
    # Normalized 0–9 masks from the stat labels and HUD. Repeated narrow
    # ones can look like letters to OCR even in an isolated, stable crop.
    refs = FEED.masks["digits"]
    digits = []
    for x, y, w, h, i in parts:
        if x == 0 or x+w == width or y == 0 or y+h == height or not .3 <= w/h <= .95:
            return ()
        glyph = (labels[y:y+h, x:x+w] == i).astype(np.uint8)*255
        # A one-pixel change in a serif can shift the entire narrow stem.
        if w/h < .60 and cv.absdiff(_center_digit(glyph), _center_digit(refs[1])).mean() < 34:
            digits.append("1")
            continue
        glyph = cv.resize(glyph, (22, 32), interpolation=cv.INTER_AREA)
        errors = np.abs(refs - glyph.astype(np.float32)).mean(axis=(1, 2)) / 255
        best, second = np.argsort(errors)[:2]
        confident = best != 1 and errors[best] < .18 and errors[second] - errors[best] > .075
        digits.append(str(best) if confident else None)
    return tuple(digits)


def _badge_counts(fields):
    digits = [_badge_digits(field) for field in fields]
    unresolved = [field for field, row in zip(fields, digits) if not row or None in row]
    texts = iter(_lines(unresolved, retry=True) if unresolved else ())
    counts = []
    for field, row in zip(fields, digits):
        if row and None not in row:
            number = "".join(row)
        else:
            number = str(_count(next(texts), field))
            if row and (len(row) != len(number) or any(
                    d is not None and d != c for d, c in zip(row, number))):
                raise Unreadable("The mega snack digits don’t match the count.")
        if number.startswith("0"):
            raise Unreadable("The mega snack digits don’t match the count.")
        counts.append(int(number))
    return counts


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
        try:
            return _read_number("XP", _lines([field])[0], field)
        except Unreadable:
            # The feeding screen can duplicate a digit (e.g. 7781/1050).
            # Re-read at double size and keep the same range checks.
            large = cv.resize(field, None, fx=2, fy=2, interpolation=cv.INTER_CUBIC)
            return _read_number("XP", _text(large), large)

    def snack_gain(self):
        # The right green +N is the snack. The left +0 is the skipped game.
        region = self.image[670:712, 280:420]
        field = cv.inRange(region, (0, 175, 0), (100, 255, 100))
        # A partially filled XP bar can join the plus sign from the left.
        # Keep only the brighter lettering when the bar reaches this crop.
        if field[:, 0].any():
            field = cv.inRange(region, (0, 225, 0), (100, 255, 100))
        if not cv.countNonZero(field):
            return None
        try:
            text = _lines([field])[0]
        except Unreadable:
            return None
        match = re.fullmatch(r"\+\s*([1-9]\d{1,2})", text)
        return int(match[1]) if match else None

    def snacks(self, *, known=None):
        """Read counts once per tray. Selecting a card only changes its outline and size."""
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
            if known is not None:
                continue
            cx, cy = (x+84, 931) if hover else (x+66, 913)
            badge = self.image[cy-17:cy+17, cx-23:cx+23]
            if cv.inRange(badge, (0, 190, 180), (170, 255, 255)).mean() < 70:
                raise Unreadable("Couldn’t see a mega snack count badge.")
            digits = cv.inRange(badge, (0,)*3, (75,)*3)
            fields.append(cv.resize(digits, None, fx=2, fy=2))
        if known is not None:
            if [(name, x) for name, x, _ in cards] != [(s.name, s.x) for s in known]:
                return ()
            return tuple(Snack(name, x, s.count, selected)
                         for (name, x, selected), s in zip(cards, known))
        return tuple(Snack(name, x, count, selected)
                     for (name, x, selected), count in zip(cards, _badge_counts(fields)))


def reveal_close(frame, panel):
    """Require four red diagonal arms with darker gaps on the level-up X."""
    x, y = panel.point(1030, 940)
    scale = panel.scale
    matrix = np.float32([[scale, 0, x-28*scale], [0, scale, y-28*scale]])
    button = cv.warpAffine(frame, matrix, (57, 57), flags=cv.WARP_INVERSE_MAP | cv.INTER_LINEAR)

    def red(dx, dy):
        patch = button[25+dy:32+dy, 25+dx:32+dx]
        b, g, r, _ = cv.mean(patch)
        return r - max(b, g)

    arms = min(red(i, j) for i in (-16, 16) for j in (-14, 14))
    gaps = max(red(i, j) for i, j in ((0, -17), (0, 17), (-19, 0), (19, 0)))
    if arms > 110 and arms > gaps + 30:
        return x, y


def find_reveal(frame):
    """Recover the tray coordinates from the X on a centered level-up popup."""
    h, w = frame.shape[:2]
    # The red cross is 470 UI units right and 420 down from the game center.
    red = cv.inRange(frame[h//2:, w//2:], (0, 0, 160), (50, 70, 255))
    for x, y, width, height, _ in cv.connectedComponentsWithStats(red)[2][1:]:
        dx, dy = x + width/2, y + height/2
        scale = (dx + dy) / 890
        if (scale < .3 or abs(dx - 470*scale) > 5*scale
                or not 44*scale < width < 74*scale or not 34*scale < height < 60*scale):
            continue
        panel = Panel(None, w//2 - 560*scale, h//2 - 520*scale, scale)
        if reveal_close(frame, panel):
            return panel


def read_reveal(frame, panel, pet):
    """Preview a named level-up using the verified tray's position and UI scale."""
    if frame is None or panel is None or AGES[pet.age] >= AGES["Mega"]:
        return None
    age = tuple(AGES)[AGES[pet.age] + 1]

    def field(x, y, width, height):
        left, top = panel.point(x, y)
        matrix = np.float32([[panel.scale, 0, left], [0, panel.scale, top]])
        return cv.warpAffine(frame, matrix, (width, height), flags=cv.WARP_INVERSE_MAP | cv.INTER_LINEAR)

    # The red combat talent is above a blue Derby ability. Never substitute
    # the lower row, or trust a name without matching both the pet and age.
    # Ancient adds a green Socket unlock below Derby and shifts both rows up.
    if age == "Ancient":
        socket = field(410, 850, 420, 41)
        if cv.inRange(socket, (0, 45, 0), (35, 160, 40)).mean() < 100:
            return None
        red_y, blue_y = 708, 779
    else:
        red_y, blue_y = 733, 824
    red = field(410, red_y, 420, 43)
    blue = field(410, blue_y, 420, 41)
    if (cv.inRange(red, (0, 0, 42), (35, 40, 160)).mean() < 100 or
            cv.inRange(blue, (35, 12, 0), (125, 80, 30)).mean() < 100):
        return None

    def matches_title(mask):
        # The same apostrophe in Lil' can read as a double quote at tray scale.
        title = _text(mask).replace("’", "'").replace('"', "'")
        return " ".join(title.split()).rstrip("!").casefold() == f"{pet.name} has leveled up to {age}".casefold()

    # At tray scale OCR can append a stray ! to names ending in I (NIKKI!).
    # Retry at double size, still requiring the full name and next age.
    title = cv.inRange(field(150, 184, 800, 43), (0,)*3, (68,)*3)
    if not matches_title(title) and not matches_title(cv.resize(title, None, fx=2, fy=2, interpolation=cv.INTER_CUBIC)):
        return None
    try:
        talent = _talent(_lines([cv.inRange(red, (0, 190, 214), (85, 255, 255))])[0])
    except Unreadable:
        return None
    # The build calculator only knows a subset of talents. A new name still
    # has to agree exactly with both book views before it can be saved.
    if talent not in RARITIES and talent not in pet.talents:
        return f"{age} · {talent}"
    return None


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
