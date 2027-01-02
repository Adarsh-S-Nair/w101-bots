"""Timing and visibility stress tests. Only sensor observations reach the planner."""
from dataclasses import dataclass, replace
import math

import cv2 as cv
import numpy as np

from src.navigation.camera import FloorCamera
from src.navigation.engine import delta
from src.navigation.hud import HudPlanner, UNITS
from src.navigation.horizon import BACK, BACK_SECONDS, BACK_SPEED, LIVE_WALK, LIVE_YAW
from src.navigation.terrain import BLOCKED, GRASS, PATH, STREET
from tools.evaluate_policy import HudSensor, gallery, slalom
from tools.fit_routes import training_world
from tools.nav_sim.camera import render, sense
from tools.nav_sim.recorded import apply_textures
from tools.nav_sim.streets import ADVANCED, STREETS, street as patrol_street
from tools.nav_sim.trial import ARRIVAL, DT, bearing
from tools.nav_sim.world import Box, Patrol, World, generate
from tools.train_detours import corridor
from tools.train_sidewalks import street_world

LAYOUTS = ("crossings", "district", "slalom", "gallery", "promenade", "parallel", "rear",
           "unmarked", "pack", "intercept", "wall", "flush") + STREETS


def frontage(seed):
    """Training streets with buildings close to paving and occasional posts."""
    world = street_world(seed)
    rng = np.random.default_rng(seed+197)
    street = replace(world.district, bend=0., width=rng.uniform(1.4, 3.3))
    length = max(world.goal[1], world.start[1])
    boxes = []
    for sign in (-1, 1):
        curb = street.offset+sign*street.width
        for y in np.arange(-1., length+1., 2.):
            x = curb+sign*rng.uniform(.73, 1.6)
            left, right = sorted((x, x+sign*1.))
            boxes.append(Box(left, y, right, y+2., rng.uniform(.45, 2.)))
        if rng.random() < .6:
            x = curb+sign*rng.uniform(-.3, .5)
            y = rng.uniform(2., length-2.)
            boxes.append(Box(x-.1, y-.1, x+.1, y+.1, 1.2))
    def endpoint(point):
        x, y = point
        side = math.copysign(1., x-world.district.center(y))
        return street.offset+side*(street.width+rng.uniform(-.4, .54)), y

    return replace(world, start=endpoint(world.start), goal=endpoint(world.goal),
                   boxes=tuple(boxes), district=street)


@dataclass(frozen=True)
class Result:
    outcome: str
    elapsed: float
    street: float
    sidewalk: float
    switches: int
    away: float
    stationary: float
    progress: float
    exposure: float
    entries: int = 0
    paved_distance: float = 0.
    travel: float = 0.
    backsteps: int = 0
    stops: int = 0
    forward_time: float = 0.
    loops: float = 0.
    regression: float = 0.
    bumps: int = 0


def avenue(seed):
    """Street training includes wider boulevards and starts on the verge."""
    world = street_world(seed)
    rng = np.random.default_rng(seed+557)
    if rng.random() < .5:
        return world
    extra = rng.uniform(.3, 1.8)
    street = replace(world.district, width=world.district.width+extra)

    def widen(point):
        x, y = point
        return x+math.copysign(extra, x-street.center(y)), y

    def shift(box):
        dx = math.copysign(extra, (box.left+box.right)/2-street.center((box.bottom+box.top)/2))
        return replace(box, left=box.left+dx, right=box.right+dx)

    return replace(world, district=street, boxes=tuple(map(shift, world.boxes)),
                   start=widen(world.start), goal=widen(world.goal))


@dataclass(frozen=True)
class Promenade:
    length: float
    width: float
    bulge: float

    def center(self, y):
        return self.bulge*4*y*(self.length-y)/self.length**2

    def edge(self, x, y):
        return np.abs(x-self.center(y))-self.width


