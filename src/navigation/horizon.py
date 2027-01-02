"""Experimental time-dependent value iteration on visible ground contacts."""
from functools import lru_cache

import cv2 as cv
import numpy as np

from src.navigation.policy import WALK, YAW
from src.navigation.rollout import CARDINAL, DIAGONAL, RolloutPlanner, bin_distance, bin_sigma
from src.navigation.temporal import CELL, CENTER, DT, GRID, TIMES, WEIGHTS, rotate
from src.navigation.terrain import BLOCKED

MODEL = WEIGHTS.with_name("horizon.npz")
H = 5
PATCH = GRID[::2, ::2]
S = 2*CELL


@lru_cache(maxsize=2)
def weights(path=MODEL):
    with np.load(path, allow_pickle=False) as data:
        params = data["params"]
    if params.shape != (8,) or not np.isfinite(params).all() or (params <= 0).any():
        raise ValueError("Invalid horizon model")
    params.flags.writeable = False
    return params


def controls():
    """Equal branching for each legal initial control, including waiting."""
    # Hold the last primitive for two ticks to bound the branching factor.
    ids, a, b, c = np.indices((len(YAW), 5, 5, 5)).reshape(4, -1)
    turn = np.array([-34.5, 0., 34.5, -34.5, 34.5])
    moving = np.array([True, True, True, False, False])
    turns = np.stack((YAW[ids].clip(-34.5, 34.5), turn[a], turn[b], turn[c], turn[c]), axis=1)
    velocity = np.stack((WALK[ids], moving[a], moving[b], moving[c], moving[c]), axis=1)
    mid = np.radians(turns.cumsum(1)-turns/2)
    points = np.stack((np.sin(mid), np.cos(mid)), axis=-1)*velocity[..., None]*DT
    return points.cumsum(1).astype(np.float32), turns.astype(np.float32), velocity


PATH, TURN, MOVING = controls()


def surfaces(votes):
    """Only a supported lower edge measures a wall. The rest occludes the floor."""
    wall = votes[..., BLOCKED] >= .5
    free = (votes.sum(-1) > 0) & ~wall
    supported = np.zeros_like(wall)
    supported[:-1] = wall[:-1] & free[1:]
    band = cv.dilate(supported.astype(np.uint8), np.ones((4, 1), np.uint8))
    out = votes.copy()
    out[wall & (band == 0)] = 0
    return out


def backup(v, cost):
    return np.minimum(cv.erode(v, CARDINAL)+cost, cv.erode(v, DIAGONAL)+cost*1.414214)


def spatial_value(goal, offset, loss):
    """Static continuation beyond the learned motion forecast.

    At the grid boundary only the remaining straight-line distance is known.
    """
    xy = PATCH-offset-goal
    terminal = np.hypot(xy[..., 0], xy[..., 1])
    value = np.full_like(terminal, np.inf)
    value[[0, -1]] = terminal[[0, -1]]
    value[:, [0, -1]] = terminal[:, [0, -1]]
    np.copyto(value, terminal, where=terminal < S)
    for _ in range(len(value)):
        value = np.minimum(value, backup(value, S+loss))
    return value, terminal


