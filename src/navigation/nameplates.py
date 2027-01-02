"""Supplemental dense patrol proposals from learned name and rank texture."""
from functools import lru_cache

import cv2 as cv
import numpy as np

from src.navigation.patrol_body import MODEL as BODY

MODEL = BODY.with_name("nameplates.xml.gz")


@lru_cache(maxsize=1)
def detector():
    forest = cv.ml.RTrees_load(str(MODEL)) if MODEL.is_file() else None
    if forest is None or not forest.isTrained() or forest.getVarCount() != 220:
        raise RuntimeError("Quest nameplate model unavailable")
    return forest


def masks(frame):
    # One sample per 4x4 block. Keep duplicate colors in separate planes.
    for low, high in (((0, 0, 155), (125, 105, 255)), ((0, 135, 180), (120, 255, 255))):
        ink = cv.inRange(frame, low, high)
        yield cv.resize(ink, (frame.shape[1]//4, frame.shape[0]//4),
                        interpolation=cv.INTER_AREA)


def features(ink, x, y):
    # Center each sliding window on the first row of the name. Pool over
    # the left and right halves so it works on partial and overlapping rows.
    means = cv.boxFilter(ink, cv.CV_32F, (6, 1), anchor=(3, 0), borderType=cv.BORDER_CONSTANT)
    padded = cv.copyMakeBorder(means, 0, 22, 30, 30, cv.BORDER_CONSTANT)
    blocks = padded[y[:, None, None]+np.arange(22)[:, None], x[:, None, None]+np.arange(3, 60, 6)]
    left, right = blocks[:, :, :5], blocks[:, :, :4:-1]
    return np.concatenate((np.minimum(left, right), np.maximum(left, right)), 2).reshape(len(x), -1)


def proposals(frame, model):
    candidates = []
    for ink in masks(frame):
        density = cv.blur(ink, (30, 5), anchor=(15, 0))
        y, x = np.where(density[::2, ::4] >= 75)
        if len(x) == 0:
            continue
        x *= 4
        y *= 2
        votes = model.getVotes(features(ink, x, y), 0)[1:]
        positive = votes[:, 1:].sum(1)
        confidence = positive/votes.sum(1)
        for i in np.flatnonzero(confidence >= .85):
            height = round(np.dot(votes[i, 1:], (24, 32, 40))/positive[i])
            candidates.append((confidence[i], int(4*x[i]), int(4*y[i]), height))
    return sorted(candidates, reverse=True)


def augment(frame, ranked):
    """Fuse independent proposals without duplicating existing rank matches."""
    found = list(ranked)
    yield from found
    peaks = proposals(frame[:852], detector())
    for score, x, y, h in peaks:
        if score < .975 and not any(0 < abs(x-u) <= 32 and abs(y-v) <= 8 for _, u, v, _ in peaks):
            continue
        if any(abs(x-u) < 2.8*max(h, height) and abs(y-v) < .82*max(h, height)
               for u, v, height, _ in found):
            continue
        item = x, y, h, 7*h
        found.append(item)
        yield item
