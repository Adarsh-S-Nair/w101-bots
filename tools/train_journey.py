"""Fit local motion and perception costs by paired, closed-loop street trials."""
import argparse
import json
from collections import Counter
from multiprocessing import Pool
from pathlib import Path

import cv2
import numpy as np

from src.navigation.hud import DRIVE_SIZE, EXPOSURE_SIZE, JOURNEY_SIZE, LIVE, model_id, weights
from tools.nav_sim.live import LAYOUTS, episode
from tools.nav_sim.recorded import textures


TRAIN = ("varied-mews", "varied-frontage", "varied-facing", "varied-sweep",
         "varied-boulevard", "varied-avenue", "varied-training", "crowded",
         "mews-bare", "varied-flank", "varied-training", "varied-boulevard")
# A second curriculum increases the proportion of close and oblique
# approaches. Keep broad street and obstacle examples to avoid forgetting.
HAZARDS = ("varied-sweep", "crowded", "varied-flank", "varied-training",
           "varied-boulevard", "varied-sweep", "varied-frontage", "crowded",
           "varied-flank", "varied-training", "varied-sweep", "varied-avenue")
ROBUST = ("mews-bare", "varied-sweep", "varied-boulevard", "crowded",
          "varied-frontage", "varied-training", "varied-mews", "varied-flank",
          "boulevard-bare", "varied-sweep", "varied-facing", "varied-training")
TEST = tuple(k for k in LAYOUTS if k.removesuffix("-bare") not in {"mews", "boulevard"})
_bank = None


def initialize(bank):
    global _bank
    cv2.setNumThreads(1)
    _bank = bank


def simulate(job, *, supervise=None):
    return episode(job, bank=_bank, stress=True, supervise=supervise)


def reward(r):
    # Score whole routes. Regressions include any travel away from the
    # objective, regardless of the control used. Loop cost uses true motion.
    if r.outcome != "arrived":
        return (-320 if r.outcome == "encounter" else -260)+40*r.progress
    return (100 + 22*r.paved_distance/max(.01, r.travel) - 30*r.exposure
            - 5*r.regression - 12*r.loops - .7*r.elapsed - 2*r.stationary
            - .8*r.switches - 2*r.stops - 3*r.backsteps - 1.2*r.entries - 2*r.bumps)


