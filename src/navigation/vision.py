"""Register map labels and read player arrows in reference-map units (BGR frames)."""
from dataclasses import dataclass
from functools import lru_cache
import math
from pathlib import Path
from typing import Mapping, Union

import cv2 as cv
import numpy as np


@lru_cache(maxsize=8)
def _signatures(path):
    with np.load(path, allow_pickle=False) as data:
        return dict(data)


def _ink(frame):
    return cv.threshold(cv.cvtColor(frame, cv.COLOR_BGR2GRAY), 100, 255, cv.THRESH_BINARY_INV)[1]


def _match(image, mask, scale):
    template = cv.resize(mask, None, fx=scale, fy=scale, interpolation=cv.INTER_AREA)
    h, w = template.shape
    if h > image.shape[0] or w > image.shape[1]:
        return 0., (0., 0.)
    _, score, _, (x, y) = cv.minMaxLoc(cv.matchTemplate(image, template, cv.TM_CCOEFF_NORMED))
    return score, (x + w / 2, y + h / 2)


def _near(image, mask, scale, center, tolerance):
    h, w = mask.shape
    x, y = center
    dx, dy = w * scale / 2 + tolerance, h * scale / 2 + tolerance
    left, top = max(0, int(x - dx)), max(0, int(y - dy))
    roi = image[top:max(0, math.ceil(y + dy)), left:max(0, math.ceil(x + dx))]
    score, (u, v) = _match(roi, mask, scale)
    return score, (left + u, top + v)


def _candidates(ink, mask, *, attempts=1):
    # Use a small search image once, then refine at the actual display scale.
    small = cv.resize(ink, None, fx=.4, fy=.4, interpolation=cv.INTER_AREA)
    for s in (1., .75, .5, .875, .625, 1.25, 1.5, .4, .55, .7, .8, .95, 1.1, 1.2, 1.35):
        sample = small
        for attempt in range(attempts):
            score, (x, y) = _match(sample, mask, s * .4)
            if score < .50:
                break
            yield s, (x / .4, y / .4)
            if attempt + 1 < attempts:
                # Similar labels may win the coarse search at small scales.
                sample = sample.copy()
                cv.circle(sample, (round(x), round(y)), round(32*s), 0, -1)


Point = tuple[int, int]


@dataclass(frozen=True)
class MapReference:
    """Two horizontally separated label centers set the scale. Extra labels verify the area.

    Coordinates use the original HUD scale. Region is (left, top, right, bottom)
    around the playable area with room for the arrow at its edges.
    """
    name: str
    templates: Union[Path, Mapping[str, np.ndarray]]
    anchors: tuple[tuple[str, float, float], ...]
    region: tuple[int, int, int, int]

    @classmethod
    def from_image(cls, name, frame, labels, region):
        """Extract ink masks from named (left, top, width, height) label crops.

        Use an unscaled BGR map screenshot. Only the masks are retained.
        """
        height, width = frame.shape[:2]
        masks, anchors = {}, []
        for key, (x, y, w, h) in labels.items():
            if min(x, y) < 0 or min(w, h) < 8 or x+w > width or y+h > height:
                raise ValueError(f"Invalid map label crop for {key}.")
            mask = _ink(frame[y:y+h, x:x+w])
            if mask.min() == mask.max():
                raise ValueError(f"No visible lettering in {key}.")
            masks[key] = mask
            anchors.append((key, x+w/2, y+h/2))
        return cls(name, masks, tuple(anchors), region)

    def __post_init__(self):
        if len(self.anchors) < 2 or self.anchors[0][1] == self.anchors[1][1]:
            raise ValueError("Provide two map labels with different horizontal positions.")
        left, top, right, bottom = self.region
        if right - left <= 56 or bottom - top <= 56:
            raise ValueError("Map region must fit a player arrow.")

    def contains(self, point):
        left, top, right, bottom = self.region
        x, y = point
        return left + 28 <= x < right - 28 and top + 28 <= y < bottom - 28

    @property
    def masks(self):
        return _signatures(self.templates) if isinstance(self.templates, Path) else self.templates

    def locate(self, frame):
        ink = _ink(frame)
        (first, ax, ay), (second, bx, by) = self.anchors[:2]
        dx, dy = bx-ax, by-ay
        masks = self.masks
        for s, center in _candidates(ink, masks[first], attempts=2):
            score, (x, y) = _near(ink, masks[first], s, center, 6)
            if score < .55:
                continue
            score, (u, v) = _near(ink, masks[second], s, (x + dx*s, y + dy*s),
                                  .063*max(abs(dx), abs(dy))*s + 5)
            if score < .55:
                continue
            scale = (u - x) / dx
            if abs(scale - s) < .002:
                scale = s  # limit rounding errors at small UI sizes
            if abs(scale - s) > .06*s or abs(v - y - dy*scale) > 6:
                continue
            box = MapBox(self, x - ax*scale, y - ay*scale, scale)
            if box.matches(ink):
                return box
        return None


