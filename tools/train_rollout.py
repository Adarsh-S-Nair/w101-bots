"""Fit contact risk and trajectory returns on synthetic scenes without map access."""
import argparse
from pathlib import Path

import cv2 as cv
import numpy as np

from src.navigation.rollout import (DEPTH, DISCOUNT, MODEL, PATHS, SPREAD, TIMES, TURNS,
                                    bin_distance, bin_sigma, features)
from src.navigation.temporal import forecast, weights
from tools.train_temporal import motion_data


def sample(rng, n):
    history, position = motion_data(rng, n, straight=rng.random() < .45)
    age = rng.uniform(0, 2.4, (n, 1))*rng.choice([0, 1], (n, 1), p=[.75, .25])
    t = (TIMES+age).astype(np.float32)
    mean, sigma = forecast(history, t, weights()[0])
    # Position relative to the forecast at a random point in the trajectory.
    direction = rng.uniform(-np.pi, np.pi, (n, 1))
    unit = np.stack((np.cos(direction), np.sin(direction)), axis=-1)
    delta = unit*rng.uniform(0, 3.6, (n, 1, 1))
    ids = rng.integers(len(PATHS), size=n)
    paths = PATHS[ids]
    i = np.arange(n)
    j = rng.integers(len(TIMES), size=n)
    offset = delta+(paths[i, j]-mean[i, j])[:, None]
    estimated = np.linalg.norm(paths-offset-mean, axis=-1)
    actual = np.linalg.norm(paths-offset-position(t), axis=-1)
    radius = rng.uniform(.7, 1.15, (n, 1))
    return ids, bin_distance(estimated/1.03), bin_sigma(sigma), actual-radius


def contact_cost(gap):
    return (gap <= 0).astype(float)+.35*np.clip(1-gap/.42, 0, 1)


def regress(count, total):
    """Kernel regression with weighted isotonic pooling along the distance axis."""
    mass, value = (cv.GaussianBlur(a, (7, 5), 1.15) for a in (count, total))
    result = np.zeros_like(mass)
    for row, (w, y) in enumerate(zip(mass, value)):
        blocks = []
        for weight, label in zip(w, y):
            blocks.append((label, weight+1e-6, 1))
            while len(blocks) > 1 and blocks[-2][0]*blocks[-1][1] < blocks[-1][0]*blocks[-2][1]:
                right, left = blocks.pop(), blocks.pop()
                blocks.append(tuple(a+b for a, b in zip(left, right)))
        result[row] = np.repeat([v/w for v, w, _ in blocks], [n for _, _, n in blocks])
    return result.astype(np.float32)


def train(seed, output):
    rng = np.random.default_rng(seed)
    count = np.zeros((SPREAD, DEPTH))
    total = np.zeros_like(count)
    for _ in range(64):
        _, dist, std, gap = sample(rng, 4096)
        np.add.at(count, (std, dist), 1.)
        np.add.at(total, (std, dist), contact_cost(gap))
    patrol = regress(count, total)
    d = rng.uniform(-.6, 3., 500000)
    sensed = bin_distance(d+rng.normal(.045, .09, d.shape))
    cost = contact_cost(d-rng.uniform(.08, .18, len(d)))
    wall = regress(np.bincount(sensed)[None].astype(float), np.bincount(sensed, weights=cost)[None])[0]
    # Independent rollouts. The fit learns how much the forecasts matter
    # relative to goal progress, turn effort and local memory.
    batches = [returns(rng, wall, patrol, 4096) for _ in range(96)]
    x, y = (np.concatenate(part).astype(float) for part in zip(*batches))
    coeff = np.linalg.lstsq(x-x.mean(0), y-y.mean(), rcond=None)[0]
    print(len(x), "rollouts, coefficients", coeff)
    np.savez_compressed(output, wall=wall, patrol=patrol, reward=coeff.astype(np.float32))


def returns(rng, wall, patrol, n):
    ids, dist, std, gap = sample(rng, n)
    paths, turns = PATHS[ids], TURNS[ids]
    angle = rng.uniform(-np.pi, np.pi, (n, 1))
    direction = np.stack((np.sin(angle), np.cos(angle)), axis=-1)
    goal = direction*rng.uniform(.4, 12., (n, 1, 1))
    remaining = np.linalg.norm(goal-paths, axis=-1)
    earned = -np.diff(remaining, prepend=np.linalg.norm(goal, axis=-1), axis=1)
    previous = rng.integers(-1, 2, n)
    clearance = np.full(dist.shape, 5.)
    for _ in range(5):
        center = rng.uniform(-5, 5, (n, 1, 2))
        half = rng.uniform(.05, 1.6, (n, 1, 2))
        side = np.abs(paths-center)-half
        edge = np.linalg.norm(side.clip(0), axis=-1)+side.max(-1).clip(max=0)
        np.minimum(clearance, edge, out=clearance)
    seen = bin_distance(clearance+rng.normal(.045, .09, clearance.shape))
    trail = rng.uniform(-2, 2, (n, 1, 2))
    revisit = np.exp(-((paths-trail)**2).sum(-1)/.32)
    x = features(paths, goal, turns, previous, revisit, wall[seen], patrol[std, dist])
    cost = contact_cost(clearance-.12)+contact_cost(gap)
    facing = np.cos(np.arctan2((goal-paths)[..., 0], (goal-paths)[..., 1])-np.radians(turns.cumsum(1)))
    active = np.minimum.accumulate(np.hstack((np.ones((n, 1)), remaining[:, :-1] > .32)), axis=1)
    weight = DISCOUNT*active
    total = ((earned-.065*revisit-.001*abs(turns)+.05*facing-.11)*weight).sum(1)
    total -= .045*(previous*turns[:, 0] < 0) + 4*(cost*weight).max(1)
    # No displacement or new camera angle means one lost observation.
    total -= .38*((paths[:, 0] == 0).all(1) & (turns[:, 0] == 0))
    return x, total


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, default=7101)
    parser.add_argument("--output", type=Path, default=MODEL)
    args = parser.parse_args()
    train(args.seed, args.output)
