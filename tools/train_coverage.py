"""Train forecast weights for extended gaps without game captures or map geometry."""
import argparse
from pathlib import Path

import numpy as np
import torch

from src.navigation.temporal import HISTORY, history_features
from tools.train_temporal import fit


def batch(rng, n):
    dt = rng.uniform(.17, .42, (n, HISTORY))
    dt *= rng.choice([1, 2, 4], dt.shape, p=[.82, .13, .05])
    dt[:, 0] = 0
    times = -dt.cumsum(1)
    speed = rng.uniform(.12, 1.15, (n, 1))
    direction = rng.uniform(-np.pi, np.pi, (n, 1))
    yaw = rng.uniform(-.96, .96, (n, 1))*(rng.random((n, 1)) < .34)
    period = rng.uniform(3.8, 21., (n, 1))
    phase = rng.uniform(0, period)
    reverse = rng.random((n, 1)) < .6

    def position(t):
        # Alternating straight or curved segments, with spontaneous reversals.
        elapsed = period-np.abs((phase+t) % (2*period)-period)-phase
        elapsed = np.where(reverse, elapsed, t)
        angle = yaw*elapsed/2
        length = speed*elapsed*np.sinc(angle/np.pi)
        return np.stack((length*np.sin(direction+angle), length*np.cos(direction+angle)), axis=-1)

    observed = position(times)
    noise = rng.uniform(.024, .11, (n, 1, 1))
    observed += noise*rng.normal(size=observed.shape)
    jitter = rng.normal(0, .21, (n, 1, 2))*(rng.random((n, 1, 1)) < .3)
    observed += jitter*(times[..., None] > rng.uniform(-1.5, 0, (n, 1, 1)))
    valid = np.arange(HISTORY) < rng.integers(1, HISTORY+1, (n, 1))
    valid[rng.random(n) < .46] = True
    samples = np.concatenate((observed, times[..., None], valid[..., None]), axis=2)
    horizon = rng.uniform(0., 9., (n, 1))*rng.choice([.12, .4, 1.], (n, 1), p=[.35, .35, .3])
    x = np.column_stack((history_features(samples), horizon))
    return x.astype(np.float32), (position(horizon)[:, 0]-observed[:, 0]).astype(np.float32)


def train(seed, output):
    torch.set_num_threads(2)
    torch.manual_seed(seed)
    rng = np.random.default_rng(seed)
    data = [batch(rng, 32768) for _ in range(16)]
    x, y = (np.concatenate(part) for part in zip(*data))
    params = fit(x, y, (64, 48), 22, motion=True)
    print(len(x), "occlusion histories")
    np.savez_compressed(output, **{"motion"+str(i): a for i, a in enumerate(params)})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, default=704)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    train(args.seed, args.output)
