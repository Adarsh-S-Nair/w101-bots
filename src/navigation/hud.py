"""Relative pose from timestamped HUD samples and frame-to-frame travel only."""
from collections import deque
from hashlib import sha256
import math

import numpy as np

from src.navigation import clearance, exposure
from src.navigation.engine import delta
from src.navigation.horizon import BACK, DURATION, LIVE_PATH, LIVE_WALK, LIVE_YAW, Horizon, MODEL as HORIZON_MODEL
from src.navigation.temporal import SpatialMemory, rotate

# Approximate on-foot calibration: 10 tracker units/s, 1.4 camera baselines/s.
UNITS = 10/1.4
BASE = HORIZON_MODEL.with_name("hud.npz")
MODEL = HORIZON_MODEL.with_name("hud_paths.npz")
LIVE = HORIZON_MODEL.with_name("hud_live.npz")
CLEARANCE_SIZE = 34+clearance.SIZE
CONTINUITY_SIZE = CLEARANCE_SIZE+2
DRIVE_SIZE = CONTINUITY_SIZE+4
JOURNEY_SIZE = DRIVE_SIZE+4
EXPOSURE_SIZE = JOURNEY_SIZE+1+exposure.SIZE
LIVE_SIZES = (23, 27, 29, 32, 33, CLEARANCE_SIZE, CONTINUITY_SIZE, DRIVE_SIZE, JOURNEY_SIZE, EXPOSURE_SIZE)
# The 125 continuations for a given first input share its initial velocity.
_FIRST = slice(None, None, len(LIVE_PATH)//len(LIVE_WALK))
_VELOCITY = LIVE_PATH[_FIRST, 0]/DURATION[_FIRST, :1]
_TIMES = np.r_[np.float32(.14), .14+DURATION[_FIRST, 0]]
_LOOKAHEAD = 1.2
_EXTENDED = np.append(_TIMES, np.float32(.14+_LOOKAHEAD))
_BACK = np.arange(len(LIVE_WALK)) == BACK


def progress_features(heading, recent_reverse):
    """One row per first action. All features use observable HUD or key history."""
    angle = math.radians(heading)
    along = _VELOCITY @ np.array([math.sin(angle), math.cos(angle)], np.float32)
    return np.column_stack((_BACK, _BACK*recent_reverse, (~LIVE_WALK)*recent_reverse, -along)).astype(np.float32)


def closing_risk(relative, radii):
    """Additional proximity at the closest point on each relative motion segment.

    Rows are patrols and columns are the delay endpoint and one endpoint per
    action. A parallel pass and an escape never increase this feature.
    """
    start = relative[:, :1]
    step = relative[:, 1:]-start
    t = np.clip(-(start*step).sum(-1)/np.maximum((step*step).sum(-1), 1e-9), 0., 1.)
    closest = start+t[..., None]*step
    scale = np.square(radii[:, None])
    before = np.exp(-(start*start).sum(-1)/scale)
    after = np.exp(-(closest*closest).sum(-1)/scale)
    return np.maximum(0., after-before).max(0)


def weights(path=MODEL):
    """Read once per planner. A subsequent launch sees any replaced checkpoint."""
    with np.load(path, allow_pickle=False) as data:
        params = data["params"]
    if (params.ndim != 1 or len(params) not in (12, 15, *LIVE_SIZES) or not np.isfinite(params).all()
            or (params[CLEARANCE_SIZE:JOURNEY_SIZE+1] <= 0).any()
            or (params[:8] <= 0).any() or (params[10:34] <= 0).any()):
        raise ValueError("Invalid HUD model")
    params.flags.writeable = False
    return params


def model_id(params):
    """Identify the effective policy weights independently of archive metadata."""
    return sha256(np.asarray(params, dtype="<f4").tobytes()).hexdigest()[:10]


class HudPose:
    """Track changes in the line of sight in a frame fixed at the first sighting."""
    def __init__(self):
        self.yaw = self.heading = 0.
        self.distance = 10.
        self.rate = 0.
        self.ranges = deque(maxlen=4)
        self.predicted = deque(maxlen=20)
        self.last = None

    def update(self, now, heading, travel, reading, lead=0.):
        """Propagate range and infer camera rotation including bearing parallax.

        reading is a newly available (capture time, integer distance), or None.
        Compare delayed OCR to the estimate at exposure time.
        """
        turn = delta(self.heading-heading)
        before = self.distance
        if self.last is not None:
            # Camera turn changes the midpoint travel vector, which changes
            # the line of sight. Refine that angle before accumulating yaw.
            for _ in range(2):
                mid = math.radians(self.heading-turn/2-lead)
                ahead = before-travel*math.cos(mid)
                side = travel*math.sin(mid)
                turn = delta(self.heading-heading+math.degrees(math.atan2(side, ahead)))
            self.distance = math.hypot(ahead, side)
        mid = math.radians(self.yaw+turn/2+lead)
        step = travel*math.sin(mid), travel*math.cos(mid)
        self.yaw = delta(self.yaw+turn)
        self.heading, self.last = heading, now
        self.predicted.append((now, self.distance))
        if reading is not None:
            stamp, value = reading
            if (0 <= now-stamp <= 1.5 and 0 < value < 100000
                    and (not self.ranges or stamp > self.ranges[-1][0])):
                distance = value/UNITS
                estimate = min(self.predicted, key=lambda p: abs(p[0]-stamp))[1]
                error = distance-estimate
                # Suppress isolated OCR jumps, allow reacquisition after gaps.
                if not self.ranges or stamp-self.ranges[-1][0] > 3:
                    self.ranges.clear()
                    self.distance += error
                elif abs(error) <= 1.5:
                    self.distance += .65*error
                else:
                    distance = None
                if distance is not None:
                    self.ranges.append((stamp, distance))
                    self.predicted[-1] = now, self.distance
        self.rate = 0.
        if len(self.ranges) > 1 and now-self.ranges[-1][0] < 2:
            a, x = self.ranges[0]
            b, y = self.ranges[-1]
            self.rate = max(-1.5, min(1.5, (x-y)/(b-a)))
        return step


_TURN = np.clip(LIVE_YAW/34.5, -1., 1.).astype(np.float32)


class MotionHistory:
    """Moving averages of executed inputs, shared by live scoring and replay."""
    def __init__(self):
        self.still = self.magnitude = self.direction = 0.

    def update(self, running, previous, heading):
        turn = max(-1., min(1., previous/34.5))
        self.still = .75*self.still + .25*(not running)
        self.magnitude = .75*self.magnitude + .25*abs(turn)
        self.direction = .75*self.direction + .25*turn
        # Opposing turns cancel in the signed mean but add in the magnitude.
        alternating = max(0., self.magnitude-abs(self.direction))
        along = progress_features(heading, 0.)[:, 3]
        return np.column_stack((self.still*(~LIVE_WALK), alternating*np.abs(_TURN),
                                self.magnitude*(_TURN*turn < 0), self.still*along)).astype(np.float32)


class JourneyHistory:
    """Action features in a moving local frame. Never consumes true map positions."""
    def __init__(self):
        self.history = deque(maxlen=64)
        self.spin = self.path = 0.

    def update(self, now, pose, position, previous, travel, lead):
        # Integrate executed motion, including commands spanning missed frames.
        self.spin += previous/360.
        self.path += abs(travel)
        while self.history and now-self.history[0][0] > 8.:
            self.history.popleft()
        self.history.append((now, position.copy(), self.spin, self.path))
        start = self.history[0]
        turn = self.spin-start[2]
        distance = self.path-start[3]
        displacement = position-start[1]
        # Excess path length and accumulated winding distinguish a loop
        # from a useful turn around a corner. Allow either action at all times.
        waste = (distance-np.linalg.norm(displacement))/(1.+distance)
        winding = (abs(turn+_TURN*34.5/360.)-abs(turn))*10
        aim = np.radians(pose.heading-lead)
        progress = _VELOCITY @ np.array([np.sin(aim), np.cos(aim)], np.float32)
        # Delayed OCR rate describes recent progress. A fresh goal direction
        # still distinguishes walking away while holding W from advancing.
        rate = pose.rate/1.5
        return np.column_stack((winding*max(0., waste), -progress,
                                np.maximum(-progress, 0.)*(1.-rate),
                                -progress*max(0., waste))).astype(np.float32)


class HudPlanner(Horizon):
    """Observation boundary shared by the launcher, archive replay and simulator."""
    label = "HUD "

    def __init__(self, params=None):
        params = weights() if params is None else np.asarray(params, np.float32)
        super().__init__(params[:8])
        self.extras = params[8:]
        self.boundary = params[29:32] if len(params) >= 32 else None
        self.passing = params[32] if len(params) >= 33 else None
        self.contact = params[33:CLEARANCE_SIZE] if len(params) >= CLEARANCE_SIZE else None
        self.stop_cost, self.contact_power = (params[CLEARANCE_SIZE:CONTINUITY_SIZE]
                                              if len(params) >= CONTINUITY_SIZE else (0., 2.))
        self.drive = params[CONTINUITY_SIZE:DRIVE_SIZE]
        self.journey = params[DRIVE_SIZE:JOURNEY_SIZE]
        self.exposure = params[JOURNEY_SIZE:]
        self.history = JourneyHistory()
        self.motion = MotionHistory()
        self.pose = HudPose()
        self.turn_history = 0.
        self.recent_reverse = 0.
        self.running = False
        self.lead = 0.
        if len(params) >= 15:
            self.memory = SpatialMemory(terrain=True)

    def observe(self, votes, camera, heading, contacts, now, previous_turn, travel, reading):
        # Summarize recently executed turns, including intervening straight steps.
        self.turn_history = .55*self.turn_history + .45*max(-34.5, min(34.5, previous_turn))
        lead = 0.
        if len(self.extras) >= 15:
            lead = self.extras[7]*max(-34.5, min(34.5, previous_turn))
        if self.pose.last is not None:
            # Use actual signed travel so an unexecuted command incurs no cost.
            self.recent_reverse *= math.exp(-max(0., now-self.pose.last)/2.)
            self.recent_reverse += float(travel < 0)
        self.position += self.pose.update(now, heading, travel, reading, (self.lead+lead)/2)
        self.lead = lead
        yaw = self.pose.yaw
        observations = []
        if contacts:
            local = np.asarray(contacts, np.float32)
            xy = rotate(local[:, :2], yaw)
            observations = [(x, y, r) for (x, y), r in zip(xy, local[:, 2])]
        result = self.decide(votes, camera, heading, yaw, observations, now, previous_turn,
                             depth=self.pose.distance, progress=self.pose.rate, extras=self.extras[:15],
                             turn_history=self.turn_history, boundary=self.boundary)
        if len(self.extras) <= 15:
            return result
        _, excluded, scores = result
        features = progress_features(heading-lead, self.recent_reverse)
        scores = scores-features @ self.extras[15:19]
        if len(self.extras) >= 21:
            # Penalize moving away from the objective even if the key is W.
            scores -= self.extras[20]*np.maximum(0., features[:, 3])
            if self.tracker.tracks:
                # Include tracks outside the camera. Project both participants
                # through the input delay before comparing possible movements.
                times = _EXTENDED if self.passing is not None else _TIMES
                centers, _ = self.tracker.predict(now, times)
                origin = self.position+rotate(np.array([0., .14*1.4*self.running], np.float32), yaw+lead)
                relative = centers[:, :len(_TIMES)]-origin
                relative[:, 1:] -= rotate(LIVE_PATH[_FIRST, 0], yaw+lead)
                radii = np.array([t.radius for t in self.tracker.tracks], np.float32)
                scores -= self.extras[19]*closing_risk(relative, radii)
                if self.passing is not None:
                    # How much would the gap close if this velocity continued?
                    # Unlike density, this distinguishes advancing into a
                    # crossing from passing a patrol at constant separation.
                    projected = centers[:, -1:]-origin-rotate(_VELOCITY*_LOOKAHEAD, yaw+lead)
                    sweep = np.concatenate((relative[:, :1], projected), axis=1)
                    scores -= self.passing*closing_risk(sweep, radii)**2
        if self.contact is not None:
            contact = clearance.risk(votes, camera, lead, self.running, self.contact[1:])
            scores -= self.contact[0]*contact**self.contact_power
        if self.running and self.stop_cost:
            # One transition cost for releasing W, independent of time spent stopped.
            scores -= self.stop_cost*(~LIVE_WALK)
        if self.drive.size:
            scores -= self.motion.update(self.running, previous_turn, heading-lead) @ self.drive
        if self.journey.size:
            features = self.history.update(now, self.pose, self.position, previous_turn, travel, lead)
            scores -= features @ self.journey
        if self.exposure.size:
            rows = exposure.features(self, now)
            if rows is not None:
                _, probability = exposure.forward(rows, self.exposure[1:])
                scores -= self.exposure[0]*probability
        if not np.isfinite(scores).all():
            raise RuntimeError("Invalid progress scores")
        return int(scores.argmax()), excluded, scores
