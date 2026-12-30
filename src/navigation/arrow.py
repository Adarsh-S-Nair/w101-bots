"""Quest arrow steering with a local collision check, independent of road type."""
import cv2 as cv
import numpy as np

from src import quest_vision as vision
from src.navigation.engine import delta
from src.navigation.local_map import FEET, FOCAL, HORIZON, PATROL_RADIUS, Patrols, project, rotation
from src.navigation.quest_route import Route
from src.navigation.rolling import Travel, _entry_margin
from src.navigation.terrain import BLOCKED, segment
from src.utils import combat_reader as combat


def body(x, y, h, width, contact=None):
    """Approximate the figure below both lines of text at the supported HUD scale."""
    # In distant views lettering stops shrinking before the character does.
    # At close range allow for limbs, weapons and the longer visible torso.
    top = y + round(2.65*h)
    feet = y + round(6.6*h + 13*max(0, h-25) + 1.1*max(0, y-450))
    if contact is not None:
        feet = max(top+2*h, round(contact))
    half = round(max(1.5*h, .51*(feet-top)) + max(0, width-11*h)/2)
    return max(0, x-half), top, min(3439, x+half), min(1439, feet)


def free_rays(votes, turns, distance):
    """Check the footprint against solid objects. Street, path and grass all count."""
    # Keep the avatar mask unknown. Require observed ground alongside
    # the mask, and reject obstacles in the actual direction of travel.
    known = votes.sum(axis=2)
    solid = votes[:, :, BLOCKED]
    floor = known-solid
    if min(np.maximum(floor[y:y+8, 165:199].mean(), floor[y:y+8, 231:265].mean())
           for y in (99, 110, 121)) < .30:
        return np.zeros(len(turns), bool)
    blocked = cv.blur(solid, (7, 5)) > .62
    t = np.radians(turns[:, None])
    step = np.linspace(.1, distance, 16)
    depth = 1 + np.cos(t)*step
    row = np.rint((HORIZON+(FEET-HORIZON)/depth)/8).astype(int)
    col = np.rint((1720+FOCAL*np.sin(t)*step/depth)/8).astype(int)
    pad = np.rint(13/depth).astype(int)
    wall = cv.dilate(blocked.astype(np.uint8), np.ones((3, 9), np.uint8))
    return ~np.any(wall[row, col] | wall[row, col-pad] | wall[row, col+pad], axis=1).astype(bool)


class ArrowRoute(Route):
    """Prefer the marker. Depart from it only for a predicted intercept or wall."""
    heading_limit = 75
    turns = np.arange(-60., 61., 4.)

    def __init__(self):
        super().__init__()
        self.patrols = Patrols()
        self.bend = 0.
        self.course = None
        self.flow = None
        self.heading = None
        self.reason = None

    def observe(self, frame, now, heading, moving):
        patrols = self.patrols
        mask = None
        if not moving:
            self.flow = Travel(frame)
            mask = patrols.motion.update(frame, heading, now)
        else:
            patrols.motion.views.clear()
            dt = now-patrols.last
            if not 0 < dt <= .55:
                return None
            change = delta(heading-self.heading)
            step = self.flow.advance(frame)
            if step is None or abs(change) > 10 or step > 1.6*dt+.07:
                # A turn spoils optical flow. Keep the near bound for
                # prior contacts until fresh observations supersede them.
                step = 1.4*dt
            c, s = rotation(self.heading + change/2)
            for track in patrols.tracks:
                track.x += s*step
                track.y -= c*step
        self.heading = heading
        observations, bodies = [], []
        for x, y, label in combat.patrol_labels(frame, wide=True):
            h, w = label.shape
            glyph = combat._label_height(label)
            y += h-glyph
            measured = patrols.motion.feet(mask, x, y, glyph)
            rect = body(x, y, glyph, w, measured)
            bodies.append(rect)
            # Use the same ground contact as the box. A wide unresolved
            # group gets an expanded radius rather than a precise center.
            row = max(rect[3], HORIZON+9*glyph)
            u, v = project(x, row, heading)
            extra = max(0, w-11*glyph)*(FEET-HORIZON)/(2*FOCAL*(row-HORIZON))
            observations.append((u, v, PATROL_RADIUS+extra))
        patrols.update(observations, now)
        return bodies

    def choose_turn(self, votes, heading, now):
        turns = self.turns
        # Always reserve the distance traveled while steering takes effect.
        c, s = rotation(heading)
        if (not free_rays(votes, np.array([0.]), .45)[0]
                or _entry_margin(self.patrols, (-s*.45, c*.45), now) <= 0):
            return None
        for reach in (1.45, .95, .65):
            valid = free_rays(votes, turns, reach)
            score = abs(turns-heading)
            if self.course is not None:
                score += .18*np.abs(turns-heading-self.course)
            best = None
            for i in np.argsort(score):
                if not valid[i] or abs(turns[i]-heading) > 78:
                    continue
                if best is not None and score[i] > best[0]:
                    break
                c, s = rotation(heading-turns[i])
                margin = _entry_margin(self.patrols, (-s*reach, c*reach), now)
                if margin <= 0:
                    continue
                cost = score[i] + 32*max(0., .55-margin)
                if best is None or cost < best[0]:
                    best = cost, float(turns[i])
            if best is not None:
                return best[1]

    def steer(self, frame, now, heading, *, hunt_distance=None, moving=True):
        bodies = self.observe(frame, now, heading, moving)
        if bodies is None:
            self.reason = "Stale view"
            return None
        votes = segment(frame, observe=False)
        turn = self.choose_turn(votes, heading, now)
        self.reason = "Following quest" if turn is not None else "Checking route"
        if turn is not None:
            self.course = delta(turn-heading)
        vision.report(frame, self.reason, heading, turn, patrols=self.patrols, bodies=bodies)
        return turn
