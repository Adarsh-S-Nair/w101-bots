"""Fit a shared finite-horizon value model from complete simulated episodes."""
import argparse
from collections import Counter
from multiprocessing import Pool
from pathlib import Path

import numpy as np

from src.navigation.horizon import weights
from tools.evaluate_policy import run
from tools.fit_routes import training_world
from tools.train_detours import corridor


INITIAL = np.array([5., 4., 1.75, 1.55, .05, .04, .02, .006])


def evaluate(job):
    seed, params = job
    hud = len(params) in (12, 15)
    world = corridor(seed) if seed % 4 else training_world(seed, dense=bool(seed % 8))
    rng = np.random.default_rng(seed+53)
    trial = (seed, None, rng.uniform(.015, .065), False)
    return run(trial, hud=params, world=world) if hud else run(trial, horizon=params, world=world)


def utility(result):
    outcome, reversals, away, ticks = result
    score = {"arrived": 4., "timeout": -1., "collision": -3., "encounter": -5.}[outcome]
    return score-.005*ticks-.012*away-.008*reversals


def train(pool, seed, rounds, runs, output, hud=False):
    rng = np.random.default_rng(seed)
    # Log-space search keeps costs and exponents positive.
    mean = np.log(INITIAL)
    spread = np.array([.65, .7, .35, .33, .65, .9, .9, .9])
    if hud:
        # Signed progress coefficients, log scale on costs and calibration.
        mean = np.r_[np.log(weights().astype(float)), .04, .04, 0., 0.]
        spread = np.r_[spread*.56, .13, .16, .32, .085]

    def decode(values):
        params = np.exp(values).astype(np.float32)
        if hud:
            params[..., 8:10] = values[..., 8:10]
        return params

    for k in range(rounds):
        population = np.vstack([mean, rng.normal(mean, spread, (7, len(mean)))])
        models = decode(population)
        # Compare on common random numbers, then retire every scene in the batch.
        jobs = [(seed+k*runs+j, model) for model in models for j in range(runs)]
        results = pool.map(evaluate, jobs, chunksize=2)
        scores = np.array(list(map(utility, results))).reshape(len(models), runs).mean(1)
        rank = np.argsort(-scores)
        elite = population[rank[:3]]
        mean = elite.mean(0)
        spread = np.maximum(elite.std(0), spread*.7)
        i = rank[0]
        print(k, scores.round(2), decode(mean).round(3),
              Counter(x[0] for x in results[i*runs:(i+1)*runs]), flush=True)
    np.savez_compressed(output, params=decode(mean))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, default=1201000)
    parser.add_argument("--rounds", type=int, default=4)
    parser.add_argument("--runs", type=int, default=24)
    parser.add_argument("--workers", type=int, default=8)
    parser.add_argument("--hud", action="store_true", help="Fit with delayed tracker and estimated travel")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if min(args.rounds, args.runs, args.workers) < 1:
        parser.error("Use positive rounds, runs and workers")
    with Pool(args.workers) as pool:
        train(pool, args.seed, args.rounds, args.runs, args.output, args.hud)
