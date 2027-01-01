"""Closed-loop camera trials. World geometry is only used for rendering and scoring."""
import argparse
from collections import Counter
from functools import partial
import math
from multiprocessing import Pool
import random

import numpy as np

from src.navigation.camera import FloorCamera
from src.navigation.engine import delta
from src.navigation.local_map import Patrols
from src.navigation.policy import WALK, YAW, decide
from src.navigation.temporal import Planner
from tools.nav_sim.camera import render, sense
from tools.nav_sim.trial import ARRIVAL, DT, bearing
from tools.nav_sim.world import Box, Patrol, World, generate


def slalom(seed):
    """Evaluation only. Alternating blind corners with diagonal crossings."""
    rng = random.Random(seed)
    boxes = [Box(-5.8, -2, -4.8, 14, 1.6), Box(4.8, -2, 5.8, 14, 1.6),
             Box(-4.8, -2, 4.8, -1, 1.6), Box(-4.8, 13, 4.8, 14, 1.6)]
    sign = rng.choice((-1, 1))
    for y in (2.5, 6., 9.5):
        left, right = sorted((sign*4.8, -sign*rng.uniform(-.55, .85)))
        boxes.append(Box(left, y-.28, right, y+.28, rng.uniform(.7, 1.6)))
        sign *= -1
    patrols = []
    for y in (4.25, 7.75):
        slope = rng.uniform(.35, .95)*rng.choice((-1, 1))
        route = ((-3.8, y+slope), (3.8, y-slope))
        patrols.append(Patrol(y, 3.8, rng.uniform(.3, .89), rng.uniform(0, 15),
                              rng.uniform(.65, .96), route))
    return World((rng.uniform(-3, 3), 0.), (rng.uniform(-3, 3), 12.), (),
                 tuple(boxes), tuple(patrols), rng.uniform(-55, 55),
                 rng.uniform(3.4, 5.6), rng.uniform(.965, 1.035))


def run(args, *, residual=None, temporal=False):
    seed, layout, noise, direct = args
    world = slalom(seed) if layout == "slalom" else generate(seed, layout)
    pos, yaw = world.start, world.yaw
    rng = np.random.default_rng(seed+500)
    patrols = Patrols()
    planner = Planner() if temporal and not direct else None
    previous = reversals = away = 0
    for tick in range(140):
        now = tick*DT
        goal = bearing(np.subtract(world.goal, pos))
        heading = delta(goal-yaw)
        if direct:
            turn, walk = heading, abs(heading) < 120
        else:
            ids = render(world, pos, yaw, now)
            votes, observed = sense(ids, yaw, rng, noise)
            if planner:
                action, _, _ = planner.decide(votes, FloorCamera(), heading, yaw, observed, now, previous)
            else:
                patrols.update(observed, now)
                action, _, _ = decide(votes, FloorCamera(), heading, patrols.tracks, now,
                                      track_heading=-yaw, previous_turn=previous, residual=residual)
            turn, walk = YAW[action], WALK[action]
        reversals += int(previous*turn < 0)
        away += int(walk and abs(heading) > 90)
        turn = float(np.clip(turn, -115*DT, 115*DT))
        previous = turn
        theta = math.radians(yaw+turn/2)
        yaw = delta(yaw+turn)
        dx, dy = (DT*math.sin(theta), DT*math.cos(theta)) if walk else (0., 0.)
        end = pos[0]+dx, pos[1]+dy
        if any(p.clearance(pos, end, now, DT) <= 0 for p in world.patrols):
            return "encounter", reversals, away, tick+1
        if any(box.intersects(pos, end) for box in world.boxes):
            return "collision", reversals, away, tick+1
        if math.dist(end, world.goal) <= ARRIVAL:
            return "arrived", reversals, away, tick+1
        for track in patrols.tracks:
            track.x -= dx
            track.y -= dy
        if planner:
            planner.position += (dx, dy)
        pos = end
    return "timeout", reversals, away, tick+1


def load_residual(path):
    with np.load(path, allow_pickle=False) as data:
        residual = data["residual"]
    if residual.shape != (5,) or not np.isfinite(residual).all():
        raise ValueError("Invalid policy correction")
    return residual


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runs", type=int, default=50)
    parser.add_argument("--seed", type=int, default=8000)
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--noise", type=float, default=.035)
    parser.add_argument("--layouts", nargs="+", choices=("crossings", "district", "slalom"),
                        default=("crossings", "district"))
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--residual", type=load_residual, help="Apply an offline candidate from tools.tune_policy")
    mode.add_argument("--temporal", action="store_true", help="Evaluate the temporal planner")
    args = parser.parse_args()
    with Pool(args.workers) as pool:
        for layout in args.layouts:
            for direct in (True, False):
                trials = [(args.seed+i, layout, args.noise, direct) for i in range(args.runs)]
                worker = partial(run, residual=args.residual, temporal=args.temporal)
                outcomes, reversals, away, steps = zip(*pool.map(worker, trials))
                label = "base" if args.residual is None else "candidate"
                if args.temporal:
                    label = "temporal"
                print(layout, "arrow" if direct else label, Counter(outcomes),
                      "reversals", sum(reversals), "walking away", sum(away),
                      "steps", sum(steps), flush=True)
