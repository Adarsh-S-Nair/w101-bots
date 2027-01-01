"""Short-lived ground map for the read-only patrol preview."""
from dataclasses import dataclass

import cv2 as cv
import numpy as np

from src.navigation.local_map import FOCAL, Track
from src.navigation.terrain import BLOCKED, STREET


# Camera-to-wizard distances. Reproject the original observations, never an
# already rasterized mask, so that repeated turns don't expand the territory.
SCALE = 20
CENTER = 160
LIFETIME = 18.
AXIS = (np.arange(2*CENTER+1, dtype=np.float32)-CENTER)/SCALE
SIDE, FORWARD = np.meshgrid(AXIS, AXIS)


def _surfaces(votes, camera):
    """Label contiguous stretches of the same terrain on the ground plane."""
    x, y = camera.pixel(SIDE, FORWARD)
    # Carry the first classified row to the horizon, as in the floor overlay.
    scores = cv.remap(cv.blur(votes, (5, 5)), x/8, np.maximum(52., y/8), cv.INTER_LINEAR)
    known = scores.sum(axis=2)
    terrain = scores[:, :, 1:].argmax(axis=2).astype(np.uint8)+1
    terrain[(scores[:, :, BLOCKED] > .48*known) | (known < .25)] = 0
    terrain[(FORWARD < -.15) | (y < max(388, camera.horizon+60)) | (x < 0) | (x >= 3440)] = 0
    # A hat or robe can divide a single road in two. Only join matching
    # surfaces across the avatar's unknown cells, never through a wall.
    for row in np.flatnonzero((known[:, CENTER] < .25) & (AXIS >= 0)):
        visible = np.flatnonzero(known[row] >= .25)
        mid = np.searchsorted(visible, CENTER)
        if 0 < mid < len(visible):
            a, b = visible[mid-1:mid+1]
            if b-a <= SCALE and terrain[row, a] == terrain[row, b]:
                terrain[row, a:b] = terrain[row, a]
    return terrain


