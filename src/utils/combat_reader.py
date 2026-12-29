"""Read solo Unicorn Way turns at the original 3440 x 1440 game UI scale."""
from dataclasses import dataclass
from difflib import SequenceMatcher
from functools import lru_cache
from pathlib import Path
import re

import cv2
import numpy as np

from src.quest_combat import ATTACKS, Enemy, choose_attack
from src.utils.local_ocr import recognize


TEMPLATES = Path(__file__).resolve().parents[2] / "assets/templates/farming"
NAMES = (*ATTACKS, "Fireblade", "Epic", "Sharpened Blade")
# Conservative starter threat estimate, not a prediction of the hidden hand.
# https://shaddowclaw.wordpress.com/tag/unicorn-way/ (historical spell list)
LOST_SOUL_HITS = tuple(attack for attack in ATTACKS.values() if attack.cost == 1)


@dataclass(frozen=True)
class Turn:
    health: int
    pips: int
    enemy: Enemy
    centers: tuple[int, ...]
    names: tuple
    enabled: tuple[bool, ...]

    def plan(self):
        hand = [ATTACKS.get(name) if active else None for name, active in zip(self.names, self.enabled)]
        return choose_attack(hand, self.pips, self.health, [self.enemy])


@lru_cache(maxsize=4)
def _icon(name):
    return cv2.imread(str(TEMPLATES / (name + ".png")))


def _matches(frame, name, x, y):
    icon = _icon(name)
    if icon is None:
        return False
    h, w = icon.shape[:2]
    patch = frame[y-3:y+h+3, x-3:x+w+3]
    if patch.shape[0] < h or patch.shape[1] < w:
        return False
    return cv2.minMaxLoc(cv2.matchTemplate(patch, icon, cv2.TM_CCOEFF_NORMED))[1] > .92


def choosing(frame):
    return (_matches(frame, "pass", 1279, 857) and _matches(frame, "first_enemy", 145, 52)
            and _matches(frame, "first_player", 2624, 1334))


def same_card(reference, frame, x):
    """Check the chosen card again after slow OCR, before hovering enlarges it."""
    if not choosing(frame) or centers(reference) != centers(frame):
        return False
    card = np.s_[637:804, x-51:x+51]
    return cv2.absdiff(reference[card], frame[card]).mean() < 3


def time_left(frame):
    timer = cv2.inRange(frame[435:549, 1630:1810], (0, 170, 200), (120, 255, 255))
    text = _text(timer, scale=2)
    return int(text) if re.fullmatch(r"[0-9]{1,2}", text) and int(text) <= 30 else 0


