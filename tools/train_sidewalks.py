"""Fit relative floor costs and turn smoothness on simulated journeys."""
import argparse
from collections import Counter
from dataclasses import dataclass
import math
from multiprocessing import Pool
from pathlib import Path
import random

import numpy as np

from src.navigation.hud import BASE, MODEL, weights
from src.navigation.terrain import PATH, STREET
from tools.evaluate_policy import run
from tools.nav_sim.world import Box, Patrol, World, generate
from tools.train_detours import corridor


@dataclass(frozen=True)
class Avenue:
    width: float
    offset: float
    bend: float
    frequency: float
    phase: float

    def center(self, y):
        return self.offset+self.bend*np.sin(self.frequency*y+self.phase)

    def edge(self, x, y):
        return np.abs(x-self.center(y))-self.width


def street_world(seed):
    """Different widths, bends, travel directions, obstacles and patrol trajectories."""
    rng = random.Random(seed)
    length = rng.uniform(8., 14.)
    street = Avenue(rng.uniform(.95, 2.2), rng.uniform(-.5, .5), rng.uniform(-1.2, 1.2),
                    rng.uniform(.18, .72), rng.uniform(0, math.tau))
    w = street.width+abs(street.offset)+abs(street.bend)+rng.uniform(1.05, 2.)
    boxes = [Box(-w-1, -1, -w, length+1, 2.), Box(w, -1, w+1, length+1, 2.)]
    for _ in range(rng.randint(0, 3)):
        y = rng.uniform(1.7, length-1.7)
        x = street.center(y)+rng.uniform(-w, w)
        r = rng.uniform(.1, .6)
        boxes.append(Box(x-r, y-r, x+r, y+r, rng.uniform(.6, 2.)))
    patrols = []
    for _ in range(rng.randint(1, 5)):
        lane = rng.uniform(-.95, .95)*street.width
        route = tuple((street.center(y)+lane+rng.uniform(-.35, .35), y)
                      for y in np.linspace(1.6, length-1.6, 6))
        if rng.random() < .5:
            route = route[::-1]
        patrols.append(Patrol(0., 0., rng.uniform(.24, .86), rng.uniform(0., length),
                              rng.uniform(.65, .97), route))

    def endpoint(y):
        side = rng.choice((-1, 1))
        offset = street.width+rng.uniform(.1, 1.) if rng.random() < .74 else rng.uniform(0, street.width)
        return street.center(y)+side*offset, y

    start, goal = endpoint(0), endpoint(length)
    if rng.random() < .5:
        start, goal = goal, start
    yaw = math.degrees(math.atan2(goal[0]-start[0], goal[1]-start[1]))+rng.uniform(-70, 70)
    return World(start, goal, (), tuple(boxes), tuple(patrols), yaw,
                 rng.uniform(3.5, 5.9), rng.uniform(.96, 1.04), street)


def episode(job):
    seed, params, layout = job
    if layout:
        world = generate(seed, layout)
        noise = .035
    else:
        world = corridor(seed) if seed % 5 == 0 else street_world(seed)
        noise = random.Random(seed+73).uniform(.015, .065)
    trace = []
    result, reversals, away, steps = run((seed, None, noise, False), hud=params, world=world, trace=trace)
    points = np.array([p for p, _, _ in trace])
    ground = world.floor(points[:, 0], points[:, 1])
    turns = [np.sign(t) for _, t, _ in trace if t]
    switches = sum(a != b for a, b in zip(turns, turns[1:]))
    return (result, steps, int((ground == STREET).sum()), int((ground == PATH).sum()),
            switches, reversals, away)


def utility(sample):
    outcome, steps, road, path, switches, reversals, away = sample
    # End-to-end preferences only. No steering labels or chosen side.
    score = {"arrived": 6., "timeout": -1., "collision": -4., "encounter": -6.}[outcome]
    return score-.048*steps-.04*road+.038*path-.08*switches-.04*reversals-.035*away


def train(pool, seed, rounds, runs, output):
    rng = np.random.default_rng(seed)
    base = weights(BASE)
    # Start with equal cost for grass, street and path. Learn the last
    # turn's influence and longer-term reversal cost jointly with terrain.
    mean = np.log([base[4], base[6], 1., 1., .12])
    spread = np.array([.7, .9, .82, .45, 1.])

    def decode(x):
        params = np.r_[base, np.ones(3)].astype(np.float32)
        params[[4, 6, 12, 13, 14]] = np.exp(x)
        return params

    for k in range(rounds):
        population = np.vstack([mean, rng.normal(mean, spread, (7, len(mean)))])
        models = [decode(x) for x in population]
        results = pool.map(episode, [(seed+k*runs+j, m, None) for m in models for j in range(runs)],
                           chunksize=2)
        scores = np.array(list(map(utility, results))).reshape(len(models), runs).mean(1)
        elite = population[np.argsort(-scores)[:3]]
        mean = elite.mean(0)
        spread = np.maximum(elite.std(0), spread*.72)
        print(k, scores.round(2), np.exp(mean).round(3), flush=True)
    np.savez_compressed(output, params=decode(mean))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, default=5420000)
    parser.add_argument("--workers", type=int, default=7)
    parser.add_argument("--runs", type=int, default=24)
    parser.add_argument("--rounds", type=int, default=5)
    parser.add_argument("--output", type=Path, default=MODEL)
    parser.add_argument("--compare", choices=("district", "crossings"))
    args = parser.parse_args()
    if min(args.runs, args.rounds, args.workers) < 1:
        parser.error("Use positive runs, rounds and workers")
    with Pool(args.workers) as pool:
        if args.compare:
            for file in (BASE, args.output):
                rows = pool.map(episode, [(args.seed+i, weights(file), args.compare)
                                          for i in range(args.runs)])
                print(file.name, Counter(r[0] for r in rows),
                      "steps, street, path, switches, reversals, away",
                      np.sum([r[1:] for r in rows], axis=0), flush=True)
        else:
            train(pool, args.seed, args.rounds, args.runs, args.output)
