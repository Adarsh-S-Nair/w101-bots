"""Screen-only patrol measurements and hypothetical walking preview."""
import cv2 as cv
import numpy as np

from src.navigation.arrow import _ranks, patrol_zone
from src.navigation.camera import FloorEstimator
from src.navigation.local_map import MotionFloor, PATROL_RADIUS
from src.navigation.patrol_projection import compact_body, figure, moving_contact
from src.navigation.patrol_preview import PatrolMotion, preview
from src.navigation.terrain import BLOCKED, segment
from src.quest_vision import _visible_ground
from src.utils.combat_reader import _rank_ink
from src.utils.quest_reader import heading


def _fairies(frame, rank, missing):
    """Look for translucent purple figures under a Life badge. Require
    evidence of two badges and bodies before splitting a single label."""
    x, y, h, width = rank
    if not (18 <= h <= 48 and 5*h < width < 12*h and 6*h < x < frame.shape[1]-6*h):
        return []
    name = frame[y:y+h, x-int(width/2):x+int(width/2)]
    dense = np.mean(_rank_ink(name) > 0) >= .47
    icons = frame[y+h:y+2*h, x-int(width/2):x]
    green = cv.inRange(cv.cvtColor(icons, cv.COLOR_BGR2HSV), (32, 75, 40), (85, 255, 255))
    stats = cv.connectedComponentsWithStats(green)[2][1:]
    left, top = x-2*h, y+2*h
    badges = sum(.6*h < w < 1.25*h and size >= .5*h and area > .20*h*h
                 for _, _, w, size, area in stats)
    fused = dense and any(1.34*h <= w <= 3*h and size >= .5*h for _, _, w, size, _ in stats)
    if not fused and badges < 2:
        if not missing or cv.countNonZero(green) < .28*h*h:
            return []
        # A faint moving fairy can blend into the street in grayscale.
        # Use its saturated body, excluding blue wisps and scattered sparks.
        patch = cv.cvtColor(frame[top:y+9*h, left:x+2*h], cv.COLOR_BGR2HSV)
        mask = cv.inRange(patch, (130, 60, 35), (179, 255, 255))
        mask = cv.morphologyEx(mask, cv.MORPH_CLOSE, np.ones((5, 5), np.uint8))
        _, labels, stats, _ = cv.connectedComponentsWithStats(mask)
        bodies = [i for i, (u, v, w, size, area) in enumerate(stats[1:], 1)
                  if .6*h < v < 3.5*h and h <= size < 4*h and .4*h < w < 3*h
                  and area > .35*h*h and abs(u+w/2-2*h) < 1.8*h]
        if len(bodies) != 1:
            return []
        u, v, w, size, _ = stats[bodies[0]]
        points = cv.findNonZero((labels == bodies[0]).astype(np.uint8))
        outline = cv.convexHull(points).reshape(-1, 2) + [left, top]
        return [(int(left+u+w/2), round(top+v+size+.75*h), outline.tolist())]
    bodies = frame[top:y+6*h, left:x+2*h]
    mask = cv.inRange(cv.cvtColor(bodies, cv.COLOR_BGR2HSV), (130, 95, 36), (179, 255, 255))
    peaks = np.count_nonzero(mask, axis=0)
    first = int(peaks.argmax())
    # A wide wing can contain both highest columns. Require a valley
    # between them before accepting the second column as another body.
    for second in np.argsort(-peaks):
        if peaks[second] < .7*h:
            return []
        lo, hi = sorted((first, int(second)))
        if .55*h <= hi-lo <= 2*h:
            cut = lo+int(np.argmin(peaks[lo:hi]))
            if peaks[cut] <= .45*peaks[second]:
                break
    else:
        return []
    result = []
    for a, b in ((max(0, lo-h), cut), (cut, hi+h)):
        ys, xs = np.nonzero(mask[:, a:b])
        if len(xs) < .22*h*h or np.ptp(ys) < h:
            return []
        points = np.column_stack((left+a+xs, top+ys)).astype(np.int32)
        outline = cv.convexHull(points).reshape(-1, 2).tolist()
        result.append((int(np.median(points[:, 0])), round(top+np.percentile(ys, 99)+.45*h), outline))
    return result


