"""Inspect learned decisions on saved game cameras. No game input or route scoring."""
import argparse
from collections import Counter
import json
from pathlib import Path
import zipfile

import cv2 as cv
import numpy as np

from src.navigation.learned import LearnedNavigator
from tools.evaluate_policy import load_residual


def replay(path, limit=None, *, residual=None, temporal=False, rollout=False, horizon=False, hud=False, trace=False):
    navigator = LearnedNavigator(residual=residual, temporal=temporal, rollout=rollout, horizon=horizon, hud=hud)
    counts = Counter()
    with zipfile.ZipFile(path) as archive:
        run = json.loads(archive.read("run.json"))
        decisions = dict(run["decisions"])
        walks = [(a, b) for key, a, b in run["inputs"] if key == "w"]
        turns = [(a, min(34.5, 150*(b-a))*(-1 if key == "a" else 1))
                 for key, a, b in run["inputs"] if key in ("a", "d")]
        last_distance = last_read = None
        for i, (name, stamp, distance, _) in enumerate(run["views"]):
            # Trial captures mask the HUD. Recover only the relative goal
            # and actual input history. The next command is held out.
            heading = decisions.get(i, {}).get("goal")
            if heading is None:
                continue
            jpg = np.frombuffer(archive.read(name), np.uint8)
            frame = cv.resize(cv.imdecode(jpg, cv.IMREAD_COLOR), (3440, 1440))
            moving = any(a <= stamp <= b for a, b in walks)
            previous = 0
            if i:
                last = run["views"][i-1][1]
                previous = next((turn for at, turn in reversed(turns) if last <= at < stamp), 0)
            reading = None
            if hud and distance is not None:
                # Older archives store the last displayed distance on every view.
                if distance != last_distance or stamp-last_read >= .75:
                    reading = (run["views"][max(i-1, 0)][1], distance)
                    last_distance, last_read = distance, stamp
            if hud and "hud_reading" in decisions[i]:
                reading = decisions[i]["hud_reading"]
            advance, yaw = navigator.step(frame, stamp, heading, moving,
                                          previous_turn=previous, reading=reading)
            if trace:
                ids = navigator.planner.ids if navigator.planner else None
                print(i, "move" if advance else "pivot" if yaw else "wait", yaw, "track IDs", ids)
            counts["reversals"] += int(previous*yaw < 0)
            counts["walking_away"] += int(advance and abs(heading) > 90)
            counts["move" if advance else "pivot" if yaw else "wait"] += 1
            counts["frames"] += 1
            counts["with_tracks"] += bool(navigator.patrols.tracks)
            if limit and counts["frames"] >= limit:
                break
    return counts


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archives", nargs="+", type=Path)
    parser.add_argument("--limit", type=int)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--residual", type=load_residual)
    mode.add_argument("--temporal", action="store_true")
    mode.add_argument("--rollout", action="store_true")
    mode.add_argument("--horizon", action="store_true")
    mode.add_argument("--hud", action="store_true")
    parser.add_argument("--trace", action="store_true")
    args = parser.parse_args()
    for path in args.archives:
        print(path.name, replay(path, args.limit, residual=args.residual,
                                temporal=args.temporal, rollout=args.rollout, horizon=args.horizon, hud=args.hud,
                                trace=args.trace), flush=True)
