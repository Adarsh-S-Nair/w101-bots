"""Fit the navigation forest from locally reviewed game captures and polygons."""
import argparse
import json
from pathlib import Path

import cv2 as cv
import numpy as np

from src.navigation.terrain import CLASSES, MODEL, PAVING_MODEL, features


def train(manifests, output, *, paving=False):
    classes = ("other", "paving") if paving else CLASSES
    groups = [[] for _ in classes]
    for manifest in manifests:
        for image, annotations in json.loads(manifest.read_text(encoding="utf8")).items():
            frame = cv.imread(str(manifest.parent / image))
            if frame is None or frame.shape[:2] not in ((1440, 3440), (1440, 3439), (720, 1720), (360, 860)):
                raise ValueError(f"Invalid game frame {image}")
            sample = features(frame)
            labels = np.full((360, 860), 255, np.uint8)
            for name, polygons in annotations.items():
                label = classes.index(name)
                for points in polygons:
                    cv.fillPoly(labels, [np.array(points, np.int32).reshape(-1, 2)], label)
            for idx, group in enumerate(groups):
                group.append(sample[labels[1::2, 1::2] == idx])
    rng = np.random.default_rng(42)
    cv.setRNGSeed(42)
    rows = [np.concatenate(group) for group in groups]
    print(dict(zip(classes, map(len, rows))))
    size = min(12000, *map(len, rows))
    if size < 300:
        raise ValueError("Label more examples of each material before fitting")
    data = np.concatenate([row[rng.choice(len(row), size, replace=False)] for row in rows])
    targets = np.repeat(np.arange(len(rows), dtype=np.int32), size)
    forest = cv.ml.RTrees_create()
    forest.setMaxDepth(14)
    forest.setMinSampleCount(8)
    forest.setTermCriteria((cv.TERM_CRITERIA_MAX_ITER, 12 if paving else 24, 0))
    if not forest.train(data, cv.ml.ROW_SAMPLE, targets):
        raise RuntimeError("Could not fit terrain model")
    output.parent.mkdir(exist_ok=True, parents=True)
    forest.save(str(output))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("labels", nargs="+", type=Path)
    parser.add_argument("--paving", action="store_true", help="Fit the binary mosaic paving classifier")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    train(args.labels, args.output or (PAVING_MODEL if args.paving else MODEL), paving=args.paving)
