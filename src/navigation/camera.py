"""One pinhole floor projection per view, shared by steering and diagnostics."""
from dataclasses import dataclass
import math

import cv2 as cv
import numpy as np

from src.navigation.local_map import FEET, FOCAL, HORIZON


@dataclass(frozen=True)
class FloorCamera:
    horizon: float = HORIZON
    feet: float = FEET

    @property
    def cosine(self):
        return math.cos(math.atan2(720-self.horizon, FOCAL))

    def ground(self, x, row):
        """Camera-relative lateral and forward position, origin at the wizard."""
        depth = (self.feet-self.horizon)/max(45, row-self.horizon)
        return (x-1720)*depth/FOCAL, (depth-1)/self.cosine

    def pixel(self, lateral, ahead):
        depth = np.maximum(.25, 1 + ahead*self.cosine)
        return 1720+FOCAL*lateral/depth, self.horizon+(self.feet-self.horizon)/depth


def vanishing_horizon(lines):
    # A vertical world edge converges at (cx, cy + f²/(cy-horizon)).
    # Vote with long, off-axis segments. Ignore roof slopes, near-horizontal
    # paving seams and isolated lines that lack a common vertical vanishing point.
    if lines is None:
        return None
    x, y, u, v = lines.reshape(-1, 4).T
    side = 1720-(x+u)/2
    dy = v-y
    use = (abs(side) > 280) & (abs(dy) > 65) & (abs(u-x) < .95*abs(dy))
    slope = (u-x)[use]/dy[use]
    denom = side[use] + slope*((y[use]+v[use])/2-720)
    ok = abs(denom) > 1
    candidates = 720-FOCAL**2*slope[ok]/denom[ok]
    rows = np.sort(candidates[(candidates > 70) & (candidates < 510)])
    if len(rows) < 6:
        return None
    ends = np.searchsorted(rows, rows+78)
    start = int(np.argmax(ends-np.arange(len(rows))))
    if ends[start]-start >= max(6, .32*len(rows)):
        return float(np.median(rows[start:ends[start]]))


class FloorEstimator:
    def __init__(self):
        self.detector = cv.createLineSegmentDetector(cv.LSD_REFINE_NONE)
        self.last = None
        self.at = None

    def estimate(self, frame, now, moving):
        small = cv.resize(frame[:680], (860, 170), interpolation=cv.INTER_AREA)
        lines = self.detector.detect(cv.cvtColor(small, cv.COLOR_BGR2GRAY))[0]
        row = vanishing_horizon(None if lines is None else lines*4)
        fresh = self.at is not None and 0 <= now-self.at < .5
        if row is not None:
            # Suppress jitter without smoothing over the jump at takeoff.
            if fresh and abs(row-self.last) < 85:
                row = .72*self.last+.28*row
            self.last, self.at = row, now
        elif fresh:
            row = self.last
        else:
            row = 210. if moving else HORIZON
        # In this HUD scale the running pose raises the boots about 80 px.
        feet = FEET - .5*min(160., max(0., HORIZON-row))
        return FloorCamera(round(row), round(feet))
