"""Learned action values in the wizard's local frame, shared with offline training."""
from functools import lru_cache
from pathlib import Path

import numpy as np

from src.navigation.local_map import rotation
from src.navigation.terrain import BLOCKED


MODEL = Path(__file__).resolve().parents[2] / "assets/navigation/policy.npz"
# Each row describes an available control, not a route. Evaluate three
# possible continuations, execute only the first control, then observe again.
YAW = np.array([0, -12, 12, -25, 25, -42, 42, -65, 65, 0, -65, 65], np.float32)
WALK = np.arange(len(YAW)) < 9
TIME = np.arange(1, 13, dtype=np.float32)*.2


def trajectories():
    first = YAW[:, None, None]
    second = np.array([0, -40, 40], np.float32)[None, :, None]
    elapsed = TIME-.1
    yaw = np.sign(first)*np.minimum(abs(first), elapsed*115)
    yaw = yaw + second*np.clip((elapsed-.8)*2.5, 0, 1)
    moving = WALK[:, None, None] | (TIME > .8)
    radians = np.radians(yaw)
    xy = np.stack((np.sin(radians), np.cos(radians)), axis=-1)
    return np.cumsum(xy*moving[..., None]*.2, axis=-2).reshape(-1, len(TIME), 2)


PATHS = trajectories()


def separation(agents):
    """Nearest moving body at each sample. Agents are x, y, vx, vy, radius."""
    n = len(agents)
    gap = np.full((n, len(PATHS), len(TIME)), 2., np.float32)
    for mob in agents.transpose(1, 0, 2):
        future = mob[:, None, :2] + TIME[None, :, None]*mob[:, None, 2:4]
        d = future[:, None] - PATHS
        np.minimum(gap, np.sqrt((d*d).sum(-1))-mob[:, None, None, 4], out=gap)
    return gap


def features(heading, walls, gaps):
    """Identical representation for rendered observations and training worlds."""
    angle = np.radians(np.asarray(heading, np.float32))
    direction = np.stack((np.sin(angle), np.cos(angle)), axis=-1)
    progress = direction @ PATHS[:, -1].T
    early = direction @ PATHS[:, 3].T
    alignment = np.cos(angle[:, None]-np.radians(YAW)).repeat(3, axis=1)
    controls = np.stack((abs(YAW)/65, WALK), axis=-1).repeat(3, axis=0)
    return np.concatenate((np.stack((progress/2.4, early/.8, alignment), axis=-1),
                           np.broadcast_to(controls, (*progress.shape, 2)),
                           walls, np.clip(gaps, -1., 2.)*.5), axis=-1).astype(np.float32)


@lru_cache(maxsize=1)
def weights():
    with np.load(MODEL, allow_pickle=False) as data:
        params = tuple(data[f"p{i}"] for i in range(6))
    if ([p.shape for p in params] != [(29, 48), (48,), (48, 24), (24,), (24, 1), (1,)]
            or any(not np.isfinite(p).all() for p in params)):
        raise ValueError("Invalid movement policy")
    return params


def predict(x, params):
    w, b, u, c, v, d = params
    hidden = np.maximum(0., x @ w + b)
    return (np.maximum(0., hidden @ u + c) @ v + d)[..., 0]


def observe(votes, camera, heading, tracks, now, track_heading=None):
    # Project the avatar's width along each candidate trajectory. Unknown
    # pixels (including the robe) carry no positive obstacle evidence.
    x, y = camera.pixel(PATHS[:, :, 0, None]+np.array([-.15, 0., .15]), PATHS[:, :, 1, None])
    row = np.clip(np.rint(y/8).astype(int), 0, votes.shape[0]-1)
    col = np.clip(np.rint(x/8).astype(int), 0, votes.shape[1]-1)
    walls = votes[row, col, BLOCKED].max(axis=2)
    c, s = rotation(heading if track_heading is None else track_heading)
    agents = []
    for track in tracks:
        x, y = track.predict(now-track.last)
        agents.append((x*c+y*s, y*c-x*s, track.vx*c+track.vy*s, track.vy*c-track.vx*s, track.radius))
    gaps = separation(np.asarray(agents, np.float32).reshape(1, -1, 5))
    return features([heading], walls[None], gaps)[0], gaps[0]


def decide(votes, camera, heading, tracks, now, *, track_heading=None, previous_turn=0, residual=None):
    x, gap = observe(votes, camera, heading, tracks, now, track_heading)
    values = predict(x, weights())
    if residual is not None:
        # Offline experiment only. Keep the frozen network and veto intact.
        opposite = (previous_turn*YAW < 0).repeat(3)
        context = np.stack((np.minimum(x[:, 1], 0), x[:, 2], opposite, x[:, 4],
                            x[:, 17:21].min(axis=-1)), axis=-1)
        values = values + context @ residual
    scores = values.reshape(len(YAW), 3).max(axis=1)
    if not np.isfinite(scores).all():
        raise RuntimeError("Quest invalid policy scores")
    # Exclude imminent contacts before choosing the highest learned value.
    # Scoring first and then stopping can repeat the same veto forever.
    # Continuations share the same initial 0.8s of movement.
    unsafe = WALK & ((gap[::3, :3].min(axis=1) <= 0) | (x[::3, 5:8].max(axis=1) > .65))
    return int(np.where(unsafe, -np.inf, scores).argmax()), unsafe, scores
