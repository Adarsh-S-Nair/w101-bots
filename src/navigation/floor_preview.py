"""Ground estimates for display only. Never feed a drawn corridor back into steering."""
import cv2 as cv
import numpy as np

from src.navigation.local_map import FEET, FOCAL, HORIZON, rotation
from src.navigation.terrain import AVATAR_MASK, BLOCKED, GRASS, PATH, STREET

CELL = 8


def _attached(mask):
    # Only islands touching the near field beside the avatar can be our flank.
    _, labels = cv.connectedComponents(mask.astype(np.uint8), connectivity=4)
    keep = np.zeros(labels.max()+1, bool)
    keep[labels[94:144, 173:257]] = True
    keep[0] = False
    return keep[labels]


def side_floor(votes, banks):
    """Grow from confident path/verge samples into weaker contiguous ones."""
    side = votes[:, :, PATH] + votes[:, :, GRASS]
    evidence = cv.blur(side, (3, 5))
    known = votes.sum(axis=2) > .5
    veto = (votes[:, :, STREET] >= .52) | (votes[:, :, BLOCKED] >= .60)
    for (x0, y0), (x1, y1) in banks:
        if y1 <= y0:
            continue
        # Clip to the observed span of a depth boundary, never extend it
        # into the distance beyond a bend.
        rows = np.arange((y0+CELL-1)//CELL, y1//CELL+1)
        x = x0+(rows*CELL-y0)*(x1-x0)/(y1-y0)
        cols = np.arange(votes.shape[1])*CELL
        veto[rows] |= (cols >= x[:, None] if x1 > 1720 else cols <= x[:, None])

    weak = known & ~veto & (evidence >= .34)
    _, labels = cv.connectedComponents(weak.astype(np.uint8), connectivity=4)
    seeded = np.zeros(labels.max()+1, bool)
    seeded[labels[evidence >= .60]] = True
    seeded[0] = False
    mask = seeded[labels]
    # Close small seams between tiles. Preserve observed walls and streets.
    kernel = cv.getStructuringElement(cv.MORPH_ELLIPSE, (7, 7))
    mask = cv.morphologyEx(mask.astype(np.uint8), cv.MORPH_CLOSE, kernel).astype(bool)
    mask &= known & ~veto

    # The classifier deliberately blanks the wizard. Interpolate only
    # *inside* that mask, where both shoulders have visible side floor.
    for start, stop, left, right in AVATAR_MASK:
        view = mask[start:stop]
        both = (view[:, left-12:left].sum(1) >= 3) & (view[:, right:right+12].sum(1) >= 3)
        both = cv.morphologyEx(both.astype(np.uint8), cv.MORPH_CLOSE,
                               np.ones((15, 1), np.uint8)).ravel().astype(bool)
        hidden = ~known[start:stop, left:right] & ~veto[start:stop, left:right]
        view[:, left:right] |= both[:, None] & hidden
    # Drop thin branches and follow the broad connected span. A row
    # that grazes a wall must not split the inset into tiny slivers.
    mask = cv.morphologyEx(mask.astype(np.uint8), cv.MORPH_OPEN,
                           cv.getStructuringElement(cv.MORPH_ELLIPSE, (9, 5)))
    mask = _attached(mask)
    return _ribbon(mask, veto | (~known & ~mask))


def _ribbon(mask, veto):
    # Smooth the outer limits along depth, then clip back to visible
    # boundaries. Short horizontal seams must not become lateral detours.
    rows, cols = mask.shape
    y, bounds = np.where(np.diff(np.pad(mask, ((0, 0), (1, 1))), axis=1))
    if not len(y):
        return mask
    runs = y[::2]
    a, b = bounds[::2], bounds[1::2]
    span = b-a
    width = np.zeros(rows, int)
    np.maximum.at(width, runs, span)
    best = span == width[runs]
    left, right = np.zeros((2, rows), np.float32)
    left[runs[best]], right[runs[best]] = a[best], b[best]
    valid = width > 0

    def smooth(values):
        return cv.GaussianBlur(values, (1, 37), 6).ravel()

    weight = np.maximum(.001, smooth(valid.astype(np.float32)))
    x = np.arange(cols)
    band = ((x >= (smooth(left)/weight)[:, None]) & (x < (smooth(right)/weight)[:, None]))
    # Reject narrow fragments cut off by a veto and unsupported tips.
    clipped = (band & valid[:, None] & ~veto).astype(np.uint8)
    kernel = cv.getStructuringElement(cv.MORPH_ELLIPSE, (7, 5))
    return _attached(cv.morphologyEx(clipped, cv.MORPH_OPEN, kernel))


def _room(floor, patrols, heading, labels, obstacles):
    """Inset each row by half a wizard in perspective and trim mapped patrol sweeps."""
    rows, cols = np.indices(floor.shape, dtype=np.float32)
    scale = np.maximum(.01, (rows*CELL-HORIZON)/(FEET-HORIZON))
    # Approximate body half-width at the feet, in client pixels.
    inset = np.ceil(110*scale/CELL)
    left = cols-np.maximum.accumulate(np.where(floor, -1, cols), axis=1)
    right = np.minimum.accumulate(np.where(floor, floor.shape[1], cols)[:, ::-1], axis=1)[:, ::-1]-cols
    room = np.minimum(left, right) > inset
    for x, y, w, h in obstacles:
        room[y//CELL:(y+h)//CELL, x//CELL:(x+w)//CELL] = False
    if patrols is None:
        # Without mapped tracks, the same conservative screen-space
        # margins as Route.choose and combat_reader.patrols bound the
        # visible approach. Don't imply clearance beyond a nearby rank.
        for x, (y, _, h, _) in labels.items():
            limit = min(500, 12*h)
            room[:(y+14*h)//CELL+1, max(0, x-limit)//CELL:(x+limit)//CELL+1] = False
    elif patrols.tracks:
        # Reuse the crossing planner's ground coordinates, velocities and
        # uncertainty. This is a short forecast, not clearance to cross.
        c, s = rotation(heading)
        i, j = np.nonzero(room)
        lateral = (j*CELL-1720)/(scale[i, j]*FOCAL)
        ahead = 1/scale[i, j]-1
        x, y = lateral*c-ahead*s, lateral*s+ahead*c
        for track in patrols.tracks:
            age = patrols.last-track.last
            tx, ty = track.predict(age)
            dx, dy = x-tx, y-ty
            speed2 = track.vx**2+track.vy**2
            t = np.clip((dx*track.vx+dy*track.vy)/max(1e-6, speed2), 0, .75)
            radius = track.radius + .25*age + (.20 if track.count < 3 else .08)*.75
            room[i, j] &= (dx-track.vx*t)**2+(dy-track.vy*t)**2 > radius**2
    return _attached(room)


def _outline(mask):
    contours, _ = cv.findContours(mask.astype(np.uint8), cv.RETR_LIST, cv.CHAIN_APPROX_SIMPLE)
    # Include interior contours so an occlusion stays a hole.
    return [(cv.approxPolyDP(shape, 1.4, True)[:, 0]*CELL).tolist()
            for shape in sorted(contours, key=cv.contourArea, reverse=True) if cv.contourArea(shape) >= 16]


def preview(votes, banks, patrols, heading, labels, obstacles):
    if votes is None:
        return [], []
    floor = side_floor(votes, banks)
    return _outline(floor), _outline(_room(floor, patrols, heading, labels, obstacles))
