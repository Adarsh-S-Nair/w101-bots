"""Offline curriculum of unfamiliar constrained turns. No controller sees map data."""
import argparse
import math
from multiprocessing import Pool
from pathlib import Path
import random

import numpy as np

from src.navigation.rollout import weights
from tools.evaluate_policy import run
from tools.nav_sim.world import Box, Patrol, World


def corridor(seed):
    """Random rooms connected by offset apertures and moving obstacles."""
    rng = random.Random(seed)
    width = rng.uniform(3.1, 5.6)
    count = rng.choice((2, 2, 3, 3, 4))
    sign = rng.choice((-1, 1))
    doors = []
    y = rng.uniform(2., 3.1)
    boxes = []
    for _ in range(count):
        depth = rng.uniform(.13, .53)
        end = rng.uniform(-.9, .9)
        outer = width*sign
        left, right = sorted((outer, end))
        boxes.append(Box(left, y-depth, right, y+depth, rng.uniform(.6, 2.)))
        if rng.random() < .48:
            tip = -outer+sign*rng.uniform(.3, 1.45)
            left, right = sorted((-outer, tip))
            boxes.append(Box(left, y-depth, right, y+depth, rng.uniform(.6, 2.)))
        doors.append(y)
        sign *= rng.choice((-1, -1, -1, 1))
        y += rng.uniform(2.9, 4.9)
    length = doors[-1]+rng.uniform(1.9, 3.4)
    boxes.extend([Box(-width-1, -2, -width, length+2, 2), Box(width, -2, width+1, length+2, 2),
                  Box(-width, -2, width, -1, 2), Box(-width, length+1, width, length+2, 2)])
    patrols = []
    for a, b in zip(doors, doors[1:]):
        if rng.random() < .16:
            continue
        center = (a+b)/2
        span = rng.uniform(.58, .96)*width
        path = tuple((x, center+rng.uniform(-.75, .75)) for x in (-span, 0., span, 0.))
        patrols.append(Patrol(center, span, rng.uniform(.25, .88), rng.uniform(0, span*4),
                              rng.uniform(.58, .98), path))
    start = (rng.uniform(-width+.6, width-.6), 0.)
    goal = (rng.uniform(-width+.6, width-.6), length)
    if rng.random() < .5:
        start, goal = goal, start
    yaw = math.degrees(math.atan2(goal[0]-start[0], goal[1]-start[1]))+rng.uniform(-55, 55)
    return World(start, goal, (), tuple(boxes), tuple(patrols), yaw,
                 rng.uniform(3.4, 5.9), rng.uniform(.96, 1.04))


def checkpoint(params):
    wall, patrol, _ = weights()
    return 1.35*(wall/1.35)**params[9], 1.35*(patrol/1.35)**params[10], params[:9]


def evaluate(job):
    seed, model = job
    result, turns, away, steps = run((seed, None, .035, False), rollout=True,
                                     world=corridor(seed), checkpoint=checkpoint(model))
    return ({"arrived": 4., "timeout": -1., "collision": -3., "encounter": -4.}[result]
            -.005*steps-.01*away-.004*turns)


def train(pool, output, seed, rounds, runs):
    _, _, reward = weights()
    start = np.r_[reward, 1., 1.]
    center = np.zeros(len(start))
    std = np.full_like(center, .55)
    for generation in range(rounds):
        rng = np.random.default_rng(seed+generation)
        population = np.vstack([center, rng.normal(center, std, (7, len(center)))])
        models = (start*np.exp(population)).astype(np.float32)
        jobs = [(seed+generation*runs+i, m) for m in models for i in range(runs)]
        scores = np.array(pool.map(evaluate, jobs, chunksize=2)).reshape(len(models), runs).mean(1)
        elite = population[np.argsort(-scores)[:3]]
        center = elite.mean(0)
        std = np.maximum(elite.std(0), .6*std)
        print(generation, scores.round(2), np.exp(center).round(2), flush=True)
    params = (start*np.exp(center)).astype(np.float32)
    wall, patrol, reward = checkpoint(params)
    np.savez_compressed(output, reward=reward, wall=wall, patrol=patrol)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, default=681800)
    parser.add_argument("--rounds", type=int, default=4)
    parser.add_argument("--runs", type=int, default=18)
    parser.add_argument("--workers", type=int, default=8)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if min(args.rounds, args.runs, args.workers) < 1:
        parser.error("Use positive rounds, runs and workers")
    with Pool(args.workers) as pool:
        train(pool, args.output, args.seed, args.rounds, args.runs)
