"""Fit per-action contact probabilities on randomized, rendered obstacle approaches."""
import argparse
from pathlib import Path

import cv2 as cv
import numpy as np

from src.navigation import clearance as net
from src.navigation.camera import FloorCamera
from src.navigation.horizon import LIVE_WALK
from src.navigation.temporal import rotate
from tools.nav_sim.camera import render, sense
from tools.nav_sim.recorded import apply_textures, textures
from tools.nav_sim.world import Box, World


def scene(rng, *, challenge=False):
    # Rotate the camera around independent faces, posts and corners.
    yaw = rng.uniform(-110., 110.)
    gap = .121 + rng.random()**1.6*1.35
    half = rng.choice([.1, .24, 1., 4.])
    x = rng.uniform(-half-.25, half+.25)
    boxes = [Box(x-half, gap, x+half, gap+rng.uniform(.12, 1.), rng.uniform(.22, 1.8))]
    if challenge or rng.random() < .4:
        sign = rng.choice([-1., 1.])
        edge = rng.uniform(.14, 1.1)
        lo, hi = sorted([edge*sign, (edge+.45)*sign])
        boxes.append(Box(lo, -.25, hi, rng.uniform(.25, 2.), rng.uniform(.3, 1.6)))
    return World((0., 0.), (0., 3.), (), tuple(boxes), (), yaw, 4., rng.uniform(.95, 1.05))


def examples(seed, count, bank=None, *, challenge=False):
    rng = np.random.default_rng(seed)
    rows, labels = [], []
    for _ in range(count):
        world = scene(rng, challenge=challenge)
        ids = render(world, world.start, world.yaw, 0.)
        votes, _ = sense(ids, 0., rng, .04)
        votes[:50] = votes[150:] = 0.
        if bank is not None:
            apply_textures(votes, bank, rng)
        # Shift, blur and occlude the sensed wall independently of the label.
        votes = cv.blur(votes, (3, 3))
        w = rng.integers(13, 29)
        votes[75:144, 215-w:215+w] = 0.
        camera = FloorCamera(370.+rng.normal(0., 24.), 1100.+rng.normal(0., 14.))
        lead = rng.uniform(-25., 25.) if rng.random() < .65 else 0.
        running = rng.random() < .7
        features = net.features(votes, camera, lead, running)
        end = rotate(net.displacements(lead, running), world.yaw)
        rows.append(features[LIVE_WALK])
        labels.extend(any(b.intersects(world.start, point) for b in world.boxes)
                      for point in end[LIVE_WALK])
    return np.vstack(rows), np.array(labels, np.float32)


def fit(x, y, seed, epochs=24, *, network=net):
    """Adam on binary cross entropy. Split by scene before building action rows."""
    rng = np.random.default_rng(seed)
    params = rng.normal(0., .1, network.SIZE).astype(np.float32)
    m = np.zeros_like(params)
    v = np.zeros_like(params)
    step = 0
    for _ in range(epochs):
        order = rng.permutation(len(y))
        for start in range(0, len(y), 256):
            idx = order[start:start+256]
            a = x[idx]
            hidden, p = network.forward(a, params)
            error = (p-y[idx])/len(idx)
            dh = (hidden>0)*error[:, None]*network.unpack(params)[2]
            grad = np.concatenate(((a.T @ dh).ravel(), dh.sum(0), hidden.T @ error, [error.sum()]))
            step += 1
            m = .9*m + .1*grad
            v = .999*v + .001*grad**2
            params -= .003*(m/(1-.9**step))/(np.sqrt(v/(1-.999**step))+1e-8)
    return params


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--seed", type=int, default=86930000)
    parser.add_argument("--scenes", type=int, default=8000)
    parser.add_argument("--recordings", nargs="+", type=Path)
    args = parser.parse_args()
    bank = textures(args.recordings, args.seed) if args.recordings else None
    params = fit(*examples(args.seed, args.scenes, bank), args.seed)
    np.savez_compressed(args.output, params=params)
    test, labels = examples(args.seed+100000, 1500, bank, challenge=True)
    hit = net.forward(test, params)[1] >= .5
    print("Action labels", len(labels), "contact recall", hit[labels==1].mean(),
          "false positive rate", hit[labels==0].mean())