def fit(pool, model, seed, rounds, runs, output, *, hazards=False, robust=False, mine=False):
    curriculum = HAZARDS if hazards else TRAIN
    if robust:
        curriculum = ROBUST
    if len(model) == DRIVE_SIZE:
        model = np.r_[model, np.float32([.6, .35, .35, .5])]
    if len(model) not in (JOURNEY_SIZE, EXPOSURE_SIZE):
        raise ValueError("Expected a drive, journey or exposure checkpoint")
    # Freeze the trained clearance network. Search log costs including
    # patrol uncertainty, lane affinity, body clearance and journey features.
    ids = np.r_[0, 1, 7, 10, 11, 12, 16, 20, 21, 22, 27, 29, 30, 31, 32, 33,
                JOURNEY_SIZE-6:JOURNEY_SIZE]
    spread = np.array([.4, .4, .75, .25, .22, .28, .55, .45, .45, .45, .4, .3,
                       .5, .35, .5, .35, .38, .24, .95, .85, .85, .85])
    if len(model) == EXPOSURE_SIZE:
        ids = np.append(ids, JOURNEY_SIZE)
        spread = np.append(spread, .5)
    rng = np.random.default_rng(seed)
    if robust:
        # Broader exploration of the balance between obstacle avoidance,
        # observed surface evidence and exposure to nearby groups.
        spread[np.isin(ids, [0, 1, 7, 20, 30, 31])] = 1.05
    initial = np.log(model[ids])
    mean = initial.copy()
    replay = []
    for k in range(rounds):
        samples = rng.normal(mean, spread, (9, len(ids)))
        samples[0] = mean
        samples[1] = initial
        samples = np.clip(samples, initial-2., initial+2.)
        population = np.tile(model, (len(samples), 1))
        population[:, ids] = np.exp(samples)
        fresh = [(seed+k*runs+j, curriculum[(k*runs+j) % len(curriculum)]) for j in range(runs)]
        jobs = [(number, layout, m) for number, layout in fresh+replay for m in population]
        rows = pool.map(simulate, jobs, chunksize=1)
        paired = np.array([reward(r) for r in rows]).reshape(-1, len(samples))
        if mine:
            # Replay a training scene at most once. Prefer cases where
            # part of the population found a safe alternative.
            success = np.array([r.outcome == "arrived" for r in rows]).reshape(paired.shape)
            candidates = [i for i in range(runs) if not success[i, 0] and success[i].any()]
            replay = [fresh[i] for i in candidates[:runs//4]]

        if hazards or robust:
            # Optimize lower-tail returns alongside the population mean.
            worst = np.sort(paired, axis=0)[:max(1, runs//4)]
            paired = .65*paired + .35*worst.mean(0)
        scores = paired.mean(0) - np.square(samples-initial).mean(1)*4
        elites = samples[scores.argsort()[-3:]]
        mean = .35*mean+.65*elites.mean(0)
        spread = np.maximum(.15, .65*spread+.35*elites.std(0))
        candidate = model.copy()
        candidate[ids] = np.exp(mean)
        save(output, candidate)
        print(k+1, model_id(candidate), Counter(r.outcome for r in rows),
              "scores", scores.round(1), flush=True)


def save(output, params):
    if output.resolve() == LIVE.resolve():
        raise ValueError("Refusing to overwrite the live policy during training")
    temp = output.with_suffix(".tmp.npz")
    np.savez_compressed(temp, params=params)
    temp.replace(output)


def clears(counts, runs):
    return bool(counts) and all(10*n > 9*runs for n in counts.values())


def evaluate(pool, model, seed, runs, layouts):
    totals = {}
    print("model", model_id(model), "seed", seed, "runs", runs)
    for layout in layouts:
        rows = pool.map(simulate, [(seed+j, layout, model) for j in range(runs)], chunksize=1)
        counts = Counter(r.outcome for r in rows)
        metrics = np.mean([[r.loops, r.regression, r.stops, r.switches,
                            r.forward_time/r.elapsed] for r in rows], axis=0)
        totals[layout] = counts["arrived"]
        clean = sum(r.outcome == "arrived" and not r.bumps for r in rows)
        print(layout, dict(counts), "clean", clean, "loop/regression/stops/switches/forward", metrics.round(3), flush=True)

    print("above 90% on every layout", clears(totals, runs), flush=True)
    return totals


def compare(pool, incumbent, trial, seed, runs):
    """Choose by paired new training-family trials only, never a test map."""
    jobs = [(seed+i, ROBUST[i % len(ROBUST)], m)
            for i in range(runs) for m in (incumbent, trial)]
    results = pool.map(simulate, jobs, chunksize=1)

    def quality(rows):
        failures = Counter(job[1] for job, r in zip(jobs[::2], rows) if r.outcome != "arrived")
        return (-max(failures.values(), default=0), -sum(failures.values()),
                -sum(r.outcome == "encounter" for r in rows), np.mean(list(map(reward, rows))))

    a, b = quality(results[::2]), quality(results[1::2])
    print("validation", seed, model_id(incumbent), a, model_id(trial), b, flush=True)
    return trial if b > a else incumbent


def study(pool, model, args):
    """Bounded offline search with disjoint train, dev, screen and confirmation sets."""
    folder = args.study
    folder.mkdir(parents=True, exist_ok=False)
    (folder/"settings.json").write_text(json.dumps(vars(args), default=str, indent=2))
    size = max(args.runs*args.rounds, 48, args.check_runs)
    for cycle in range(args.cycles):
        seed = args.seed+cycle*size*4
        path = folder/f"cycle-{cycle+1}.npz"
        fit(pool, model, seed, args.rounds, args.runs, path, robust=True, mine=args.mine)
        model = compare(pool, model, weights(path), seed+size, 48)
        save(folder/"best.npz", model)
        # Fresh development samples from the *training* generators. Do
        # not keep testing on held-out families to fish for a passing seed.
        dev = evaluate(pool, model, seed+2*size, args.check_runs,
                       ("mews-bare", "varied-sweep", "crowded", "varied-boulevard"))
        if clears(dev, args.check_runs):
            break
    final_seed = args.seed+(4*args.cycles+1)*size
    if args.validation_recordings:
        bank = textures(args.validation_recordings, final_seed)
        with Pool(args.workers, initializer=initialize, initargs=(bank,)) as validation:
            results = evaluate(validation, model, final_seed, args.check_runs, LAYOUTS)
    else:
        results = evaluate(pool, model, final_seed, args.check_runs, LAYOUTS)
    summary = dict(checkpoint=model_id(model), seed=final_seed, runs=args.check_runs,
                   arrivals=results, passed=clears(results, args.check_runs))
    (folder/"results.json").write_text(json.dumps(summary, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", type=Path, default=LIVE)
    parser.add_argument("--seed", type=int, required=True)
    parser.add_argument("--workers", type=int, default=10)
    parser.add_argument("--runs", type=int, default=12)
    parser.add_argument("--rounds", type=int, default=5)
    parser.add_argument("--recordings", type=Path, nargs="+")
    parser.add_argument("--validation-recordings", type=Path, nargs="+",
                        help="Separate recordings for final study confirmation")
    parser.add_argument("--hazards", action="store_true", help="Emphasize tail risk on the encounter curriculum")
    parser.add_argument("--mine", action="store_true", help="Replay solvable training failures once")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--study", type=Path, help="Run a bounded offline search in a new directory")
    parser.add_argument("--cycles", type=int, default=3)
    parser.add_argument("--check-runs", type=int, default=40)
    mode.add_argument("--output", type=Path)
    mode.add_argument("--evaluate", nargs="*", choices=LAYOUTS)
    args = parser.parse_args()
    if min(args.runs, args.rounds, args.workers, args.cycles, args.check_runs) < 1:
        parser.error("Use positive counts")
    if args.validation_recordings:
        if not args.study or {p.resolve() for p in args.validation_recordings} & {
                p.resolve() for p in args.recordings or []}:
            parser.error("Use separate confirmation recordings with --study")
    if args.output and args.output.resolve() == LIVE.resolve():
        parser.error("Save the candidate separately before promoting it")
    bank = textures(args.recordings, args.seed) if args.recordings else None
    with Pool(args.workers, initializer=initialize, initargs=(bank,)) as workers:
        params = weights(args.model)
        if args.study:
            study(workers, params, args)
        elif args.output:
            fit(workers, params, args.seed, args.rounds, args.runs, args.output, hazards=args.hazards, mine=args.mine)
        else:
            evaluate(workers, params, args.seed, args.runs, args.evaluate or TEST)
