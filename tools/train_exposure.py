"""Learn per-input short-term patrol exposure from simulator-only labels."""
import argparse
from collections import Counter
from multiprocessing import Pool
from pathlib import Path

import numpy as np

from src.navigation import exposure as net
from src.navigation.hud import JOURNEY_SIZE, weights, model_id
from src.navigation.temporal import rotate
from tools.nav_sim.recorded import textures
from tools.train_clearance import fit
from tools import train_journey as journey


def collect(job):
    samples = []

    def teach(planner, world, now, pos, yaw, speed, gain):
        rows = net.features(planner, now)
        if rows is None or not world.patrols:
            return
        # Label free-space exposure under a common delay. Wall contact
        # is handled independently by the terrain clearance network.
        endpoints = pos+rotate(net.pulses(planner.running, speed, gain=gain), yaw)
        patrols = np.array([[p.at(now+dt) for dt in net.TIMES] for p in world.patrols])
        gap = np.linalg.norm(endpoints[:, None]-patrols[None], axis=-1)
        radii = np.array([p.radius for p in world.patrols])
        labels = (gap.min(2) <= radii).any(1)
        samples.append(np.column_stack((rows, labels)))

    journey.simulate(job, supervise=teach)
    if samples:
        return np.concatenate(samples)


def examples(pool, params, seed, count):
    jobs = [(seed+i, journey.ROBUST[i % len(journey.ROBUST)], params) for i in range(count)]
    data = np.concatenate([s for s in pool.map(collect, jobs, chunksize=1) if s is not None])
    return data[:, :-1], data[:, -1]


def calibrate(pool, base, params, seed, count):
    """Estimate the additive cost by paired closed-loop development trials."""
    if len(base) != JOURNEY_SIZE or params.shape != (net.SIZE,):
        raise ValueError("Expected a journey checkpoint and a fitted exposure network")
    models = [base]+[np.r_[base, np.float32(cost), params] for cost in (2., 8., 32.)]
    jobs = [(seed+i, journey.ROBUST[i % len(journey.ROBUST)], m)
            for i in range(count) for m in models]
    results = pool.map(journey.simulate, jobs, chunksize=1)
    scores = []
    for index, model in enumerate(models):
        rows = results[index::len(models)]
        scores.append(np.mean(list(map(journey.reward, rows))))
        print(model_id(model), Counter(r.outcome for r in rows), scores[-1], flush=True)
    return models[np.argmax(scores)]


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--seed", type=int, required=True)
    cli.add_argument("--model", type=Path, required=True)
    cli.add_argument("--output", type=Path, required=True)
    cli.add_argument("--workers", type=int, default=8)
    cli.add_argument("--runs", type=int, default=144)
    cli.add_argument("--recordings", nargs="+", type=Path)
    cli.add_argument("--calibrate", type=Path, help="Fit cost of a previously learned network")
    args = cli.parse_args()
    if args.runs < 1:
        cli.error("Need positive episode count")
    base = weights(args.model)
    bank = textures(args.recordings, args.seed) if args.recordings else None
    with Pool(args.workers, initializer=journey.initialize, initargs=(bank,)) as pool:
        if args.calibrate:
            with np.load(args.calibrate, allow_pickle=False) as archive:
                model = calibrate(pool, base, archive["params"], args.seed, args.runs)
            journey.save(args.output, model)
            raise SystemExit(0)
        x, y = examples(pool, base, args.seed, args.runs)
        print(len(y), "examples", y.mean(), "exposed")
        params = fit(x, y, args.seed, network=net)
        a, b = examples(pool, base, args.seed+args.runs, 36)
        probs = net.forward(a, params)[1]
        print(len(b), "validation labels, Brier", ((probs-b)**2).mean(),
              "constant baseline", ((y.mean()-b)**2).mean())
        journey.save(args.output, params)
