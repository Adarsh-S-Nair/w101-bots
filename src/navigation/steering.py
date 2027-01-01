"""Rank candidate headings using the ground map and observed moving bodies."""
from functools import lru_cache
from pathlib import Path

import cv2 as cv
import numpy as np

from src.navigation.local_map import rotation
from src.navigation.terrain import BLOCKED, PATH, STREET


MODEL = Path(__file__).resolve().parents[2] / "assets/navigation/steering.xml.gz"


@lru_cache(maxsize=1)
def model():
    return cv.ml.RTrees_load(str(MODEL)) if MODEL.is_file() else None


def features(votes, camera, heading, turns, tracks, now, path):
    # Look along each possible heading. Hard checks on the actual running
    # arcs, including braking and camera latency, stay in ArrowRoute.
    theta = np.radians(turns[:, None])
    depth = np.arange(1, 9)*.22
    side, ahead = np.sin(theta)*depth, np.cos(theta)*depth
    px, py = camera.pixel(side[:, :, None]+np.array([-.15, 0, .15]), ahead[:, :, None])
    strips = cv.blur(votes, (7, 5))[np.rint(py/8).astype(int), np.rint(px/8).astype(int)]
    terrain = strips[:, :, :, [BLOCKED, PATH, STREET]].reshape(len(turns), 2, 4, 3, 3)
    ground = terrain.mean(axis=(2, 3)).reshape(len(turns), -1)
    c, s = rotation(heading)
    x, y = side*c-ahead*s, side*s+ahead*c
    gap = np.full_like(x, 4.)
    for track in tracks:
        tx, ty = track.predict(now-track.last+depth)
        gap = np.minimum(gap, np.hypot(tx-x, ty-y))
    lane = abs(turns-path) if path is not None else np.full(len(turns), 180.)
    return np.column_stack((abs(turns-heading), abs(turns), lane,
                            ground, gap[:, :4].min(1), gap[:, 4:].min(1),
                            gap[:, -1])).astype(np.float32)


def rank(votes, camera, heading, turns, tracks, now, path):
    forest = model()
    if forest is None:
        return None
    data = features(votes, camera, heading, turns, tracks, now, path)
    return forest.predict(data)[1].ravel()


def turn_cost(turns, preferred, scores, *, traffic):
    deviation = abs(turns-preferred)
    if scores is None:
        return deviation
    # Give the learned passing side more influence around patrols.
    return deviation + (90 if traffic else 15)*(1-scores)
