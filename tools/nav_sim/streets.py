"""Seeded long streets. The controller never receives the street geometry."""
from dataclasses import dataclass
import math

import cv2 as cv
import numpy as np

from src.navigation.terrain import GRASS, PATH, STREET
from .world import Box, Patrol, World

# Keep two different families of bends out of training. The unmarked twin
# has identical geometry, actors and collision rules to its marked partner.
STREETS = ("boulevard", "boulevard-bare", "dogleg", "dogleg-bare", "switchback", "switchback-bare")
RESOLUTION = 12


@dataclass(frozen=True)
class StreetWorld(World):
    origin: tuple = ()
    tiles: np.ndarray = None
    spine: tuple = ()
    half_width: float = 0.
    greens: tuple = ()

    def floor(self, x, y):
        # PATH denotes the physical outer strip for scoring. Appearance can
        # hide it entirely before the first stage of camera perception.
        ox, oy = self.origin
        if np.ndim(x) == 0:
            return self.tiles[round((float(y)-oy)*RESOLUTION), round((float(x)-ox)*RESOLUTION)]
        u, v = np.broadcast_arrays((x-ox)*RESOLUTION, (y-oy)*RESOLUTION)
        return cv.remap(self.tiles, u.astype(np.float32, copy=False), v.astype(np.float32, copy=False),
                        cv.INTER_NEAREST, borderValue=GRASS).reshape(u.shape)


def _walls(distance, limit, origin, rng):
    # Solid facades on a coarse grid. Include diagonal neighbors so the
    # corners are closed. Merge consecutive cells to reduce ray tests.
    stride = 8
    outside = (distance[::stride, ::stride] >= limit).astype(np.uint8)
    rim = outside-cv.erode(outside, np.ones((3, 3), np.uint8))
    step = stride/RESOLUTION
    for j, row in enumerate(rim):
        y = origin[1]+(j-.5)*step
        ends = np.flatnonzero(np.diff(np.r_[0, row, 0]))
        for a, b in zip(ends[::2], ends[1::2]):
            yield Box(origin[0]+(a-.5)*step, y, origin[0]+(b-.5)*step, y+step,
                      rng.uniform(.35, 2.4))


def street(seed, layout):
    """Each long block has its own patrol group and clear ends for turns."""
    family = layout.removesuffix("-bare")
    rng = np.random.default_rng(seed+7101)
    sign = rng.choice((-1, 1))
    if family == "boulevard":
        # One to three independent, gradual changes of direction.
        turns = rng.uniform(-48., 48., rng.integers(1, 4))
    elif family == "dogleg":
        turns = [sign*rng.uniform(62., 94.)]
    elif family == "switchback":
        turns = [sign*rng.uniform(50., 82.), -sign*rng.uniform(50., 82.)]
    else:
        raise ValueError(layout)
    yaw = rng.uniform(-180., 180.)
    angles = np.radians(yaw+np.cumsum(np.r_[0., turns]))
    directions = np.column_stack((np.sin(angles), np.cos(angles)))
    normals = np.column_stack((directions[:, 1], -directions[:, 0]))
    lengths = rng.uniform(7., 10., len(angles))
    nodes = np.vstack((np.zeros(2), np.cumsum(directions*lengths[:, None], axis=0)))
    width = rng.uniform(1.85, 2.65)
    boundary = width+rng.uniform(1.5, 2.)
    origin = tuple(np.floor(nodes.min(axis=0)-boundary-3))
    shape = np.ceil((nodes.max(axis=0)+boundary+3-origin)*RESOLUTION).astype(int)
    mask = np.ones(tuple(shape[::-1]), np.uint8)
    cv.polylines(mask, [np.rint((nodes-origin)*RESOLUTION).astype(np.int32)], False, 0, 1)
    distance = cv.distanceTransform(mask, cv.DIST_L2, cv.DIST_MASK_PRECISE)/RESOLUTION
    tiles = np.where(distance < width, STREET, PATH).astype(np.uint8)
    boxes = list(_walls(distance, boundary, origin, rng))
    greens = []
    for x, y in nodes[1:-1]:
        if rng.random() < .45:
            radius = rng.uniform(.58, .93)
            greens.append((x, y, radius))
            center = np.rint((np.array([x, y])-origin)*RESOLUTION).astype(int)
            cv.circle(tiles, tuple(center), round(radius*RESOLUTION), GRASS, -1)
            if rng.random() < .5:
                boxes.append(Box(x-.27, y-.27, x+.27, y+.27, rng.uniform(.6, 2.)))
    patrols = []
    for start, forward, across, length in zip(nodes, directions, normals, lengths):
        # Circumscribe every swept pull disk within this block. Even at a
        # bend the protected strip stays clear for the entire lap.
        radius = rng.uniform(.64, .91)
        minor = rng.uniform(.42, width-radius-.24)
        major = length/2-rng.uniform(2.05, 2.35)
        phase = rng.uniform(0., 2*math.pi)
        theta = np.arange(32)*rng.choice((-1, 1))*math.tau/32+phase
        ellipse = (start+(length/2+major*np.cos(theta[:, None]))*forward
                   + minor*np.sin(theta[:, None])*across)
        route = tuple(map(tuple, ellipse))
        speed = rng.uniform(.42, 1.05)
        count = rng.integers(1, 5)
        lap = sum(map(math.dist, route, route[1:]+route[:1]))
        for index in range(count):
            patrols.append(Patrol(0., 0., speed, lap*index/count, radius, route))
    side = rng.choice((-1, 1))
    start = nodes[0]+side*(width+rng.uniform(.3, .85))*normals[0]
    goal = nodes[-1]+rng.choice((-1, 1))*(width+rng.uniform(.25, .8))*normals[-1]
    return StreetWorld(tuple(start), tuple(goal), (), tuple(boxes), tuple(patrols),
                       yaw+rng.uniform(-45., 45.), rng.uniform(3.7, 5.6), rng.uniform(.96, 1.04),
                       origin=origin, tiles=tiles, spine=tuple(map(tuple, nodes)),
                       half_width=width, greens=tuple(greens))
