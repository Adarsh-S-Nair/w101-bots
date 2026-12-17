"""Look for repeated music notes and moving Fly Swarms around a verified bed."""
from dataclasses import dataclass
from functools import lru_cache
import math

import cv2
import numpy as np

from src.utils.garden_reader import TEMPLATES


@dataclass(frozen=True)
class Signals:
    notes: int
    flies: tuple


@lru_cache(maxsize=1)
def _notes():
    note = cv2.imread(str(TEMPLATES / "need_music.png"), cv2.IMREAD_GRAYSCALE)
    if note is None:
        raise RuntimeError("Missing garden music reference.")
    # Suppress bright background differences. The notes vary in apparent size
    # with distance from the camera, even at a fixed game resolution.
    return [cv2.resize(np.minimum(note, 130), None, fx=s, fy=s,
                       interpolation=cv2.INTER_AREA if s < 1 else cv2.INTER_CUBIC)
            for s in (.71, .85, 1., 1.15, 1.3)]


def _note_count(region):
    gray = np.minimum(cv2.cvtColor(region, cv2.COLOR_BGR2GRAY), 130)
    points = []
    for note in _notes():
        h, w = note.shape
        if h > len(gray) or w > gray.shape[1]:
            continue
        scores = cv2.matchTemplate(gray, note, cv2.TM_CCOEFF_NORMED)
        peaks = cv2.dilate(scores, np.ones((15, 15), np.uint8))
        for y, x in zip(*np.where((scores == peaks) & (scores >= .64))):
            center = int(x + w//2), int(y + h//2)
            if all(math.dist(center, p) > 32 for p in points):
                points.append(center)
    return len(points)


def _fly_points(region):
    # Pairs of small, similarly sized white eyes rotate with the fly. Look
    # perpendicular to each pair for a shaded brown body on either side.
    white = (np.min(region, axis=2) > 162).astype("uint8")
    _, _, stats, centers = cv2.connectedComponentsWithStats(white)
    eyes = [(x, y, area) for (x, y), (_, _, w, h, area) in zip(centers[1:], stats[1:])
            if 5 <= area <= 85 and max(w, h) <= 13]
    if len(eyes) > 300:
        return ()  # Heavy particle effects make pair matching unreliable.
    points = []
    height, width = white.shape
    for i, (x, y, size) in enumerate(eyes):
        for u, v, other in eyes[i+1:]:
            gap = math.hypot(x-u, y-v)
            if not 4 <= gap <= 11 or min(size, other) < .43*max(size, other):
                continue
            if not .2 < (size+other)/2/gap**2 < 1.1:
                continue
            mx, my = round((x+u)/2), round((y+v)/2)
            if min(mx, my, width-mx, height-my) < 2.7*gap:
                continue
            if any(math.dist((mx, my), p) < 22 for p in points):
                continue
            radius = round(.85*gap)
            for direction in (-1.5, 1.5):
                cx, cy = round(mx+direction*(y-v)), round(my-direction*(x-u))
                body = region[cy-radius:cy+radius+1, cx-radius:cx+radius+1]
                gray = cv2.cvtColor(body, cv2.COLOR_BGR2GRAY)
                warm = body[:, :, 2].astype(np.int16) - body[:, :, 0] > 10
                if gray.std() > 22 and gray.mean() < 115 and np.mean(gray < 80) > .19 and np.mean(warm) > .6:
                    points.append((mx, my))
                    break
    return tuple(points)


def observe(frame, bed):
    """Normalize the crop to the reference bed width, independent of screen position."""
    x, y = bed.center
    w = bed.width
    top = max(0, int(y-.42*w))
    region = frame[top:int(y+.14*w), max(0, int(x-.54*w)):int(x+.54*w)]
    scale = 1150/w
    region = cv2.resize(region, None, fx=scale, fy=scale)
    # Only search above the plants for music. Never match the spell toolbar.
    band = max(1, round((y-top-.15*w)*scale))
    return Signals(_note_count(region[:band]), _fly_points(region))


def confirmed_spells(samples):
    """Reject isolated glints, static eye-like decorations and single-frame matches."""
    spells = set()
    if sum(s.notes >= 2 for s in samples) >= 2:
        spells.add("flute_ensemble")
    swarms = [s.flies for s in samples if len(s.flies) >= 2]
    if len(swarms) >= 2 and any(all(math.dist(p, q) > 12 for q in swarms[0])
                                for swarm in swarms[1:] for p in swarm):
        spells.add("gusty_winds")
    return spells