def matches_prompt(frame, title, instruction, offset):
    """Require both the location title and its action at the expected relative offset."""
    h, w = frame.shape[:2]
    ink = _ink(frame[h // 2:, w // 6:5 * w // 6])
    dx, dy = offset
    for s, center in _candidates(ink, title):
        for scale in (s, s * .975, s * 1.025):
            score, (x, y) = _near(ink, title, scale, center, 6)
            if score >= .70:
                play, _ = _near(ink, instruction, scale, (x + dx*scale, y + dy*scale), 12)
                if play >= .57:
                    return True
    return False


@dataclass(frozen=True)
class MapBox:
    reference: MapReference
    left: float
    top: float
    scale: float

    def point(self, x, y):
        return self.left + x * self.scale, self.top + y * self.scale

    def matches(self, ink):
        masks = self.reference.masks
        return all(_near(ink, masks[name], self.scale, self.point(x, y), 6)[0] >= .63
                   for name, x, y in self.reference.anchors)

    def read(self, frame):
        return marker(frame, self) if self.matches(_ink(frame)) else None


@dataclass(frozen=True)
class Pose:
    x: float
    y: float
    heading: float  # clockwise degrees from map right (positive y is down)

    @property
    def point(self):
        return self.x, self.y


def marker(frame, box):
    """Find a single luminous green arrow and infer its heading from the tip and reflection."""
    x0, y0, x1, y1 = box.reference.region
    width, height = x1-x0, y1-y0
    left, top = box.point(x0, y0)
    right, bottom = box.point(x1, y1)
    x, y = round(left), round(top)
    if min(x, y) < 0 or right > frame.shape[1] or bottom > frame.shape[0]:
        return None
    patch = cv.resize(frame[y:round(bottom), x:round(right)], (width, height))
    b, g, r = cv.split(patch)
    green = (g > 209) & (r < 185) & (b < 150)
    glow = np.uint8((b.astype(np.uint16) + g + r) > 690)
    _, _, stats, centers = cv.connectedComponentsWithStats(glow)
    candidates = []
    for row, center in zip(stats[1:], centers[1:]):
        if not 65 <= row[-1] <= 300:
            continue
        u, v = np.rint(center).astype(int)
        if min(u, v, width-u, height-v) < 28:
            continue
        # The white glint is near the base. The saturated green is ahead
        # of it, towards the apex. A tight cluster excludes the map icons.
        # Direct routes can cross green map icons. Only include green
        # components that reach the glint, inside the arrow's gold border.
        _, labels = cv.connectedComponents(np.uint8(green[v-28:v+29, u-28:u+29]))
        nearby = np.unique(labels[20:37, 20:37])
        yy, xx = np.where(np.isin(labels, nearby[nearby != 0]))
        dx, dy = xx - 28, yy - 28
        inside = np.hypot(dx, dy) < 28
        if inside.sum() < 60:
            continue
        dx, dy = dx[inside], dy[inside]
        a, b = dx.mean(), dy.mean()
        if np.hypot(dx-a, dy-b).mean() > 9 or not 6 < math.hypot(a, b) < 18:
            continue
        heading = math.degrees(math.atan2(b, a)) % 360
        candidates.append(Pose(round(x0+u+.75*a), round(y0+v+.75*b), round(heading)))
    return candidates[0] if len(candidates) == 1 else None
