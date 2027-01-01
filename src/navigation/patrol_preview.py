"""Counterfactual walking decisions for the manual overlay. No game controls."""
import math

import cv2 as cv
import numpy as np

from src.navigation.arrow import _free_paths, path_heading
from src.navigation.camera import steering_arc
from src.navigation.local_map import FOCAL, Patrols
from src.navigation.patrol_territory import Territory
from src.navigation.terrain import BLOCKED


def _ground(camera, points):
    x, y = points.T * 4
    depth = (camera.feet-camera.horizon)/np.maximum(45, y-camera.horizon)
    return np.column_stack(((x-1720)*depth/FOCAL, (depth-1)/camera.cosine))


def _register(previous, current, camera):
    """Rigid transform between floor views. Reject a bad fit instead of
    interpreting camera rotation or walking as a charging patrol."""
    old, points, before = previous
    if points is None or len(points) < 10:
        return None
    new, status, error = cv.calcOpticalFlowPyrLK(old, current, points, None, winSize=(17, 17), maxLevel=2)
    keep = ((status[:, 0] == 1) & (error[:, 0] < 18)
            & (new[:, 0, 1] > 150) & (new[:, 0, 1] < 294))
    if keep.sum() < 10:
        return None
    start = _ground(before, points[keep, 0])
    end = _ground(camera, new[keep, 0])
    transform, inliers = cv.estimateAffinePartial2D(start, end, ransacReprojThreshold=.075)
    if transform is None or inliers.sum() < max(9, len(start)*.45):
        return None
    scale = np.linalg.norm(transform[0, :2])
    if not .92 < scale < 1.08 or np.linalg.norm(transform[:, 2]) > .85:
        return None
    return transform[:, :2]/scale, transform[:, 2]


class PatrolMotion:
    def __init__(self):
        self.history = Patrols()
        self.territory = Territory()
        self.previous = None

    def measure(self, frame, votes, camera, zones, now, moving):
        history = self.history
        if not zones and not self.territory.trails:
            history.tracks.clear()
            self.previous = None
            return []
        small = cv.cvtColor(cv.resize(frame[:1200], (860, 300), interpolation=cv.INTER_AREA),
                            cv.COLOR_BGR2GRAY)
        if self.previous is not None and 0 < now-history.last < .65:
            transform = _register(self.previous, small, camera)
            if transform is not None:
                rotation, offset = transform
                self.territory.align(rotation, offset)
                for t in history.tracks:
                    t.x, t.y = rotation @ [t.x, t.y] + offset
                    t.vx, t.vy = rotation @ [t.vx, t.vy]
            elif moving or abs(camera.horizon-self.previous[2].horizon) > 15:
                history.tracks.clear()
                self.territory.clear()
        else:
            history.tracks.clear()
            self.territory.clear()
        # Only follow texture on visible floor, away from the player and HUD.
        floor = votes[:150].sum(axis=2) - votes[:150, :, BLOCKED]
        mask = cv.resize((floor > .6).astype(np.uint8), (860, 300), interpolation=cv.INTER_NEAREST)
        mask[:155] = mask[285:] = 0
        mask[:, 372:488] = 0
        points = cv.goodFeaturesToTrack(small, 150, .015, 12, mask=mask)
        self.previous = small, points, camera
        tracks = history.update([(*camera.ground(x, y), radius) for x, y, _, radius in zones], now)
        self.territory.observe(tracks, now, camera, votes)
        # Smoothing applies only to velocity. The labels and preview always
        # use precisely the same current contact, including during a turn.
        return [(float(t.vx), float(t.vy)) if t.count >= 3 and math.hypot(t.vx, t.vy) > .09
                else (0., 0.) for t in tracks]


def preview(votes, camera, zones, velocities, heading, moving, territory=None):
    """Score possible turns, then draw only the chosen stride. A distant
    intercept can bias a turn but cannot veto the entire clear approach."""
    if heading is not None and abs(heading) > 80:
        return ("Face right" if heading > 0 else "Face left"), []
    lane = path_heading(votes, camera)
    preferred = heading or 0.
    if lane is not None and abs(lane-preferred) <= 45:
        preferred = .8*lane+.2*preferred
    turns = np.arange(-60., 61., 12.)
    speed = 1.15 if moving else 1.
    side, forward, times = steering_arc(turns, (speed,), running=moving)
    side, forward, times = side[0], forward[0], times[0, 0]
    # Extend the tangent for planning only. Compare both actors at each
    # instant, rather than treating the mob's whole trail as occupied.
    tail = np.arange(1, 24)

    def extend(a):
        return np.column_stack((a, a[:, -1:] + (a[:, -1:]-a[:, -2:-1])*tail))

    side, forward = extend(side), extend(forward)
    times = np.r_[times, times[-1]+.05*tail/speed]
    near = times <= (.85 if moving else .70)
    # One terrain result per point so that paint ends at the first wall.
    clear = _free_paths(votes, side[..., None], forward[..., None], camera)
    # Match the live terrain probe: the first two points are occupied
    # by the wizard's own boots. Still check patrols at the origin.
    clear[:, :2] = clear[:, 2:3]
    clear = np.logical_and.accumulate(clear, axis=1)
    gap = np.full_like(side, np.inf)
    for (x, y, _, radius), (vx, vy) in zip(zones, velocities):
        a, b = camera.ground(x, y)
        lead = np.minimum(times, 1.35)
        gap = np.minimum(gap, np.hypot(a+vx*lead-side, b+vy*lead-forward)/radius)
    gap[~clear] = np.inf
    valid = clear[:, near].all(axis=1) & (gap[:, near].min(axis=1) > 1.)
    cost = abs(turns-preferred) + 28*np.maximum(0., 1.32-gap[:, near].min(axis=1))
    cost += 16*np.clip(1.2-gap.min(axis=1), 0., 1.) + 12*(1.-clear.mean(axis=1))
    # A learned route is a preference, never a stop condition. Keep the
    # time-matched live collision checks above even on a familiar crossing.
    exposure = None
    if territory is not None and territory.field is not None:
        exposure = territory.sample(side, forward)*clear
        # A path ending at a wall must not earn credit for the unobserved
        # portion beyond it. Prefer a full alternative when one exists.
        penalty = 48*exposure.mean(axis=1) + 14*exposure.max(axis=1)
        if np.any(valid & clear[:, -1]):
            penalty[~clear[:, -1]] = penalty.max()
        cost += penalty
    if valid.any():
        i = int(np.argmin(np.where(valid, cost, np.inf)))
        action = "Turn left" if turns[i] < 0 else "Turn right" if turns[i] > 0 else "Continue"
    else:
        walkable = clear[:, near].all(axis=1)
        if not walkable.any():
            return "Check ground", []
        i = int(np.argmin(np.where(walkable, abs(turns-preferred), np.inf)))
        action = "Stop"
    px, py = camera.pixel(side[i], forward[i])
    path = []
    for j, (u, v, distance, open_floor) in enumerate(zip(px, py, gap[i], clear[i])):
        if not open_floor:
            break
        crossing = exposure is not None and exposure[i, j] > .35
        path.append((float(u), float(v), 2 if distance <= 1 else 1 if crossing or distance < 1.32 else 0))
        if distance <= 1:
            if action != "Stop":
                action += " · crossing ahead"
            break
    return action, path
