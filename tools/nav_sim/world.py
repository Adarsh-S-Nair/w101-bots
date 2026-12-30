"""Geometry and scoring. None of the collision oracle is available to steering."""
from bisect import bisect_right
from dataclasses import dataclass
from functools import cached_property
from itertools import accumulate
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
    route: tuple = ()

    @cached_property
    def distances(self):
        points = self.route + self.route[:1]
        return tuple(accumulate((math.dist(a, b) for a, b in zip(points, points[1:])), initial=0.))

    def offset(self, now):
        length = self.distances[-1]
        d = (self.phase+self.speed*now) % length
        # A tiny negative phase can round up to exactly one lap.
        return 0. if d >= length else d

    def at(self, now):
        if self.route:
            length = self.distances
            d = self.offset(now)
            i = bisect_right(length, d)-1
            a, b = self.route[i], self.route[(i+1) % len(self.route)]
            f = (d-length[i])/(length[i+1]-length[i])
            return a[0]+(b[0]-a[0])*f, a[1]+(b[1]-a[1])*f
        x = (self.phase + self.speed*now) % (4*self.span)
        return self.span-abs(x-2*self.span), self.y

    def turns(self, now, dt):
        """Split the sweep at every waypoint, including the loop seam."""
        travel = self.speed*dt
        if self.route:
            length = self.distances
            d = self.offset(now)
            i = bisect_right(length, d)
            until = length[i]-d
            while until < travel:
                yield until/travel
                i %= len(self.route)
                until += length[i+1]-length[i]
        else:
            period = 2*self.span
            until = period-(self.phase+self.speed*now) % period
            while until < travel:
                yield until/travel
                until += period

    def clearance(self, start, end, now, dt):
        """Minimum swept distance, including a reversal between camera frames."""
        times = (0., *self.turns(now, dt), 1.)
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
class District:
    middle: float
    bend: float
    half: float
    island: float

    def spine(self, y):
        t = y-self.middle
        return self.bend*np.sin(.68*t)*np.clip((np.abs(t)-2.2)/2, 0, 1)

    def edge(self, x, y):
        """Signed distance approximation to the street, negative on cobbles."""
        dy = y-self.middle
        r = np.hypot(x, dy)
        avenue = np.abs(x-self.spine(y))-self.half
        cross = np.abs(dy-.28*np.sin(x))-.95
        pavement = np.minimum(np.minimum(avenue, cross), r-3.53)
        return np.maximum(self.island-r, pavement)

    def loop(self, offset):
        # Two lanes fan out around the green, then rejoin the avenue.
        lane = .60+offset
        def point(t, sign):
            u = min(1., max(0., (abs(t)-1.1)/2.25))
            spread = (2.45+offset-lane)*(1-u*u*(3-2*u))
            return (float(self.spine(self.middle+t)+sign*(lane+spread)), self.middle+t)
        ends = self.middle-.45
        result = []
        for sign in (1, -1):
            result.extend(point(sign*t, sign) for t in np.linspace(-ends, ends, 70))
            x, y = point(sign*ends, sign)
            for a in np.linspace(0, math.pi, 13)[1:-1]:
                result.append((x+sign*lane*(math.cos(a)-1), y+sign*lane*math.sin(a)))
        return tuple(result)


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
    district: District = None

    def floor(self, x, y):
        if self.district:
            edge = self.district.edge(x, y)
            return np.where(edge < 0, STREET, np.where(edge < .78, PATH, GRASS)).astype(np.uint8)
        surface = np.full(x.shape, GRASS, np.uint8)
        for center, half in self.roads:
            delta = abs(y-center)
            surface[delta < half+.65] = PATH
            surface[delta < half] = STREET
        return surface


def generate(seed, layout="district"):
    rng = random.Random(seed)
    if layout == "district":
        return _district(rng)
    if layout != "crossings":
        raise ValueError("Unknown layout")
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


def _district(rng):
    length = rng.uniform(12.4, 14.4)
    mid = length/2
    district = District(mid, rng.choice((-1, 1))*rng.uniform(.72, 1.24),
                        rng.uniform(1.33, 1.56), rng.uniform(1.22, 1.46))
    def endpoint(y):
        return float(district.spine(y))+rng.choice((-1, 1))*(district.half+.49), y
    start, goal = endpoint(0), endpoint(length)
    side = 5.4
    boxes = [Box(-side-1, -2, -side, length+2, 2.2), Box(side, -2, side+1, length+2, 2.2),
             Box(-side, -2, side, -1, 2.2), Box(-side, length+1, side, length+2, 2.2),
             Box(-.48, mid-.48, .48, mid+.48, 1.8)]
    for sign in (-1, 1):
        for y in (1.3, mid-2.8, mid+2.8, length-1.3):
            x = sign*rng.uniform(3.9, 4.3)
            boxes.append(Box(x-.34, y-.34, x+.34, y+.34, rng.uniform(1.35, 2.25)))
        # A pair of banner posts on the plaza green.
        x, y = sign*.77, mid+sign*.55
        boxes.append(Box(x-.055, y-.055, x+.055, y+.055, .91))

    patrols = []
    for pack in range(4):
        speed = rng.uniform(.36, .60)
        phase = rng.uniform(.0, .25)+pack/4
        size = 2 if pack == 0 or rng.random() < .45 else 1
        for member in range(size):
            route = district.loop(.065 if member else -.065)
            total = sum(math.dist(a, b) for a, b in zip(route, route[1:]+route[:1]))
            # A shared lap time lets a pair round bends without drifting apart.
            patrols.append(Patrol(0, 0, speed*total/32, phase*total-.60*member,
                                  rng.uniform(.72, .96), route))
    circle = tuple((1.99*math.cos(t), mid-1.99*math.sin(t))
                   for t in np.linspace(0, math.tau, 80, endpoint=False))
    patrols.append(Patrol(0, 0, rng.uniform(.36, .51), rng.uniform(0, 12), .8, circle))
    return World(start, goal, (), tuple(boxes), tuple(patrols), rng.uniform(-24, 24),
                 rng.uniform(4.1, 5.7), rng.uniform(.965, 1.035), district)
