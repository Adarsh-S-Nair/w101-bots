"""Estimate the two-pulse arrow response from a pre-combat portion of a trial."""
import argparse
import json
from pathlib import Path
from zipfile import ZipFile

import numpy as np


def measure(path, stop):
    with ZipFile(path) as archive:
        report = json.loads(archive.read("run.json"))
    decisions = dict(report["decisions"])
    times = np.array([v[1] for v in report["views"][:stop]])
    # Use actual guarded key intervals. Ignore intervals with missing inputs,
    # missing headings, or a second turn before the next frame.
    samples = []
    prior = None
    for i, (a, b) in enumerate(zip(times, times[1:])):
        d = decisions.get(i, {})
        heading = d.get("goal")
        next_heading = decisions.get(i+1, {}).get("goal")
        turns = [(key, t, end) for key, t, end in report["inputs"] if key in ("a", "d") and a <= t < b]
        if (None in (heading, next_heading, d.get("steer"), d.get("sent"))
                or len(turns) != int(bool(d["steer"])) or not 0 < b-a < .8):
            prior = None
            continue
        turn = 0.
        if turns:
            key, t, end = turns[0]
            turn = min(34.5, (end-t)*150)*(1 if key == "d" else -1)
        if prior is not None:
            change = (heading-next_heading+180) % 360-180
            samples.append((turn, prior, change, d["sent"]-a, b-a-abs(turn)/150))
        prior = turn
    if len(samples) < 12:
        raise ValueError("Insufficient consecutive observations")
    data = np.asarray(samples)
    x, y = data[:, :2], data[:, 2]
    split = len(data)//2
    fit = np.linalg.lstsq(x[:split], y[:split], rcond=None)[0]
    return dict(samples=len(data), response=np.linalg.lstsq(x, y, rcond=None)[0].tolist(),
                latency=float(np.median(data[:, 3])), overhead=float(np.median(data[:, 4])),
                instantaneous_mae=float(abs(y[split:]-x[split:, 0]).mean()),
                fitted_mae=float(abs(y[split:]-x[split:]@fit).mean()))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--stop", type=int, help="Exclusive frame index, before pull effects")
    args = parser.parse_args()
    print(json.dumps(measure(args.archive, args.stop), indent=2))
