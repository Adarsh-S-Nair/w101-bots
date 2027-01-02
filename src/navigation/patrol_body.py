"""Find visible patrol bodies below enemy labels in the 3440 x 1440 view."""
from functools import lru_cache
from pathlib import Path

import cv2 as cv
import numpy as np


MODEL = Path(__file__).resolve().parents[2] / "assets/navigation/patrol-body.xml.gz"
CONTACT_MODEL = MODEL.with_name("contact.xml.gz")
ZOOM_MODEL = MODEL.with_name("contact_zoom.xml.gz")
KINDS = ("hidden", "fairy", "pirate")
OFFSETS = np.arange(84, 373, 8)


def features(patch):
    """Score possible lower edges in a 240 x 520 crop starting at the name.

    Normalize each candidate's height, then pool color and contrast across
    central and outer bands. No map coordinates, names or quest distance.
    """
    small = cv.resize(patch, (60, 130), interpolation=cv.INTER_AREA)
    b, g, r = cv.split(small.astype(np.float32))
    gray = cv.cvtColor(small, cv.COLOR_BGR2GRAY).astype(np.float32)
    edge = cv.morphologyEx(gray, cv.MORPH_GRADIENT, np.ones((3, 3), np.uint8))
    channels = np.stack((r-g, b-g, np.minimum(r, b)-g, gray, edge,
                         cv.blur(gray, (13, 13))-gray), axis=-1)
    # Sample several rows above and below each possible pair of boots.
    y = np.rint(OFFSETS[:, None]*np.linspace(.32, 1.24, 40)/4).astype(int)
    region = channels[y, 10:50].reshape(len(y), 10, 4, 4, 10, -1)
    region = np.concatenate((region[:, :, :, :2], region[:, :, :, :1:-1]), axis=4)
    bands = region.transpose(0, 1, 3, 5, 2, 4).reshape(-1, 80)
    stats = [cv.reduce(bands, 1, op).reshape(len(y), 20, 6)
             for op in (cv.REDUCE_AVG, cv.REDUCE_MIN, cv.REDUCE_MAX)]
    return np.concatenate(stats, axis=2).reshape(len(y), -1)


@lru_cache(maxsize=1)
def model():
    return cv.ml.RTrees_load(str(MODEL)) if MODEL.is_file() else None


def locate(patch, forest):
    votes = forest.getVotes(features(patch), 0)[1:]
    scores = votes[:, 1:] / votes.sum(axis=1, keepdims=True)
    scores = cv.blur(scores, (1, 3))
    i, kind = np.unravel_index(scores.argmax(), scores.shape)
    return KINDS[kind+1], int(OFFSETS[i]), float(scores[i, kind])


@lru_cache(maxsize=2)
def contact_model(*, multiscale=False):
    return cv.ml.RTrees_load(str(ZOOM_MODEL if multiscale else CONTACT_MODEL))


def contact_features(patch):
    """Contrast across a possible ground contact, invariant to channel order."""
    img = cv.resize(patch, (60, 130), interpolation=cv.INTER_AREA).astype(np.float32)

    def strongest(rgb):
        return np.maximum(np.maximum(rgb[..., 0], rgb[..., 1]), rgb[..., 2])

    edge = strongest(cv.morphologyEx(img, cv.MORPH_GRADIENT, np.ones((3, 3), np.uint8)))
    detail = strongest(np.abs(img - cv.blur(img, (11, 11))))
    vertical = strongest(np.abs(cv.Sobel(img, cv.CV_32F, 0, 1)))
    channels = np.stack((edge, detail, vertical), axis=-1)
    y = np.rint(OFFSETS[:, None]*np.linspace(.50, 1.34, 36)/4).astype(int)
    # Pool horizontal pairs once per source row. Each candidate
    # reuses the same statistics at different vertical spacings.
    block = channels[:, 6:54].reshape(130, 6, 8, 3)
    bands = np.concatenate((block[:, :3], block[:, :2:-1]), axis=2)
    bands = bands.transpose(0, 1, 3, 2).reshape(-1, 16)
    rows = y.reshape(len(y), 9, 4)
    mean = cv.reduce(bands, 1, cv.REDUCE_AVG).reshape(130, 3, 3)[rows].mean(axis=2)
    peak = cv.reduce(bands, 1, cv.REDUCE_MAX).reshape(130, 3, 3)[rows].max(axis=2)
    # Compare the candidate silhouette to its sides and to the floor below.
    inputs = (mean, peak, mean-mean[:, :, :1], mean-mean[:, -2:].mean(axis=1, keepdims=True))
    return np.concatenate(inputs, axis=-1).reshape(len(y), -1)


