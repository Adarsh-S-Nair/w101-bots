"""Read the gardening tooltip locally. No screen pixels or raw OCR in reports."""
from dataclasses import dataclass, replace
from difflib import SequenceMatcher
from functools import lru_cache
from pathlib import Path
import re
import time

import cv2
import numpy as np

from src.garden_status import ITEMS, NEEDS, STAGES, PlantReading
from src.utils.local_ocr import OcrUnavailable, recognize as _ocr

TEMPLATES = Path(__file__).resolve().parents[2] / "assets/templates/gardening"
LIKE_IMAGES = {"this_house": "This house", "garden_gnomes": "Garden Gnomes",
               "king_parsley": "King Parsley", "pixie": "Pixie",
               "sandwich_station": "Sandwich Station", "litter": "Litter"}
NEXT = {"young": "Seedling", "mature": "Young", "elder": "Mature"}


@dataclass
class ScanStats:
    """Counts only. Never retain screen pixels or OCR output between attempts."""
    frames: int = 0
    panels: int = 0
    titles: int = 0


def _label(text):
    text = text.replace("tropical garden gnome", "garden gnome")
    if text == "garden gnome":
        return "Garden Gnomes"
    ratios = [(SequenceMatcher(None, text, item.lower()).ratio(), item) for item in ITEMS]
    score, name = max(ratios)
    return name if score >= 0.85 else None


def parse_tooltip(text, template_likes=()):
    """Read only named fields. A target stage in a growth bar isn't a current stage."""
    lines = [re.sub("[^a-z]+", " ", s.lower()).strip() for s in text.splitlines()]
    headers = [i for i, line in enumerate(lines)
               if re.search(r"\bcou[cg]h potato(?:es|s)?\b", line)]
    if len(headers) != 1:
        return None
    lines = lines[headers[0]:headers[0] + 24]
    likes, dislikes, needs = set(template_likes), set(), set()
    stages, targets = set(), set()
    condition = pests = None
    for line in lines:
        if not line:
            continue
        match = re.search(r"\b((?:dis)?l[ie]kes?) (.+)", line)
        if match:
            item = _label(match[2])
            if item:
                (dislikes if match[1].startswith("dis") else likes).add(item)
            continue
        if re.search(r"\b(dead|deceased)\b", line):
            condition = "Dead"
        elif "wilt" in line and condition != "Dead":
            condition = "Wilting"
        elif "ready to harvest" in line and not condition:
            condition = "Ready to harvest"
        # Wizard101's block N is sometimes read as W on a verified plant panel.
        line = re.sub(r"^weeds (?=music\b|water\b|none\b)", "needs ", line)
        if re.search(r"\b(needs?|requires?)\b", line):
            needs.update(x for x in NEEDS if re.search(r"\b" + x.lower() + r"\b", line))
            if re.search(r"\bneeds? none\b", line):
                needs.add("None currently")
        if re.search(r"\bpests? (?:none|no)\b", line):
            pests = "None currently"
        elif re.search(r"^pests? (?:rank|fly swarm|aphids?|slugs?|weevils?|spider mites?|gnats?|present)\b", line):
            pests = "Present"
        # OCR can join the whole heading, e.g. "PROGRESS TOELDER".
        # The labelled stage is the destination even when the spaces vanish.
        target = re.search(r"\b(?:progress *to *|to |until |next stage )(young|mature|elder)\b", line)
        if target:
            targets.add(NEXT[target[1]])
            line = line[:target.start()]
        elif line.startswith("progress"):
            # A damaged heading like "Progress ... Elder" isn't proof of Elder.
            continue
        for stage in STAGES:
            if re.search(r"\b" + stage.lower() + r"\b", line):
                stages.add(stage)
    # An explicit stage takes precedence. Never advance the plant by counting runs.
    observed = stages or targets
    stage = next(iter(observed)) if len(observed) == 1 else None
    likes.difference_update(dislikes)
    if len(needs) > 1:
        needs.discard("None currently")
    if not any((stage, condition, likes, dislikes, needs, pests)):
        return None
    return PlantReading(time.time(), stage, condition, tuple(sorted(likes)),
                        tuple(sorted(dislikes)), tuple(sorted(needs)), pests)


@lru_cache(maxsize=1)
def _templates():
    return [(name, cv2.imread(str(TEMPLATES / f"likes_{key}.png"), cv2.IMREAD_GRAYSCALE))
            for key, name in LIKE_IMAGES.items()]