class Horizon(RolloutPlanner):
    label = "Horizon "

    def __init__(self, params=None):
        super().__init__()
        self.params = weights() if params is None else np.asarray(params, np.float32)

    def decide(self, votes, camera, heading, yaw, observations, now, previous_turn=0, *,
               depth=None, progress=0., extras=None, turn_history=0.):
        wall_gain, mob_gain, wp, mp, rotation, idle, change, revisit = self.params
        if extras is not None:
            gain, rate, uncertainty_scale, radius_scale = extras[:4]
        obs = [(x+self.position[0], y+self.position[1], r) for x, y, r in observations]
        self.ids = self.tracker.update(obs, now, self.position)
        offset = self.memory.update(self.position, yaw, now, camera, surfaces(votes))
        contact = (self.memory.blocked >= .5) & (now-self.memory.seen <= 10.)
        distance = cv.distanceTransform((~contact).astype(np.uint8), cv.DIST_L2, 5)*CELL
        wall = wall_gain*(self.wall[bin_distance(distance)]/1.35)**wp
        terrain = None
        if self.memory.floor is not None:
            # Expected traversal cost relative to neutral ground. Smooth the
            # projected probabilities across the avatar footprint. Unseen
            # cells have zero adjustment, including newly rolled borders.
            observed = (now-self.memory.seen <= 6.) & ~contact
            evidence = self.memory.floor @ (extras[4:6]-1)
            terrain = cv.GaussianBlur(evidence*observed, (11, 11), 2.)
        goal_angle = np.radians(heading+yaw)
        if depth is None:
            depth = self.bearings.estimate(self.position, goal_angle)
        goal = np.array([np.sin(goal_angle), np.cos(goal_angle)], np.float32)*max(.35, depth)
        coarse = wall[::2, ::2]
        if terrain is not None:
            coarse = coarse+S*terrain[::2, ::2]
        future, terminal = spatial_value(goal, offset, coarse)
        probes = rotate(PATH, yaw)+offset
        index = (probes/CELL+CENTER).astype(np.float32)
        local = cv.remap(wall, index, None, cv.INTER_LINEAR)
        if terrain is not None:
            local += DT*cv.remap(terrain, index, None, cv.INTER_LINEAR)
        collision = cv.remap(distance, index[:, :2], None, cv.INTER_NEAREST) <= .15
        if self.tracker.tracks:
            center, uncertainty = self.tracker.predict(now, TIMES)
            later = np.zeros((len(TIMES)-H, *PATCH.shape[:2]), np.float32)
            risk = np.zeros_like(local)
            if extras is not None:
                uncertainty = uncertainty*uncertainty_scale
            for track, xy, std in zip(self.tracker.tracks, center-self.position+offset, uncertainty):
                table = mob_gain*(self.patrol[bin_sigma(std)]/1.35)**mp
                dt = np.hypot(probes[..., 0]-xy[:H, 0], probes[..., 1]-xy[:H, 1])
                collision |= dt[:, :2] <= track.radius
                scale = track.radius if extras is None else track.radius*radius_scale
                np.maximum(risk, table[np.arange(H), bin_distance(dt/scale)], out=risk)
                d = np.hypot(PATCH[..., 0]-xy[H:, 0, None, None], PATCH[..., 1]-xy[H:, 1, None, None])
                np.maximum(later, table[np.arange(H, len(TIMES))[:, None, None],
                                        bin_distance(d/scale)], out=later)
            local += risk
            # Back up one risk map per time slice to the end of the sampled paths.
            for hazard in later[::-1]:
                future = backup(future+hazard+coarse, S)
                np.copyto(future, terminal, where=terminal < S)
        continuation = cv.remap(future, index[:, -1:, :]*.5, None, cv.INTER_LINEAR)[:, 0]
        length = np.hypot(probes[..., 0]-offset[0]-goal[0], probes[..., 1]-offset[1]-goal[1])
        active = np.minimum.accumulate(np.column_stack((np.ones(len(PATH), bool), length[:, :-1] > .32)), 1)
        costs = DT+local+rotation*abs(TURN)/34.5+idle*(~MOVING)
        if revisit:
            for _, point in list(self.memory.trail)[:-1]:
                x, y = point-self.position+offset
                costs += revisit*np.exp(-((probes[..., 0]-x)**2+(probes[..., 1]-y)**2)/.25)
        loss = (costs*active).sum(1)+continuation*(length.min(1) > .32)
        loss += change*(TURN[:, 0]*previous_turn < 0)
        if self.memory.floor is not None:
            loss += extras[6]*np.maximum(0., -TURN[:, 0]*turn_history/34.5**2)
        if extras is not None:
            # Correct the continuation value using the observed progress rate.
            loss += (gain+rate*progress)*(length[:, -1]-depth)
        scores = -loss.reshape(len(YAW), -1).min(1)
        if not np.isfinite(scores).all():
            raise RuntimeError("Invalid horizon scores")
        # HUD learns from the full action set. A close approach can make
        # every stationary continuation more costly than moving away.
        if extras is not None:
            return int(scores.argmax()), np.zeros_like(WALK), scores
        # Historical controls retain their original emergency mask.
        veto = WALK & collision.any(1).reshape(len(YAW), -1).all(1)
        return int(np.where(veto, -np.inf, scores).argmax()), veto, scores
