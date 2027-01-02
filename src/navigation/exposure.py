"""Short-term pull probability for each available input, using tracked contacts."""
import numpy as np

from src.navigation.horizon import BACK, BACK_SECONDS, BACK_SPEED, LIVE_WALK, LIVE_YAW
from src.navigation.temporal import rotate

TIMES = np.array([.15, .4, .65, .9, 1.15], np.float32)
INPUTS = len(TIMES)*5
HIDDEN = 24
SIZE = (INPUTS+2)*HIDDEN+1


def pulses(running, speed=1.4, lag=.15, gain=1.):
    """Constant continuation after a single key pulse, in the avatar frame."""
    turn = np.clip(LIVE_YAW, -34.5, 34.5)[:, None]
    span = np.abs(turn)/150.
    t = np.maximum(TIMES-lag, 0.)
    a = np.radians(turn*gain)
    turning = np.minimum(t, span)
    mid = .5*a*turning/np.maximum(span, 1.e-6)
    after = t-turning
    x = (np.sin(mid)*turning+np.sin(a)*after)*LIVE_WALK[:, None]
    y = (np.cos(mid)*turning+np.cos(a)*after)*LIVE_WALK[:, None]
    y[BACK] = -BACK_SPEED*np.minimum(BACK_SECONDS, t)
    y += running*np.minimum(TIMES, lag)
    return speed*np.stack((x,y), axis=-1)


def features(planner, now):
    tracks = planner.tracker.tracks
    if not tracks:
        return None
    xy, sigma = planner.tracker.predict(now, TIMES)
    endpoints = planner.position+rotate(pulses(planner.running), planner.pose.yaw+planner.lead)
    gaps = np.linalg.norm(xy[None]-endpoints[:, None], axis=-1)
    gaps -= np.array([t.radius for t in tracks])[None, :, None]
    i = gaps.argmin(1)
    step = np.arange(len(TIMES))
    age = np.array([now-t.last for t in tracks])
    support = np.array([len(t.samples) for t in tracks])
    inputs = (np.tanh(gaps.min(1)), sigma[i, step], age[i], support[i]/8.,
              np.log1p(np.exp(-gaps).sum(1)))
    return np.stack(inputs, axis=-1).reshape(len(LIVE_WALK), INPUTS).astype(np.float32)


def unpack(params):
    first = params[:INPUTS*HIDDEN].reshape(INPUTS, HIDDEN)
    bias, second = params[INPUTS*HIDDEN:-1].reshape(2, HIDDEN)
    return first, bias, second, params[-1]


def forward(rows, params):
    w, b, v, c = unpack(params)
    hidden = np.maximum(rows @ w+b, 0.)
    return hidden, 1./(1.+np.exp(-np.clip(hidden @ v+c, -35., 35.)))
