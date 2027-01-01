"""Cross-entropy policy search on new procedurally generated camera episodes."""
import argparse
from collections import Counter
from multiprocessing import Pool
from pathlib import Path
import random

import numpy as np

from src.navigation.rollout import weights
from tools.evaluate_policy import run
from tools.nav_sim.world import Box, Patrol, World


def training_world(seed, dense=False, crowded=False):
    rng = random.Random(seed)
    length = rng.uniform(7, 13)
    width = rng.uniform(3, 5.6)
    rows = rng.randint(1, 3)
    if crowded:
        rows = rng.randint(2, 4)
        length = (rows+1)*rng.uniform(2.7, 3.8)
        width = rng.uniform(3.1, 4.8)
    boxes = [Box(-width-1, -2, -width, length+2, 2), Box(width, -2, width+1, length+2, 2),
             Box(-width, -2, width, -1, 2), Box(-width, length+1, width, length+2, 2)]
    patrols = []
    for j in range(rows):
        y = (j+1)*length/(rows+1)
        x = rng.uniform(-width, width)
        side = rng.choice((-1, 1))
        w = rng.uniform(.15, width*.79)
        dy = rng.uniform(.08, .46)
        x = side*width if rng.random() < .5 else x
        if crowded:
            x = rng.uniform(-width, width)
            w = rng.uniform(.32, .78)*width
        boxes.append(Box(x-w, y-dy, x+w, y+dy, rng.uniform(.38, 2)))
    for j in rng.sample(range(rows+1), rng.randint(1, rows+1)):
        y = (j+.5)*length/(rows+1)
        span = rng.uniform(.54, .93)*width
        slope = rng.uniform(-.48, .48)
        route = ((-span, y-slope), (span, y+slope))
        patrols.append(Patrol(y, span, rng.uniform(.22, 1.02), rng.uniform(0, 4*span),
                              rng.uniform(.64, .98), route))
    if dense:
        # Random isolated pillars and diagonal or looping
        # patrols. Resample the whole environment for each new episode.
        for i in range(rows):
            y = (i+1)*length/(rows+1)
            x = rng.uniform(-width+.45, width-.45)
            half = rng.uniform(.10, .42)
            boxes.append(Box(x-half, y-half, x+half, y+half, rng.uniform(.6, 1.9)))
        for j in range(rng.randint(0, 2)):
            y = (j+.5)*length/2
            span = rng.uniform(1.1, width-.5)
            route = ((-span, y), (0., y+.8), (span, y), (0., y-.8))
            patrols.append(Patrol(y, span, rng.uniform(.28, .72), rng.uniform(0, 4*span),
                                  rng.uniform(.62, .91), route))
    start = (rng.uniform(-width+.7, width-.7), 0.)
    goal = (rng.uniform(-width+.7, width-.7), length)
    return World(start, goal, (), tuple(boxes), tuple(patrols), rng.uniform(-80, 80),
                 rng.uniform(3.6, 5.8), rng.uniform(.96, 1.04))


def episode(job):
    seed, coefficients, dense, crowded = job
    noise = random.Random(seed+600).uniform(.01, .08)
    return run((seed, None, noise, False), rollout=True, world=training_world(seed, dense, crowded), extended=crowded,
               coefficients=coefficients)


def utility(result):
    status, reversals, away, steps = result
    value = {"arrived": 3., "collision": -2., "encounter": -3., "timeout": -1.}[status]
    return value-.003*steps-.006*away-.008*reversals


def train(pool, seed, runs, rounds, output, dense=False, crowded=False):
    wall, patrol, start = weights()
    rng = np.random.default_rng(seed)
    # Optimize the relative scale of each predicted utility. Each generation
    # shares camera seeds across candidates and draws entirely new episodes.
    center = np.zeros(len(start))
    std = np.ones_like(center)*(.55 if dense else .9)
    if crowded:
        std.fill(.65)
    for generation in range(rounds):
        samples = np.vstack((center, rng.normal(center, std, (9, len(center)))))
        models = (start*np.exp(samples)).astype(np.float32)
        jobs = [(seed+generation*runs+i, model, dense, crowded) for model in models for i in range(runs)]
        results = pool.map(episode, jobs, chunksize=2)
        scores = np.array(list(map(utility, results))).reshape(len(models), runs).mean(1)
        if dense:
            effort = np.array([.018*rev+.016*away for _, rev, away, _ in results])
            scores -= effort.reshape(len(models), runs).mean(1)
        if crowded:
            effort = np.array([.004*rev+.053*away+.005*steps for _, rev, away, steps in results])
            scores -= effort.reshape(len(models), runs).mean(1)
        elite = samples[np.argsort(-scores)[:3]]
        center = elite.mean(0)
        std = np.maximum(elite.std(0), std*.62)
        i = scores.argmax()
        print(generation, scores.round(2), Counter(r[0] for r in results[i*runs:(i+1)*runs]),
              (start*np.exp(center)).round(3), flush=True)
    reward = (start*np.exp(center)).astype(np.float32)
    np.savez_compressed(output, wall=wall, patrol=patrol, reward=reward)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, default=520100)
    parser.add_argument("--rounds", type=int, default=4)
    parser.add_argument("--runs", type=int, default=18)
    parser.add_argument("--workers", type=int, default=7)
    parser.add_argument("--output", type=Path, required=True)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--dense", action="store_true")
    mode.add_argument("--crowded", action="store_true")
    args = parser.parse_args()
    if min(args.rounds, args.runs, args.workers) < 1:
        parser.error("Use positive rounds, runs and workers")
    with Pool(args.workers) as pool:
        train(pool, args.seed, args.runs, args.rounds, args.output, args.dense, args.crowded)