def _contact(frame, camera, motion, rank):
    """Range a visible figure. Never use a nameplate alone as its feet."""
    x, y, h, width = rank
    measured = moving_contact(motion, x, y, h) or MotionFloor.feet(motion, x, y, h)
    _, estimate, _, _ = patrol_zone(x, y, h, width, measured, camera)
    # Keep the full search patch inside the screen for peripheral bodies.
    center = min(frame.shape[1]-4*h, max(4*h, x))
    gx, gy, outline = figure(frame, center, y, h, estimate)
    if not outline and y <= camera.horizon+.7*h:
        body = compact_body(frame, x, y, h)
        if body:
            gx, gy, outline = body
    if not outline:
        return (x, round(measured), []) if measured is not None else None
    left, top, w, height = cv.boundingRect(np.int32(outline))
    if abs(gx-x) > 2*h or w > 5*h or height > 9*h:
        return None
    # An overlapping rank can be the strongest contrast below a distant
    # label. Don't anchor another patrol on the text of a nearer one.
    if np.mean(_rank_ink(frame[top:top+height, left:left+w]) > 0) > .15:
        return None
    bottom = top+height
    if measured is not None and bottom <= measured < bottom+1.3*h:
        gy = measured
    elif gy == estimate or not bottom-.5*h <= gy <= bottom+1.5*h:
        # A partial contour can end far above the label-based depth bound.
        # Use its visible base, allowing a small gap for hovering figures.
        gx, gy = left+w/2, bottom+.4*h
    elif abs(gy-bottom) < .4*h:
        gy = bottom
    if abs(gx-x) > 2*h:
        return None
    return round(gx), round(gy), outline


class PatrolView:
    def __init__(self, percent=75):
        self.percent = percent
        self.camera = FloorEstimator()
        self.motion = MotionFloor()
        self.tracker = PatrolMotion()
        self.previous = None

    def measure(self, frame, now):
        # During manual play there is no commanded yaw or speed. Broad scene
        # motion invalidates stationary foot measurements, even on a pivot.
        view = cv.cvtColor(cv.resize(frame[240:1080], (172, 42), interpolation=cv.INTER_AREA),
                           cv.COLOR_BGR2GRAY)
        moving = self.previous is not None and np.mean(cv.absdiff(view, self.previous) > 18) > .12
        self.previous = view
        if moving:
            self.motion.views.clear()
        mask = None if moving else self.motion.update(frame, 0, now)
        camera = self.camera.estimate(frame, now, moving)
        zones, figures = [], []
        votes = segment(frame, observe=False)
        contacts = []
        for rank in _ranks(frame):
            contact = _contact(frame, camera, mask, rank)
            fairies = _fairies(frame, rank, contact is None)
            if fairies:
                contacts.extend(fairies)
            elif contact:
                contacts.append(contact)
        for x, y, outline in contacts:
            if not camera.horizon+45 < y < 1200:
                continue
            # Require visible ground at or just below the contact. A label
            # behind a wall should not mark the foreground as a pull area.
            u, v = x//8, max(50, y//8)
            patch = votes[v:v+6, max(0, u-4):u+5]
            if not np.any((patch.sum(axis=2) > .2) & (patch[:, :, BLOCKED] < .58)):
                continue
            if any(abs(x-u) < 10 and abs(y-v) < 16 for u, v, _, _ in zones):
                continue
            zones.append((x, y, y, PATROL_RADIUS*self.percent/100))
            if outline:
                figures.append(outline)
            if len(zones) == 32:
                break
        velocities = self.tracker.measure(frame, votes, camera, zones, now, moving)
        aim = heading(frame)
        territory = self.tracker.territory
        action, path = preview(votes, camera, zones, velocities, aim, moving, territory)
        patches = territory.contours(camera)
        floor = _visible_ground(votes, camera, frame, zones) if zones else []
        # The path must also be visible on clear ground outside the rings.
        path_floor = _visible_ground(votes, camera, frame) if path or patches else []
        return dict(manual=True, at=now, camera=(camera.horizon, camera.feet),
                    territory=patches,
                    decision=action, path=path, path_floor=path_floor, velocities=velocities,
                    percent=self.percent, has_arrow=aim is not None,
                    zones=zones, figures=figures, floor=floor)