def promenade(seed):
    """Held-out curved streets. A connected sidewalk always reaches the goal."""
    rng = np.random.default_rng(seed)
    length = rng.uniform(10., 16.)
    side = rng.choice((-1, 1))
    street = Promenade(length, rng.uniform(1.6, 3.), side*rng.uniform(.9, 2.8))
    start, goal = [(side*(street.width+rng.uniform(.2, .6)), y) for y in (0., length)]
    if rng.random() < .5:
        start, goal = goal, start
    yaw = (0 if start[1] == 0 else 180)+rng.uniform(-65., 65.)
    w = street.width+abs(street.bulge)+2.
    walls = (Box(-w-1, -2, -w, length+2, 2.), Box(w, -2, w+1, length+2, 2.))
    mobs = []
    for _ in range(rng.integers(1, 5)):
        lane = rng.uniform(-.6, .6)
        points = [(street.center(y)+lane, y) for y in np.linspace(1., length-1, 9)]
        route = tuple(points+points[-2:0:-1])
        mobs.append(Patrol(0., 0., rng.uniform(.25, .85), rng.uniform(0., 2*length),
                           rng.uniform(.68, .97), route))
    return World(start, goal, (), walls, tuple(mobs), yaw,
                 rng.uniform(3.5, 5.5), rng.uniform(.95, 1.05), street)


def curb_trial(seed, *, rear):
    """Held-out sidewalk beside a parallel patrol or turning away from pursuit."""
    rng = np.random.default_rng(seed+773)
    length = rng.uniform(8., 13.)
    width = rng.uniform(1.6, 3.1)
    side = rng.choice((-1, 1))
    x = side*(width+rng.uniform(.3, .5))
    wall = width+rng.uniform(.95, 1.4)
    walls = (Box(-wall-1, -6., -wall, length+2., 2.), Box(wall, -6., wall+1, length+2., 2.))
    radius = rng.uniform(.72, .95)
    if rear:
        # The patrol is visible during the initial turn and then leaves view.
        lane = x-side*rng.uniform(.18, .6)
        route = ((lane, -rng.uniform(2.6, 4.)), (lane, length+1.))
        yaw = 180+rng.uniform(-30., 30.)
    else:
        # Following the curb directly is safe throughout the parallel pass.
        lane = x-side*(radius+rng.uniform(.18, .7))
        route = ((lane, rng.uniform(2., 4.)), (lane, length+1.), (lane, -1.))
        yaw = rng.uniform(-30., 30.)
    patrol = Patrol(0., 0., rng.uniform(.45, .93), 0., radius, route)
    return World((x, 0.), (x, length), (), walls, (patrol,), yaw,
                 rng.uniform(4., 5.5), rng.uniform(.96, 1.04), Promenade(length, width, 0.))


def flank(seed):
    """Train on variable-width passages with groups between the outer edges."""
    rng = np.random.default_rng(seed+419)
    world = frontage(seed)
    street = world.district
    sign = rng.choice((-1, 1))
    x = street.offset+sign*(street.width+rng.uniform(-.45, .55))
    start = (x, world.start[1])
    goal = (street.offset+sign*(street.width+rng.uniform(-.7, .45)), world.goal[1])
    yaw = (0 if start[1] == 0 else 180)+rng.uniform(-55., 55.)
    patrols = []
    for _ in range(rng.integers(2, 7)):
        lane = rng.uniform(-.75, .75)*street.width
        points = tuple((street.offset+lane+rng.uniform(-.45, .45), y)
                       for y in np.linspace(1.7, max(goal[1], start[1])-1.7, 5))
        patrols.append(Patrol(0., 0., rng.uniform(.35, 1.15), rng.uniform(0., 16.),
                              rng.uniform(.72, 1.05), points))
    return replace(world, start=start, goal=goal, yaw=yaw, patrols=tuple(patrols))


