"""Local terrain segmentation. The forest supplies evidence, never key presses."""
from functools import lru_cache
from pathlib import Path
import threading
import weakref

import cv2 as cv
import numpy as np


MODEL = Path(__file__).resolve().parents[2] / "assets/navigation/terrain.xml.gz"
PAVING_MODEL = MODEL.with_name("paving.xml.gz")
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


def _load_model(path):
    tree = cv.ml.RTrees_load(str(path))
    if tree is None or not tree.isTrained() or tree.getVarCount() != 17:
        raise RuntimeError("Quest terrain unavailable")
    return tree


@lru_cache(maxsize=1)
def forest():
    return _load_model(MODEL)


@lru_cache(maxsize=1)
def _paving_forest():
    return _load_model(PAVING_MODEL)


# 16px cells in the ground crop. Demand a single connected patch with
# at least 80 cells beside the wizard, not scattered stone-like speckles.
_NEAR = np.s_[23:39, 77:138]
_MIN_PAVING = 80


def _paving_support(probability):
    """Accept only coherent patches that extend alongside the wizard."""
    # One sample spans 16 client pixels. Exclude the robe from both the
    # vote and the connectivity test, so it can't join unrelated patches.
    probability[16:47, 99:116] = 0
    paving = (probability > .55) & (cv.blur(probability, (9, 7)) > .60)
    n, labels = cv.connectedComponents(paving.astype(np.uint8))
    counts = np.bincount(labels[_NEAR].ravel(), minlength=n)
    counts[0] = 0
    return probability * (counts[labels] >= _MIN_PAVING)


def _paving_probability(features):
    votes = _paving_forest().getVotes(features.reshape(-1, features.shape[-1]), 0)
    if not np.array_equal(votes[0], (0, 1)):
        raise RuntimeError("Quest paving model unavailable")
    totals = votes[1:].sum(axis=1, dtype=np.float32)
    return (votes[1:, 1].astype(np.float32) / np.maximum(totals, 1)).reshape(features.shape[:2])


def _bridge_deck(frame):
    """Look for an extended run of parallel wood grain across the path."""
    small = cv.resize(frame[384:1216], (860, 208), interpolation=cv.INTER_AREA)
    b, g, r = cv.split(small.astype(np.float32))
    gold = (r > g+14) & (g > b+15) & (r-b > 38)
    if gold[96:156, 308:552].mean() < .08:
        return None
    # A patch of brown alone is not a floor. Check for sustained
    # parallel ridges across the image, excluding vertical boards.
    x = cv.Sobel(g, cv.CV_32F, 1, 0)
    y = cv.Sobel(g, cv.CV_32F, 0, 1)
    xx, yy, xy, wood = (cv.blur(z, (23, 21))[5:205:4, 1::4]
                        for z in (x*x, y*y, x*y, gold.astype(np.float32)))
    energy = xx+yy
    parallel = (xx-yy)**2 + 4*xy**2 > (.70*energy)**2
    planks = (wood > .48) & parallel & (energy > 4800) & (yy > .55*xx)
    n, labels, stats, _ = cv.connectedComponentsWithStats(planks.astype(np.uint8))
    near = np.bincount(labels[_NEAR].ravel(), minlength=n)
    active = (near >= 100) & (stats[:, cv.CC_STAT_AREA] >= 400)
    active[0] = False
    return active[labels]


def _refine_paving(scores, features):
    # Skip the full pass when even the unfiltered near votes can't qualify.
    if np.count_nonzero(_paving_probability(features[_NEAR]) > .55) < _MIN_PAVING:
        return
    # The base model mistakes the dark seams and bright stones of the
    # Commons mosaic for vertical structures. Only redistribute blocked
    # votes. Keep existing path/grass evidence and obstacle holes intact.
    support = _paving_support(_paving_probability(features))
    correction = scores[:, :, BLOCKED] * support
    scores[:, :, BLOCKED] -= correction
    scores[:, :, STREET] += correction


