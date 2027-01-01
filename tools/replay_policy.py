"""Inspect learned decisions on saved game cameras. No game input or route scoring."""
import argparse
from collections import Counter
import json
from pathlib import Path
import zipfile

import cv2 as cv
import numpy as np

from src.navigation.learned import LearnedNavigator


def replay(path, limit=None):
    navigator = LearnedNavigator()
    counts = Counter()
    with zipfile.ZipFile(path) as archive:
        run = json.loads(archive.read("run.json"))
        decisions = dict(run["decisions"])
        walks = [(a, b) for key, a, b in run["inputs"] if key == "w"]
        for i, (name, stamp, _, _) in enumerate(run["views"]):
            # Trial captures mask the HUD. Recover only the relative goal
            # and actual camera motion, never the old planner's steering.
            heading = decisions.get(i, {}).get("goal")
            if heading is None:
                continue
            jpg = np.frombuffer(archive.read(name), np.uint8)
            frame = cv.resize(cv.imdecode(jpg, cv.IMREAD_COLOR), (3440, 1440))
            moving = any(a <= stamp <= b for a, b in walks)
            advance, yaw = navigator.step(frame, stamp, heading, moving)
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
    args = parser.parse_args()
    for path in args.archives:
        print(path.name, replay(path, args.limit), flush=True)