def body_edge(patch, forest, *, multiscale=False):
    """Visible body vs background at each offset, independent of species."""
    if not multiscale:
        votes = forest.getVotes(contact_features(patch), 0)[1:]
        scores = cv.blur(votes[:, 1] / votes.sum(axis=1), (1, 3)).ravel()
        i = scores.argmax()
        return int(OFFSETS[i]), float(scores[i])
    # Reproject votes from several small zoom changes into the same
    # pixel coordinates. Isolated false edges are less stable under zoom.
    small = cv.resize(patch, (60, 130), interpolation=cv.INTER_AREA)
    scales = (1., .92, 1.08)
    samples = [contact_features(small)]
    for scale in scales[1:]:
        transform = np.float32([[scale, 0, 30*(1-scale)], [0, scale, 0]])
        zoom = cv.warpAffine(small, transform, (60, 130), borderMode=cv.BORDER_REPLICATE)
        samples.append(contact_features(zoom))
    votes = forest.getVotes(np.concatenate(samples), 0)[1:]
    curves = (votes[:, 1]/votes.sum(axis=1)).reshape(len(scales), -1)
    shared = [np.interp(OFFSETS*scale, OFFSETS, curve) for scale, curve in zip(scales, curves)]
    scores = cv.blur(np.mean(shared, axis=0), (1, 3)).ravel()
    i = scores.argmax()
    return int(OFFSETS[i]), float(scores[i])


def _stacked_fairies(name):
    # Two offset rows leave short, independent letters at opposite
    # ends and fused tall components where the rows overlap.
    h, w = name.shape[:2]
    core = cv.inRange(name, (0, 0, 175), (70, 65, 255))
    stats = cv.connectedComponentsWithStats(core)[2][1:]
    x, y, width, height, area = stats.T
    small = (height > .35*h) & (height < .59*h) & (area > 32)
    high = small & (y < .18*h)
    low = small & (y >= .32*h)
    return (high.sum() >= 2 and low.any() and (height > .8*h).any()
            and abs(np.median(x[high])-np.median(x[low])) > .45*w)


def contact(frame, x, y, h):
    """Return a grounded estimate and a nearer bound, or defer to geometry."""
    if not (120 <= x <= 3320 and 0 <= y <= 720 and 19 <= h <= 54):
        return None
    forest = model()
    if forest is None:
        return None
    patch = frame[y:y+520, x-120:x+120]
    kind, offset, confidence = locate(patch, forest)
    if confidence < .55 or not 3*h <= offset <= 10*h:
        return None
    # Held-out Lost Souls can resemble a pale pirate. Require a matching
    # red or orange name above the body, and reserve space below wings.
    name = patch[:h, 40:200]
    fairy = kind == "fairy"
    if h > 44 and (not fairy or not _stacked_fairies(patch[:h])):
        return None
    if fairy:
        ink = cv.inRange(name, (0, 0, 170), (90, 80, 255))
    else:
        ink = cv.inRange(name, (0, 115, 195), (80, 205, 255))
    if cv.countNonZero(ink) < .08*ink.size:
        return None
    anchor = y+offset+(round(.18*offset) if fairy else 0)
    return anchor, anchor+max(24, round(.12*offset))
