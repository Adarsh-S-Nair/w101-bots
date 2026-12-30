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


def patrol_zone(x, y, h, width, contact=None):
    """Ground anchor, conservative depth row and radius for one ranked figure."""
    top = y + round(2.65*h)
    feet = y + round(6.6*h + 13*max(0, h-25) + 1.1*max(0, y-450))
    if contact is not None:
        feet = max(top+2*h, round(contact))
    # The collision check allows for a closer opponent when the camera
    # pitches. Anchor the projection at the visible feet, not that bound.
    anchor = feet
    if contact is None:
        # Peripheral labels stay large even for distant figures. Use the
        # same fallback while walking and braking to avoid a jump on stop.
        weight = min(1., max(0., (h-24)/5))
        anchor = y + round(6.6*h + weight*max(-65, min(210, y-265)))
    row = max(min(1439, feet), HORIZON+9*h)
    extra = max(0, width-11*h)*(FEET-HORIZON)/(2*FOCAL*(row-HORIZON))
    return x, anchor, row, PATROL_RADIUS+extra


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
    heading_limit = 90
    resolution = 4.
    turns = np.arange(-60., 61., resolution)
    # One steering pulse, then a fresh look before turning any farther.
    yaw_rate = 150.
    pulse_limit = .15
    gain = .8

    def pulse(self, angle):
        return min(self.pulse_limit, self.gain*abs(angle)/self.yaw_rate)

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
        observations, zones = [], []
        for x, y, label in combat.patrol_labels(frame, wide=True):
            h, w = label.shape
            glyph = combat._label_height(label)
            y += h-glyph
            measured = patrols.motion.feet(mask, x, y, glyph)
            zone = patrol_zone(x, y, glyph, w, measured)
            zones.append(zone)
            _, _, row, radius = zone
            u, v = project(x, row, heading)
            observations.append((u, v, radius))
        patrols.update(observations, now)
        return zones

    def choose_turn(self, votes, heading, now):
        turns = self.turns
        # Forward stays down during the turn. Check the whole first stride,
        # from the old bearing through the maximum yaw of one key pulse.
        # A clear final bearing alone could cut through the inside corner.
        stride = .45
        limit = self.pulse_limit*self.yaw_rate
        sweep = turns[abs(turns) < limit+self.resolution]
        clear = free_rays(votes, sweep, stride)
        for i, angle in enumerate(sweep):
            c, s = rotation(heading-angle)
            clear[i] &= _entry_margin(self.patrols, (-s*stride, c*stride), now) > 0
        if not clear[len(sweep)//2]:
            return None
        pulses = np.clip(turns*self.gain, -limit, limit)
        left = max(sweep[~clear & (sweep < 0)], default=-np.inf)
        right = min(sweep[~clear & (sweep > 0)], default=np.inf)
        safe = (pulses >= left+self.resolution) & (pulses <= right-self.resolution)
        for reach in (1.45, .95, .65):
            valid = safe & free_rays(votes, turns, reach)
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
        zones = self.observe(frame, now, heading, moving)
        if zones is None:
            self.reason = "Stale view"
            return None
        votes = segment(frame, observe=False)
        turn = self.choose_turn(votes, heading, now)
        self.reason = "Following quest" if turn is not None else "Checking route"
        if turn is not None:
            self.course = delta(turn-heading)
        vision.report(frame, self.reason, heading, turn, patrols=self.patrols, zones=zones)
        return turn
