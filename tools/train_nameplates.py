"""Train on reviewed game crops and mine negatives from unoccupied scenes."""
import argparse
import json
from pathlib import Path
import zipfile

import cv2 as cv
import numpy as np

from src.navigation.nameplates import MODEL, features, masks, proposals


def backgrounds(path, stride=4):
    with zipfile.ZipFile(path) as z:
        for name, *_ in json.loads(z.read("run.json"))["views"][::stride]:
            image = cv.imdecode(np.frombuffer(z.read(name), np.uint8), cv.IMREAD_COLOR)
            yield cv.resize(image[:426], (3440, 852))


def fit(folder, output):
    cv.setRNGSeed(941)
    rng = np.random.default_rng(941)
    labels = json.loads((folder/"bodies.json").read_text())
    rows = json.loads((folder/"rows.json").read_text())
    positives, test = [], []
    for file, (split, _, _) in labels.items():
        image = cv.imread(str(folder/file))
        if split == "test":
            test.append(image)
        elif split == "train":
            stem = Path(file).stem
            if stem.isdecimal():
                h = rows[int(stem)][3]
            else:
                ink = max(masks(image), key=lambda m: m[:12].sum())
                h = 4*(5+np.argmin(ink[5:11].sum(1)))
            positives.append((image, h))
    data, target = [], []

    def add(ink, x, y, label):
        data.append(features(ink, x, y))
        target.extend([label]*len(x))

    for image, h in positives:
        for k in range(6):
            crop = image[:144]
            if k % 2:
                small = cv.resize(crop, (120, 72), interpolation=cv.INTER_AREA)
                jpg = cv.imencode(".jpg", small, [cv.IMWRITE_JPEG_QUALITY, 90])[1]
                crop = cv.resize(cv.imdecode(jpg, cv.IMREAD_COLOR), (240, 144))
            ink = max(masks(crop), key=lambda m: m[:12].sum())
            plane = np.zeros((66, 120), np.uint8)
            if k >= 2:
                other = positives[rng.integers(len(positives))][0]
                second = max(masks(other[:144]), key=lambda m: m[:12].sum())
                dx, dy = rng.integers(0, 61), rng.integers(0, 30)
                plane[dy:dy+36, dx:dx+60] = second
            region = plane[15:51, 30:90]
            np.maximum(region, ink, out=region)
            add(plane, rng.integers(56, 65, 8), rng.integers(14, 17, 8), 1+int(h > 28)+int(h > 36))
            if k < 2:
                x, y = np.meshgrid(np.arange(30, 91, 6), np.arange(8, 34, 2))
                bad = (abs(y-15) >= 4) | (abs(x-60) >= 18)
                add(plane, x[bad], y[bad], 0)
    for frame in backgrounds(folder/"commons.zip"):
        for plane in masks(frame):
            y, x = np.where(cv.blur(plane, (28, 5), anchor=(14, 0)) > 40)
            if len(y):
                indices = rng.choice(len(y), min(len(y), 600), replace=False)
                add(plane, x[indices], y[indices], 0)

    def train():
        forest = cv.ml.RTrees_create()
        forest.setMaxDepth(17)
        forest.setMinSampleCount(5)
        forest.setTermCriteria((cv.TERM_CRITERIA_MAX_ITER, 40, 0))
        y = np.array(target, np.int32)
        print(len(positives), "training crops", np.bincount(y), flush=True)
        if not forest.train(np.concatenate(data), cv.ml.ROW_SAMPLE, y):
            raise RuntimeError("Nameplate training failed")
        return forest

    forest = train()
    # Mine confusing real background windows (e.g. lit windows and trees).
    # The negative archive must only contain non-combat scenes.
    for frame in backgrounds(folder/"commons.zip", stride=1):
        for plane in masks(frame):
            y, x = np.where(cv.blur(plane, (30, 5), anchor=(15, 0))[::2, ::4] >= 75)
            if len(y):
                values = features(plane, x*4, y*2)
                votes = forest.getVotes(values, 0)[1:]
                hard = values[votes[:, 0] < .52*votes.sum(1)]
                if len(hard):
                    data.append(hard)
                    target.extend([0]*len(hard))
    forest = train()
    forest.save(str(output))
    hits = sum(any(abs(x-120) < 45 and top < 10 for _, x, top, _ in proposals(img, forest))
               for img in test)
    print("Held-out centered proposals", hits, "/", len(test))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--output", type=Path, default=MODEL)
    args = parser.parse_args()
    fit(args.folder, args.output)
