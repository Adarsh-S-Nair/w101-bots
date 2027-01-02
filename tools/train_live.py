"""Learn trajectory utilities on procedurally generated training worlds only."""
import argparse
from collections import Counter
from multiprocessing import Pool
from pathlib import Path

import numpy as np

from src.navigation.hud import LIVE, weights
from tools.nav_sim.live import LAYOUTS, episode


def utility(row):
    reward = {"arrived": 15., "timeout": -4., "collision": -9., "encounter": -12.}[row.outcome]
    return (reward+4*row.progress-.18*row.elapsed-.32*row.street+.15*row.sidewalk
            -.18*row.switches-.42*row.away-.12*row.stationary-6*row.exposure)


def side_utility(row):
    """Score complete journeys. Standing still on a sidewalk earns no credit."""
    share = row.paved_distance/max(row.travel, 1e-6)
    return (utility(row)-.15*row.sidewalk-.65*row.street-1.2*row.entries
            +9*share*(row.outcome == "arrived"))


def evaluate(pool, params, seed, runs, layouts):
    for name in layouts:
        rows = pool.map(episode, [(seed+j, name, params) for j in range(runs)], chunksize=1)
        print(name, dict(Counter(r.outcome for r in rows)),
              "arrivals without entering street", sum(r.outcome == "arrived" and r.entries == 0 for r in rows),
              "time, street, sidewalk, switches, away, stationary, entries, sidewalk % of travel",
              np.mean([[r.elapsed, r.street, r.sidewalk, r.switches, r.away, r.stationary,
                        r.entries, 100*r.paved_distance/max(r.travel, 1e-6)]
                       for r in rows], axis=0).round(2), flush=True)


def train(pool, model, seed, runs, rounds, output, *, sides=False):
    """Paired worlds within each generation. Fresh geometry across generations."""
    rng = np.random.default_rng(seed)
    start = np.r_[model, .70, .06, .035, .2, .25, .75, 1.8, 1.2] if len(model) == 15 else model.copy()
    if len(start) != 23:
        raise ValueError("Need terrain or live policy")
    spread = np.array([.45, .42, .22, .24, .62, .52, .65, .5, .16, .08,
                       .28, .10, .26, .22, .65, .12, .75, .7, .85, .85, .85, .9, .9])
    if len(model) == 23:
        spread *= .55
    if sides:
        if len(model) != 23:
            raise ValueError("Side training needs a live checkpoint")
        # Refit only the two traversal costs, with symmetric exploration.
        spread[:] = 0.
        spread[12:14] = .9
    mean = start.astype(float)
    mean[:8] = np.log(mean[:8])
    mean[10:] = np.log(mean[10:])

    def decode(x):
        params = np.exp(x).astype(np.float32)
        params[8:10] = x[8:10]
        params[15] = min(params[15], 1.)
        return params

    for k in range(rounds):
        population = np.vstack([mean, rng.normal(mean, spread, (7, len(mean)))])
        jobs = [(seed+k*runs+j, "avenue" if sides else "training", decode(p))
                for p in population for j in range(runs)]
        rows = pool.map(episode, jobs, chunksize=1)
        scores = np.array(list(map(side_utility if sides else utility, rows))).reshape(len(population), runs)
        elite = population[np.argsort(-scores.mean(1))[:3]]
        mean = .3*mean+.7*elite.mean(0)
        spread = np.maximum(elite.std(0), .81*spread)
        successes = np.array([r.outcome == "arrived" for r in rows]).reshape(scores.shape)
        print(k, successes.sum(1), scores.mean(1).round(2), decode(mean).round(3), flush=True)
        np.savez_compressed(output, params=decode(mean))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workers", type=int, default=11)
    parser.add_argument("--seed", type=int, default=6100000)
    parser.add_argument("--runs", type=int, default=36)
    parser.add_argument("--model", type=Path, default=LIVE)
    parser.add_argument("--rounds", type=int, default=6)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--sides", action="store_true", help="Refit terrain preferences on randomized avenues")
    parser.add_argument("--evaluate", nargs="+", choices=LAYOUTS+("training", "avenue"))
    args = parser.parse_args()
    if min(args.rounds, args.runs, args.workers) < 1:
        parser.error("Use positive rounds, runs and workers")
    if not args.evaluate and not args.output:
        parser.error("Training requires --output")
    with Pool(args.workers) as pool:
        model = weights(args.model)
        if args.evaluate:
            evaluate(pool, model, args.seed, args.runs, args.evaluate)
        else:
            train(pool, model, args.seed, args.runs, args.rounds, args.output, sides=args.sides)
