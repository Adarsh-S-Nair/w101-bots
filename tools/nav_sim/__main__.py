"""Run with python -m tools.nav_sim --help."""
import argparse
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
import csv
from dataclasses import asdict
from functools import partial
from pathlib import Path
from statistics import mean

from .trial import run


def report(results):
    counts = Counter(r.outcome for r in results)
    winners = [r for r in results if r.outcome == "arrived"]
    print(f"{len(results)} runs, {dict(counts)}, closest margin {min(r.clearance for r in results):.2f}")
    if winners:
        print(f"Arrivals averaged {mean(r.seconds for r in winners):.1f}s, "
              f"{mean((r.distance+r.remaining)/r.direct for r in winners):.2f}x straight line, "
              f"{mean(r.stops for r in winners):.1f} stops, {mean(r.turns for r in winners):.1f} turns")


def main():
    parser = argparse.ArgumentParser(description="Offline 3D navigation trials. No client or inputs.")
    parser.add_argument("--seed", type=int, default=0, help="first map seed")
    parser.add_argument("--layout", choices=("district", "crossings"), default="district")
    parser.add_argument("--runs", type=int, default=10, help="consecutive seeds per mode")
    parser.add_argument("--workers", type=int, default=1)
    parser.add_argument("--noise", type=float, default=.035, help="sensor dropout and contact jitter")
    parser.add_argument("--mode", choices=("memory", "reset", "both"), default="memory")
    parser.add_argument("--csv", type=Path, help="per-trial results")
    parser.add_argument("--replay", type=Path, help="interactive HTML replay for the first seed")
    args = parser.parse_args()
    if args.runs < 1 or args.seed < 0 or args.workers < 1 or not 0 <= args.noise <= 1:
        parser.error("Use positive runs/workers, nonnegative seed and noise in [0,1]")
    modes = ["reset", "memory"] if args.mode == "both" else [args.mode]
    seeds = range(args.seed, args.seed+args.runs)
    results = []
    with ProcessPoolExecutor(max_workers=args.workers) as pool:
        for mode in modes:
            trial = partial(run, memory=mode == "memory", noise=args.noise, layout=args.layout)
            batch = list(map(trial, seeds) if args.workers == 1 else pool.map(trial, seeds))
            print(mode, flush=True)
            report(batch)
            results.extend(batch)
    if args.csv:
        with args.csv.open("w", newline="", encoding="utf8") as output:
            writer = csv.DictWriter(output, fieldnames=asdict(results[0]))
            writer.writeheader()
            writer.writerows(asdict(r) for r in results)
    if args.replay:
        from .replay import write
        write(args.replay, args.seed, modes, args.noise, layout=args.layout)


if __name__ == "__main__":
    main()
