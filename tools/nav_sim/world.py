"""Geometry and scoring. None of the collision oracle is available to steering."""
from dataclasses import dataclass
import math
import random

import numpy as np

from src.navigation.terrain import GRASS, PATH, STREET


@dataclass(frozen=True)
class Box:
    left: float
    bottom: float
    right: float
    top: float
    height: float

    def intersects(self, start, end, padding=.12):
        """Segment against a footprint expanded by the player's half width."""
        low, high = 0., 1.
        for a, b, lo, hi in zip(start, end, (self.left, self.bottom), (self.right, self.top)):
            if a == b:
                if not lo-padding <= a <= hi+padding:
                    return False
                continue
            u, v = sorted(((lo-padding-a)/(b-a), (hi+padding-a)/(b-a)))
            low, high = max(low, u), min(high, v)
        return low <= high


@dataclass(frozen=True)
class Patrol:
    y: float
    span: float
    speed: float
    phase: float
    radius: float

    def at(self, now):
        x = (self.phase + self.speed*now) % (4*self.span)
        return self.span-abs(x-2*self.span), self.y

    def clearance(self, start, end, now, dt):
        """Minimum swept distance, including a reversal between camera frames."""
        period = 2*self.span
        phase = (self.phase + self.speed*now) % period
        turn = (period-phase)/self.speed/dt
        times = (0., turn, 1.) if 0 < turn < 1 else (0., 1.)
        best = math.inf
        for a, b in zip(times, times[1:]):
            x, y = self.at(now+a*dt)
            u, v = self.at(now+b*dt)
            dx, dy = end[0]-start[0], end[1]-start[1]
            x0, y0 = x-start[0]-a*dx, y-start[1]-a*dy
            vx, vy = u-x-(b-a)*dx, v-y-(b-a)*dy
            t = min(1., max(0., -(x0*vx+y0*vy)/max(1e-12, vx*vx+vy*vy)))
            best = min(best, math.hypot(x0+t*vx, y0+t*vy))
        return best-self.radius


@dataclass(frozen=True)
class World:
    start: tuple
    goal: tuple
    roads: tuple
    boxes: tuple
    patrols: tuple
    yaw: float
    sight: float
    zoom: float

    def floor(self, x, y):
        surface = np.full(x.shape, GRASS, np.uint8)
        for center, half in self.roads:
            delta = abs(y-center)
            surface[delta < half+.65] = PATH
            surface[delta < half] = STREET
        return surface


def generate(seed):
    rng = random.Random(seed)
    side = rng.uniform(3.5, 5.)
    length = rng.uniform(8.5, 11.)
    start = (rng.uniform(-side+1, side-1), 0.)
    goal = (rng.uniform(-side+1, side-1), length)
    boxes = [Box(-side-1, -2, -side, length+2, 1.6),
             Box(side, -2, side+1, length+2, 1.6),
             Box(-side, -2, side, -1, 1.6),
             Box(-side, length+1, side, length+2, 1.6)]
    patrols, roads = [], []
    for fraction in (.28, .72):
        y = length*fraction+rng.uniform(-.35, .35)
        half = rng.uniform(.72, 1.14)
        roads.append((y, half))
        for _ in range(rng.choice((1, 1, 2))):
            patrols.append(Patrol(y+rng.uniform(-.32, .32), side-.45, rng.uniform(.3, .83),
                                  rng.uniform(0, 4*(side-.45)), rng.uniform(.65, .96)))
    # Keep a connected route around either side of the central obstacles.
    for _ in range(rng.randint(1, 4)):
        x = rng.uniform(-side+1.5, side-1.5)
        y = length/2+rng.uniform(-.36, .36)
        w = rng.uniform(.09, .84)
        boxes.append(Box(x-w, y-.28, x+w, y+.28, rng.uniform(.33, 1.5)))
    return World(start, goal, tuple(roads), tuple(boxes), tuple(patrols),
                 rng.uniform(-55, 55), rng.uniform(3.4, 5.6), rng.uniform(.965, 1.035))
