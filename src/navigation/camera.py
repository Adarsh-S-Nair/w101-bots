"""One pinhole floor projection per view, shared by steering and diagnostics."""
from dataclasses import dataclass
import math

import cv2 as cv
import numpy as np

from src.navigation.local_map import FEET, FOCAL, HORIZON

YAW_RATE = 150.
PULSE_LIMIT = .15
TURN_GAIN = .8
RUNNING_DELAY = .15


def steering_arc(turns, speeds=(1.,), *, running=False):
    """Ground positions at .05-unit intervals for successive W + turn taps."""
    turns = np.asarray(turns)[None, :, None]
    times = np.arange(30)*.05/np.asarray(speeds)[:, None, None]
    # Integrate at the midpoint of each step. Between key pulses the
    # wizard keeps running along the tangent while the next view arrives.
    elapsed = np.maximum(0., (times[..., 1:]+times[..., :-1])/2 - (RUNNING_DELAY if running else 0.))
    remaining = np.abs(turns)
    turned = np.zeros_like(elapsed)
    for start in np.arange(0., elapsed.max(), .35):
        pulse = np.where(remaining > 8, np.minimum(remaining*TURN_GAIN, PULSE_LIMIT*YAW_RATE), 0.)
        turned = turned + np.minimum(pulse, np.maximum(0., elapsed-start)*YAW_RATE)
        remaining = remaining-pulse
    yaw = np.radians(np.sign(turns)*turned)

    def integrate(direction):
        return np.pad(np.cumsum(direction*.05, axis=-1), ((0, 0), (0, 0), (1, 0)))

    return integrate(np.sin(yaw)), integrate(np.cos(yaw)), times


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
        self.last_run = -math.inf

    def estimate(self, frame, now, moving):
        if moving:
            self.last_run = now
        small = cv.resize(frame[:680], (860, 170), interpolation=cv.INTER_AREA)
        lines = self.detector.detect(cv.cvtColor(small, cv.COLOR_BGR2GRAY))[0]
        row = vanishing_horizon(None if lines is None else lines*4)
        fresh = self.at is not None and 0 <= now-self.at < .5
        if row is not None:
            # After W comes up the horizon drops back down the screen over
            # several frames. Lagging behind it projects distant ranks closer
            # on each frame, producing a fictitious charge towards the player.
            if fresh and abs(row-self.last) < 85:
                settling = not moving and 0 <= now-self.last_run <= 1.5 and row-self.last > 15
                gain = .85 if settling else .28
                row = self.last+gain*(row-self.last)
            self.last, self.at = row, now
        elif fresh:
            row = self.last
        else:
            row = 210. if moving else HORIZON
        # In this HUD scale the running pose raises the boots about 80 px.
        feet = FEET - .5*min(160., max(0., HORIZON-row))
        return FloorCamera(round(row), round(feet))
