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
from src.navigation.horizon import MODEL as HORIZON_MODEL, Horizon, weights as horizon_weights
from src.navigation.hud import MODEL as HUD_MODEL, HudPlanner, UNITS, weights as hud_weights
from src.navigation.local_map import Patrols
from src.navigation.policy import WALK, YAW, decide
from src.navigation.temporal import Planner
from src.navigation.rollout import RolloutPlanner, weights as rollout_weights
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


def gallery(seed):
    """Held-out east/west hall with islands and patrols following perimeter loops."""
    rng = random.Random(seed)
    side = rng.uniform(4.3, 5.4)
    boxes = [Box(-8, -side-1, 8, -side, 2), Box(-8, side, 8, side+1, 2),
             Box(-8, -side, -7, side, 2), Box(7, -side, 8, side, 2)]
    patrols = []
    for x in (-2.7, 2.7):
        y = rng.uniform(-1.4, 1.4)
        w, h = rng.uniform(.4, 1.), rng.uniform(.6, 1.3)
        boxes.append(Box(x-w, y-h, x+w, y+h, rng.uniform(1., 2.)))
        route = ((x-w-1, y), (x-w, y-h-1), (x+w, y-h-1), (x+w+1, y),
                 (x+w, y+h+1), (x-w, y+h+1))
        if rng.random() < .5:
            route = route[::-1]
        patrols.append(Patrol(y, w, rng.uniform(.34, .85), rng.uniform(0, 13),
                              rng.uniform(.67, .94), route))
    sign = rng.choice((-1, 1))
    start = (-sign*5.9, rng.uniform(-3, 3))
    goal = (sign*5.9, rng.uniform(-3, 3))
    return World(start, goal, (), tuple(boxes), tuple(patrols), sign*90+rng.uniform(-60, 60),
                 rng.uniform(3.5, 5.7), rng.uniform(.965, 1.035))


class HudSensor:
    """Synthetic front end. Only quantized readings cross into the controller."""
    def __init__(self, seed):
        self.rng = np.random.default_rng(seed+317)
        self.pending = None
        self.next_read = 0.
        self.scale = self.rng.uniform(.94, 1.06)
        self.stride = self.rng.uniform(.96, 1.04)

    def sample(self, now, heading, distance, moving, noise):
        reading, self.pending = self.pending, None
        if now >= self.next_read:
            self.next_read = now+.75
            if self.rng.random() >= noise:
                self.pending = now, round(distance*UNITS*self.scale+self.rng.normal(0, 6*noise))
        bearing_read = delta(round(heading+self.rng.normal(0, 28*noise)))
        flow = max(0., DT*self.stride+self.rng.normal(0, .52*noise)) if moving else 0.
        return bearing_read, flow, reading


def run(args, *, residual=None, temporal=False, rollout=False, world=None,
        coefficients=None, extended=True, checkpoint=None, horizon=None, hud=None, trace=None):
    seed, layout, noise, direct = args
    if world is None:
        custom = {"slalom": slalom, "gallery": gallery}
        world = custom[layout](seed) if layout in custom else generate(seed, layout)
    pos, yaw = world.start, world.yaw
    rng = np.random.default_rng(seed+500)
    patrols = Patrols()
    planner = None
    if not direct and hud is not None:
        if len(hud) >= 23:
            raise ValueError("The live checkpoint requires variable timing. Use tools.train_live --evaluate.")
        planner = HudPlanner(hud)
        sensor = HudSensor(seed)
        walk = False
    elif not direct and horizon is not None:
        planner = Horizon(horizon)
    elif not direct and (temporal or rollout):
        planner = RolloutPlanner(extended=extended) if rollout else Planner()
        if rollout and checkpoint is not None:
            planner.wall, planner.patrol, planner.reward = checkpoint
        if rollout and coefficients is not None:
            planner.reward = coefficients
    previous = reversals = away = 0
    for tick in range(140):
        now = tick*DT
        goal = bearing(np.subtract(world.goal, pos))
        heading = delta(goal-yaw)
        if direct:
            turn, walk = heading, abs(heading) < 120
        else:
            ids = render(world, pos, yaw, now)
            votes, observed = sense(ids, 0. if hud is not None else yaw, rng, noise)
            if hud is not None:
                angle, travel, reading = sensor.sample(now, heading, math.dist(world.goal, pos), walk, noise)
                action, _, _ = planner.observe(votes, FloorCamera(), angle, observed, now, previous,
                                               travel, reading)
            elif planner:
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
        if trace is not None:
            trace.append((end, turn, walk))
        if any(p.clearance(pos, end, now, DT) <= 0 for p in world.patrols):
            return "encounter", reversals, away, tick+1
        if any(box.intersects(pos, end) for box in world.boxes):
            return "collision", reversals, away, tick+1
        if math.dist(end, world.goal) <= ARRIVAL:
            return "arrived", reversals, away, tick+1
        for track in patrols.tracks:
            track.x -= dx
            track.y -= dy
        if planner and hud is None:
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
    parser.add_argument("--layouts", nargs="+", choices=("crossings", "district", "slalom", "gallery"),
                        default=("crossings", "district"))
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--residual", type=load_residual, help="Apply an offline candidate from tools.tune_policy")
    mode.add_argument("--temporal", action="store_true", help="Evaluate the temporal planner")
    mode.add_argument("--rollout", action="store_true", help="Evaluate learned step risks and returns")
    mode.add_argument("--horizon", nargs="?", const=str(HORIZON_MODEL), type=horizon_weights,
                      help="Evaluate the time-dependent planner, optionally with an alternate npz")
    mode.add_argument("--hud", nargs="?", const=str(HUD_MODEL), type=hud_weights,
                      help="Use delayed distance, arrow bearing and estimated motion")
    mode.add_argument("--checkpoint", type=rollout_weights, help="Evaluate a candidate rollout npz")
    args = parser.parse_args()
    with Pool(args.workers) as pool:
        for layout in args.layouts:
            for direct in (True, False):
                trials = [(args.seed+i, layout, args.noise, direct) for i in range(args.runs)]
                rollout = args.rollout or args.checkpoint is not None
                worker = partial(run, residual=args.residual, temporal=args.temporal,
                                 rollout=rollout, checkpoint=args.checkpoint, horizon=args.horizon, hud=args.hud)
                outcomes, reversals, away, steps = zip(*pool.map(worker, trials))
                label = "base" if args.residual is None else "candidate"
                if args.temporal:
                    label = "temporal"
                if rollout:
                    label = "rollout"
                if args.horizon is not None:
                    label = "horizon"
                if args.hud is not None:
                    label = "hud"
                print(layout, "arrow" if direct else label, Counter(outcomes),
                      "reversals", sum(reversals), "walking away", sum(away),
                      "steps", sum(steps), flush=True)
