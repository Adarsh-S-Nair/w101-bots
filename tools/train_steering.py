"""Fit turn preferences from reviewed route recordings and moving crossings."""
import argparse
import json
from pathlib import Path
import zipfile

import cv2 as cv
import numpy as np

from src.navigation.arrow import ArrowRoute, path_heading
from src.navigation.camera import FloorCamera
from src.navigation.local_map import Track, rotation
from src.navigation.steering import MODEL, features, turn_cost
from src.navigation.terrain import segment


TURNS = np.arange(-76., 77., 4.)


def examples(archive, labels, rng):
    with zipfile.ZipFile(archive) as z:
        run = json.loads(z.read("run.json"))
        decisions = dict(run["decisions"])
        for key, aim in labels.items():
            i = int(key)
            d = decisions[i]
            heading = d["goal"]
            camera = FloorCamera(*d["camera"])
            raw = np.frombuffer(z.read(run["views"][i][0]), np.uint8)
            frame = cv.resize(cv.imdecode(raw, cv.IMREAD_COLOR), (3440, 1440))
            votes = segment(frame, observe=False)
            path = path_heading(votes, camera)
            if path is not None and (abs(path-heading) > 85 or abs(path) > 48):
                path = None
            # Keep the reviewed unoccupied heading, then place a crossing
            # on either side, at different speeds, in the same scene.
            c, s = rotation(heading)
            for trial in range(8):
                tracks = []
                quality = np.maximum(0., 1-abs(TURNS-aim)/75)
                if trial == 1:
                    for (x, _, row, _), (vx, vy) in zip(d.get("zones", []), d.get("sweeps", [])):
                        side, depth = camera.ground(x, row)
                        tracks.append(Track(side*c-depth*s, side*s+depth*c, 0.,
                                            (vx*c-vy*s)/ArrowRoute.forecast,
                                            (vx*s+vy*c)/ArrowRoute.forecast, 4))
                    if not tracks:
                        continue
                elif trial:
                    side = rng.uniform(-2.4, 2.4)
                    depth = rng.uniform(1.8, 3.6)
                    vx = -np.sign(side)*rng.uniform(.1, 1.)
                    vy = rng.uniform(-.6, .3)
                    tracks = [Track(side*c-depth*s, side*s+depth*c, 0.,
                                    vx*c-vy*s, vx*s+vy*c, 4)]
                # Closest approach under constant relative velocity.
                theta = np.radians(TURNS-heading)
                separation = np.full(len(TURNS), np.inf)
                for track in tracks:
                    dx, dy = track.vx-np.sin(theta), track.vy-np.cos(theta)
                    t = np.clip(-(track.x*dx+track.y*dy)/np.maximum(.001, dx*dx+dy*dy), 0., 1.8)
                    gap = np.hypot(track.x+t*dx, track.y+t*dy)
                    separation = np.minimum(separation, gap)
                quality *= np.clip((separation-.95)/.95, 0., 1.)
                yield features(votes, camera, heading, TURNS, tracks, 0., path), quality, aim, heading, trial


def train(manifest, output):
    cv.setRNGSeed(43)
    train_rows = []
    tests = {}
    for seed, (path, (split, labels)) in enumerate(json.loads(manifest.read_text()).items(), 43):
        rows = list(examples(manifest.parent / path, labels, np.random.default_rng(seed)))
        if split == "train":
            train_rows.extend(rows)
        elif split == "test":
            tests[path] = rows
        else:
            raise ValueError(split)
    forest = cv.ml.RTrees_create()
    forest.setMaxDepth(13)
    forest.setMinSampleCount(10)
    forest.setRegressionAccuracy(.005)
    forest.setTermCriteria((cv.TERM_CRITERIA_MAX_ITER, 40, 0))
    x = np.vstack([row[0] for row in train_rows])
    y = np.concatenate([row[1] for row in train_rows]).astype(np.float32)
    if not forest.train(x, cv.ml.ROW_SAMPLE, y):
        raise RuntimeError("Turn training failed")
    forest.save(str(output))
    print("Training views", sum(row[-1] == 0 for row in train_rows), "candidate scores", len(y))
    combined = []
    for path, rows in tests.items():
        errors, recorded, utility = [], [], []
        for data, truth, aim, heading, trial in rows:
            scores = forest.predict(data)[1].ravel()
            choice = scores.argmax()
            direct = abs(TURNS-heading).argmin()
            blend = turn_cost(TURNS, heading, scores, traffic=bool(trial)).argmin()
            combined.append((trial, truth[blend], truth[direct]))
            if not trial:
                errors.append((abs(TURNS[choice]-aim), abs(TURNS[direct]-aim)))
            elif trial == 1:
                recorded.append((truth[choice], truth[direct]))
            else:
                utility.append((truth[choice], truth[direct]))
        print(path, len(errors), "views, model vs arrow, MAE degrees", np.mean(errors, axis=0),
              "synthetic crossing utility", np.mean(utility, axis=0))
        if recorded:
            print(len(recorded), "recorded patrol scenes, estimated utility", np.mean(recorded, axis=0))
    for group, label in enumerate(("clear", "recorded", "synthetic")):
        pairs = [(blend, arrow) for trial, blend, arrow in combined if min(trial, 2) == group]
        if pairs:
            print(len(pairs), label, "blended vs arrow utility", np.mean(pairs, axis=0))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("--output", type=Path, default=MODEL)
    args = parser.parse_args()
    train(args.manifest, args.output)
