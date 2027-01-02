"""Location-independent motion forecasts and trajectory values. No game input."""
from collections import deque
from functools import lru_cache
import math

import numpy as np

from src.navigation.policy import MODEL, WALK, YAW
from src.navigation.terrain import BLOCKED, PATH, STREET


WEIGHTS = MODEL.with_name("temporal.npz")
HISTORY = 8
TRACK_TTL = 2.4
DT = .3
TIMES = np.arange(1, 16, dtype=np.float32)*DT
N = len(TIMES)


def network(x, params):
    w, b, u, c, v, d = params
    return np.maximum(0, np.maximum(0, x @ w + b) @ u + c) @ v + d


@lru_cache(maxsize=1)
def weights():
    with np.load(WEIGHTS, allow_pickle=False) as f:
        models = [tuple(f[name+str(i)] for i in range(6)) for name in ("motion", "value")]
    for net, dims in zip(models, ((4*HISTORY+1, 64, 48, 3), (6+4*N, 64, 32, 1))):
        for i, (a, b) in enumerate(zip(dims, dims[1:])):
            if (net[2*i].shape != (a, b) or net[2*i+1].shape != (b,)
                    or not all(np.isfinite(p).all() for p in net[2*i:2*i+2])):
                raise ValueError("Invalid temporal navigation model")
    return models


def history_features(samples):
    """Newest first. Relative positions and seconds, plus a valid sample bit."""
    centered = samples.copy()
    centered[..., :3] -= samples[..., :1, :3]
    centered[..., :3] *= centered[..., 3:]
    return centered.reshape(len(samples), 4*HISTORY)


def forecast(samples, horizons, params):
    context = history_features(samples)
    x = np.concatenate((np.broadcast_to(context[:, None], (*horizons.shape, context.shape[-1])),
                        horizons[..., None]), axis=-1)
    pred = network(x, params)
    mean = samples[:, :1, :2] + pred[..., :2]
    sigma = np.exp(np.clip(pred[..., 2], -4., 2.))
    return mean, sigma


def rotate(points, angle):
    """Camera to fixed local axes at a clockwise camera bearing."""
    c, s = math.cos(math.radians(angle)), math.sin(math.radians(angle))
    return points @ np.array([[c, -s], [s, c]], np.float32)


class Track:
    def __init__(self, uid):
        self.uid = uid
        self.samples = deque(maxlen=HISTORY)

    def add(self, x, y, radius, now):
        self.samples.appendleft((x, y, now, 1))
        self.last, self.radius = now, radius


class Tracker:
    """Associate unordered observations to persistent, independently moving tracks."""
    def __init__(self, params, *, lifetime=TRACK_TTL):
        self.params = params
        self.lifetime = lifetime
        self.projection = params
        self.tracks = []
        self.next_id = 0

    def predict(self, now, times, *, association=False):
        samples = np.zeros((len(self.tracks), HISTORY, 4), np.float32)
        for i, track in enumerate(self.tracks):
            # Times stay small even when the system monotonic clock is large.
            for j, (x, y, stamp, valid) in enumerate(track.samples):
                samples[i, j] = (x, y, stamp-now, valid)
        return forecast(samples, times[None]-samples[:, :1, 2], self.params if association else self.projection)

    def update(self, observations, now, origin=(0., 0.)):
        self.tracks = [t for t in self.tracks if 0 <= now-t.last <= self.lifetime]
        matched = {}
        if self.tracks and len(observations):
            centers, sigma = self.predict(now, np.zeros(1, np.float32), association=True)
            # Gaussian negative log likelihood. The observation error grows
            # with depth. Reject outliers and never reuse a detection twice.
            xy = np.asarray(observations)[:, :2]
            delta = centers-xy[None]
            variance = sigma**2 + (.10+.065*np.linalg.norm(xy-origin, axis=1))**2
            normalized = (delta**2).sum(2)/variance
            costs = normalized + 2*np.log(variance)
            used = set()
            for _, i, j in sorted((costs[i, j], i, j) for i, j in zip(*np.where(normalized < 12))):
                if i not in used and j not in matched:
                    matched[j] = self.tracks[i]
                    used.add(i)
        for j, obs in enumerate(observations):
            if j not in matched:
                matched[j] = Track(self.next_id)
                self.next_id += 1
                self.tracks.append(matched[j])
            matched[j].add(*obs, now)
        return [matched[j].uid for j in range(len(observations))]


def trajectories():
    # Kinematic action library. All first controls get identical branches.
    first, second, third = np.indices((len(YAW), 5, 3)).reshape(3, -1)
    targets = np.stack((YAW[first], np.linspace(-80, 80, 5)[second],
                        np.linspace(-65, 65, 3)[third])).cumsum(0)
    angle = np.zeros(len(first))
    path = []
    for t in range(N):
        turn = np.clip(targets[int(t >= 3)+int(t >= 8)]-angle, -115*DT, 115*DT)
        mid = np.radians(angle+turn/2)
        path.append(np.stack((np.sin(mid), np.cos(mid)), axis=-1)*DT*(WALK[first] | (t >= 3))[:, None])
        angle += turn
    return np.cumsum(path, axis=0).transpose(1, 0, 2).astype(np.float32), first


PATHS, FIRST = trajectories()


def value_features(heading, previous, ids, walls, gaps, sigma, revisits):
    """One row per possible trajectory. No coordinates, route IDs or species."""
    angle = np.radians(heading)[:, None]
    paths, actions = PATHS[ids], FIRST[ids]
    progress = np.sin(angle)[..., None]*paths[..., 0]+np.cos(angle)[..., None]*paths[..., 1]
    yaw = YAW[actions]
    context = np.stack((progress[..., 2], progress[..., 7]/2.4, progress[..., -1]/4.5,
                        np.cos(angle-np.radians(yaw)), WALK[actions], previous[:, None]*yaw < 0), axis=-1)
    return np.concatenate((context, walls, np.clip(gaps, -1, 2)*.5,
                           np.minimum(sigma, 2)*.5, revisits), axis=-1).astype(np.float32)