def _text(ink, scale=3, mode=7):
    page = cv2.resize(255-ink, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
    return recognize(cv2.copyMakeBorder(page, 20, 20, 20, 20, cv2.BORDER_CONSTANT, value=255), mode).strip()


def _letters(text):
    return re.sub("[^a-z]", "", text.lower())


def _hp(patch):
    red = cv2.inRange(patch, (0, 0, 145), (90, 90, 255))
    match = re.fullmatch(r"(\d+)/(\d+)", _text(red).replace(",", "").replace(" ", ""))
    if match:
        current, maximum = map(int, match.groups())
        if 0 < current <= maximum:
            return current, maximum


def _pips(frame, x, y, fire=False):
    # Only Fire has multi-pip hits in the initial catalog. Credit bonus
    # Fire pips only on a confirmed Fire panel. Count other pips once.
    total = 0
    for i in range(7):
        cx = x + 30*i
        patch = frame[y-11:y+12, cx-11:cx+12]
        blue, green, red = cv2.split(patch)
        if np.mean(patch.min(axis=2) > 190) > .3:
            total += 1
        elif (np.mean((green > 210) & (red > 235)) > .32 or
              np.mean((green < 135) & (red > 200) & (blue < 100)) > .45):
            total += 2 if fire else 1
        else:
            break
    return total


def lost_soul(frame):
    if not _matches(frame, "first_enemy", 145, 52):
        return None
    second = _icon("second_enemy")
    if second is None or cv2.matchTemplate(frame[:780, :1200], second, cv2.TM_CCOEFF_NORMED).max() > .83:
        return None
    name = _letters(_text(cv2.inRange(frame[34:69, 215:427], (0,)*3, (70,)*3)))
    hp = _hp(frame[69:103, 215:427])
    if name == "lostsoul" and hp and hp[1] == 55:
        return Enemy("Lost Soul", hp[0], _pips(frame, 222, 14), LOST_SOUL_HITS)


def centers(frame):
    """The red Cards counter and the remaining hand are centered as one row."""
    candidates = []
    for count in range(1, 8):
        x = round(frame.shape[1]/2 - 1 - 62.5*count)
        red = cv2.inRange(frame[630:810, x-57:x+57], (0, 0, 55), (74, 70, 205))
        yellow = cv2.inRange(frame[691:719, x-39:x+39], (0, 206, 206), (45, 255, 255))
        if cv2.countNonZero(red) > .68*red.size and cv2.countNonZero(yellow) > 190:
            candidates.append(tuple(x + i*125 for i in range(1, count+1)))
    return candidates[0] if len(candidates) == 1 else ()


def _name(readings):
    # Require agreement across two thresholds. Keep blank slots in place.
    matches = []
    for name in NAMES:
        key = _letters(name)
        scores = [SequenceMatcher(None, key, word).ratio() for word in readings]
        threshold = .78 if len(key) >= 7 else 1
        if sum(s >= threshold for s in scores) >= 2:
            matches.append(name)
    return matches[0] if len(matches) == 1 else None


def hand(frame, slots):
    readings = [[] for _ in slots]
    # Thin anti-aliased titles lose strokes at the higher thresholds.
    for cutoff, scale in ((140, 5), (155, 5), (230, 5), (240, 5), (225, 3), (247, 3)):
        labels = [cv2.inRange(frame[640:656, x-52:x+53], (cutoff,)*3, (255,)*3) for x in slots]
        page = np.vstack([np.pad(m, ((4, 4), (5, 5))) for m in labels])
        lines = _text(page, scale=scale, mode=6).splitlines()
        if len(lines) == len(slots):
            for slot, line in zip(readings, lines):
                slot.append(_letters(line.replace("$", "S")))
    return tuple(_name(words) for words in readings)


def enabled(frame, x):
    # Unavailable cards still have colored school badges and accuracy text.
    return np.mean(np.ptp(frame[665:729, x-30:x+30], axis=2) > 40) > .25


def read_turn(frame):
    if not choosing(frame):
        return None
    slots = centers(frame)
    enemy = lost_soul(frame)
    hp = _hp(frame[1350:1381, 2698:2894])
    if not slots or not enemy or not hp:
        return None
    fire = cv2.inRange(frame[1365:1421, 2593:2649], (0, 0, 160), (64, 75, 255))
    pips = _pips(frame, 2705, 1405, cv2.countNonZero(fire) > .08*fire.size)
    return Turn(hp[0], pips, enemy, slots, hand(frame, slots), tuple(enabled(frame, x) for x in slots))


def highlighted(frame, x):
    """The selected card is outlined and the first enemy is highlighted pink."""
    if choosing(frame) or x not in centers(frame) or not enabled(frame, x):
        return False
    rim = frame[630:633, x-58:x+58]
    pink = cv2.inRange(frame[360:478, 1140:1310], (110, 0, 225), (255, 165, 255))
    return np.mean(rim.min(axis=2) > 200) >= .5 and cv2.countNonZero(pink) > .12*pink.size


def targeting(frame, x):
    if not highlighted(frame, x):
        return False
    prompt = cv2.inRange(frame[554:602, 1476:2016], (200,)*3, (255,)*3)
    return _letters(_text(prompt, scale=2)).endswith("selecttarget")