def _match_likes(gray):
    """Supplement OCR with the actual lettering in the repo at common game UI scales."""
    for name, template in _templates():
        if template is None:
            continue
        for scale in (1.0, 0.75, 0.5, 1.25, 0.625, 0.875):
            sample = cv2.resize(template, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
            h, w = sample.shape
            if h > gray.shape[0] or w > gray.shape[1]:
                continue
            _, score, _, (x, y) = cv2.minMaxLoc(cv2.matchTemplate(gray, sample, cv2.TM_CCOEFF_NORMED))
            if score >= 0.86:
                # "Dislikes" contains "likes". Reject a match embedded in a longer word.
                prefix = gray[y:y+h, max(0, x-int(40*scale)):x]
                if not prefix.size or np.mean(prefix < 70) < 0.1:
                    yield name
                break


def _growth_percent(panel):
    """Measure the contiguous green fill inside the gold progress rectangle."""
    hsv = cv2.cvtColor(panel, cv2.COLOR_BGR2HSV)
    gold = cv2.inRange(hsv, (24, 165, 110), (36, 255, 255))
    gold = cv2.morphologyEx(gold, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))
    contours, _ = cv2.findContours(gold, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    candidates = []
    for c in contours:
        x, y, w, h = cv2.boundingRect(c)
        if w >= 75 and 5 < w/h < 12 and cv2.contourArea(c) > 0.75*w*h:
            candidates.append((x, y, w, h))
    if len(candidates) != 1:
        return None
    x, y, w, h = candidates[0]
    inset = round(h * 0.15)
    bar = hsv[y+h//3:y+2*h//3, x+inset:x+w-inset]
    green = cv2.inRange(bar, (40, 65, 45), (95, 255, 255)).mean(axis=0) > 120
    if not green.any():
        # An unfilled track has a shaded tan interior. Do not turn a
        # missing, black, obscured or solid gold bar into a fresh timer.
        track = cv2.inRange(bar, (12, 65, 90), (26, 160, 195))
        light = bar[:, :, 2].mean(axis=1)
        if np.mean(track > 0) >= .95 and np.ptp(light) >= 8:
            return 0
        return None
    if np.argmax(green) > 2:
        return None
    if np.count_nonzero(np.diff(green)) > 2:
        return None
    return round(100 * green.mean())


def _panels(frame, *, live=False):
    """Find tooltip rectangles anywhere in the client. Only OCR whole offline crops."""
    hue = cv2.cvtColor(frame, cv2.COLOR_BGR2HSV)
    # Isolate the inner edge of the red frame even against brown soil.
    red = cv2.inRange(hue, (164, 110, 45), (179, 255, 190))
    red |= cv2.inRange(hue, (0, 110, 45), (4, 255, 190))
    red = cv2.morphologyEx(red, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))
    contours, _ = cv2.findContours(red, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
    boxes = []
    for contour in sorted(contours, key=cv2.contourArea, reverse=True):
        x, y, w, h = cv2.boundingRect(contour)
        if w >= 185 and h >= 80 and 0.45 < w/h < 5 and cv2.contourArea(contour) > w*h*0.93:
            if any(abs(x-bx) + abs(y-by) < 0.07*w for bx, by in boxes):
                continue
            boxes.append((x, y))
            inset = max(2, round(w*0.023))
            yield frame[y+inset:y+h-inset, x+inset:x+w-inset], 6
            if len(boxes) == 3:
                break
    mask = cv2.inRange(hue, (6, 35, 95), (38, 220, 255))
    kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (11, 7))
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, kernel)
    contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    panels = []
    for contour in contours:
        x, y, w, h = cv2.boundingRect(contour)
        if w >= 145 and h >= 70 and 0.32 < w/h < 4 and cv2.contourArea(contour) > w*h*0.62:
            panels.append((w*h, x, y, w, h))
    for _, x, y, w, h in sorted(panels, reverse=True)[:2]:
        yield frame[y:y+h, x:x+w], 6
    if not live:
        yield frame, 11


def _panel_text(gray, mode):
    """Try solid dark lettering first, then normalize scale and contrast for faded text."""
    ink = cv2.threshold(gray, 85, 255, cv2.THRESH_BINARY)[1]
    if gray.shape[1] < 600:
        ink = cv2.resize(ink, None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC)
    yield _ocr(cv2.copyMakeBorder(ink, 14, 14, 14, 14, cv2.BORDER_CONSTANT, value=255), mode)
    if mode == 6:
        scale = 640 / gray.shape[1]
        resized = cv2.resize(gray, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
        ink = cv2.threshold(resized, 0, 255, cv2.THRESH_BINARY | cv2.THRESH_OTSU)[1]
        yield _ocr(cv2.copyMakeBorder(ink, 14, 14, 14, 14, cv2.BORDER_CONSTANT, value=255), mode)


def read_plant(frame, *, stats=None):
    """BGR in, one validated reading or None out. Never combine different plants."""
    if stats is not None:
        stats.frames += 1
    for panel, mode in _panels(frame, live=stats is not None):
        gray = cv2.cvtColor(panel, cv2.COLOR_BGR2GRAY)
        if stats is not None:
            # Ignore expanses of ground and menu chrome that match the parchment hue.
            if gray.shape[1] > 1550 or gray.shape[0] > 1400:
                continue
            if not 0.015 < np.mean(gray < 85) < 0.55 or np.mean(gray > 125) < 0.35:
                continue
            stats.panels += 1
        best, best_score, likes = None, (), None
        for text in _panel_text(gray, mode):
            if not re.search(r"cou[cg]h[^a-z]+potato", text.lower()):
                continue
            if likes is None:
                if stats is not None:
                    stats.titles += 1
                likes = tuple(_match_likes(gray))
            reading = parse_tooltip(text, likes)
            if not reading:
                continue
            if reading.stage in STAGES[:-1] and "progress" in text.lower():
                reading = replace(reading, progress=_growth_percent(panel))
            # Keep a single, independently verified pass. Don't merge contradictory text.
            score = (sum(map(bool, (reading.stage, reading.condition, reading.needs,
                                    reading.pests, reading.likes, reading.dislikes))),
                     reading.progress is not None, len(reading.likes) + len(reading.dislikes))
            if score > best_score:
                best, best_score = reading, score
            if (reading.stage and reading.needs and reading.pests
                    and (reading.progress is not None or reading.stage == "Elder" or reading.condition)):
                break
        if best:
            return best
    return None