CELL = .1
CENTER = 52
GRID = (np.indices((2*CENTER+1,)*2, dtype=np.float32)[::-1].transpose(1, 2, 0)-CENTER)*CELL
PROBES = PATHS[:, :, None, :] + np.array([[-.15, 0], [0., 0], [.15, 0]], np.float32)


class SpatialMemory:
    """A bounded patch around the moving camera. Visits are observations, not obstacles."""
    def __init__(self, *, terrain=False):
        self.center = np.zeros(2, int)
        self.floor = np.zeros((*GRID.shape[:2], 2), np.float32) if terrain else None
        self.blocked = np.zeros(GRID.shape[:2], np.float32)
        self.seen = np.full_like(self.blocked, -np.inf, dtype=np.float64)
        self.trail = deque(maxlen=24)

    def update(self, position, yaw, now, camera, votes):
        center = np.rint(position/CELL).astype(int)
        dx, dy = (self.center-center).clip(-len(GRID), len(GRID))
        if dx or dy:
            self.center = center
            if self.floor is not None:
                self.floor = np.roll(self.floor, (dy, dx), (0, 1))
            self.blocked = np.roll(self.blocked, (dy, dx), (0, 1))
            self.seen = np.roll(self.seen, (dy, dx), (0, 1))
            if dx > 0:
                self.seen[:, :dx] = -np.inf
            elif dx < 0:
                self.seen[:, dx:] = -np.inf
            if dy > 0:
                self.seen[:dy] = -np.inf
            elif dy < 0:
                self.seen[dy:] = -np.inf
        relative = (position-center*CELL).astype(np.float32)
        local = rotate(GRID-relative, -yaw)
        px, py = camera.pixel(local[..., 0], local[..., 1])
        col, row = np.rint(px/8).astype(int), np.rint(py/8).astype(int)
        valid = ((local[..., 1] >= 0) & (row >= 0) & (row < votes.shape[0])
                 & (col >= 0) & (col < votes.shape[1]))
        y, x = np.where(valid)
        samples = votes[row[y, x], col[y, x]]
        visible = samples.sum(1) > 0
        self.blocked[y[visible], x[visible]] = samples[visible, BLOCKED]
        if self.floor is not None:
            self.floor[y[visible], x[visible]] = samples[visible][:, [STREET, PATH]]
        self.seen[y[visible], x[visible]] = now
        while self.trail and now-self.trail[0][0] > 12:
            self.trail.popleft()
        if not self.trail or np.linalg.norm(self.trail[-1][1]-position) > .35:
            self.trail.append((now, position.copy()))
        return relative

    def observe(self, position, yaw, now, camera, votes):
        relative = self.update(position, yaw, now, camera, votes)
        probes = np.rint((rotate(PROBES, yaw)+relative)/CELL).astype(int)+CENTER
        index = probes[..., 1], probes[..., 0]
        walls = np.where(now-self.seen[index] <= 6, self.blocked[index], 0).max(2)
        visits = np.zeros(PATHS.shape[:2], np.float32)
        if len(self.trail) > 1:
            trail = rotate(np.stack([p for _, p in self.trail])-position, -yaw)
            for x, y in trail[:-1]:
                distance = (PATHS[..., 0]-x)**2 + (PATHS[..., 1]-y)**2
                np.maximum(visits, np.exp(-distance/.32), out=visits)
        return walls, visits


class Planner:
    """Replan on every observation. The network ranks all legal actions."""
    label = "Temporal "

    def __init__(self):
        motion, self.value = weights()
        self.tracker = Tracker(motion)
        self.memory = SpatialMemory()
        self.position = np.zeros(2, np.float32)

    def decide(self, votes, camera, heading, yaw, observations, now, previous_turn=0):
        # Observations and odometry use the same fixed local axes. Only
        # relative coordinates are ever exposed to learned models.
        obs = [(x+self.position[0], y+self.position[1], r) for x, y, r in observations]
        self.ids = self.tracker.update(obs, now, self.position)
        walls, visits = self.memory.observe(self.position, yaw, now, camera, votes)
        gap = np.full(PATHS.shape[:2], 10., np.float32)
        sigma = np.zeros_like(gap)
        if self.tracker.tracks:
            mean, uncertainty = self.tracker.predict(now, TIMES)
            centers = rotate(mean-self.position, -yaw)
            for track, xy, std in zip(self.tracker.tracks, centers, uncertainty):
                distance = np.sqrt(((PATHS-xy)**2).sum(-1))-track.radius
                sigma = np.where(distance < gap, std, sigma)
                np.minimum(gap, distance, out=gap)
        x = value_features(np.array([heading]), np.array([previous_turn]),
                           np.arange(len(PATHS))[None], walls[None], gap[None],
                           sigma[None], visits[None])
        scores = network(x[0], self.value).reshape(len(YAW), -1).max(1)
        if not np.isfinite(scores).all():
            raise RuntimeError("Quest invalid temporal scores")
        # Same separate 0.6-second emergency veto as the base policy.
        first = slice(None, None, len(PATHS)//len(YAW))
        unsafe = WALK & ((gap[first, :2].min(1) <= 0) | (walls[first, :2].max(1) > .65))
        return int(np.where(unsafe, -np.inf, scores).argmax()), unsafe, scores
