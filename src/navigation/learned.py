"""Frame-to-action inference for the movement-only policy trial."""
import numpy as np

from src import quest_vision
from src.navigation import nameplates, patrol_body, policy
from src.navigation.arrow import _ranks, patrol_zone
from src.navigation.camera import FloorEstimator
from src.navigation.engine import delta
from src.navigation.local_map import Patrols, rotation
from src.navigation.rolling import Travel
from src.navigation.temporal import Planner, TRACK_TTL
from src.navigation.terrain import forest, segment


class LearnedNavigator:
    def __init__(self, *, residual=None, temporal=False, rollout=False, horizon=False, hud=False):
        if sum((temporal, rollout, horizon, hud)) > 1:
            raise ValueError("Choose one learned policy")
        self.residual = residual
        self.planner = None
        # Load before any keys go down. No fallback to scripted steering.
        self.hud = hud
        self.multiscale = False
        if temporal or rollout or horizon or hud:
            if residual is not None:
                raise ValueError("Residual belongs to base policy")
            if hud:
                from src.navigation.hud import JOURNEY_SIZE, LIVE, LIVE_SIZES, HudPlanner, model_id, weights
                checkpoint = weights(LIVE)
                if len(checkpoint) not in LIVE_SIZES:
                    raise RuntimeError("Quest live controller incompatible")
                self.multiscale = len(checkpoint) >= JOURNEY_SIZE
                self.planner = HudPlanner(checkpoint)
                self.model_id = model_id(checkpoint)
                nameplates.detector()
            elif horizon:
                from src.navigation.horizon import Horizon
                self.planner = Horizon()
            elif rollout:
                from src.navigation.rollout import RolloutPlanner
                self.planner = RolloutPlanner()
            else:
                self.planner = Planner()
        else:
            policy.weights()
        forest()
        self.detector = patrol_body.contact_model(multiscale=self.multiscale)
        if self.detector is None or not self.detector.isTrained():
            raise RuntimeError("Quest patrol model unavailable")
        self.estimator = FloorEstimator()
        self.patrols = self.planner.tracker if self.planner else Patrols()
        self.flow = self.heading = None
        self.last = None
        self.record_step = self.walk_seconds = None
        self.reverse = False

    def step(self, frame, now, heading, moving, *, previous_turn=0, reading=None, vision_pool=None):
        reset = self.last is None
        if self.planner and self.last is not None and not 0 <= now-self.last <= TRACK_TTL:
            # Odometry can't align two views across a discontinuity.
            self.estimator = FloorEstimator()
            if self.hud:
                self.planner = type(self.planner)(np.r_[self.planner.params, self.planner.extras])
            else:
                self.planner = type(self.planner)()
            self.patrols = self.planner.tracker
            self.flow = None
            reset = True
        # Terrain and patrol inference read the same capture independently.
        # Join before planning so a slow frame can never reuse stale votes.
        terrain = None
        if vision_pool is not None:
            terrain = vision_pool.submit(segment, frame, observe=False, learned_only=True)
        camera = self.estimator.estimate(frame, now, moving)
        travel = 0.
        if self.walk_seconds is not None and self.hud:
            travel = 0. if reset else 1.4*self.walk_seconds
        elif moving and self.flow is not None:
            dt = now-self.last
            change = delta(heading-self.heading)
            step = self.flow.advance(frame)
            if step is None or abs(change) > 10 or step > 1.6*dt+.07:
                step = 1.4*dt
            c, s = rotation(self.heading+change/2)
            if self.hud:
                travel = step
            elif self.planner:
                self.planner.position += (-s*step, c*step)
            else:
                for track in self.patrols.tracks:
                    track.x += s*step
                    track.y -= c*step
        else:
            self.flow = Travel(frame)
        self.heading, self.last = heading, now
        observations, zones = [], []
        c, s = rotation(0 if self.hud else heading)
        ranks = _ranks(frame)
        for x, y, h, width in (nameplates.augment(frame, ranks) if self.hud else ranks):
            # When the body is hidden or clipped, retain the conservative
            # rank-only estimate. A detection miss never clears a hazard.
            _, anchor, row, radius = patrol_zone(x, y, h, width, camera=camera)
            patch = frame[y:y+520, x-120:x+120]
            if patch.shape == (520, 240, 3):
                bottom, confidence = patrol_body.body_edge(patch, self.detector, multiscale=self.multiscale)
                if confidence >= .5:
                    anchor = y+bottom
                    row = max(anchor+24, camera.horizon+6.2*h)
            lateral, forward = camera.ground(x, row)
            observations.append((lateral*c-forward*s, lateral*s+forward*c, radius))
            zones.append((x, anchor, row, radius))
        votes = terrain.result() if terrain is not None else segment(frame, observe=False, learned_only=True)
        if self.hud:
            self.planner.running = moving
            action, excluded, scores = self.planner.observe(
                votes, camera, heading, observations, now, previous_turn, travel, reading)
            if self.record_step is not None:
                self.record_step(votes, dict(
                    reset=reset, now=now, heading=float(heading), running=moving,
                    previous=float(previous_turn), travel=float(travel), reading=reading,
                    camera=[float(camera.horizon), float(camera.feet)],
                    contacts=np.asarray(observations).tolist(), action=int(action), scores=scores.tolist(),
                    params=np.r_[self.planner.params, self.planner.extras].tolist() if reset else None))
        elif self.planner:
            action, excluded, scores = self.planner.decide(
                votes, camera, heading, -heading, observations, now, previous_turn)
        else:
            self.patrols.update(observations, now)
            action, excluded, scores = policy.decide(votes, camera, heading, self.patrols.tracks, now,
                                                     previous_turn=previous_turn, residual=self.residual)
        if self.hud:
            from src.navigation.horizon import BACK, LIVE_WALK, LIVE_YAW
            self.reverse = action == BACK
            yaw, advance = float(LIVE_YAW[action]), bool(LIVE_WALK[action])
        else:
            yaw, advance = float(policy.YAW[action]), bool(policy.WALK[action])
        label = "Retreat" if self.reverse else "Move" if advance else "Turn" if yaw else "Wait"
        if excluded[scores.argmax()]:
            label += " (collision veto)"
        prefix = self.planner.label if self.planner else "ML "
        quest_vision.report(frame, prefix+label, heading, yaw, patrols=None if self.planner else self.patrols,
                            zones=zones, camera=camera, ground=votes, running=moving)
        return advance, yaw
