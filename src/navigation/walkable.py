"""Screen-space room for a wizard, shared by short-range steering and display."""
import cv2 as cv
import numpy as np

from src.navigation.local_map import FEET, FOCAL, HORIZON, PATROL_RADIUS, rotation
from src.navigation.terrain import AVATAR_MASK, BLOCKED, PATH, GRASS, STREET

CELL = 8
Y, X = np.indices((180, 430), dtype=np.float32) * CELL
SCALE = np.maximum(.01, (Y-HORIZON)/(FEET-HORIZON))
LATERAL = (X-1720)/(FOCAL*SCALE)
AHEAD = 1/SCALE-1


def _attached(mask):
    count, labels = cv.connectedComponents(mask.astype(np.uint8), connectivity=4)
    if count < 2:
        return mask
    # Prefer the ground directly underfoot, then the best-supported
    # adjacent strip when the wizard is straddling a boundary.
    foot = labels[126:143, 178:252]
    scores = np.bincount(foot.ravel(), minlength=count)
    scores += 5*np.bincount(foot[:, 27:47].ravel(), minlength=count)
    # A tiny patch of floor between the robe and HUD must not
    # displace the broad connected ground just ahead of the feet.
    approach = np.bincount(labels[102:126, 178:252].ravel(), minlength=count)
    scores += approach
    scores[np.bincount(labels.ravel(), minlength=count) < 110] = 0
    scores[0] = 0
    if scores.max() < 12:
        return np.zeros_like(mask)
    return labels == scores.argmax()


def _patrols(room, boxes, patrols, heading):
    # Exclude a range of possible foot positions under each rank. The
    # camera can pitch during a turn, particularly at the first step.
    for x, (y, width, height, _) in boxes.items():
        if height < 12:
            continue
        # A nearby figure can extend well below the default estimate
        # as its label rises above the horizon. Bound the offset by
        # the motion detector's search range plus animation slack.
        near = min(1190, y+19*height, y+12*height+max(0, HORIZON-y))
        far = max(HORIZON+45, y+6*height)
        if near < far:
            continue
        scale = np.clip(SCALE, (far-HORIZON)/(FEET-HORIZON), (near-HORIZON)/(FEET-HORIZON))
        dx = LATERAL - (x-1720)/(FOCAL*scale)
        dy = AHEAD - (1/scale-1)
        radius = PATROL_RADIUS + .20 + max(0, width-7*height)/(2*FOCAL*scale)
        room &= dx*dx+dy*dy > radius*radius
    if patrols is None or heading is None or not patrols.tracks:
        return
    c, s = rotation(heading)
    u = LATERAL*c - AHEAD*s
    v = LATERAL*s + AHEAD*c
    for track in patrols.tracks:
        age = patrols.last-track.last
        tx, ty = track.predict(age)
        dx, dy = u-tx, v-ty
        t = np.clip((dx*track.vx+dy*track.vy)/max(1e-6, track.vx**2+track.vy**2), 0, 1.)
        radius = track.radius+.25*age+(.20 if track.count < 3 else .1)
        room &= (dx-track.vx*t)**2+(dy-track.vy*t)**2 > radius**2


def walkable(votes, boxes, *, banks=(), obstacles=(), patrols=None, heading=None,
             history=None, stamp=None):
    """Estimate a connected footprint, without selecting a branch or issuing input."""
    evidence = votes[:, :, PATH]+votes[:, :, GRASS]+votes[:, :, STREET]
    if history is not None:
        evidence = history.stabilize(evidence, heading, stamp)
    # Exclude the horizon, interface and strong current negative evidence.
    # Fine tile patterns and shadows can look like isolated wall cells.
    # Preserve every strong veto before applying the body-width inset.
    support = cv.blur(evidence, (7, 5))
    mask = (support >= .46) & (votes[:, :, BLOCKED] < .80) & (evidence > .19)
    mask &= (Y >= 536) & (Y < 1192)
    mask[:, :12] = False
    mask[:, -12:] = False
    for top, bottom, left, right in AVATAR_MASK:
        bands = mask[top:bottom]
        across = ((bands[:, left-9:left].sum(1) >= 4) &
                  (bands[:, right:right+9].sum(1) >= 4))
        unseen = votes[top:bottom, left:right].sum(2) == 0
        bands[:, left:right] |= across[:, None] & unseen
    for (x0, y0), (x1, y1) in banks:
        if y1 > y0:
            boundary = x0+(Y-y0)*(x1-x0)/(y1-y0)
            mask &= ~((Y >= y0) & (Y <= y1) & ((X >= boundary) if x1 > 1720 else (X <= boundary)))
    for x, y, w, h in obstacles:
        mask[y//CELL:(y+h)//CELL+1, x//CELL:(x+w)//CELL+1] = False
    # Erode in perspective. Vertical ground distances are foreshortened.
    clean = cv.morphologyEx(mask.astype(np.uint8), cv.MORPH_OPEN,
                            cv.getStructuringElement(cv.MORPH_ELLIPSE, (7, 3)))
    stretched = cv.resize(clean, (430, 540), interpolation=cv.INTER_NEAREST)
    clearance = cv.distanceTransform(stretched, cv.DIST_L2, 3)[1::3]
    room = (clearance > 96*SCALE/CELL) & mask
    _patrols(room, boxes, patrols, heading)
    return _attached(room)


def polygons(room):
    """Keep holes for obstacles and predicted patrols inside the connected floor."""
    contours, _ = cv.findContours(room.astype(np.uint8), cv.RETR_LIST, cv.CHAIN_APPROX_SIMPLE)
    rings = []
    for contour in contours:
        points = cv.approxPolyDP(contour, 1., True).reshape(-1, 2)
        if len(points) >= 3:
            rings.append((points*CELL).tolist())
    return rings


def bearing(room, goal, *, limit=28):
    """Closest safe direction to the marker over a short swept approach."""
    if goal is None or abs(goal) > 55:
        return None
    angles = np.arange(-limit, limit+1, 2)
    rows = np.arange(95, 138)
    reach = (FEET-rows*CELL)/(FEET-HORIZON)
    cols = np.rint((1720 + FOCAL*np.tan(np.radians(angles[:, None]))*reach)/CELL).astype(int)
    legal = room[rows, cols].all(1)
    if not legal.any():
        return None
    # Favor clearance over tracking the last few degrees of a moving arrow.
    center = cv.distanceTransform(room.astype(np.uint8), cv.DIST_L2, 3)
    score = abs(angles-goal) + .15*abs(angles) - .6*np.minimum(12, center[rows, cols].min(1))
    return float(angles[np.argmin(np.where(legal, score, np.inf))])
