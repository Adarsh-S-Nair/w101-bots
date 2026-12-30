"""Replan on connected shelter in the live camera's moving reference frame."""
import math

import cv2 as cv
import numpy as np

from src.navigation.engine import delta
from src.navigation.local_map import (
    CENTER, FEET, FOCAL, HORIZON, PATROL_RADIUS, STEP, LocalMap, Patrols, project, rotation,
)
from src.navigation.terrain import BLOCKED, STREET


class Travel:
    """Measure translation from ground features during a straight approach."""
    def __init__(self, frame):
        self.last = self.crop(frame)

    @staticmethod
    def crop(frame):
        return cv.cvtColor(cv.resize(frame[600:1152, 520:2920], (600, 138),
                                     interpolation=cv.INTER_AREA), cv.COLOR_BGR2GRAY)

    def advance(self, frame):
        old, self.last = self.last, self.crop(frame)
        mask = np.zeros_like(old)
        mask[8:112, 70:255] = mask[8:112, 345:530] = 255
        points = cv.goodFeaturesToTrack(old, 140, .012, 7, mask=mask)
        if points is None or len(points) < 12:
            return None
        new, ok, error = cv.calcOpticalFlowPyrLK(old, self.last, points, None,
                                                 winSize=(19, 19), maxLevel=3)
        use = ((ok[:, 0] > 0) & (error[:, 0] < 27) & (new[:, 0, 1] < 135)
               & (new[:, 0, 1] >= 0))
        if use.sum() < 10:
            return None
        before = 600 + points[use, 0, 1]*4
        after = 600 + new[use, 0, 1]*4
        # Camera pitch changes at takeoff. Horizontal expansion around
        # the vanishing point is less sensitive than ground row shift.
        x0 = points[use, 0, 0]-300
        x1 = new[use, 0, 0]-300
        k = (FEET-HORIZON)/(before-HORIZON)
        expansion = k*(1-x0/np.where(abs(x1) > 12, x1, 1))
        left, right = expansion[x0 < -40], expansion[x0 > 40]
        if min(len(left), len(right)) >= 4:
            a, b = float(np.median(left)), float(np.median(right))
            if abs(a-b) < .13 and -.04 <= (a+b)/2 <= .55:
                return max(0., (a+b)/2)
        steps = k - (FEET-HORIZON)/(after-HORIZON)
        step = float(np.median(steps))
        if np.mean(abs(steps-step) < .09) >= .55 and -.04 <= step <= .55:
            return max(step, 0.)


def _free(patrols, start, end, now):
    # Resolve different plausible movement speeds. A missed frame,
    # disappearing label or uncertain first sighting cannot grant a gap.
    return min(patrols.margin(start, end, now, speed) for speed in (.72, 1., 1.4))


def _entry_margin(patrols, target, now):
    # Before leaving cover reserve one fast stride between observations.
    # Camera motion at takeoff can shift the projected feet of a patrol.
    # Once committed, keep testing actual separation on each moving frame.
    reserve = 1.4 * .15
    return _free(patrols, (0., 0.), target, now) - reserve


# Test short steering arcs by checking both the current stopping distance
# and the proposed bearing. Longer looks increase confidence, not hold time.
TURNS = np.arange(-48., 49., 4.)
DISTANCES = np.arange(1, 24)*STEP


