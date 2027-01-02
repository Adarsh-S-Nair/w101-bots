"""Seeded long streets. The controller never receives the street geometry."""
from dataclasses import dataclass, replace
import math

import cv2 as cv
import numpy as np

from src.navigation.terrain import GRASS, PATH, STREET
from .world import Box, Patrol, World

# Keep two different families of bends out of training. The unmarked twin
# has identical geometry, actors and collision rules to its marked partner.
STREETS = ("boulevard", "boulevard-bare", "dogleg", "dogleg-bare", "switchback", "switchback-bare")
# Train on the mews only. Terraces and gardens use different turn sequences.
ADVANCED = ("mews", "terraces", "gardens")
HELD_OUT = ("dogleg", "switchback", "terraces", "gardens")
STREETS += tuple(label+suffix for label in ADVANCED for suffix in ("", "-bare"))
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


def _district_turns(family, rng, sign):
    # Sample headings around a common axis, so long streets keep advancing
    # instead of folding an unseen later patrol over an earlier block.
    if family == "mews":
        bearings = rng.uniform(-39., 39., rng.integers(4, 7))
    elif family == "terraces":
        # Alternating rows of townhouses with sharp, staggered corners.
        bearings = (-1.)**np.arange(rng.integers(5, 8))*rng.uniform(32., 46.)
        bearings += rng.uniform(-4., 4., len(bearings))
    else:
        # Two sweeping crescents around courtyards with short straight links.
        bearings = np.sin(np.linspace(-1., 2., rng.integers(6, 9))*math.pi)*rng.uniform(36., 53.)
    return sign*np.diff(bearings)


def _courts(distance, nodes, normals, boundary, origin, rng):
    """Open public squares and short side courts in the building line."""
    mask = np.ones(distance.shape, np.uint8)
    for i, node in enumerate(nodes[1:-1], 1):
        center = np.rint((node-origin)*RESOLUTION).astype(int)
        if i % 2:
            radius = boundary+rng.uniform(.65, 1.65)
            cv.circle(mask, tuple(center), round(radius*RESOLUTION), 0, -1)
        else:
            end = node+normals[i]*rng.choice((-1, 1))*(boundary+.65)
            target = np.rint((end-origin)*RESOLUTION).astype(int)
            cv.line(mask, tuple(center), tuple(target), 0, round(2.45*RESOLUTION))
    return np.where(mask, distance, 0.)


def street(seed, layout, *, crowded=False):
    """Each long block has its own patrol group and clear ends for turns."""
    family = layout.removesuffix("-bare")
    rng = np.random.default_rng(seed+7101)
    sign = rng.choice((-1, 1))
    advanced = family in ADVANCED
    if advanced:
        turns = _district_turns(family, rng, sign)
    elif family == "boulevard":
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
    if advanced:
        lengths = rng.uniform(9.8, 13.5, len(angles))
    nodes = np.vstack((np.zeros(2), np.cumsum(directions*lengths[:, None], axis=0)))
    width = rng.uniform(1.85, 2.65)
    boundary = width+rng.uniform(1.5, 2.)
    origin = tuple(np.floor(nodes.min(axis=0)-boundary-3))
    shape = np.ceil((nodes.max(axis=0)+boundary+3-origin)*RESOLUTION).astype(int)
    mask = np.ones(tuple(shape[::-1]), np.uint8)
    cv.polylines(mask, [np.rint((nodes-origin)*RESOLUTION).astype(np.int32)], False, 0, 1)
    distance = cv.distanceTransform(mask, cv.DIST_L2, cv.DIST_MASK_PRECISE)/RESOLUTION
    tiles = np.where(distance < width, STREET, PATH).astype(np.uint8)
    facades = _courts(distance, nodes, normals, boundary, origin, rng) if advanced else distance
    boxes = list(_walls(facades, boundary, origin, rng))
    if advanced:
        # Posts and foliage along the building line. Keep a walkable band
        # between each obstacle and the outer limit of the patrol lane.
        post_sides = rng.choice((-1, 1), len(lengths))
        for a, f, n, length, side in zip(nodes, directions, normals, lengths, post_sides):
            t = rng.uniform(.42, .58)
            x, y = a+t*length*f+side*(width+1.12)*n
            half = rng.uniform(.09, .28)
            boxes.append(Box(x-half, y-half, x+half, y+half, rng.uniform(.55, 1.6)))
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
        count = rng.integers(4, 9) if crowded else rng.integers(1, 5)
        lap = sum(map(math.dist, route, route[1:]+route[:1]))
        for index in range(count):
            patrols.append(Patrol(0., 0., speed, lap*index/count, radius, route))
    side = rng.choice((-1, 1))
    if advanced:
        # Start opposite the first post, on the flank visited by a mob
        # at time zero. Change only the phase, preserving its lap speed.
        side = -post_sides[0]
        first = patrols[0]
        target = nodes[0]+directions[0]*lengths[0]/2+side*width*normals[0]
        index = min(range(len(first.route)), key=lambda i: math.dist(first.route[i], target))
        phase = first.distances[index]
        patrols = [replace(p, phase=p.phase+phase) if p.route == first.route else p for p in patrols]
    start = nodes[0]+side*(width+rng.uniform(.3, .85))*normals[0]
    goal = nodes[-1]+rng.choice((-1, 1))*(width+rng.uniform(.25, .8))*normals[-1]
    if advanced:
        # Start partway along a busy block beside a patrol, sometimes
        # looking in toward it, sometimes out toward the building line.
        start += directions[0]*(lengths[0]*.5+rng.uniform(-.6, .6))
        yaw += rng.uniform(-42., 42.)
    return StreetWorld(tuple(start), tuple(goal), (), tuple(boxes), tuple(patrols),
                       yaw+rng.uniform(-45., 45.), rng.uniform(3.7, 5.6), rng.uniform(.96, 1.04),
                       origin=origin, tiles=tiles, spine=tuple(map(tuple, nodes)),
                       half_width=width, greens=tuple(greens))
