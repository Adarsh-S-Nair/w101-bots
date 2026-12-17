"""Read visible kiosk fields from a screenshot. Never infer hidden talents or base caps."""
from dataclasses import dataclass
import re

import cv2
import numpy as np

from src.pet_builds import ATTRIBUTES, RULES
from src.utils.local_ocr import recognize


@dataclass(frozen=True)
class PetReading:
    name: str
    body: str
    displayed_stats: tuple
    talents: tuple

    def compare(self, goal):
        observed = {t.casefold() for t in self.talents}
        wanted = {t.casefold() for t in goal.talents}
        missing = [t for t in goal.talents if t.casefold() not in observed]
        remaining = 5 - len(self.talents)
        return {
            "goal": goal.name,
            "body_matches": self.body.casefold() == goal.body.casefold(),
            "displayed_values_match_goal_caps": self.displayed_stats == goal.caps,
            "missing_from_manifested": missing,
            "outside_goal": [t for t in self.talents if t.casefold() not in wanted],
            "remaining_talent_slots": remaining,
            "enough_slots_for_goal": len(missing) <= remaining,
        }


def _text(mask):
    padded = cv2.copyMakeBorder(255 - mask, 15, 15, 15, 15, cv2.BORDER_CONSTANT, value=255)
    return recognize(padded, 6).strip()


def derby_tabs(frame, *, book=False):
    # The blue Derby tab anchors the panel even when the game window moves.
    blue = cv2.inRange(frame, (115, 50, 0), (255, 208, 90))
    # A selected Derby tab almost touches the first blue ability row. Join
    # horizontally only in the book, where the banner and XP bar also verify it.
    kernel = (1, 7) if book else (5, 5)
    blue = cv2.morphologyEx(blue, cv2.MORPH_CLOSE, np.ones(kernel, np.uint8))
    contours, _ = cv2.findContours(blue, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    for contour in contours:
        x, y, w, h = cv2.boundingRect(contour)
        if w < 115 or not 4.7 < w / h < 6.1:
            continue
        if cv2.contourArea(cv2.convexHull(contour)) < (.52 if book else .9) * w * h:
            continue
        yield x, y, w


def _kiosk_panels(frame):
    for x, y, w in derby_tabs(frame):
        # Work in tab widths, excluding the surrounding frame, buttons and talent icons.
        top, bottom = round(y - 1.2*w), round(y + 2.59*w)
        left, right = x - w, x + w
        if min(left, top) < 0 or bottom > frame.shape[0] or right > frame.shape[1]:
            continue
        yield cv2.resize(frame[top:bottom, left:right], (540, 1023), interpolation=cv2.INTER_CUBIC)


def _read_panel(panel):
    gold = cv2.inRange(panel, (0, 190, 214), (85, 255, 255))
    heading = re.fullmatch(r"TALENTS\s*([0-5])\s*/\s*5", _text(gold[330:372, 10:263]), re.I)
    if not heading:
        return None
    dark = cv2.inRange(panel, (0, 0, 0), (68, 68, 68))
    # Separate the numeric column so the stylized labels cannot introduce extra digits.
    labels = _text(dark[141:322, 325:467]).upper().replace("UNTELLECT", "INTELLECT")
    if labels.split() != [key.upper() for key in ATTRIBUTES]:
        return None
    numbers = _text(dark[141:322, 467:]).split()
    if len(numbers) != len(ATTRIBUTES) or not all(re.fullmatch(r"[1-9]\d{0,2}", n) for n in numbers):
        return None
    names = {t.upper(): t for t in RULES}
    talents = tuple(names.get(line.strip().upper()) for line in _text(gold[382:, 23:463]).splitlines()
                    if line.strip())
    if None in talents or len(set(talents)) != len(talents) or len(talents) != int(heading[1]):
        return None
    name = _text(dark[:45, 63:466])
    body = _text(gold[81:129, 67:508])
    if not all(re.fullmatch(r"[A-Za-z][A-Za-z '\-]{1,59}", field) for field in (name, body)):
        return None
    return PetReading(name.title(), body.title(), tuple(map(int, numbers)), talents)


def read_kiosk(frame):
    """Return all readable panels separately. Do not guess which pet belongs to the user."""
    from src.utils.pet_kiosk import find_comparison

    def crop(rect):
        x, y, w, h = rect
        return frame[y:y+h, x:x+w]

    page = find_comparison(list(derby_tabs(frame, book=True)), *frame.shape[1::-1], crop)
    if page:
        try:
            pair = page.read()
            return [pair.owned, pair.donor]
        except ValueError:
            pass  # A partial screenshot may still contain a single readable pet.
    return [pet for panel in _kiosk_panels(frame) if (pet := _read_panel(panel))]
