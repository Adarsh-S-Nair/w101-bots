"""Train the body localizer from reviewed enemy crops, split by encounter."""
import argparse
import json
from pathlib import Path

import cv2 as cv
import numpy as np

from src.navigation.patrol_body import (KINDS, MODEL, OFFSETS, ZOOM_MODEL, body_edge,
                                        contact_features, features, locate)


def train(manifest, output, *, generic=False, hold_out=None):
    rng = np.random.default_rng(71)
    cv.setRNGSeed(71)
    groups = [[], []] if generic else [[] for _ in KINDS]
    test = []
    labels = json.loads(manifest.read_text())
    if hold_out and hold_out not in {k for s, k, _ in labels.values() if s == "train"}:
        raise ValueError("Unknown training species")
    for name, (split, kind, bottom) in labels.items():
        if split == "train" and kind == hold_out:
            continue
        patch = cv.imread(str(manifest.parent / name))
        if patch is None or patch.shape != (520, 240, 3):
            raise ValueError(name)
        if split == "test":
            test.append((patch, kind, bottom))
            continue
        if split != "train" or (kind == "hidden") != (bottom == 0):
            raise ValueError(name)
        for trial in range(10 if generic else 6):
            factor = 1. if not trial else rng.uniform(.9, 1.15)
            dx = 0 if not trial else rng.uniform(-14, 14)
            transform = np.float32([[factor, 0, 120*(1-factor)+dx], [0, factor, 0]])
            sample = cv.warpAffine(patch, transform, (240, 520), borderMode=cv.BORDER_REPLICATE)
            if trial:
                sample = cv.convertScaleAbs(sample, alpha=rng.uniform(.8, 1.2), beta=rng.uniform(-10, 10))
            if generic and trial >= 6:
                # Vary compression, partial occlusion and overlapping ranks
                # without changing the target body or its ground truth.
                low = cv.resize(sample, (120, 260), interpolation=cv.INTER_AREA)
                sample = cv.resize(low, (240, 520))
                if trial % 2:
                    start = int(rng.integers(0, 40))
                    sample[start:start+48] = np.roll(sample[:48], 47, axis=1)
            data = contact_features(sample) if generic else features(sample)
            error = abs(OFFSETS-bottom*factor)
            if bottom:
                groups[1 if generic else KINDS.index(kind)].extend(data[error <= max(10, bottom*.07)])
            groups[0].extend(data[error >= max(28, bottom*.20)])
    print("Samples", dict(zip(("background", "body") if generic else KINDS, map(len, groups))))
    n = min(map(len, groups[1:]))
    if n < 300 or len(groups[0]) < 4*n:
        raise ValueError("Need more labeled patrols")
    sizes = [4*n, n] if generic else [4*n, n, n]
    x = np.concatenate([np.asarray(group)[rng.choice(len(group), size, replace=False)]
                        for group, size in zip(groups, sizes)])
    y = np.repeat(np.arange(len(groups), dtype=np.int32), sizes)
    forest = cv.ml.RTrees_create()
    forest.setMaxDepth(14)
    forest.setMinSampleCount(5)
    forest.setTermCriteria((cv.TERM_CRITERIA_MAX_ITER, 80 if generic else 32, 0))
    if not forest.train(x, cv.ml.ROW_SAMPLE, y):
        raise RuntimeError("Patrol training failed")
    if output is not None:
        forest.save(str(output))
    return forest, test


def evaluate(forest, test):
    results = [(kind, truth, *locate(patch, forest)) for patch, kind, truth in test]
    for threshold in (.35, .45, .55, .65):
        for label in KINDS:
            group = [row for row in results if row[0] == label]
            selected = [row for row in group if row[-1] >= threshold]
            errors = [abs(y-p) for k, y, pred, p, score in selected if k == pred]
            print(threshold, label, "accepted", len(selected), "/", len(group),
                  "correct", len(errors), "median/p90/max pixels",
                  np.percentile(errors, (50, 90, 100)) if errors else "-")


def evaluate_contacts(forest, test):
    rows = [(kind, bottom, *body_edge(image, forest, multiscale=True)) for image, kind, bottom in test]
    for kind in sorted({r[0] for r in rows}):
        group = [r for r in rows if r[0] == kind]
        error = [abs(y-p) for _, y, p, confidence in group if confidence >= .5]
        print(kind, "accepted", len(error), "/", len(group),
              "within 24px", sum(e <= 24 for e in error) if kind != "hidden" else "-",
              "median/p90/max pixels", np.percentile(error, [50, 90, 100]) if error and kind != "hidden" else "-")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--generic", action="store_true", help="Learn body contacts without species classes")
    parser.add_argument("--hold-out", help="Exclude one species from generic training for evaluation only")
    args = parser.parse_args()
    if args.hold_out and (not args.generic or args.output or args.hold_out == "hidden"):
        parser.error("--hold-out requires --generic, a species name and no --output")
    output = None if args.hold_out else args.output or (ZOOM_MODEL if args.generic else MODEL)
    scorer = evaluate_contacts if args.generic else evaluate
    scorer(*train(args.manifest, output, generic=args.generic, hold_out=args.hold_out))
