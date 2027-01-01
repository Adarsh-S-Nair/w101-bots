"""Offline training on randomized local scenes, with no game or evaluation layouts."""
import argparse
from pathlib import Path

import numpy as np
import torch
from torch import nn

from src.navigation.temporal import (HISTORY, PATHS, TIMES, WEIGHTS,
                                     forecast, history_features, value_features)


def motion_data(rng, n, *, straight=False):
    # Randomly oriented lines, curves and reversals. Jitter the sensor,
    # cadence, visible history, dropouts and coherent changes of perspective.
    step = rng.uniform(.14, .50, (n, HISTORY))
    step *= rng.choice([1, 2, 3], (n, HISTORY), p=[.80, .15, .05])
    step[:, 0] = 0
    stamp = -step.cumsum(1)
    speed = rng.uniform(.05, 1.18, (n, 1))
    direction = rng.uniform(-np.pi, np.pi, (n, 1))
    turn = rng.uniform(-1.35, 1.35, (n, 1))*(rng.random((n, 1)) < .65)
    # Vary the two velocity components independently, from narrow
    # back-and-forth sweeps to full rotations at constant speed.
    aspect = rng.uniform(.08, 1, (n, 1))
    if straight:
        turn.fill(0)
        aspect.fill(1)
    axis = rng.uniform(-np.pi, np.pi, (n, 1))
    reversal = rng.uniform(-4, 8, (n, 1))
    reversal[rng.random(n) < .6] = 10

    def position(t):
        elapsed = np.minimum(t, 2*reversal-t)
        mid = direction+turn*elapsed/2
        length = speed*elapsed*np.sinc(turn*elapsed/(2*np.pi))
        x, y = length*np.sin(mid), length*np.cos(mid)*aspect
        c, s = np.cos(axis), np.sin(axis)
        return np.stack((x*c-y*s, y*c+x*s), axis=-1)

    past = position(stamp)
    noise = rng.uniform(.025, .17, (n, 1, 1))
    past += rng.normal(size=past.shape)*noise
    jump = rng.normal(0, .34, (n, 1, 2))*(rng.random((n, 1, 1)) < .35)
    past += jump*(stamp[:, :, None] > rng.uniform(-1.2, 0, (n, 1, 1)))
    count = rng.integers(1, HISTORY+1, (n, 1))
    count[rng.random(n) < .45] = HISTORY
    samples = np.concatenate((past, stamp[..., None], (np.arange(HISTORY) < count)[..., None]), axis=2)
    return samples.astype(np.float32), position


def fit(x, y, dims, epochs, motion=False):
    model = nn.Sequential(nn.Linear(x.shape[1], dims[0]), nn.ReLU(),
                          nn.Linear(*dims), nn.ReLU(), nn.Linear(dims[1], 3 if motion else y.shape[1]))
    optimizer = torch.optim.AdamW(model.parameters(), lr=.003)
    x, y = torch.from_numpy(x).float(), torch.from_numpy(y).float()
    for epoch in range(epochs):
        optimizer.param_groups[0]["lr"] = .003*(1-.93*epoch/epochs)
        for indices in torch.randperm(len(x)).split(1024):
            pred = model(x[indices])
            if motion:
                log_std = pred[:, 2].clamp(-4, 2)
                error = (pred[:, :2]-y[indices]).square().mean(1)
                loss = (.5*error*torch.exp(-2*log_std)+log_std).mean()
            else:
                loss = (pred-y[indices]).square().mean()
            optimizer.zero_grad(set_to_none=True)
            loss.backward()
            optimizer.step()
    return tuple(p.detach().numpy().T.copy() for p in model.parameters())