def sweep(seed):
    """Procedural training encounters with varying lateral incursion and timing."""
    world = flank(seed)
    rng = np.random.default_rng(seed+637)
    x, y = world.start
    sign = math.copysign(1., x-world.district.offset)
    group = list(world.patrols[:rng.integers(0, 4)])
    for _ in range(rng.integers(1, 3)):
        speed = rng.uniform(.45, 1.2)
        middle = rng.uniform(.26, .76)
        at = y+middle*(world.goal[1]-y)
        along = rng.uniform(-2., 2.)
        inner = world.district.offset+sign*rng.uniform(-.4, .8)
        outer = world.district.offset+sign*(world.district.width+rng.uniform(-.8, .6))
        points = ((inner, at-along), (outer, at), (inner, at+along))
        group.append(Patrol(0., 0., speed, rng.uniform(0., 5.), rng.uniform(.7, 1.), points))
    return replace(world, patrols=tuple(group))


def pack_trial(seed, *, intercept):
    """Held-out approach to a group, optionally with one path crossing the edge."""
    world = curb_trial(seed, rear=False)
    rng = np.random.default_rng(seed+611)
    x, length = world.goal
    sign = math.copysign(1., x)
    group = list(world.patrols)
    for j in range(3):
        lane = x-sign*rng.uniform(1.5, 2.8)
        far = length-rng.uniform(.6, 1.4)
        near = rng.uniform(1.4, 2.5)
        mid = x if intercept and j == 0 else lane
        route = ((lane, far), (mid, length*.52), (lane, near))
        group.append(Patrol(0., 0., rng.uniform(.65, 1.05), rng.uniform(0., 1.),
                            rng.uniform(.76, .97), route))
    return replace(world, start=(x-sign*rng.uniform(.15, .8), 0.), patrols=tuple(group),
                   yaw=rng.uniform(-45., 45.))


def floor_variation(ids, unmarked, seams):
    """Vary visual cues only. Collisions and scoring still use the physical world."""
    if seams:
        # Thin false obstacles along surface transitions.
        road = (ids == STREET).astype(np.uint8)
        edge = cv.morphologyEx(road, cv.MORPH_GRADIENT, np.ones((3, 3), np.uint8))
        ids[(edge > 0) & ((ids == PATH) | (ids == STREET))] = BLOCKED
    if unmarked:
        ids[(ids == PATH) | (ids == STREET)] = GRASS


def advance(pos, yaw, distance):
    theta = math.radians(yaw)
    return pos[0]+distance*math.sin(theta), pos[1]+distance*math.cos(theta)


def faded_tracker(angle, distance, now, raised):
    """Render the last few units of a synthetic HUD through the live reader."""
    from src.utils.quest_reader import heading

    # A nearby non-target scroll may lift the tracker during the approach.
    # Distance OCR remains simulated independently by HudSensor.
    frame = np.zeros((1310, 1880, 3), np.uint8)
    top = 889 if raised else 1140
    patch = frame[top:top+170, 1560:]
    patch[:] = (78, 143, 103)
    a = math.radians(angle)
    points = []
    for x, y in ((0, 100), (76, 24), (37, 24), (48, -120), (-48, -120), (-37, 24), (-76, 24)):
        right, ahead = x*math.cos(a)+y*math.sin(a), y*math.cos(a)-x*math.sin(a)
        scale = 1/(1+.00155*ahead)
        points.append((round(160+scale*right), round(80+4*math.sin(5*now)-.47*scale*ahead)))
    face = patch.copy()
    cv.fillPoly(face, [np.array(points, np.int32)], (45, 232, 255))
    cv.putText(face, str(round(distance)), (151, 91), 0, .85, (0, 0, 0), 2)
    opacity = min(1., distance/15)
    cv.addWeighted(face, opacity, patch, 1-opacity, 0, dst=patch)
    return heading(frame, dim=True, raised=raised)


