"""Resample local segmentation uncertainty without replaying a route or action labels."""
import json
from zipfile import ZipFile
import zlib

import numpy as np


def textures(archives, seed):
    """Build four balanced banks of 10x10 vote patches. Labels are estimates.

    Sample the interior of predominantly single-surface regions, retaining
    clustered disagreement, including obstacle votes on apparent ground.
    Missing classes fall back to the synthetic sensor.
    """
    rng = np.random.default_rng(seed)
    banks = [[] for _ in range(4)]
    for path in archives:
        with ZipFile(path) as archive:
            samples = json.loads(archive.read("run.json")).get("policy")
            if not samples:
                raise ValueError(f"No lossless terrain observations in {path}")
            for sample in samples:
                raw = zlib.decompress(archive.read(sample["votes"]))
                votes = np.frombuffer(raw, "<f4").reshape(180, 430, 4)[50:150]
                tiles = votes.reshape(10, 10, 43, 10, 4).transpose(0, 2, 1, 3, 4).reshape(-1, 100, 4)
                means = tiles.mean(1)
                for label, bank in enumerate(banks):
                    valid = np.flatnonzero(means[:, label] >= .7)
                    if len(valid):
                        bank.append(tiles[rng.choice(valid)].copy())
    # Limit the payload sent to each worker and keep common classes from
    # dominating. Do not expose view positions, goals, turns or distances.
    result = np.empty((4, 64, 100, 4), np.float32)
    for label, bank in enumerate(banks):
        if bank:
            result[label] = np.asarray(bank)[rng.choice(len(bank), 64, replace=len(bank) < 64)]
        else:
            result[label] = np.eye(4)[label]
    return result


def apply_textures(votes, bank, rng):
    """Replace random image tiles, preserving simulated occlusions and dropouts."""
    cells = votes[50:150].reshape(10, 10, 43, 10, 4).transpose(0, 2, 1, 3, 4)
    i, j = np.where(rng.random((10, 43)) < .42)
    region = cells[i, j].reshape(-1, 100, 4)
    labels = region.argmax(-1)
    samples = bank[labels, rng.integers(64, size=(len(i), 1)), np.arange(100)]
    np.copyto(region, samples, where=region.any(-1, keepdims=True))
    cells[i, j] = region.reshape(-1, 10, 10, 4)
