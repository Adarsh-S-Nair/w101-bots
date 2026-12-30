"""Ground estimates for display only. Never feed a drawn corridor back into steering."""
import math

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
    # A weak pixel beside the avatar can leave a seam where the two
    # estimates meet. Repair it before applying the body-width inset.
    bridged = cv.morphologyEx(mask.astype(np.uint8), cv.MORPH_CLOSE, kernel)
    mask |= bridged.astype(bool) & known & ~veto
    # Drop thin branches and follow the broad connected span. A row
    # that grazes a wall must not split the inset into tiny slivers.
    mask = cv.morphologyEx(mask.astype(np.uint8), cv.MORPH_OPEN,
                           cv.getStructuringElement(cv.MORPH_ELLIPSE, (9, 5)))
    return _attached(mask)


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
        # A nameplate is a screen-space cue, not a wall across the
        # entire approach. For distant ranks check whether the ground
        # directly beneath the figure overlaps our connected flank.
        # Retain the full guard for nearby ranks and on-path figures.
        for x, (y, _, h, _) in labels.items():
            reach = y+14*h
            if reach < 780:
                footprint = floor[(y+3*h)//CELL:(y+6*h)//CELL+1,
                                  max(0, x-h)//CELL:(x+h)//CELL+1]
                if footprint.size and footprint.mean() < .25:
                    continue
            limit = min(500, 12*h)
            room[:reach//CELL+1, max(0, x-limit)//CELL:(x+limit)//CELL+1] = False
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


def _corridor(room, lane, steer):
    """Trace one branch from the feet. Never connect two islands across a gap."""
    y, bounds = np.where(np.diff(np.pad(room, ((0, 0), (1, 1))), axis=1))
    runs = y[::2]
    left, right = bounds[::2]*CELL, bounds[1::2]*CELL
    rows = []
    # Only acquire a route within one body width of the wizard. After
    # acquisition each slice must overlap the previous slice.
    center = 1720
    lo, hi = center-220, center+220
    slope = FOCAL*math.tan(math.radians(max(-50, min(50, steer or 0))))
    for row in range(int(FEET/CELL)+4, int(HORIZON/CELL), -1):
        depth = row*CELL
        scale = (depth-HORIZON)/(FEET-HORIZON)
        if lane:
            near, far = lane
            aim = 1720+near+(far-near)*max(0, (1064-depth)/384)
        else:
            aim = 1720+slope*max(0, 1-scale)
        # At a junction prefer the branch on the planned bearing.
        indices = np.flatnonzero((runs == row) & (left < hi) & (right > lo))
        spans = [(left[i], right[i]) for i in indices if right[i]-left[i] >= 40*scale]
        if not spans:
            if rows or depth < FEET-120:
                break
            continue
        a, b = min(spans, key=lambda pair: max(pair[0]-aim, aim-pair[1], 0))
        # Taper the guidance band toward the limit of the visible floor.
        radius = min(160*scale**1.35, (b-a)/2)
        # The near steering line is a tangent. As it leaves the visible
        # lane, let the connected floor carry the band around the bend.
        if lane:
            weight = min(1., max(0., (1064-depth)/384))
            # Keep the steering line on broad open ground.
            weight *= min(1., 600*scale/(b-a))
            aim += weight*((a+b)/2-aim)
        center = max(a+radius, min(b-radius, aim))
        rows.append((depth, center-radius, center+radius, a, b))
        lo, hi = a, b
    if len(rows) < 8:
        return []
    # Smooth the two edges together in depth, keeping them within the
    # selected span. Return near-to-far cross sections in client pixels.
    data = np.asarray(rows, np.float32)
    # Anticipate a tightening turn before smoothing. The wizard's hat
    # can obscure the inside edge for several rows, leaving the opening
    # in the following row far to one side of the previous center.
    for i in range(len(data)-2, -1, -1):
        a, b, left_limit, right_limit = data[i, 1:]
        delta = (data[i+1, 1]+data[i+1, 2]-a-b)/2
        shift = delta-max(-2*CELL, min(2*CELL, delta))
        data[i, 1:3] += max(left_limit-a, min(right_limit-b, shift))
    edges = cv.GaussianBlur(data[:, 1:3], (1, 31), 5, borderType=cv.BORDER_REPLICATE)
    # Ease into bottlenecks from both directions instead of showing the
    # stair steps of the 8px grid. Only narrow the band, never expand it.
    inward = np.array([1, -1], np.float32)
    inset = np.maximum(0, (data[:, 3:5]-edges)*inward)
    ramp = np.arange(len(rows))[:, None]*(CELL/4)
    for direction in (inset, inset[::-1]):
        direction[:] = np.maximum.accumulate(direction+ramp, axis=0)-ramp
    # A short moving maximum keeps the smoothed correction on the
    # inside even at the narrowest row.
    peak = cv.dilate(inset, np.ones((9, 1), np.uint8))
    data[:, 1:3] = edges + cv.GaussianBlur(peak, (1, 9), 2)*inward
    # A turn too sharp for a continuous band ends the visible path.
    pinch = np.flatnonzero(data[:, 2]-data[:, 1] < CELL)
    if len(pinch):
        data = data[:pinch[0]]
    return np.rint(data[:, :3]).astype(int).tolist() if len(data) >= 8 else []


def preview(votes, banks, patrols, heading, labels, obstacles, lane=None, steer=None):
    if votes is None:
        return []
    floor = side_floor(votes, banks)
    room = _room(floor, patrols, heading, labels, obstacles)
    return _corridor(room, lane, steer)


def crossing_preview(remaining):
    """Only show the forward segment the crossing planner has committed to."""
    if remaining <= .10:
        return []
    end = HORIZON+(FEET-HORIZON)/(1+remaining)
    rows = []
    for y in range(int(FEET), int(end), -CELL):
        half = round(160*(y-HORIZON)/(FEET-HORIZON))
        rows.append([y, 1720-half, 1720+half])
    return rows
