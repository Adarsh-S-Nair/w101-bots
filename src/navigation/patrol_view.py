"""Camera-only patrol measurements. No input, quest target or route decisions."""
import cv2 as cv
import numpy as np

from src.navigation.arrow import _ranks, patrol_zone
from src.navigation.camera import FloorEstimator
from src.navigation.local_map import MotionFloor, PATROL_RADIUS
from src.navigation.patrol_projection import compact_body, figure, moving_contact
from src.navigation.terrain import BLOCKED, segment
from src.quest_vision import _visible_ground
from src.utils.combat_reader import _rank_ink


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
    if measured is not None and abs(measured-bottom) < 1.3*h:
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
    def __init__(self):
        self.camera = FloorEstimator()
        self.motion = MotionFloor()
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
        zones, figures, floor = [], [], []
        votes = None
        for rank in _ranks(frame):
            contact = _contact(frame, camera, mask, rank)
            if not contact:
                continue
            x, y, outline = contact
            if not camera.horizon+45 < y < 1200:
                continue
            if votes is None:
                votes = segment(frame, observe=False)
            # Require visible ground at or just below the contact. A label
            # behind a wall should not mark the foreground as a pull area.
            u, v = x//8, max(50, y//8)
            patch = votes[v:v+6, max(0, u-4):u+5]
            if not np.any((patch.sum(axis=2) > .2) & (patch[:, :, BLOCKED] < .58)):
                continue
            zones.append((x, y, y, PATROL_RADIUS))
            if outline:
                figures.append(outline)
            if len(zones) == 32:
                break
        if zones:
            floor = _visible_ground(votes, camera, frame, zones)
        return dict(manual=True, at=now, camera=(camera.horizon, camera.feet),
                    zones=zones, figures=figures, floor=floor)
