"""Pinhole sensor with a ground plane, solid prisms and a third-person avatar."""
from functools import lru_cache
import math

import cv2 as cv
import numpy as np

from src.navigation.local_map import FEET, FOCAL, HORIZON, PATROL_RADIUS, project
from src.navigation.terrain import BLOCKED
from .world import Box


UNKNOWN, AVATAR, ENEMY = 4, 5, 6
VOTES = np.vstack((np.eye(4, dtype=np.float32), np.zeros((3, 4), np.float32)))
ROWS, COLS = 180, 430
H = HORIZON/8
Z = (FEET-HORIZON)/FOCAL


@lru_cache(maxsize=4)
def rays(zoom):
    f = FOCAL*zoom/8
    horizontal = (np.arange(COLS, dtype=np.float32)-COLS/2)/f
    depth = Z*f/np.maximum(.01, np.arange(ROWS, dtype=np.float32)-H)
    return horizontal, depth


def render(world, pos, yaw, now, *, clip_walls=False):
    """Return visible class IDs. Each moving prism has its own instance ID."""
    q, depth = rays(world.zoom)
    s, c = math.sin(math.radians(yaw)), math.cos(math.radians(yaw))
    ox, oy = pos[0]-s, pos[1]-c
    dx, dy = s+c*q, c-s*q
    x, y = ox+depth[:, None]*dx, oy+depth[:, None]*dy
    ids = world.floor(x, y)
    ids[(x-pos[0])**2+(y-pos[1])**2 > world.sight**2] = UNKNOWN
    zbuf = np.broadcast_to(depth[:, None], ids.shape).copy()
    inv_x = 1/np.where(abs(dx) < 1e-7, 1e-7, dx)
    inv_y = 1/np.where(abs(dy) < 1e-7, 1e-7, dy)
    objects = [(box, BLOCKED) for box in world.boxes]
    for index, patrol in enumerate(world.patrols):
        px, py = patrol.at(now)
        objects.append((Box(px-.085, py-.085, px+.085, py+.085, .46), ENEMY+index))
    # Intersect each camera column with the box footprint, then clip the
    # vertical extent against the ground and the nearest preceding surface.
    for box, label in objects:
        # A winding street may contain many building faces in other blocks.
        if (box.left > pos[0]+world.sight or box.right < pos[0]-world.sight or
                box.bottom > pos[1]+world.sight or box.top < pos[1]-world.sight):
            continue
        a, b = (box.left-ox)*inv_x, (box.right-ox)*inv_x
        u, v = (box.bottom-oy)*inv_y, (box.top-oy)*inv_y
        near = np.maximum(.05, np.maximum(np.minimum(a, b), np.minimum(u, v)))
        if clip_walls and label == BLOCKED:
            # Cut away scenery between the chase camera and the player.
            near = np.maximum(near, .92)
        far = np.minimum(np.maximum(a, b), np.maximum(u, v))
        cols = np.flatnonzero((far >= near) & ((near-1)**2+(q*near)**2 <= world.sight**2))
        if not len(cols):
            continue
        sl = slice(cols[0], cols[-1]+1)
        near, far = near[sl], far[sl]
        top = (Z-box.height)*FOCAL*world.zoom/8
        rows = np.arange(ROWS)[:, None]-H
        distance = (near if top <= 0 else
                    np.maximum(near, top/np.maximum(rows, .001)))
        visible = ((rows*near >= top) if top <= 0 else (rows > 0))
        visible = visible & (distance <= far) & (distance < zbuf[:, sl])
        np.copyto(zbuf[:, sl], distance, where=visible)
        ids[:, sl][visible] = label
    # Model the foreground occlusion seen in the captured 3440x1440 views.
    cv.fillPoly(ids, [np.array([(215, 66), (203, 86), (209, 89), (199, 122),
                               (205, 144), (223, 144), (231, 122), (221, 89),
                               (227, 86)], np.int32)], AVATAR)
    return ids


def sense(ids, yaw, rng, noise):
    """No world coordinates here. Recover patrol contacts from visible pixels."""
    observations = []
    rows, cols = np.where(ids >= ENEMY)
    labels = ids[rows, cols]
    for label in np.unique(labels):
        match = labels == label
        if match.sum() < 10 or rng.random() < noise:
            continue
        x = float(cols[match].mean())
        foot = float(rows[match].max())+.5
        px, py = project(8*x, 8*foot, -yaw)
        observations.append((px+rng.normal(0, noise), py+rng.normal(0, noise), PATROL_RADIUS))
    votes = VOTES[np.minimum(ids, ENEMY)]
    if noise:
        # Correlated dropouts rather than independent salt-and-pepper noise.
        missing = rng.random((18, 43)) < noise
        votes[cv.resize(missing.astype(np.uint8), (COLS, ROWS),
                        interpolation=cv.INTER_NEAREST) > 0] = 0
    return votes, observations
