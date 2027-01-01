"""Closed-loop camera trials. World geometry is only used for rendering and scoring."""
import argparse
from collections import Counter
from functools import partial
import math
from multiprocessing import Pool

import numpy as np

from src.navigation.camera import FloorCamera
from src.navigation.engine import delta
from src.navigation.local_map import Patrols
from src.navigation.policy import WALK, YAW, decide
from tools.nav_sim.camera import render, sense
from tools.nav_sim.trial import ARRIVAL, DT, bearing
from tools.nav_sim.world import generate


def run(args, *, residual=None):
    seed, layout, noise, direct = args
    world = generate(seed, layout)
    pos, yaw = world.start, world.yaw
    rng = np.random.default_rng(seed+500)
    patrols = Patrols()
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
            patrols.update(observed, now)
            # The simulator tracker uses fixed axes. Only the goal bearing
            # and camera-relative patrols reach the network.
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
    parser.add_argument("--residual", type=load_residual, help="Apply an offline candidate from tools.tune_policy")
    args = parser.parse_args()
    with Pool(args.workers) as pool:
        for layout in ("crossings", "district"):
            for direct in (True, False):
                trials = [(args.seed+i, layout, args.noise, direct) for i in range(args.runs)]
                worker = partial(run, residual=args.residual)
                outcomes, reversals, away, steps = zip(*pool.map(worker, trials))
                label = "base" if args.residual is None else "candidate"
                print(layout, "arrow" if direct else label, Counter(outcomes),
                      "reversals", sum(reversals), "walking away", sum(away),
                      "steps", sum(steps), flush=True)
