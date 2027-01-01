"""Model-predictive control with offline learned per-step values. No game input."""
from collections import deque
from functools import lru_cache

import cv2 as cv
import numpy as np

from src.navigation.policy import WALK, YAW
from src.navigation.temporal import (CELL, CENTER, DT, GRID, HISTORY, TIMES, WEIGHTS, Planner,
                                     rotate)

MODEL = WEIGHTS.with_name("rollout.npz")
COVERAGE = WEIGHTS.with_name("coverage.npz")
RESOLUTION = 40
DEPTH = 100
SPREAD = 24


def trajectories():
    """Reachable camera-relative paths. Every control gets the same continuations."""
    first, mid, last, duration = np.indices((len(YAW), 9, 5, 2)).reshape(4, -1)
    initial = np.clip(YAW[first], -115*DT, 115*DT)
    second = initial + np.linspace(-120, 120, 9)[mid]
    third = second + np.linspace(-100, 100, 5)[last]
    angle = np.zeros(len(first))
    steps, turns = [], []
    for t in range(len(TIMES)):
        target = initial if t == 0 else np.where(t < 6+duration*3, second, third)
        turn = (target-angle).clip(-115*DT, 115*DT)
        direction = np.radians(angle+turn/2)
        moving = WALK[first] | (t >= 1+duration*2)
        steps.append(np.stack((np.sin(direction), np.cos(direction)), axis=1)*DT*moving[:, None])
        turns.append(turn)
        angle += turn
    return (np.stack(steps, axis=1).astype(np.float32),
            np.stack(turns, axis=1).astype(np.float32), first)


STEPS, TURNS, FIRST = trajectories()
PATHS = STEPS.cumsum(1)
SHAPE = PATHS.shape[:2]
SPEED = np.linalg.norm(STEPS, axis=-1)
DISCOUNT = np.exp(-.32*TIMES)


@lru_cache(maxsize=2)
def weights(path=MODEL):
    with np.load(path, allow_pickle=False) as data:
        params = tuple(data[key] for key in ("wall", "patrol", "reward"))
    for table, shape in zip(params, ((DEPTH,), (SPREAD, DEPTH), (9,))):
        if table.shape != shape or not np.isfinite(table).all():
            raise ValueError("Invalid rollout model")
    return params


@lru_cache(maxsize=1)
def coverage():
    with np.load(COVERAGE, allow_pickle=False) as data:
        params = tuple(data["motion"+str(i)] for i in range(6))
    dims = (4*HISTORY+1, 64, 48, 3)
    for i, (a, b) in enumerate(zip(dims, dims[1:])):
        if params[2*i].shape != (a, b) or params[2*i+1].shape != (b,):
            raise ValueError("Invalid forecast shape")
    if not all(np.isfinite(p).all() for p in params):
        raise ValueError("Invalid forecast weights")
    return params


def bin_distance(distance):
    return np.rint(np.clip(distance, 0, (DEPTH-1)/RESOLUTION)*RESOLUTION).astype(np.int32)


def bin_sigma(sigma):
    return np.clip(np.rint(sigma*20), 0, SPREAD-1).astype(np.int32)


CARDINAL = cv.getStructuringElement(cv.MORPH_CROSS, (3, 3))
DIAGONAL = np.maximum(np.eye(3, dtype=np.uint8), np.eye(3, dtype=np.uint8)[::-1])


def cost_to_go(distance, wall, offset, goal, grid):
    """Bellman backups on local camera evidence, with the learned wall loss.

    The grid provides a continuation value, never an action. The boundary
    condition outside the observed patch is unobstructed distance to goal.
    """
    step = 2*CELL
    xy = GRID[::2, ::2]-offset-goal
    terminal = np.hypot(xy[..., 0], xy[..., 1])
    # Use ground contact evidence rather than extruding a wall's apparent
    # height through all the space behind it.
    risk = wall[bin_distance(distance[::2, ::2])]
    loss = step*(1+3*risk)
    val = np.full_like(terminal, np.inf)
    val[[0, -1]] = terminal[[0, -1]]
    val[:, [0, -1]] = terminal[:, [0, -1]]
    np.copyto(val, terminal, where=terminal < step)
    for _ in range(len(val)):
        cardinal = cv.erode(val, CARDINAL)+loss
        diagonal = cv.erode(val, DIAGONAL)+loss*1.414214
        np.minimum(val, np.minimum(cardinal, diagonal), out=val)
    samples = cv.remap(val, (grid*.5).astype(np.float32), None, cv.INTER_LINEAR)
    current = cv.remap(val, (offset/CELL+CENTER).reshape(1, 1, 2).astype(np.float32)*.5,
                       None, cv.INTER_LINEAR)[0, 0]
    # Distance earned cannot exceed actual displacement, even where the
    # potential changes abruptly across an obstacle.
    return np.minimum(-np.diff(samples, axis=1, prepend=current), SPEED)


