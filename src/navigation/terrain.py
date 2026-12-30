"""Local terrain segmentation. The forest supplies evidence, never key presses."""
from functools import lru_cache
from pathlib import Path

import cv2 as cv
import numpy as np


MODEL = Path(__file__).resolve().parents[2] / "assets/navigation/terrain.xml.gz"
BLOCKED, STREET, PATH, GRASS = range(4)
CLASSES = ("blocked", "street", "path", "grass")
AVATAR_MASK = ((67, 74, 208, 222), (74, 82, 204, 226), (82, 144, 199, 231))


def features(view, *, ground_only=False):
    """One sample per 8x8 screen cell. No position, map or objective inputs."""
    if ground_only:
        small = cv.resize(view[384:1216], (860, 208), interpolation=cv.INTER_AREA)
    else:
        small = cv.resize(view, (860, 360), interpolation=cv.INTER_AREA)
    lab = cv.cvtColor(small, cv.COLOR_BGR2LAB).astype(np.float32)
    grey = lab[:, :, 0]
    parts = [lab]
    for size in (5, 13):
        mean = cv.blur(lab, (size, size))
        variance = cv.blur(lab*lab, (size, size)) - mean*mean
        parts.extend((mean, np.sqrt(np.maximum(variance, 0))))
    for axis in (0, 1):
        grad = cv.Sobel(grey, cv.CV_32F, axis, 1-axis)
        parts.append(cv.blur(abs(grad), (7, 7))[:, :, None])
    return np.concatenate([a[1::2, 1::2] for a in parts], axis=2)


@lru_cache(maxsize=1)
def forest():
    tree = cv.ml.RTrees_load(str(MODEL))
    if tree is None or not tree.isTrained() or tree.getVarCount() != 17:
        raise RuntimeError("Quest terrain unavailable")
    return tree


def segment(frame, *, observe=True):
    # Restrict classification to the ground view. Unobserved areas have
    # zero votes, distinct from both visible obstacles and open ground.
    feat = features(frame, ground_only=True)[2:102:2, ::2].copy()
    votes = forest().getVotes(feat.reshape(-1, feat.shape[-1]), 0)
    if not np.array_equal(votes[0], np.arange(len(CLASSES))):
        raise RuntimeError("Quest terrain unavailable")
    scores = votes[1:].reshape(50, 215, -1).astype(np.float32)
    scores /= np.maximum(scores.sum(axis=2, keepdims=True), 1)
    result = np.zeros((180, 430, len(CLASSES)), np.float32)
    result[50:150] = cv.resize(scores, (430, 100))
    # The hat narrows toward the horizon. Preserve the floor on
    # either side of its tip for far-side confirmation after a turn.
    for top, bottom, left, right in AVATAR_MASK:
        result[top:bottom, left:right] = 0
    if observe:
        from src import quest_vision
        quest_vision.terrain(frame, result)
    return result
