"""Short-lived ground map for the read-only patrol preview."""
from dataclasses import dataclass

import cv2 as cv
import numpy as np

from src.navigation.local_map import FOCAL, Track


# Camera-to-wizard distances. Reproject the original observations, never an
# already rasterized mask, so that repeated turns don't expand the territory.
SCALE = 20
CENTER = 160
LIFETIME = 18.


@dataclass
class Trail:
    track: Track
    points: np.ndarray   # x, forward, seconds
    confirmed: bool = False


class Territory:
    def __init__(self):
        self.trails = {}
        self.field = None

    def clear(self):
        self.trails.clear()
        self.field = None

    def align(self, rotation, offset):
        for trail in self.trails.values():
            xy = trail.points[:, :2]
            xy[:] = xy @ rotation.T + offset

    def observe(self, tracks, now):
        """Keep distinct tracks separate, even when their nameplates cross."""
        for key, trail in list(self.trails.items()):
            points = trail.points
            keep = (now-points[:, 2] < LIFETIME) & (np.max(np.abs(points[:, :2]), axis=1) < 9.)
            if not keep.any() or (not trail.confirmed and now-points[-1, 2] > .85):
                del self.trails[key]
            else:
                trail.points = points[keep]
        for track in tracks:
            # Keep a strong reference until expiry. A nearby new detection
            # cannot inherit an old track's identity or draw a bridge to it.
            key = id(track)
            point = np.array([[track.x, track.y, now]])
            trail = self.trails.get(key)
            if trail is None:
                self.trails[key] = Trail(track, point)
                continue
            if now-trail.points[-1, 2] < .09:
                continue
            trail.points = np.vstack((trail.points, point))
            if not trail.confirmed and len(trail.points) >= 3:
                delta = trail.points[-1]-trail.points[0]
                # Don't learn a route from a flashing label or an idle
                # figure jittering in place. Live pull checks still apply.
                trail.confirmed = delta[2] >= .25 and np.linalg.norm(delta[:2]) >= .18
        self._rasterize(now)

    def _rasterize(self, now):
        self.field = None
        visits = []
        for trail in self.trails.values():
            if not trail.confirmed:
                continue
            radius = round(trail.track.radius*SCALE)
            coords = np.rint(trail.points[:, :2]*SCALE+CENTER).astype(np.int32)
            visits.extend((stamp, tuple(center), radius) for center, stamp in zip(coords, trail.points[:, 2]))
        if not visits:
            return
        # Paint individual pull disks, never a convex hull across unvisited
        # ground. First and last visits measure sustained or repeated use
        # without counting high frame rates or overlapping names as evidence.
        visits.sort()
        last = np.zeros((2*CENTER+1, 2*CENTER+1), np.float32)
        first = np.zeros_like(last)
        for stamp, center, radius in visits:
            cv.circle(last, center, radius, LIFETIME+stamp-now, -1)
        for stamp, center, radius in reversed(visits):
            cv.circle(first, center, radius, LIFETIME+stamp-now, -1)
        confidence = .75 + .25*np.minimum(1., (last-first)/3.)
        self.field = cv.GaussianBlur(confidence*np.minimum(1., last/7.), (5, 5), 1.)

    def sample(self, side, forward):
        """Risk along each proposed path in the same space as the display."""
        if self.field is None:
            return np.zeros_like(side)
        return cv.remap(self.field, (CENTER+side*SCALE).astype(np.float32),
                        (CENTER+forward*SCALE).astype(np.float32), cv.INTER_LINEAR)

    def contours(self, camera):
        if self.field is None:
            return []
        # Inverse projection at quarter resolution avoids drawing behind
        # the camera when a remembered patch passes underneath the wizard.
        row = np.arange(300, dtype=np.float32)[:, None]*4
        col = np.arange(860, dtype=np.float32)[None, :]*4
        depth = (camera.feet-camera.horizon)/np.maximum(45, row-camera.horizon)
        side = (col-1720)*depth/FOCAL
        strength = self.sample(side, np.broadcast_to((depth-1)/camera.cosine, side.shape))
        strength[:int((camera.horizon+45)/4)+1] = 0.
        strength = cv.GaussianBlur(strength, (5, 5), 1.)
        contours, _ = cv.findContours((strength > .35).astype(np.uint8), cv.RETR_LIST, cv.CHAIN_APPROX_SIMPLE)
        return [(cv.approxPolyDP(c, .75, True).reshape(-1, 2)*4).tolist()
                for c in contours if cv.contourArea(c) > 15]