def path_shoulder(votes):
    """Which side of the avatar touches a sustained path beside the road?"""
    for side in (1, -1):
        view = votes[:, ::side]
        # The mask ends at column 230. A detached path across visible
        # street or a solid object must not count as underfoot.
        band = view[102:138, 231:245]
        if (view[104:131, 130:165, STREET].mean() > .55
                and band[:, :, PATH].reshape(6, -1).mean(1).min() >= .46
                and band[:, :, PATH].mean() >= .65
                and band[:, :5, STREET].mean() < .18
                and band[:, :5, BLOCKED].mean() < .28):
            return side
    return 0


_cache = threading.local()


def _wide_shoulders(frame, votes):
    """Check both sleeves against the visible tunic when the camera moves in."""
    if min(votes[95:118, x:x+14, BLOCKED].mean() for x in (185, 231)) < .30:
        return False
    crop = cv.resize(frame[720:1000, 1400:2040], (80, 35), interpolation=cv.INTER_AREA)
    for half in (crop, crop[:, ::-1]):
        # Sample inside the existing mask. Require a change to different
        # surroundings beyond each sleeve, so plain paving doesn't match.
        robe = np.median(half[20:30, 29:34], axis=(0, 1))
        distance = np.linalg.norm(half[12:29, :24]-robe, axis=2)
        if (distance[:, 15:24] < 48).mean() < .46 or (distance[:, 1:11] > 65).mean() < .65:
            return False
    return True


def _sleeve_overlap(frame, votes):
    """Detect a modest zoom where swaying arms cross the normal silhouette."""
    if max(votes[100:115, x:x+5, BLOCKED].mean() for x in (194, 231)) < .20:
        return False
    arms = cv.resize(frame[816:912, 1480:1960], (60, 12), interpolation=cv.INTER_AREA)
    arms = arms.astype(np.float32)
    matches = []
    for side in (arms, arms[:, ::-1]):
        core = np.median(side[:, 16:21], axis=1)
        distance = np.linalg.norm(side[:, :16]-core[:, None], axis=2)
        if (distance[:, 1:8] > 75).mean() < .65:
            return False
        matches.append((distance[:, 12:16] < 68).mean())
    return min(matches) > .08 and sum(matches) >= .55


def segment(frame, *, observe=True, learned_only=False):
    # Several planners inspect one immutable game capture. Only reuse
    # its raw forest votes, never a decision or a previous frame.
    if not frame.flags.writeable and not learned_only:
        cached = getattr(_cache, "entry", None)
        if cached is not None and cached[0]() is frame:
            return cached[1]
    # Restrict classification to the ground view. Unobserved areas have
    # zero votes, distinct from both visible obstacles and open ground.
    feat = features(frame, ground_only=True)[2:102:2, ::2].copy()
    votes = forest().getVotes(feat.reshape(-1, feat.shape[-1]), 0)
    if not np.array_equal(votes[0], np.arange(len(CLASSES))):
        raise RuntimeError("Quest terrain unavailable")
    scores = votes[1:].reshape(50, 215, -1).astype(np.float32)
    scores /= np.maximum(scores.sum(axis=2, keepdims=True), 1)
    _refine_paving(scores, feat)
    deck = None if learned_only else _bridge_deck(frame)
    if deck is not None:
        shift = .9 * scores[:, :, BLOCKED] * deck
        scores[:, :, BLOCKED] -= shift
        scores[:, :, STREET] += shift
    result = np.zeros((180, 430, len(CLASSES)), np.float32)
    result[50:150] = cv.resize(scores, (430, 100))
    # The hat narrows toward the horizon. Preserve the floor on
    # either side of its tip for far-side confirmation after a turn.
    for top, bottom, left, right in AVATAR_MASK:
        result[top:bottom, left:right] = 0
    if _wide_shoulders(frame, result):
        # Unknown, never positive floor evidence. Move the obstacle probes
        # to visible ground and leave the wider gap in the local map.
        result[95:118, 184:246] = 0
    elif _sleeve_overlap(frame, result):
        # The brim expands along with the sleeves. Leave these cells
        # unknown so a previous side view still supplies the evidence.
        result[79:89, 193:237] = 0
        result[98:126, 193:237] = 0
    if not frame.flags.writeable and observe and not learned_only:
        result.flags.writeable = False
        _cache.entry = weakref.ref(frame), result
    if observe:
        from src import quest_vision
        quest_vision.terrain(frame, result)
    return result