def train_motion(rng, epochs):
    samples, position = motion_data(rng, 393216)
    t = rng.uniform(0, 6.9, (len(samples), 1))
    t[:len(samples)//2] *= .2
    x = np.column_stack((history_features(samples), t))
    return fit(x.astype(np.float32), position(t)[:, 0]-samples[:, 0, :2], (64, 48), epochs, True)


def scenes(rng, motion, n=256, branches=48):
    ids = rng.integers(0, len(PATHS), (n, branches))
    paths = PATHS[ids]
    heading = rng.uniform(-180, 180, n)
    heading[:n//2] *= .35
    previous = rng.integers(-1, 2, n)
    empty = np.zeros(paths.shape[:-1], np.float32)
    walls, gaps, sigma, actual = empty.copy(), empty+10, empty.copy(), empty+10
    # Mix open ground, isolated obstructions and long opaque barriers.
    for j in range(6):
        center = rng.uniform([-4, -.7], [4, 4.8], (n, 2)).astype(np.float32)
        half = rng.uniform(.06, 1.05, (n, 2)).astype(np.float32)
        if j == 0:
            half[np.arange(n), rng.integers(2, size=n)] *= rng.uniform(1, 4, n)
        center[rng.random(n) < .18] += 10
        center[(abs(center)-half).max(1) < .34] += 10
        distance = (abs(paths-center[:, None, None])-half[:, None, None]).max(-1)
        np.maximum(walls, np.clip((.27-distance)/.22, 0, 1), out=walls)
    count = rng.integers(0, 5, n)
    for j in range(4):
        history, position = motion_data(rng, n, straight=rng.random() < .45)
        age = rng.exponential(.27, (n, 1)).clip(0, 2.4).astype(np.float32)
        age[:n//2] = 0
        t = TIMES[None]+age
        mean, uncertainty = forecast(history, t, motion)
        offset = rng.uniform([-3.6, -.8], [3.6, 5], (n, 2))
        radius = rng.uniform(.78, 1.24, n)
        offset[(np.linalg.norm(offset, axis=1) < radius+.07) | (count <= j)] += 15
        origin = offset[:, None]-position(age)
        truth = position(t)+origin
        projected = mean+origin
        sensed = np.linalg.norm(paths-projected[:, None], axis=-1)-1.03
        sigma = np.where(sensed < gaps, uncertainty[:, None], sigma)
        np.minimum(gaps, sensed, out=gaps)
        true_gap = np.linalg.norm(paths-truth[:, None], axis=-1)-radius[:, None, None]
        np.minimum(actual, true_gap, out=actual)
    # Sample trails with random curvature. A repeated visit is a cost in
    # the training return, never an exclusion at inference.
    revisit = empty.copy()
    a = rng.uniform(-np.pi, np.pi, n)
    a[:n//2] = rng.normal(np.pi, .48, n//2)
    point = np.zeros((n, 2))
    for _ in range(7):
        a += rng.normal(0, .47, n)
        point += np.column_stack((np.sin(a), np.cos(a)))*.52
        squared = ((paths-point[:, None, None])**2).sum(-1)
        np.maximum(revisit, np.exp(-squared/.32), out=revisit)
    revisit[rng.random(n) < .24] = 0
    observed = np.clip(walls+rng.normal(0, .07, walls.shape), 0, 1)
    observed[rng.random(walls.shape) < .02] = 0
    x = value_features(heading, previous, ids, observed, gaps, sigma, revisit)
    # Privileged future positions are only used to score simulated outcomes.
    goal = np.column_stack((np.sin(np.radians(heading)), np.cos(np.radians(heading))))
    goal *= rng.uniform(3, 18, (n, 1))
    progress = np.linalg.norm(goal, axis=1)[:, None, None]-np.linalg.norm(goal[:, None, None]-paths, axis=-1)
    # Reward distance earned up to the first contact. Far-future errors
    # count less, but losing clearance early still dominates progress.
    discount = np.exp(-.53*TIMES)
    delta = np.diff(progress, axis=-1, prepend=0.)
    alive = np.minimum.accumulate((walls < .5) & (actual > 0), axis=-1)
    success = ((delta-.09*revisit)*alive*discount).sum(-1)
    loss = ((~alive)*discount).max(-1)
    near_miss = (np.clip(1-actual/.38, 0, 1)*discount).max(-1)
    returns = success - 8*loss - 2*near_miss + .42*x[..., 3] - .22*x[..., 5]
    returns += .7*np.minimum(progress[..., 2], 0)
    return x.reshape(n*branches, -1), returns.reshape(-1, 1).astype(np.float32)


def train(seed, batches, epochs, output):
    torch.set_num_threads(2)
    torch.manual_seed(seed)
    rng = np.random.default_rng(seed)
    motion = train_motion(rng, epochs)
    print("Forecast trained", flush=True)
    data = [scenes(rng, motion) for _ in range(batches)]
    x, y = (np.concatenate(vals) for vals in zip(*data))
    print(len(x), "candidate trajectories", flush=True)
    value = fit(x, y, (64, 32), epochs)
    np.savez_compressed(output, **{name+str(i): p for name, net in
                        (("motion", motion), ("value", value)) for i, p in enumerate(net)})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, default=501)
    parser.add_argument("--batches", type=int, default=96)
    parser.add_argument("--epochs", type=int, default=18)
    parser.add_argument("--output", type=Path, default=WEIGHTS)
    args = parser.parse_args()
    train(args.seed, args.batches, args.epochs, args.output)
