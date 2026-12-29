"""Visual checks for the opening Wizard City quest at 3440 × 1440, normal UI scale."""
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


def tracker(frame):
    return cv2.countNonZero(_yellow(frame[1312:1349, 1240:2200])) > 150


def ambrose_target(frame):
    text = _read(_yellow(frame[1312:1349, 1220:2220]))
    return "ambrose" in text and "commons" in text


def facing_forward(frame):
    # Only move on the short, straight starting path. A sideways, backwards
    # or missing arrow never authorizes a forward pulse.
    arrow = _yellow(frame[1170:1300, 1630:1810])
    return (cv2.countNonZero(arrow[10:42, 71:109]) > 460 and
            cv2.countNonZero(arrow[65:112, 60:120]) > 1900 and
            cv2.countNonZero(arrow[12:28, :44]) < 160 and
            cv2.countNonZero(arrow[12:28, -44:]) < 160)


def chamber(frame):
    # Red patterned walls on either side of the headmaster's desk.
    return all(cv2.countNonZero(cv2.inRange(frame[190:450, x:x+530],
                                            (0, 0, 63), (65, 58, 220))) > 26000
               for x in (255, 2290))


def prompt(frame):
    banner = frame[780:1310, 1160:2280]
    text = _read(_yellow(banner), 11) + _read(cv2.inRange(banner, (0, 0, 0), (85, 85, 85)), 11)
    return "ambrose" in text and "pressx" in text and "talk" in text


def dialogue_ink(frame):
    return cv2.inRange(frame[980:1320, 1290:2150], (0, 0, 0), (57, 57, 57))


def dialogue(frame):
    """Recognize Ambrose's own pages. Never return or log captured dialogue."""
    panel = frame[760:1430, 870:2570]
    labels = _read(_yellow(panel), 11)
    body = _read(cv2.inRange(panel, (0, 0, 0), (57, 57, 57)), 11)
    if "ambrose" not in labels + body:
        return None
    if "accept" in labels:
        action = "accept"
    elif "next" in labels and "decline" not in labels:
        action = "next"
    else:
        return None
    return action, ("unicornway" in body + labels or "privateconnelly" in body + labels)
