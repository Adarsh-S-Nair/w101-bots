"""Frame-to-action inference for the movement-only policy trial."""
from src import quest_vision
from src.navigation import patrol_body, policy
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
        if temporal or rollout or horizon or hud:
            if residual is not None:
                raise ValueError("Residual belongs to base policy")
            if hud:
                from src.navigation.hud import HudPlanner
                self.planner = HudPlanner()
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
        self.detector = patrol_body.contact_model()
        if self.detector is None or not self.detector.isTrained():
            raise RuntimeError("Quest patrol model unavailable")
        self.estimator = FloorEstimator()
        self.patrols = self.planner.tracker if self.planner else Patrols()
        self.flow = self.heading = None
        self.last = None

    def step(self, frame, now, heading, moving, *, previous_turn=0, reading=None):
        if self.planner and self.last is not None and not 0 <= now-self.last <= TRACK_TTL:
            # Odometry can't align two views across a discontinuity.
            self.estimator = FloorEstimator()
            self.planner = type(self.planner)()
            self.patrols = self.planner.tracker
            self.flow = None
        camera = self.estimator.estimate(frame, now, moving)
        votes = segment(frame, observe=False, learned_only=True)
        travel = 0.
        if moving and self.flow is not None:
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
        for x, y, h, width in _ranks(frame):
            # When the body is hidden or clipped, retain the conservative
            # rank-only estimate. A detection miss never clears a hazard.
            _, anchor, row, radius = patrol_zone(x, y, h, width, camera=camera)
            patch = frame[y:y+520, x-120:x+120]
            if patch.shape == (520, 240, 3):
                bottom, confidence = patrol_body.body_edge(patch, self.detector)
                if confidence >= .5:
                    anchor = y+bottom
                    row = max(anchor+24, camera.horizon+6.2*h)
            lateral, forward = camera.ground(x, row)
            observations.append((lateral*c-forward*s, lateral*s+forward*c, radius))
            zones.append((x, anchor, row, radius))
        if self.hud:
            action, excluded, scores = self.planner.observe(
                votes, camera, heading, observations, now, previous_turn, travel, reading)
        elif self.planner:
            action, excluded, scores = self.planner.decide(
                votes, camera, heading, -heading, observations, now, previous_turn)
        else:
            self.patrols.update(observations, now)
            action, excluded, scores = policy.decide(votes, camera, heading, self.patrols.tracks, now,
                                                     previous_turn=previous_turn, residual=self.residual)
        yaw, advance = float(policy.YAW[action]), bool(policy.WALK[action])
        label = "Move" if advance else "Turn" if yaw else "Wait"
        if excluded[scores.argmax()]:
            label += " (collision veto)"
        prefix = self.planner.label if self.planner else "ML "
        quest_vision.report(frame, prefix+label, heading, yaw, patrols=None if self.planner else self.patrols,
                            zones=zones, camera=camera, ground=votes, running=moving)
        return advance, yaw