class RollingRoute:
    """One continuous leg. Never carry a map through unmeasured inputs."""

    def __init__(self):
        self.grid = LocalMap()
        self.patrols = Patrols()
        self.residual = np.zeros(2)
        self.flow = self.heading = self.course = None
        self.labels = None
        self.view = None
        self.straight = False

    def _shift(self, dx, dy):
        # Keep sub-cell steps instead of rounding away small movements.
        self.residual += (dx, dy)
        x, y = np.rint(self.residual/STEP).astype(int)
        self.residual -= np.array([x, y])*STEP
        if x or y:
            for layer in (self.grid.samples, self.grid.votes):
                layer[:] = np.roll(layer, (-y, -x), axis=(0, 1))
                if x > 0:
                    layer[:, -x:] = 0
                elif x < 0:
                    layer[:, :-x] = 0
                if y > 0:
                    layer[-y:] = 0
                elif y < 0:
                    layer[:-y] = 0
        # Track velocities are in quest coordinates. Walking toward a
        # stationary enemy must not turn it into an approaching one.
        for track in self.patrols.tracks:
            track.x -= dx
            track.y -= dy

    def observe(self, frame, votes, heading, now, moving):
        dt = None if self.grid.last is None else now-self.grid.last
        if moving:
            change = delta(heading-self.heading)
            step = self.flow.advance(frame) if abs(change) <= 12 else None
            if step is None or not 0 < dt <= .5 or step > 1.65*dt+.07:
                # Do not guess travel from key time. Keep a live hazard
                # veto if velocity compensation just became unreliable.
                if dt > .5 or any(math.hypot(t.x, t.y) < t.radius+3 for t in self.patrols.tracks):
                    return False
                self.grid = LocalMap()
                self.patrols = Patrols()
                self.residual.fill(0)
                self.course = None
                self.flow = Travel(frame)
            else:
                c, s = rotation(self.heading+change/2)
                self._shift(-s*step, c*step)
        else:
            self.flow = Travel(frame)
        if self.grid.last is not None:
            # Cap history even at high FPS, and age occluded cells too.
            weight = math.exp(-max(dt, 0.)/.85)
            scale = weight/np.maximum(1., self.grid.samples/3)
            self.grid.samples *= scale
            self.grid.votes *= scale[:, :, None]
        self.heading = heading
        self.view = self.grid.integrate(votes, heading, now)
        self.labels = self.patrols.observe(frame, heading, now, moving=moving)
        return True

    def close_labels(self, steer):
        """Retain the screen veto for nearby or ambiguous silhouettes.

        A distant lateral nameplate can overlap the screen guard even
        on a wide bank. Test the nearest edge against the entire next
        stride, independent of the motion-based patrol estimate.
        """
        _, s = rotation(steer)
        for x, y, label in self.labels:
            h, w = label.shape
            if h > 32 or w > 10*h or abs(x-1720) < 500 or y > 360:
                yield x, y, label
                continue
            # Use the nominal foot projection with the full nameplate
            # footprint and extra room for lateral motion.
            row = y+11.5*h
            u, v = project(x, row, 0)
            half = w*(FEET-HORIZON)/(2*FOCAL*max(45, row-HORIZON))
            clearance = math.hypot(max(0., abs(u)-half-.7*abs(s)), max(0., v-.7))
            if clearance <= PATROL_RADIUS+.40:
                yield x, y, label

    def choose(self, goal, now, *, aligned=False):
        """Return steering and endpoint, or (None, reason) when held."""
        walk, width, _ = self.grid.layers()
        self.straight = False
        # A new obstacle or stretch of road wins over every old vote.
        # Also reject missing evidence except the avatar shadow between
        # matching shoulders. Grid x/y are relative to the quest arrow.
        view = self.view
        if now-self.grid.last > .45 or not np.any(view):
            return None, "Refreshing view"
        denied = (view[:, :, BLOCKED] > .42) | (view[:, :, STREET] > .35)
        denied = cv.dilate(denied.astype(np.uint8), np.ones((3, 3), np.uint8)) > 0
        # Each steering update still needs current floor on both sides
        # of the avatar, even if the rolling map remembers the whole area.
        fresh = (view[:, :, 2:].sum(axis=2) > .64).astype(np.uint8)
        fresh = cv.morphologyEx(fresh, cv.MORPH_CLOSE,
                                cv.getStructuringElement(cv.MORPH_ELLIPSE, (9, 9)))
        angle = np.radians(TURNS-self.heading)[:, None]
        x, y = np.sin(angle)*DISTANCES, np.cos(angle)*DISTANCES
        rays = tuple(CENTER+np.rint(axis/STEP).astype(int) for axis in (y, x))
        room = width[rays]
        safe = (walk & ~denied)[rays] & ((DISTANCES < .25) | (room >= 1.))
        safe &= (DISTANCES < .4) | ((room >= 2) & (fresh[rays] > 0))
        connected = np.logical_and.accumulate(safe, axis=1)
        # Stay well inside a bank, leave space to brake or change course,
        # and avoid snapping back toward the marker after every turn.
        self.straight = bool(connected[len(TURNS)//2, 6])
        valid = connected & (DISTANCES >= .7) & (DISTANCES <= goal)
        progress = goal-np.hypot(x, goal-y)
        valid &= progress >= .32
        if not valid.any():
            return None, "No supported route"
        if aligned:
            # Do not give up a clear stride just because a farther
            # waypoint outside the steering range scores higher.
            nearby = valid & (abs(TURNS[:, None]) <= 16)
            if self.straight and nearby.any():
                valid = nearby
        score = progress + .09*np.minimum(room, 5) - .005*abs(TURNS[:, None])
        if self.course is not None:
            drift = abs((TURNS-self.heading-self.course+180) % 360-180)
            score -= .007*drift[:, None]
        # Test successively nearer waypoints as well as alternate bearings
        # when a moving patrol cuts across the farther end of a route.
        score[~valid] = -np.inf
        best = -math.inf
        choice = None
        for index in np.argsort(-score.ravel()):
            i, j = divmod(index, len(DISTANCES))
            if score[i, j] <= best:
                break
            target = float(x[i, j]), float(y[i, j])
            margin = _entry_margin(self.patrols, target, now)
            if margin <= 0:
                continue
            value = score[i, j] - .4*max(0., .65-margin)
            if value > best:
                best = value
                choice = float(TURNS[i]), target
        if choice is None:
            return None, "Patrol ahead"
        return choice

    def patrol_clear(self, steer, now):
        """Check both coasting during keyboard lag and the intended stride."""
        for turn in (0, steer):
            c, s = rotation(self.heading-turn)
            target = (-s*.7, c*.7)
            if _entry_margin(self.patrols, target, now) <= 0:
                return False
        return True