def _region(terrain, seeds):
    """Expand across the occupied surface, bounded by walls, borders and
    local travel distance. Separate sightings on the same road share a region."""
    field = np.zeros(terrain.shape, np.float32)
    for kind, anchors in seeds.items():
        # Ignore small classification speckles without bridging narrow walls.
        surface = cv.morphologyEx((terrain == kind).astype(np.uint8), cv.MORPH_OPEN,
                                  np.ones((3, 3), np.uint8))
        # Downsample conservatively so a thin separator can't disappear.
        coarse = cv.erode(surface, np.ones((3, 3), np.uint8))[::2, ::2]
        reach = np.zeros(coarse.shape, np.float32)
        for x, y, weight in anchors:
            # Snap to one nearby interior cell. A mob standing beside a
            # divider cannot seed territory on both sides of it.
            u, v = x//2, y//2
            left, top = max(0, u-4), max(0, v-4)
            rows, cols = np.nonzero(coarse[top:v+5, left:u+5])
            if not len(rows):
                continue
            rows += top
            cols += left
            idx = np.argmin((2*rows-y)**2+(2*cols-x)**2)
            r, c = rows[idx], cols[idx]
            reach[r, c] = max(reach[r, c], weight)
        for _ in range(5*SCALE//2):
            reach = cv.dilate(reach, None)*coarse
        expanded = cv.resize(reach, terrain.shape[::-1], interpolation=cv.INTER_LINEAR)
        occupied = expanded*surface
        # Wings and particle effects often carve a notch into both edges
        # of an otherwise continuous band. Repair it only between reached
        # cells of this surface, leaving adjacent paths and grass untouched.
        # Close each connected patch independently so two occupied roads
        # cannot fill the divider between them.
        _, labels, stats, _ = cv.connectedComponentsWithStats((occupied > 0).astype(np.uint8))
        kernel = cv.getStructuringElement(cv.MORPH_ELLIPSE, (19, 15))
        for label, (x, y, w, h, _) in enumerate(stats[1:], 1):
            box = np.s_[y:y+h, x:x+w]
            patch = occupied[box]*(labels[box] == label)
            padded = cv.copyMakeBorder(patch, 7, 7, 9, 9, cv.BORDER_CONSTANT)
            closed = cv.morphologyEx(padded, cv.MORPH_CLOSE, kernel)[7:-7, 9:-9]
            repair = (terrain[box] == BLOCKED) | (terrain[box] == kind)
            np.maximum(occupied[box], closed, out=occupied[box], where=repair)
        field = np.maximum(field, occupied)
    # A mob's body, shadow and particles can look like a small island of
    # other terrain. Fill enclosed speckles only after growing the region,
    # so a wall or an unoccupied parallel road doesn't become a seed.
    _, labels, stats, _ = cv.connectedComponentsWithStats((field < .01).astype(np.uint8))
    holes = ((stats[:, cv.CC_STAT_AREA] < SCALE*SCALE)
             & (stats[:, cv.CC_STAT_WIDTH] < 2*SCALE)
             & (stats[:, cv.CC_STAT_HEIGHT] < 2*SCALE))
    holes[0] = False
    if holes.any():
        field[holes[labels]] = field.max()
    # Soften the inside edge without leaking risk onto an adjacent path.
    return np.minimum(field, cv.GaussianBlur(field, (9, 9), 2.))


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

    @classmethod
    def street(cls, votes, camera, zones):
        """Current occupied road for steering. Never reuse a screen mask
        across camera turns or seed it from the conservative collision row."""
        area = cls()
        if not zones:
            return area
        terrain = _surfaces(votes, camera)
        anchors = []
        for x, y, *_ in zones:
            side, ahead = camera.ground(x, y)
            u, v = round(CENTER+side*SCALE), round(CENTER+ahead*SCALE)
            if not (0 <= u < len(AXIS) and 0 <= v < len(AXIS)):
                continue
            patch = terrain[max(0, v-6):v+7, max(0, u-6):u+7]
            if np.count_nonzero(patch == STREET) >= 35:
                anchors.append((u, v, 1.))
        if anchors:
            area.field = _region(terrain, {STREET: anchors})
        return area

    def align(self, rotation, offset):
        for trail in self.trails.values():
            xy = trail.points[:, :2]
            xy[:] = xy @ rotation.T + offset

    def observe(self, tracks, now, camera, votes):
        """Keep distinct tracks separate, even when their nameplates cross."""
        for key, trail in list(self.trails.items()):
            points = trail.points
            keep = (now-points[:, 2] < LIFETIME) & (np.max(np.abs(points[:, :2]), axis=1) < 9.)
            if not keep.any() or (not trail.confirmed and now-points[-1, 2] > .85):
                del self.trails[key]
            else:
                trail.points = points[keep]
        for track in tracks:
            # A new detection must not inherit another track's identity.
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
        self._rasterize(now, camera, votes, {id(t) for t in tracks})

    def _rasterize(self, now, camera, votes, live):
        self.field = None
        visits = []
        for key, trail in self.trails.items():
            # Live contacts mark a common surface immediately. Only a
            # confirmed moving track can keep it marked after disappearing.
            if not trail.confirmed and key not in live:
                continue
            coords = np.rint(trail.points[:, :2]*SCALE+CENTER).astype(np.int32)
            duration = trail.points[-1, 2]-trail.points[0, 2]
            confidence = .75+.25*min(1., duration/3.)
            visits.extend((stamp, x, y, confidence) for (x, y), stamp in zip(coords, trail.points[:, 2]))
        if not visits:
            return
        terrain = _surfaces(votes, camera)
        seeds = {}
        # Sample a small patch around each contact. Bodies and shadows can
        # be classified as obstacles. Anchor to the prevailing ground nearby.
        for stamp, x, y, weight in visits:
            if not (0 <= x < len(AXIS) and 0 <= y < len(AXIS)):
                continue
            box = np.s_[max(0, y-6):y+7, max(0, x-6):x+7]
            patch = terrain[box]
            counts = np.bincount(patch.ravel(), minlength=4)
            kind = int(counts[1:].argmax()+1)
            if counts[kind] < 12:
                continue
            strength = weight*min(1., (LIFETIME+stamp-now)/7.)
            seeds.setdefault(kind, []).append((x, y, strength))
        if seeds:
            self.field = _region(terrain, seeds)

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