def features(paths, goal, turns, previous, visits, walls, patrols, progress=None):
    """Same discounted basis at training time and in the camera loop."""
    reverse = turns[:, 0]*previous < 0
    stationary = (paths[:, 0] == 0).all(1) & (turns[:, 0] == 0)
    remaining = goal-paths
    distance = np.hypot(remaining[..., 0], remaining[..., 1])
    start = np.broadcast_to(np.linalg.norm(goal, axis=-1), distance[:, :1].shape)
    if progress is None:
        progress = -np.diff(distance, axis=1, prepend=start)
    # Absorbing goal in the rollout objective. Only the real arrival
    # detector in the caller can end an episode.
    active = np.minimum.accumulate(np.hstack((np.ones_like(start), distance[:, :-1] > .32)), axis=1)
    weight = active*DISCOUNT
    angle = np.radians(turns.cumsum(1))
    facing = (np.sin(angle)*remaining[..., 0]+np.cos(angle)*remaining[..., 1])/distance.clip(.01)
    return np.stack(((progress*weight).sum(1), (abs(turns)*weight).sum(1)/90,
                     reverse, (visits*weight).sum(1), (walls*weight).max(1),
                     (patrols*weight).max(1), (facing*weight).sum(1), weight.sum(1), stationary), axis=1).astype(np.float32)


class BearingHistory:
    """Least-squares range from lines of sight in the local odometry frame."""
    def __init__(self):
        self.samples = deque(maxlen=36)

    def estimate(self, position, angle):
        direction = np.array([np.sin(angle), np.cos(angle)])
        normal = np.array([direction[1], -direction[0]])
        self.samples.append((*normal, normal @ position))
        m = np.array(self.samples)
        a = m[:, :2] @ direction
        b = m[:, 2]-m[:, :2] @ position
        # Weak far-field prior for straight travel with no parallax.
        return (a @ b+.002)/(a @ a+.0002)


class RolloutPlanner(Planner):
    label = "Rollout "

    def __init__(self, *, extended=True):
        super().__init__()
        if extended:
            self.tracker.projection = coverage()
            self.tracker.lifetime = 3.3
        self.wall, self.patrol, self.reward = weights()
        self.bearings = BearingHistory()

    def decide(self, votes, camera, heading, yaw, observations, now, previous_turn=0):
        obs = [(x+self.position[0], y+self.position[1], r) for x, y, r in observations]
        self.ids = self.tracker.update(obs, now, self.position)
        offset = self.memory.update(self.position, yaw, now, camera, votes)
        known = now-self.memory.seen <= 6
        occupancy = np.where(known, self.memory.blocked, 0)
        distance = cv.distanceTransform((occupancy < .5).astype(np.uint8), cv.DIST_L2, 5)*CELL
        probes = (rotate(PATHS, yaw)+offset)/CELL
        grid = np.rint(probes).astype(np.int32)+CENTER
        index = grid[..., 1], grid[..., 0]
        walls = self.wall[bin_distance(distance[index])]
        history = np.ones(GRID.shape[:2], np.uint8)
        for _, position in list(self.memory.trail)[:-1]:
            x, y = np.rint(position/CELL).astype(int)-self.memory.center+CENTER
            if 0 <= x < len(GRID) and 0 <= y < len(GRID):
                history[y, x] = 0
        trail = cv.distanceTransform(history, cv.DIST_L2, 5)*CELL
        visits = np.exp(-np.minimum(trail[index], 10)**2/.32)
        risks = np.zeros(SHAPE, np.float32)
        gap = np.full(SHAPE, np.inf, np.float32)
        if self.tracker.tracks:
            centers, sigma = self.tracker.predict(now, TIMES)
            for track, xy, std in zip(self.tracker.tracks, rotate(centers-self.position, -yaw), sigma):
                d = np.hypot(PATHS[..., 0]-xy[:, 0], PATHS[..., 1]-xy[:, 1])
                np.minimum(gap, d-track.radius, out=gap)
                risk = self.patrol[bin_sigma(std), bin_distance(d/track.radius)]
                np.maximum(risks, risk, out=risks)
        angle = np.radians(heading)
        depth = self.bearings.estimate(self.position, np.radians(heading+yaw))
        goal = np.array([np.sin(angle), np.cos(angle)], np.float32)[None, None]*max(.35, depth)
        free = (known & (occupancy < .5)).astype(np.uint8)
        edge = (occupancy >= .5) & (cv.dilate(free, np.ones((5, 5), np.uint8)) > 0)
        surface = cv.distanceTransform((~edge).astype(np.uint8), cv.DIST_L2, 5)*CELL
        progress = cost_to_go(surface, self.wall, offset, rotate(goal[0, 0], yaw), probes+CENTER)
        x = features(PATHS, goal, TURNS, previous_turn, visits, walls, risks, progress)
        values = x @ self.reward
        scores = values.reshape(len(YAW), -1).max(1)
        if not np.isfinite(scores).all():
            raise RuntimeError("Invalid learned rollout scores")
        # Separate emergency guard. All continuations of a control must be
        # unsafe to exclude it. It never picks the direction of a detour.
        contact = (gap[:, :2] <= 0) | (distance[index][:, :2] <= .15)
        veto = WALK & contact.any(1).reshape(len(YAW), -1).all(1)
        return int(np.where(veto, -np.inf, scores).argmax()), veto, scores
