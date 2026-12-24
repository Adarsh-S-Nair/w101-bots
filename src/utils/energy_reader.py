"""Passive Wizard101 HUD reader. Capture small regions only, in memory."""
from functools import lru_cache
from pathlib import Path
import re

import cv2
import numpy as np

from src.utils.local_ocr import recognize


@lru_cache(maxsize=2)
def _reference(name):
    path = Path(__file__).resolve().parents[2] / "assets/templates/game" / name
    return cv2.imdecode(np.frombuffer(path.read_bytes(), np.uint8), cv2.IMREAD_GRAYSCALE)


def _number(image):
    # Separate the bright lettering from the lighter yellow fluid in the orb.
    mask = cv2.inRange(image, (0, 228, 228), (36, 255, 255))
    h, w = mask.shape
    _, labels, stats, _ = cv2.connectedComponentsWithStats(mask)
    digits = [i for i, (x, y, width, height, _) in enumerate(stats[1:], 1)
              if .51*h < height < h and .15 < width/height < 1.05]
    if not 1 <= len(digits) <= 3:
        return None
    mask = np.isin(labels, digits).astype(np.uint8) * 255
    x, y, width, height = cv2.boundingRect(mask)
    if abs(x + width/2 - w/2) > .18 * height:
        return None
    # Match known HUD glyphs before OCR. At small scales Tesseract can
    # consistently confuse a narrow 1 with a 4, even on repeated frames.
    refs = np.asarray(np.hsplit(_reference("energy_digits.png"), 8), dtype=np.float32)
    known = []
    for i in sorted(digits, key=lambda i: stats[i, 0]):
        u, v, a, b, _ = stats[i]
        glyph = cv2.resize(mask[v:v+b, u:u+a], (22, 32), interpolation=cv2.INTER_AREA)
        scores = np.abs(refs - glyph).mean(axis=(1, 2)) / 255
        best, second = np.argsort(scores)[:2]
        confident = scores[best] < .2 and scores[second] - scores[best] > .08
        known.append(str(best+1) if confident else None)
    if all(known):
        return int("".join(known))
    text = mask[y:y+height, x:x+width]
    text = cv2.resize(text, (round(width * 54 / height), 54), interpolation=cv2.INTER_CUBIC)
    padded = cv2.copyMakeBorder(255 - text, 18, 18, 18, 18, cv2.BORDER_CONSTANT, value=255)
    for mode in (7, 8):
        raw = recognize(padded, mode).strip()
        if (re.fullmatch(r"0|[1-9][0-9]{0,2}", raw) and len(raw) == len(digits)
                and all(not k or k == c for k, c in zip(known, raw))):
            return int(raw)


def playing(frame):
    patch = energy_patch(frame)
    if patch is not None:
        return _number(patch)


def energy_patch(frame):
    """Locate the in-world health, mana and energy cluster without running OCR."""
    # Energy sits directly below health, to the left of mana. Estimate the
    # HUD scale from the digit height, independently of the window size.
    mask = cv2.inRange(frame, (0, 228, 228), (60, 255, 255))
    rows = cv2.connectedComponentsWithStats(mask)[2][1:]
    glyphs = [(int(x), int(y), int(w), int(h)) for x, y, w, h, _ in rows
              if h >= 10 and .2 < w/h < 1.05]
    for x, y, w, h in sorted(glyphs, key=lambda row: -row[1]):
        row = [(u, u+a) for u, v, a, b in glyphs
               if abs(v-y) < .22*h and abs(u-x) < 2.2*h and abs(b-h) < .22*h]
        if not 1 <= len(row) <= 3:
            continue
        cx = (min(a for a, _ in row) + max(b for _, b in row))/2
        cy = y + h/2
        # The same HUD can occupy very different fractions of a widescreen.
        if not (3.5 < cx/h < 5.5 and 2.6 < (len(frame)-cy)/h < 4.1):
            continue

        def orb(dx, dy, channel):
            xx, yy = round(cx + dx*h), round(cy + dy*h)
            patch = frame[yy-h:yy+h, xx-h:xx+h]
            if patch.shape[:2] != (2*h, 2*h):
                return False
            b, g, r = cv2.split(patch.astype(np.int16))
            return ((patch[:, :, channel] > g+25) &
                    (patch[:, :, channel] > (r if channel == 0 else b)+45)).mean() > .13

        if orb(-.35, -3.1, 2) and orb(3.4, -1, 0):
            return frame[round(cy-.72*h):round(cy+.72*h),
                         round(cx-1.41*h):round(cx+1.41*h)]


def gardening(frame):
    yellow = cv2.inRange(frame, (0, 195, 210), (90, 255, 255))
    # Find the line of yellow letters first so arbitrary UI scales work
    # without sweeping a large set of resized templates on every poll.
    gap = max(7, (len(frame) // 16) | 1)
    grouped = cv2.morphologyEx(yellow, cv2.MORPH_CLOSE, np.ones((3, gap), np.uint8))
    for x, y, w, h, _ in cv2.connectedComponentsWithStats(grouped)[2][1:]:
        if h < 9 or not 3 < w/h < 4.2:
            continue
        scale = w / 74
        ref = cv2.resize(_reference("energy_refill_mask.png"), None, fx=scale, fy=scale)
        x0, y0 = max(0, x-round(10*scale)), max(0, y-round(10*scale))
        area = yellow[y0:y+h+round(10*scale), x0:x+w+round(10*scale)]
        if any(a > b for a, b in zip(ref.shape, area.shape)):
            continue
        _, score, _, (dx, dy) = cv2.minMaxLoc(cv2.matchTemplate(area, ref, cv2.TM_CCOEFF_NORMED))
        if score < .69:
            continue
        x, y = x0 + dx, y0 + dy
        # The relative offset from the REFILL lettering scales with the HUD.
        top = y - round(73 * scale)
        left = x + round(4 * scale)
        if top < 0:
            continue
        orb = frame[top:y-round(34*scale), left:left+round(70*scale)]
        return _number(orb)


def read_game(game):
    if game.width < 640 or game.height < 480:
        return None
    for reader, rect in regions(game.width, game.height):
        frame = game.capture(rect)
        if frame is None:
            continue
        value = reader(frame)
        if value is not None:
            return game.session.pid, value


def regions(width, height):
    w, h = min(width, round(height*.46)), round(height*.34)
    yield playing, (0, height-h, w, h)
    start = width // 2
    yield gardening, (start, 0, min(width-start, w), round(height*.18))
