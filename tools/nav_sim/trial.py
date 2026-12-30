"""Movement experiments using the live terrain grid and patrol predictor."""
from dataclasses import dataclass
import math

import cv2 as cv
import numpy as np

from src.navigation.engine import delta
from src.navigation.local_map import CENTER, STEP, LocalMap, Patrols
from src.navigation.passage import _entry_margin
from src.navigation.terrain import BLOCKED, STREET
from .camera import render, sense
from .world import generate


DT = .3
ARRIVAL = .32
# Evaluate directions the quantized movement model can actually take.
ANGLES = np.array(sorted(math.degrees(math.atan2(x, y))
                         for x in range(-3, 4) for y in range(-3, 4)
                         if 2.8 <= math.hypot(x, y) <= 3.2))
LENGTHS = np.arange(1, 36)*STEP
X = np.sin(np.radians(ANGLES))[:, None]*LENGTHS
Y = np.cos(np.radians(ANGLES))[:, None]*LENGTHS
RAYS = tuple(CENTER+np.rint(axis/STEP).astype(int) for axis in (Y, X))


def translate(grid, dx, dy):
    """Recenter static evidence after a measured step. Never wrap map edges."""
    for array in (grid.samples, grid.votes):
        array[:] = np.roll(array, (-dy, -dx), axis=(0, 1))
        if dx > 0:
            array[:, -dx:] = 0
        elif dx < 0:
            array[:, :-dx] = 0
        if dy > 0:
            array[-dy:] = 0
        elif dy < 0:
            array[:-dy] = 0


def bearing(vector):
    return math.degrees(math.atan2(*vector))


def choose(grid, goal, yaw, patrols, now):
    """Experimental short-horizon steering. Only traverse supported ground."""
    walk, width, probabilities = grid.layers()
    blocked = cv.dilate((probabilities[:, :, BLOCKED] > .42).astype(np.uint8),
                        np.ones((5, 5), np.uint8))
    open_ray = np.logical_and.accumulate((walk & (blocked == 0))[RAYS], axis=1)
    road = probabilities[:, :, STREET][RAYS] > .5
    # Approach a crossing only if we can already see a sheltered landing.
    support = width[RAYS]
    valid = open_ray & (support >= 2) & (LENGTHS >= .5)
    progress = math.hypot(*goal)-np.hypot(goal[0]-X, goal[1]-Y)
    turn = abs((ANGLES-yaw+180) % 360-180)
    score = progress-.004*turn[:, None]-.18*road.cumsum(axis=1)*STEP
    score += .05*np.minimum(4, support)
    score[~valid] = -np.inf
    best = score.argmax(axis=1)
    ranks = score[np.arange(len(ANGLES)), best]
    # Before entering, allow time for the velocity estimate to settle.
    exposed = road[:, :3].mean() > .12
    if not exposed and any(t.count < 3 and math.hypot(t.x, t.y) < 2.8
                           for t in patrols.tracks):
        return bearing(goal), None
    for i in np.argsort(-ranks):
        if ranks[i] < -.15:
            break
        if exposed and turn[i] > 40:
            continue
        j = best[i]
        target = (float(X[i, j]), float(Y[i, j]))
        margin = _entry_margin(patrols, target, now)
        if margin > 0:
            return float(ANGLES[i]), target
    # A launch veto in the middle of a crossing can strand the wizard.
    # Compare continuing toward observed cover with remaining stationary.
    # Evaluate the same future times for every candidate, including waiting.
    if exposed and patrols.tracks:
        candidates = np.flatnonzero(open_ray[:, 5] & (turn <= 40))
        if len(candidates):
            times = np.array([DT, 2*DT, 3*DT])
            indices = (times/STEP).round().astype(int)-1
            steps = np.minimum(indices, open_ray[candidates].sum(axis=1)[:, None]-1)
            xx = np.vstack((np.zeros(3), X[candidates[:, None], steps]))
            yy = np.vstack((np.zeros(3), Y[candidates[:, None], steps]))
            margins = np.full_like(xx, np.inf)
            for t in patrols.tracks:
                px, py = t.predict(now-t.last+times)
                margins = np.minimum(margins, np.hypot(xx-px, yy-py)-t.radius)
            safety = margins.min(axis=1)+.5*margins[:, -1]
            winner = int(safety.argmax())
            if winner and safety[winner] > safety[0]+.05:
                i = candidates[winner-1]
                return float(ANGLES[i]), (X[i, 5], Y[i, 5])
    return bearing(goal), None


@dataclass
class Result:
    seed: int
    memory: bool
    outcome: str
    seconds: float
    distance: float
    direct: float
    remaining: float
    clearance: float
    stops: int
    turns: int


def run(seed, *, memory=True, noise=.035, record=None, ticks=160, layout="district"):
    world = generate(seed, layout)
    rng = np.random.default_rng(seed)
    pos, yaw = world.start, world.yaw
    grid, patrols = LocalMap(), Patrols()
    outcome, clearance, distance = "timeout", math.inf, 0.
    moving = False
    stops = turns = 0
    stationary = 0
    for tick in range(ticks):
        now = tick*DT
        ids = render(world, pos, yaw, now)
        votes, observed = sense(ids, yaw, rng, noise)
        grid.integrate(votes, -yaw, now)
        patrols.update(observed, now)
        goal = (world.goal[0]-pos[0], world.goal[1]-pos[1])
        desired, target = choose(grid, goal, yaw, patrols, now)
        if (target is None and 5 <= stationary < 15
                and all(math.hypot(t.x, t.y) > 2 for t in patrols.tracks)):
            # One stationary survey for a way around a blind corner.
            desired += 65 if stationary < 9 else -65
        correction = delta(desired-yaw)
        turn = min(40., max(-40., correction))
        advance = target is not None and abs(correction) <= 40
        if record:
            record(world, pos, yaw, now, ids, grid, target)
        yaw = delta(yaw+turn)
        turns += abs(turn) >= 20
        stops += moving and not advance
        moving = advance
        stationary = 0 if moving else stationary+1
        dx = round(math.sin(math.radians(yaw))*DT/STEP) if moving else 0
        dy = round(math.cos(math.radians(yaw))*DT/STEP) if moving else 0
        end = (pos[0]+dx*STEP, pos[1]+dy*STEP)
        gap = min(p.clearance(pos, end, now, DT) for p in world.patrols)
        clearance = min(clearance, gap)
        collision = any(box.intersects(pos, end) for box in world.boxes)
        distance += math.dist(pos, end)
        pos = end
        if gap <= 0 or collision or math.dist(pos, world.goal) <= ARRIVAL:
            outcome = "encounter" if gap <= 0 else "collision" if collision else "arrived"
            break
        if moving:
            if memory:
                translate(grid, dx, dy)
            else:
                grid = LocalMap()
            for track in patrols.tracks:
                track.x -= dx*STEP
                track.y -= dy*STEP
    if record:
        record(world, pos, yaw, now+DT, render(world, pos, yaw, now+DT), None, None)
    return Result(seed, memory, outcome, round(now+DT, 2), round(distance, 3),
                  round(math.dist(world.start, world.goal), 3),
                  round(math.dist(pos, world.goal), 3), round(clearance, 3), stops, turns)