def uncertain_contacts(contacts, rng):
    """Stress range errors and duplicate proposals from the same nameplate.

    These are perturbations of visible contacts, never hidden world actors.
    A vertical foot error affects both lateral offset and depth along a ray.
    """
    result = []
    for x, y, radius in contacts:
        # A merged rank or an occluded body can put the projected foot
        # hundreds of pixels below the visible figure. Include that tail
        # separately from ordinary jitter. Rates are stress-test settings.
        draw = rng.random()
        if draw < .055:
            scale = rng.uniform(.28, .58)
        elif draw < .22:
            scale = rng.uniform(.58, 1.28)
        else:
            scale = rng.normal(1., .045)
        x, y = x*scale, (y+1)*scale-1
        result.append((x, y, radius))
        if rng.random() < .12:
            result.append((x+rng.normal(0, .045), y+rng.normal(0, .065), radius))
    return result


def slide(boxes, start, end):
    """Resolve solid contact along a segment, retaining only tangential motion.

    Yield (endpoint, fraction of segment time) so a patrol can still hit
    the player during approach, sliding, or a completely blocked movement.
    """
    if not any(box.intersects(start, end) for box in boxes):
        return [(end, 1.)]
    lo, hi = 0., 1.
    x, y = start
    dx, dy = end[0]-x, end[1]-y
    for _ in range(14):
        t = (lo+hi)*.5
        mid = x+dx*t, y+dy*t
        if any(box.intersects(start, mid) for box in boxes):
            hi = t
        else:
            lo = t
    at = x+dx*lo, y+dy*lo
    for tangent in ((at[0], end[1]), (end[0], at[1])):
        if tangent != at and not any(b.intersects(at, tangent) for b in boxes):
            return [(at, lo), (tangent, 1.-lo)]
    return [(at, lo), (at, 1.-lo)]


