"""Train a shared action-value network from counterfactual movement rollouts."""
import argparse
from pathlib import Path

import numpy as np

from src.navigation.policy import MODEL, PATHS, TIME, WALK, features, predict, separation


def batch(rng, n):
    # Each draw is a new egocentric scene. No game route, player input,
    # previous planner decision or map name is a target.
    heading = rng.uniform(-180, 180, n)
    heading[:n//2] *= .32
    walls = np.zeros((n, len(PATHS), len(TIME)), np.float32)
    for _ in range(4):
        center = rng.uniform((-2.8, -.4), (2.8, 3.), (n, 2))
        half = rng.uniform((.08, .08), (1.1, .7), (n, 2))
        # Keep the spawn free. Generate independent walls, corners and posts.
        center[(abs(center)-half).max(-1) < .32] += 5
        d = abs(PATHS-center[:, None, None])-half[:, None, None]
        np.maximum(walls, np.clip((.23-d.max(-1))/.18, 0, 1), out=walls)
    agents = rng.uniform([-3., -.5, -1., -.8, .6], [3., 4., 1., .8, 1.15], (n, 4, 5))
    agents[:, :, 0] += np.where(
        (np.linalg.norm(agents[:, :, :2], axis=-1) < agents[:, :, 4]+.12) |
        (np.arange(4) >= rng.integers(0, 5, (n, 1))), 10., 0.)
    truth = separation(agents)
    # Train on noisy observations, score on actual motion. A collision
    # ends a rollout. Otherwise reward progress toward the sampled goal.
    goal = np.stack((np.sin(np.radians(heading)), np.cos(np.radians(heading))), axis=-1)
    goal *= rng.uniform(2.4, 15., (n, 1))
    progress = np.linalg.norm(goal, axis=1)[:, None]-np.linalg.norm(goal[:, None]-PATHS[:, -1], axis=-1)
    failed = (walls > .5) | (truth <= 0)
    first = np.where(failed, TIME, 3.).min(axis=-1)
    returns = np.where(first < 3., -4.+first, progress)
    agents[:, :, :4] += rng.normal(size=(n, 4, 4))*[.055, .055, .085, .085]
    sensed = np.clip(walls+rng.normal(0, .08, walls.shape), 0, 1)
    x = features(heading, sensed, separation(agents))
    return x, returns.astype(np.float32), failed, progress


def fit(x, y, epochs, rng):
    def layer(a, b):
        return (rng.normal(size=(a, b)).astype(np.float32)*np.sqrt(2/a), np.zeros(b, np.float32))

    params = [*layer(x.shape[-1], 48), *layer(48, 24), *layer(24, 1)]
    m, v = [[np.zeros_like(p) for p in params] for _ in range(2)]
    step = 0
    for epoch in range(epochs):
        order = rng.permutation(len(x))
        for start in range(0, len(order), 1024):
            ids = order[start:start+1024]
            a = x[ids]
            w, b, u, c, z, d = params
            h = np.maximum(a @ w+b, 0)
            j = np.maximum(h @ u+c, 0)
            error = (j @ z+d-y[ids, None])/len(ids)
            dj = (error @ z.T)*(j > 0)
            dh = (dj @ u.T)*(h > 0)
            grads = (a.T @ dh, dh.sum(0), h.T @ dj, dj.sum(0), j.T @ error, error.sum(0))
            step += 1
            lr = .003*(1-.9*epoch/epochs)*np.sqrt(1-.999**step)/(1-.9**step)
            for i, g in enumerate(grads):
                m[i] = .9*m[i]+.1*g
                v[i] = .999*v[i]+.001*g*g
                params[i] -= lr*m[i]/(np.sqrt(v[i])+1e-8)
    return params


def evaluate(params, seed, n=3000):
    x, y, failed, progress = batch(np.random.default_rng(seed), n)
    rows = np.arange(n)
    for label, action in (("network", predict(x, params).argmax(1)),
                          ("goal only", progress.argmax(1)), ("oracle", y.argmax(1))):
        print(label, "mean return", round(y[rows, action].mean(), 3),
              "first 0.8s contact", round(failed[rows, action, :4].any(1).mean(), 4),
              "forward", round(WALK[action//3].mean(), 3))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=MODEL)
    parser.add_argument("--seed", type=int, default=143)
    parser.add_argument("--batches", type=int, default=32)
    parser.add_argument("--epochs", type=int, default=10)
    args = parser.parse_args()
    rng = np.random.default_rng(args.seed)
    samples = [batch(rng, 512)[:2] for _ in range(args.batches)]
    x, y = (np.concatenate(a) for a in zip(*samples))
    print(len(x), "scenes,", y.size, "rollouts", flush=True)
    params = fit(x.reshape(-1, x.shape[-1]), y.ravel(), args.epochs, rng)
    evaluate(params, args.seed+1)
    np.savez_compressed(args.output, **{f"p{i}": p for i, p in enumerate(params)})
