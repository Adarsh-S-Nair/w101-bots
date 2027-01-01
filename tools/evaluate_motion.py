"""Independent forecast benchmark on elliptical patrol loops with sensor gaps."""
import argparse

import numpy as np

from src.navigation.temporal import HISTORY, forecast, weights


def evaluate(seed, count, *, rollout=False):
    rng = np.random.default_rng(seed)
    times = np.array([.3, .9, 1.8, 3.6], np.float32)
    periods = rng.uniform(5., 17., (count, 1))
    phase = rng.uniform(-np.pi, np.pi, (count, 1))
    direction = rng.uniform(-np.pi, np.pi, (count, 1))
    major = periods*rng.uniform(.35, 1.12, (count, 1))/(2*np.pi)
    minor = major*rng.uniform(.15, .9, (count, 1))

    def at(t):
        angle = phase+2*np.pi*t/periods
        x, y = major*np.cos(angle), minor*np.sin(angle)
        c, s = np.cos(direction), np.sin(direction)
        return np.stack((x*c-y*s, y*c+x*s), axis=-1)

    cadence = rng.uniform(.14, .4, (count, HISTORY))
    cadence *= rng.choice([1, 2, 3], cadence.shape, p=[.75, .2, .05])
    cadence[:, 0] = 0
    stamp = -cadence.cumsum(1)
    observed = at(stamp)+rng.normal(0, .09, (count, HISTORY, 2))
    samples = np.concatenate((observed, stamp[..., None], np.ones_like(stamp[..., None])), axis=-1)
    horizons = np.broadcast_to(times, (count, len(times)))
    truth = at(horizons)
    if rollout:
        from src.navigation.rollout import coverage
        params = coverage()
    else:
        params = weights()[0]
    mean, sigma = forecast(samples.astype(np.float32), horizons, params)
    # Least squares straight-line extrapolation on the four most recent views.
    t = stamp[:, :4, None]
    centered = t-t.mean(1, keepdims=True)
    velocity = (observed[:, :4]*centered).sum(1)/(centered**2).sum(1)
    linear = observed[:, :4].mean(1, keepdims=True)+velocity[:, None]*(horizons[..., None]-t.mean(1, keepdims=True))
    errors = [np.linalg.norm(pred-truth, axis=-1) for pred in (observed[:, :1], linear, mean)]
    return np.column_stack((times, *(err.mean(0) for err in errors), (errors[-1] <= 2*sigma).mean(0)))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, default=141000)
    parser.add_argument("--count", type=int, default=4096)
    parser.add_argument("--rollout", action="store_true")
    args = parser.parse_args()
    print("seconds  last_seen  linear  learned  within_2_sigma")
    for row in evaluate(args.seed, args.count, rollout=args.rollout):
        print(" ".join(f"{x:8.3f}" for x in row))
