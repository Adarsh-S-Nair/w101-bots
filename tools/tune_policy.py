"""Fit the small temporal residual by cross-entropy search on simulated routes."""
import argparse
from collections import Counter
from multiprocessing import Pool
from pathlib import Path

import numpy as np

from src.navigation.policy import MODEL
from tools.evaluate_policy import run


def episode(job):
    candidate, trial = job
    return run(trial, residual=candidate)


def reward(result):
    outcome, reversals, away, steps = result
    value = {"arrived": 1., "timeout": 0., "collision": -2., "encounter": -5.}[outcome]
    return value - .03*reversals - .06*away - .002*steps


def fit(pool, seed, runs, rounds):
    rng = np.random.default_rng(seed)
    best = np.zeros(5, np.float32)
    mean, std = best, np.array([.6, .18, .15, .06, .4])
    for generation in range(rounds):
        trials = [(seed + generation*runs+i, layout, .035, False)
                  for i in range(runs) for layout in ("crossings", "district")]
        samples = rng.normal(mean, std, (8, len(best))).astype(np.float32)
        # Monotonic priors for clearance, goal progress and smoothness.
        # Learn the magnitude of each from realized route outcomes.
        samples[:, [0, 1, 4]] = abs(samples[:, [0, 1, 4]])
        samples[:, 2] = -abs(samples[:, 2])
        candidates = np.vstack((best, samples))
        episodes = pool.map(episode, [(c, trial) for c in candidates for trial in trials], chunksize=4)
        scores = np.array(list(map(reward, episodes))).reshape(len(candidates), -1).mean(1)
        # A search that finishes more routes by zigzagging more often
        # does not meet the training objective.
        reversals = np.array([r[1] for r in episodes]).reshape(len(candidates), -1).sum(1)
        encounters = np.array([r[0] == "encounter" for r in episodes]).reshape(len(candidates), -1).sum(1)
        eligible = (reversals <= reversals[0]) & (encounters <= encounters[0])
        ranked = np.argsort(-np.where(eligible, scores, -np.inf))
        elite = candidates[ranked[:min(3, eligible.sum())]]
        best = elite[0]
        mean, std = elite.mean(0), np.maximum(elite.std(0), std*.4)
        for k in (0, ranked[0]):
            outcomes = episodes[k*len(trials):(k+1)*len(trials)]
            print(generation, k, round(scores[k], 3), candidates[k],
                  Counter(r[0] for r in outcomes), "reversals", sum(r[1] for r in outcomes), flush=True)
    return best


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--seed", type=int, default=12100)
    parser.add_argument("--runs", type=int, default=32)
    parser.add_argument("--rounds", type=int, default=2)
    parser.add_argument("--workers", type=int, default=6)
    args = parser.parse_args()
    if args.output.resolve() == MODEL.resolve() or args.output.with_suffix(".npz").resolve() == MODEL.resolve():
        parser.error("Choose a separate candidate file")
    if min(args.rounds, args.runs, args.workers) < 1:
        parser.error("Use positive rounds, runs and workers")
    with Pool(args.workers) as pool:
        residual = fit(pool, args.seed, args.runs, args.rounds)
    np.savez_compressed(args.output, residual=residual)
