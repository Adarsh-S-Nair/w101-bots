"""Relative pose from timestamped HUD samples and frame-to-frame travel only."""
from collections import deque
from functools import lru_cache
import math

import numpy as np

from src.navigation.engine import delta
from src.navigation.horizon import Horizon, MODEL as HORIZON_MODEL
from src.navigation.temporal import SpatialMemory, rotate

# Approximate on-foot calibration: 10 tracker units/s, 1.4 camera baselines/s.
UNITS = 10/1.4
BASE = HORIZON_MODEL.with_name("hud.npz")
MODEL = HORIZON_MODEL.with_name("hud_paths.npz")
LIVE = HORIZON_MODEL.with_name("hud_live.npz")


@lru_cache(maxsize=2)
def weights(path=MODEL):
    with np.load(path, allow_pickle=False) as data:
        params = data["params"]
    if (params.shape not in ((12,), (15,), (23,)) or not np.isfinite(params).all()
            or (params[:8] <= 0).any() or (params[10:] <= 0).any()):
        raise ValueError("Invalid HUD model")
    params.flags.writeable = False
    return params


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


class HudPlanner(Horizon):
    """Observation boundary shared by the launcher, archive replay and simulator."""
    label = "HUD "

    def __init__(self, params=None):
        params = weights() if params is None else np.asarray(params, np.float32)
        super().__init__(params[:8])
        self.extras = params[8:]
        self.pose = HudPose()
        self.turn_history = 0.
        self.running = False
        self.lead = 0.
        if len(params) >= 15:
            self.memory = SpatialMemory(terrain=True)

    def observe(self, votes, camera, heading, contacts, now, previous_turn, travel, reading):
        # Summarize recently executed turns, including intervening straight steps.
        self.turn_history = .55*self.turn_history + .45*max(-34.5, min(34.5, previous_turn))
        lead = 0.
        if len(self.extras) == 15:
            lead = self.extras[7]*max(-34.5, min(34.5, previous_turn))
        self.position += self.pose.update(now, heading, travel, reading, (self.lead+lead)/2)
        self.lead = lead
        yaw = self.pose.yaw
        observations = []
        if contacts:
            local = np.asarray(contacts, np.float32)
            xy = rotate(local[:, :2], yaw)
            observations = [(x, y, r) for (x, y), r in zip(xy, local[:, 2])]
        return self.decide(votes, camera, heading, yaw, observations, now, previous_turn,
                           depth=self.pose.distance, progress=self.pose.rate, extras=self.extras,
                           turn_history=self.turn_history)
