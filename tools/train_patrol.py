"""Train the body localizer from reviewed enemy crops, split by encounter."""
import argparse
import json
from pathlib import Path

import cv2 as cv
import numpy as np

from src.navigation.patrol_body import KINDS, MODEL, OFFSETS, features, locate


def train(manifest, output):
    rng = np.random.default_rng(71)
    cv.setRNGSeed(71)
    groups = [[] for _ in KINDS]
    test = []
    for name, (split, kind, bottom) in json.loads(manifest.read_text()).items():
        patch = cv.imread(str(manifest.parent / name))
        if patch is None or patch.shape != (520, 240, 3):
            raise ValueError(name)
        if split == "test":
            test.append((patch, kind, bottom))
            continue
        if split != "train" or (kind == "hidden") != (bottom == 0):
            raise ValueError(name)
        for trial in range(6):
            factor = 1. if not trial else rng.uniform(.9, 1.15)
            dx = 0 if not trial else rng.uniform(-14, 14)
            transform = np.float32([[factor, 0, 120*(1-factor)+dx], [0, factor, 0]])
            sample = cv.warpAffine(patch, transform, (240, 520), borderMode=cv.BORDER_REPLICATE)
            if trial:
                sample = cv.convertScaleAbs(sample, alpha=rng.uniform(.8, 1.2), beta=rng.uniform(-10, 10))
            data = features(sample)
            error = abs(OFFSETS-bottom*factor)
            if bottom:
                groups[KINDS.index(kind)].extend(data[error <= max(10, bottom*.07)])
            groups[0].extend(data[error >= max(28, bottom*.20)])
    print("Samples", dict(zip(KINDS, map(len, groups))))
    n = min(map(len, groups[1:]))
    if n < 300 or len(groups[0]) < 4*n:
        raise ValueError("Need more labeled patrols")
    sizes = [4*n, n, n]
    x = np.concatenate([np.asarray(group)[rng.choice(len(group), size, replace=False)]
                        for group, size in zip(groups, sizes)])
    y = np.repeat(np.arange(len(groups), dtype=np.int32), sizes)
    forest = cv.ml.RTrees_create()
    forest.setMaxDepth(14)
    forest.setMinSampleCount(5)
    forest.setTermCriteria((cv.TERM_CRITERIA_MAX_ITER, 32, 0))
    if not forest.train(x, cv.ml.ROW_SAMPLE, y):
        raise RuntimeError("Patrol training failed")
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


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("--output", type=Path, default=MODEL)
    args = parser.parse_args()
    evaluate(*train(args.manifest, args.output))