def episode(job, *, bank=None, record=None, stress=False, supervise=None):
    seed, layout, params = job
    varied = layout.startswith("varied-")
    layout = layout.removeprefix("varied-")
    advanced = layout.removesuffix("-bare") in ADVANCED
    clutter = np.random.default_rng(seed+645)
    appearance = np.random.default_rng(seed+821)
    unmarked = layout == "unmarked" or layout.endswith("-bare") or (varied and appearance.random() < .5)
    seams = layout == "pack" or (varied and not unmarked and appearance.random() < .65)
    if layout in STREETS:
        world = patrol_street(seed, layout, crowded=stress)
    elif layout in ("facing", "wall", "flush"):
        # A side route may begin facing the boundary. Training uses uneven
        # building fronts. Evaluation uses a continuous wall beside a patrol.
        world = flank(seed) if layout == "facing" else curb_trial(seed, rear=False)
        sign = math.copysign(1., world.start[0]-world.district.center(world.start[1]))
        world = replace(world, yaw=sign*90.+appearance.uniform(-32., 32.))
        if layout == "flush":
            # The avatar is already against a wall at the first observation.
            start = sign*(world.boxes[1].left-appearance.uniform(.125, .22)), 0.
            world = replace(world, start=start)
    elif layout == "sweep":
        world = sweep(seed)
    elif layout == "flank":
        world = flank(seed)
    elif layout in ("pack", "intercept"):
        world = pack_trial(seed, intercept=layout == "intercept")
    elif layout == "frontage":
        world = frontage(seed)
    elif layout == "avenue":
        world = avenue(seed)
    elif layout in ("promenade", "unmarked"):
        world = promenade(seed)
    elif layout in ("parallel", "rear"):
        world = curb_trial(seed, rear=layout == "rear")
    elif layout == "crowded":
        world = training_world(seed, crowded=True)
    elif layout == "training":
        if seed % 5 == 1:
            world = training_world(seed, dense=bool(seed % 2))
        else:
            world = corridor(seed) if seed % 5 else street_world(seed)
    elif layout in ("slalom", "gallery"):
        world = (gallery if layout == "gallery" else slalom)(seed)
    else:
        world = generate(seed, layout)
    if stress:
        # Wider sight lines expose more groups, even around the player.
        # Camera occlusion still applies. The planner only sees detections.
        scene = np.random.default_rng(seed+459)
        world = replace(world, sight=max(world.sight, scene.uniform(6., 9.)),
                        yaw=world.yaw+scene.uniform(-180, 180))
    rng = np.random.default_rng(seed+534)
    noise = np.random.default_rng(seed+194)
    texture_rng = np.random.default_rng(seed+911)
    sensor = HudSensor(seed)
    planner = HudPlanner(params)
    pos, yaw, camera_yaw = world.start, world.yaw, world.yaw
    # Two archived runs gave previous-pulse coefficients .68 and .73,
    # median command latency .14s and median non-turn overhead .239s.
    lag = rng.uniform(.55, .83)
    gain = rng.uniform(.93, 1.07)
    speed = rng.uniform(1.28, 1.52)
    miss = rng.uniform(.08, .32)
    blind = False
    previous = last_sign = switches = 0
    last_valid = 0.
    now = stride = street = sidewalk = away = stationary = pitch = forward_time = 0.
    moving = False
    outcome = "timeout"
    closest = math.inf
    entries = backsteps = stops = 0
    paved_distance = travel_distance = 0.
    on_road = world.floor(*map(np.asarray, pos)) == STREET
    reverse_speed = np.random.default_rng(seed+28).uniform(.46, .94)
    limit = 480 if advanced else 240 if layout in STREETS else 140
    trail = []
    loops = net_turn = regression = 0.
    bumps = stalled = 0
    for _ in range(limit):
        ids = render(world, pos, camera_yaw, now, clip_walls=stress)
        if unmarked or seams:
            floor_variation(ids, unmarked, seams)
        votes, contacts = sense(ids, 0., noise, .035)
        # Same field of valid terrain votes as segment(learned_only=True).
        votes[:50] = votes[150:] = 0
        votes[50:150] *= .9
        votes[50:150, :, STREET] += .1*votes[50:150, :, PATH]
        if bank is not None:
            apply_textures(votes, bank, texture_rng)
        # Short shared detection outages and individual missed/merged labels.
        blind = rng.random() < (.43 if blind else .035)
        contacts = [] if blind else [(x, y, r) for x, y, r in contacts if noise.random() >= miss]
        if advanced or stress:
            contacts = uncertain_contacts(contacts, clutter)
        pitch = .75*pitch+rng.normal(0., 6.)
        camera = FloorCamera(FloorCamera().horizon+pitch)
        heading = delta(bearing(np.subtract(world.goal, pos))-camera_yaw)
        distance = math.dist(world.goal, pos)
        angle, travel, reading = sensor.sample(now, heading, distance, stride != 0, .055)
        remaining = distance*UNITS
        if (advanced or stress) and remaining < 10:
            angle = faded_tracker(angle, remaining, now, (seed % 2 == 0 and remaining > 5))
        if angle is None:
            # Missing HUD observations release movement. Never substitute
            # a perfect bearing from the map when the reader misses.
            action, turn, walk = None, 0., False
            if now-last_valid > 3:
                outcome = "timeout"
                break
        else:
            last_valid = now
            planner.running = moving
            # Live navigation integrates actual key durations. Keep the
            # legacy flow noise on older benchmarks for comparability.
            signed_travel = stride if advanced or stress else travel*stride/DT
            action, _, _ = planner.observe(votes, camera, angle, contacts, now, previous,
                                           signed_travel, reading)
            turn = float(np.clip(LIVE_YAW[action], -34.5, 34.5))
            walk = bool(LIVE_WALK[action])
            if supervise is not None:
                supervise(planner, world, now, pos, yaw, speed, gain)
        if stress:
            # Simulator-only reward. A detour can earn progress on the
            # following segment. True positions never enter HudPlanner.
            net_turn += turn
            trail.append((now, pos, net_turn, travel_distance))
            while now-trail[0][0] > 8.:
                trail.pop(0)
            _, old, spin, path = trail[0]
            length = travel_distance-path
            waste = (length-math.dist(pos, old))/(1.+length)
            loops += max(0., waste)*(abs(net_turn-spin)/360)**2*abs(turn)/90
        if record is not None:
            record(world, now, pos, camera_yaw, ids, action, angle, contacts, votes)
        stops += int(moving and not walk)
        latency = rng.uniform(.12, .19)
        if advanced or stress:
            # Occasional slow camera samples while the prior key is held.
            latency += clutter.uniform(.05, .18) if clutter.random() < .16 else 0.
        interval = latency+rng.uniform(.078, .12)+abs(turn)/150
        switches += int(last_sign*turn < 0)
        if turn:
            last_sign = turn
        # W stays in its old state during inference. Check both segments
        # (including stationary time) against continuously moving patrols.
        if action is not None:
            stride = 0.
        segments = [(latency, moving, yaw)]
        if action == BACK:
            backsteps += 1
            segments += [(BACK_SECONDS, -reverse_speed, yaw), (interval-latency, False, yaw)]
        else:
            segments.append((interval-latency, walk, yaw+turn*gain*.5))
        for duration, forward, direction in segments:
            length = duration*speed*forward
            stride += duration*1.4*(-BACK_SPEED if forward < 0 else float(forward))
            end = advance(pos, direction, length)
            facing = direction+(180 if forward < 0 else 0)
            away += duration*(forward and abs(delta(bearing(np.subtract(world.goal, pos))-facing)) > 90)
            stationary += duration*(not forward)
            forward_time += duration*(forward > 0)
            parts = slide(world.boxes, pos, end) if stress else [(end, 1.)]
            bumps += int(len(parts) > 1)
            stalled = stalled+duration if len(parts) > 1 and math.dist(pos, parts[-1][0]) < .01 else 0.
            for end, fraction in parts:
                if not fraction:
                    continue
                dt = duration*fraction
                length = math.dist(pos, end)
                midpoint = ((pos[0]+end[0])/2, (pos[1]+end[1])/2)
                regression += max(0., math.dist(world.goal, end)-math.dist(world.goal, pos))
                surface = world.floor(*map(np.asarray, midpoint))
                entries += int(surface == STREET and not on_road)
                on_road = surface == STREET
                travel_distance += length
                paved_distance += length*(surface == PATH)
                street += dt*(surface == STREET)
                sidewalk += dt*(surface == PATH)
                gap = min((p.clearance(pos, end, now, dt) for p in world.patrols), default=math.inf)
                closest = min(closest, gap)
                if gap <= 0:
                    outcome = "encounter"
                elif not stress and any(b.intersects(pos, end) for b in world.boxes):
                    outcome = "collision"
                elif math.dist(world.goal, end) <= ARRIVAL:
                    outcome = "arrived"
                now += dt
                pos = end
                if outcome != "timeout":
                    break
            if stalled > 3. and outcome == "timeout":
                outcome = "collision"
            if outcome != "timeout":
                break
        if outcome != "timeout":
            break
        moving, previous = walk, turn
        yaw = delta(yaw+turn*gain)
        camera_yaw = delta(yaw-turn*gain*lag+rng.normal(0., 3.5))
    if record is not None:
        ids = render(world, pos, camera_yaw, now, clip_walls=stress)
        floor_variation(ids, unmarked, seams)
        record(world, now, pos, camera_yaw, ids, None)
    progress = 1.-math.dist(pos, world.goal)/math.dist(world.start, world.goal)
    return Result(outcome, now, street, sidewalk, switches, away, stationary, progress,
                  math.exp(-max(0., closest)/.35), entries, paved_distance, travel_distance, backsteps, stops, forward_time,
                  loops, regression, bumps)
