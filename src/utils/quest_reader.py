"""Quest Helper and quest journal recognition at 3440 × 1440, normal UI scale."""
from dataclasses import dataclass
import re

import cv2
import numpy as np

from src.utils.local_ocr import recognize


def _yellow(image):
    return cv2.inRange(image, (0, 170, 200), (120, 255, 255))


def _read(mask, mode=7):
    if cv2.countNonZero(mask) < 50:
        return ""
    ink = cv2.resize(mask, None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC)
    page = cv2.copyMakeBorder(255-ink, 14, 14, 14, 14, cv2.BORDER_CONSTANT, value=255)
    return re.sub("[^a-z0-9]", "", recognize(page, mode).lower())


def _star(patch):
    # A filled gold star has five tips and deep notches. Ignore the straight
    # trim and the much smaller lettering along the top of the quest card.
    contours, _ = cv2.findContours(_yellow(patch), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    for contour in contours:
        _, _, w, h = cv2.boundingRect(contour)
        if 29 <= w <= 73 and 29 <= h <= 73 and .75 <= w/h <= 1.3:
            hull = cv2.contourArea(cv2.convexHull(contour))
            corners = cv2.approxPolyDP(contour, .025 * cv2.arcLength(contour, True), True)
            if hull and 9 <= len(corners) <= 11 and .45 < cv2.contourArea(contour)/hull < .88:
                return True
    return False


@dataclass(frozen=True)
class Card:
    kind: str
    x: int
    y: int
    tracked: bool


def journal_open(frame):
    if frame.shape[:2] != (1440, 3440):
        return False
    world = frame[180:220, 2060:2295]
    tabs = frame[308:855, 985:1055]
    return (cv2.countNonZero(_yellow(world)) >= 420 and
            cv2.countNonZero(cv2.inRange(tabs, (105, 35, 0), (255, 190, 100))) >= 4000)


def journal(frame):
    """Read only the visible quest page. Never choose a random side quest."""
    if not journal_open(frame):
        return None
    cards = []
    for y in (275, 780):
        for x in (1410, 1990):
            title = frame[y-17:y+18, x-185:x+185]
            if cv2.countNonZero(cv2.inRange(title, (0, 0, 51), (70, 57, 161))) < 3000:
                continue
            marker = frame[y+36:y+83, x-178:x-131]
            tracked = (cv2.countNonZero(_yellow(marker)) > 155 and
                       cv2.countNonZero(cv2.inRange(marker, (90, 35, 0), (255, 190, 100))) > 180)
            kind = "other"
            if (_star(frame[y-69:y+22, x-275:x-186]) and
                    _star(frame[y-69:y+22, x+186:x+275])):
                kind = "main"
            elif x == 1410 and y == 275:
                # Quest Finder's green bullseye and large yellow exclamation.
                icon = frame[351:467, 1350:1465]
                if (cv2.countNonZero(_yellow(icon)) > 800 and
                        cv2.countNonZero(cv2.inRange(icon, (0, 80, 0), (115, 255, 90))) > 900):
                    kind = "finder"
            cards.append(Card(kind, x, y, tracked))
    main = [c for c in cards if c.kind == "main"]
    if len(main) == 1:
        return main[0]
    if len(cards) == 1 and cards[0].kind == "finder":
        return cards[0]
    return None


def caption(frame):
    """Only the yellow Quest Helper line, above the XP bar."""
    # The carpet and other scenery can also be gold. Keep the centered line
    # of bright lettering and discard disconnected patches outside the words.
    ink = cv2.inRange(frame[1312:1349, 1080:2360], (0, 225, 225), (50, 255, 255))
    grouped = cv2.dilate(ink, np.ones((5, 31), np.uint8))
    _, labels, stats, _ = cv2.connectedComponentsWithStats(grouped)
    for i, (x, y, w, h, _) in enumerate(stats[1:], 1):
        if x <= 640 < x+w and h >= 15:
            ink[labels != i] = 0
            return ink
    return np.zeros_like(ink)


def same_caption(reference, current):
    # Compare the location of the actual letters. An extra fleck of scenery
    # is not evidence that the objective text moved or disappeared.
    overlap = cv2.countNonZero(cv2.bitwise_and(reference, current))
    return overlap >= .91 * max(cv2.countNonZero(reference), cv2.countNonZero(current), 1)


def objective(mask):
    text = _read(mask)
    return text if sum(c.isalpha() for c in text) >= 4 else None


def heading(frame):
    """Clockwise degrees from straight ahead, or None for a partial/hidden arrow."""
    patch = frame[1140:1310, 1560:1880]
    angle = _outline(_yellow(patch))
    if angle is not None:
        return angle
    # Near the target the arrow becomes translucent. Cut the mask at sharp
    # color transitions so the carpet underneath cannot join its outline.
    gradient = cv2.morphologyEx(patch, cv2.MORPH_GRADIENT, np.ones((3, 3), np.uint8))
    faded = cv2.inRange(patch, (0, 98, 126), (155, 255, 255))
    faded[gradient.max(axis=2) >= 30] = 0
    return _outline(faded)


def _outline(face):
    contours, _ = cv2.findContours(face, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    for contour in contours:
        if not 5500 <= cv2.contourArea(contour) <= 12500:
            continue
        # The inside corners separate the triangular head from the shaft.
        # Read the silhouette only, ignoring holes from the distance digits.
        poly = cv2.approxPolyDP(contour, 5, True)
        if len(poly) != 7:
            continue
        inside = sorted(set(range(7)) - set(cv2.convexHull(poly, returnPoints=False).ravel()))
        if len(inside) != 2:
            continue
        i, j = inside
        if j-i == 4:
            i, j = j, i+7
        if j-i != 3:
            continue
        # Undo the foreshortening of the tilted HUD plane before measuring yaw.
        points = np.roll(poly[:, 0].astype(float), 2-i, axis=0) - (160, 80)
        points = points * (1, 2.15) / (1 + .003 * points[:, 1:])
        tip = points[0]
        tail = points[3:5].mean(axis=0)
        axis = tip-tail
        length = np.linalg.norm(axis)
        if not 175 < length < 265 or np.linalg.norm((tip+tail)/2) > 30:
            continue
        # Both wings must extend beyond the neck on opposite sides.
        across = points @ np.array([-axis[1], axis[0]]) / length
        if (across[1]*across[6] >= 0 or
                any(abs(across[w]) < abs(across[n])+15 for w, n in ((1, 2), (6, 5)))):
            continue
        return float(np.degrees(np.arctan2(axis[0], -axis[1])))


def distance(frame):
    """Read the fixed black label. Never accept a collapsed 11 as a single 1."""
    patch = frame[1206:1239, 1665:1775]
    # The digits fade along with the arrow. Ignore shadows entering the crop.
    for ceiling in ((65, 65, 65), (95, 100, 142)):
        digits = _digits(cv2.inRange(patch, (0,)*3, ceiling))
        if digits is None:
            continue
        mask, count = digits
        for mode in (7, 8):
            text = _read(mask, mode)
            if text.isdecimal() and len(text) == count:
                return int(text)
        break
    return None


def _digits(ink):
    _, labels, stats, _ = cv2.connectedComponentsWithStats(ink)
    digits = [i for i, (x, y, w, h, _) in enumerate(stats[1:], 1)
              if 0 < x and x+w < ink.shape[1] and 16 <= h <= 24 and 4 <= w <= 22 and abs(y+h/2-16) <= 3]
    if not 1 <= len(digits) <= 5:
        return None
    mask = np.isin(labels, digits).astype(np.uint8)*255
    x, y, w, h = cv2.boundingRect(mask)
    if abs(x + w/2 - 55) > 5:
        return None
    return mask[y:y+h, x:x+w], len(digits)
