"""Direct navigation within one verified area. Stop when the destination confirms arrival."""
from dataclasses import dataclass, field
import math
from types import MappingProxyType
from typing import Callable, Mapping, Optional

import numpy as np

from src.utils.garden_reentry import spellbook_scale
from .vision import MapReference, Point

MAX_WALK = 12.0  # seconds per hold, with live map checks throughout
ARRIVAL_RADIUS = 9  # map units, still requires the destination's prompt


@dataclass(frozen=True)
class Destination:
    """A target and its arrival check. Optional fallback edges lead toward the target."""
    name: str
    area: MapReference
    point: Point
    arrived: Callable[[np.ndarray], bool]
    trails: Mapping[Point, Point] = field(default_factory=dict)
    departure: Optional[Callable[[Point], tuple]] = None

    def __post_init__(self):
        edges = dict(self.trails)
        if not self.area.contains(self.point) or self.point in edges:
            raise ValueError("The destination must be inside the map and end the trail.")
        if not callable(self.arrived):
            raise ValueError("An arrival check is required.")
        for node in edges:
            seen = set()
            while node != self.point:
                if node in seen or node not in edges or not self.area.contains(node):
                    raise ValueError("Every trail must stay on the map and lead to the destination.")
                seen.add(node)
                node = edges[node]
        object.__setattr__(self, "trails", MappingProxyType(edges))

    def fallback(self, point):
        if not self.trails:
            return [self.point]
        offset, fraction, start, end = min(
            (*_projection(point, a, b), a, b) for a, b in self.trails.items())
        if offset > 110:
            raise RuntimeError("Too far from a mapped path. Move onto a path and retry.")
        path = [start if fraction < 0 else end]
        while path[-1] != self.point:
            path.append(self.trails[path[-1]])
        return path


def _projection(point, start, end):
    x, y = start
    dx, dy = end[0]-x, end[1]-y
    t = ((point[0]-x)*dx + (point[1]-y)*dy) / (dx*dx + dy*dy or 1)
    f = max(0., min(1., t))
    return math.dist(point, (x + f*dx, y + f*dy)), t


def delta(angle):
    return (angle + 180) % 360 - 180


class MissingPlayerMarker(RuntimeError):
    """The initial map never showed a player marker. No walking has started."""


def _pose(game, box, *, initial=False, settle=0, turned_from=None, target=None):
    # A fresh heading already aligned with the path can end a turn early.
    # Otherwise allow the delayed map to catch up and confirm stability.
    if turned_from is not None:
        game.wait(.16)
        pose = box.read(game.frame())
        if (pose and abs(delta(pose.heading - turned_from.heading)) >= 8
                and abs(delta(_bearing(pose, target) - pose.heading)) <= 10):
            return pose
        game.wait(.23)
    elif settle:
        game.wait(settle)
    previous = None
    seen = False
    for _ in range(6):
        pose = box.read(game.frame())
        seen |= pose is not None
        if pose and previous and math.dist(pose.point, previous.point) <= 4 and abs(
                delta(pose.heading - previous.heading)) <= 9:
            return pose
        previous = pose
        game.wait(.10)
    error = MissingPlayerMarker if initial and not seen else RuntimeError
    raise error("Lost the map or couldn't read a steady player arrow.")


def _bearing(origin, target):
    return math.degrees(math.atan2(target[1]-origin.y, target[0]-origin.x))


class ObstacleRecovery:
    """Remember failed directions only for this run. The map has no collision layer."""

    def __init__(self, destination):
        self.destination = destination
        self.attempts = []
        self.tried_trail = False

    def plan(self, before, after, target):
        if len(self.attempts) >= 6:
            raise RuntimeError("Couldn't get around the obstacles. Move to an open path and retry.")

        # Use the actual point of contact. A long forward hold can slide along
        # a wall and stop far from the point where the walk began.
        origin = after.point
        towards = _bearing(after, self.destination.point)
        blocked = [after.heading, _bearing(after, target)]
        nearby = [a for a in self.attempts if math.dist(origin, a[0]) < 34]
        for _, failed, chosen in nearby:
            blocked.extend((failed, chosen))

        def clear(angle):
            return all(abs(delta(angle - previous)) >= 45 for previous in blocked)

        # Prefer an established path only if it actually changes direction.
        if not self.tried_trail:
            self.tried_trail = True
            trail = self.destination.fallback(origin)
            _advance(trail, after, shortcut=True)
            heading = _bearing(after, trail[0])
            if trail[0] != self.destination.point and clear(heading):
                self.attempts.append((origin, after.heading, heading))
                return "trail", trail

        # Probe across the blocked line first, then angle back out of a
        # corner. Favour the side closer to a path and any observed slide.
        # During a bypass use the whole slide, even if the last short tap
        # was stationary. Avoid doubling back into the previous contact.
        anchor = self.attempts[-1][0] if self.attempts and target != self.destination.point else before.point
        slide = (math.degrees(math.atan2(after.y - anchor[1], after.x - anchor[0]))
                 if math.dist(anchor, origin) > 12 else None)
        options = []
        for offset in (-80, 80, -125, 125):
            angle = towards + offset
            if not clear(angle):
                continue
            radians = math.radians(angle)
            point = (round(after.x + 72 * math.cos(radians)),
                     round(after.y + 72 * math.sin(radians)))
            if not self.destination.area.contains(point):
                continue
            separation = min((_projection(point, a, b)[0] for a, b in self.destination.trails.items()),
                             default=0)
            if separation > 110:
                continue
            score = separation + abs(offset)
            if slide is not None:
                score += abs(delta(angle - slide)) * .5
            if any(math.dist(old, origin) > 34 and _projection(old, origin, point)[0] < 28
                   for old, _, _ in self.attempts):
                score += 100
            options.append((score, angle, point))
        if not options or len(nearby) >= 3:
            raise RuntimeError("No progress around this obstacle. Move to an open path and retry.")
        _, heading, side = min(options)
        self.attempts.append((origin, after.heading, heading))
        return "bypass", [side, self.destination.point]


def _advance(path, pose, *, shortcut, walking=False):
    """Recheck bends from the actual position, including during a forward hold."""
    while len(path) > 1:
        gap = math.dist(pose.point, path[0])
        if gap > 17 and (not shortcut or _projection(path[0], pose.point, path[1])[0] > 17):
            break
        if walking and abs(delta(_bearing(pose, path[1]) - pose.heading)) > 28:
            break  # stop to take sharp corners
        path.pop(0)


def _walk(game, box, current, path, speed, turn_rate, *, shortcut, adjustments):
    """Follow gentle bends without releasing W. Never steer twice on stale map data."""
    target = path[0]
    distance = math.dist(current.point, target)
    margin = 4 if target == path[-1] else 9
    # A full walk in the recorded run was about 54 map units/s. Limit the
    # first, uncalibrated approach on short legs to accommodate faster wizards.
    pace = speed or (125 if distance < 100 else 54)
    duration = min(MAX_WALK, max(.05, (distance - margin) / pace))
    blocked = False
    with game.pressed("w"):
        start = game.clock()
        last_progress = 0
        best = distance
        last_steer = -1
        while True:
            left = duration - (game.clock() - start)
            if left <= .33:
                if left > 0:
                    game.wait(left)
                break
            game.wait(.16)
            pose = box.read(game.frame())
            elapsed = game.clock() - start
            if not pose:
                break
            gap = math.dist(pose.point, target)
            fresh = gap < best - 3
            if fresh:
                best, last_progress = gap, elapsed
                _advance(path, pose, shortcut=shortcut, walking=True)
                if path[0] != target:
                    adjustments.append(dict(action="skip", at=vars(pose), skipped=target, target=path[0]))
                    target = path[0]
                    best = gap = math.dist(pose.point, target)
                    margin = 4 if target == path[-1] else 9
                    distance = math.dist(current.point, target)
                    duration = min(MAX_WALK, (distance - margin) / pace)
            error = delta(_bearing(pose, target) - pose.heading)
            # Detect a wall even if we covered most of the leg before hitting it.
            blocked = elapsed - last_progress >= 1.05 and gap > 25
            if blocked or gap <= margin + 4 or gap > best + 5 or abs(error) > 30:
                break
            # Treat measured speed as a lower bound because the marker lags.
            if elapsed >= .35 and distance-gap > 12:
                measured = math.dist(current.point, pose.point) / elapsed
                duration = min(duration, (distance - margin) / measured)
            # Small heading noise doesn't justify a tap. Allow a full map
            # refresh before steering again and leave room to brake.
            if (fresh and 11 < abs(error) <= 30 and gap > 30 and duration - elapsed > .55
                    and elapsed - last_steer >= .65):
                key = "d" if error > 0 else "a"
                seconds = min(.17, .85 * abs(error) / turn_rate)
                game.hold(key, seconds)
                last_steer = game.clock() - start
                adjustments.append(dict(action="steer", at=vars(pose), target=target,
                                        key=key, seconds=round(seconds, 3)))
    return game.clock() - start, blocked


def _open_map(game, frame, area, report):
    box = area.locate(frame)
    if box:
        return box
    h, w = frame.shape[:2]
    if not spellbook_scale(frame[2*h//3:, 2*w//3:]):
        raise RuntimeError(f"Open the {area.name} map or close other menus and retry.")
    report("Opening the map…")
    game.hold("m", .07)
    for _ in range(5):
        game.wait(.23)
        box = area.locate(game.frame())
        if box:
            return box
    raise RuntimeError(f"Couldn't verify the {area.name} map. Open it with M and retry.")


def navigate(game, destination: Destination, report=lambda message: None, trace=lambda **kwargs: None):
    """Walk to one target using a guarded game or an offline simulation. Never interact."""
    goal = destination.point
    name = destination.name
    report(f"Checking for the {name}…")
    frame = game.frame()
    if destination.arrived(frame):
        return
    box = _open_map(game, frame, destination.area, report)
    report("Finding your wizard…")
    current = _pose(game, box, initial=True)
    via = destination.departure(current.point) if destination.departure else ()
    if any(not destination.area.contains(point) for point in via):
        raise ValueError("Departure waypoints must stay inside the map.")
    path = [*via, goal]
    deadline = game.clock() + 90
    turn_rate, speed = 150, None
    turned = False
    recovery = ObstacleRecovery(destination)
    mode = "departure" if via else "direct"
    rejoining = False
    stalled = 0
    for _ in range(48):
        if game.clock() >= deadline:
            break
        # Keep the chosen escape direction until a walk confirms progress.
        shortcut = mode == "trail" and not rejoining
        _advance(path, current, shortcut=shortcut)
        if mode in ("departure", "bypass") and path[0] == goal:
            mode = "direct"
            report(f"Heading back toward the {name}…")
        target = path[0]
        remaining = math.dist(current.point, target)
        if target == goal and remaining <= ARRIVAL_RADIUS:
            report(f"Checking arrival at the {name}…")
            game.hold("m", .07)
            for _ in range(7):
                game.wait(.2)
                if destination.arrived(game.frame()):
                    return
            raise RuntimeError(f"Near the {name}, but its prompt didn't appear.")

        error = delta(_bearing(current, target) - current.heading)
        adjustments = []
        blocked = False
        if abs(error) > 14:
            key = "d" if error > 0 else "a"
            seconds = min(1.05 if turned else .55, max(.055, .97 * abs(error) / turn_rate))
            report("Turning " + ("right…" if key == "d" else "left…"))
            game.hold(key, seconds)
        else:
            key = "w"
            report({"direct": f"Walking straight to the {name}…",
                    "departure": "Clearing the approach before turning…",
                    "trail": "Following the mapped path…",
                    "bypass": "Moving around the obstacle…"}[mode])
            seconds, blocked = _walk(game, box, current, path, speed, turn_rate,
                                     shortcut=shortcut, adjustments=adjustments)
            target = path[0]
            remaining = math.dist(current.point, target)
        # Two quick reads can agree on the old marker after a short tap. Give
        # the map a full refresh before sizing the next move near the goal.
        settle = 1.1 if target == goal and remaining < 100 else .44
        after = _pose(game, box, settle=settle, turned_from=current if key != "w" else None,
                      target=target)
        gap = math.dist(after.point, target)
        progress = remaining - gap
        reached = target == goal and gap <= ARRIVAL_RADIUS
        crossed = False
        if key == "w":
            # Crossing the destination can leave us just as far away on the
            # other side. Re-aim from there instead of treating it as a wall.
            offset, fraction = _projection(target, current.point, after.point)
            crossed = (target == goal and gap > ARRIVAL_RADIUS and 0 < fraction < 1
                       and offset <= ARRIVAL_RADIUS)
            if crossed:
                blocked = False
                adjustments.append(dict(action="overshoot", target=target, at=vars(after)))
            elif progress <= 2 and gap > 17:
                blocked = True
        trace(area=destination.area.name, destination=name, before=vars(current), target=target, key=key, seconds=round(seconds, 3),
              after=vars(after), adjustments=adjustments, blocked=blocked, route=mode)
        # Learn the rates from this wizard. Never assume the requested motion happened.
        if key == "w":
            travel = math.dist(current.point, after.point)
            if crossed or (progress > 5 and not blocked and travel >= 12 and seconds >= .2):
                measured = max(30, min(400, travel / seconds))
                if crossed:
                    speed = max(speed or 0, measured)
                else:
                    speed = measured if speed is None else .6*speed + .4*measured
            if progress > 2:
                rejoining = False
            if blocked and math.dist(after.point, goal) > 25:
                mode, path = recovery.plan(current, after, target)
                rejoining = mode == "trail"
                report("Trying the mapped path…" if mode == "trail" else
                       "Obstacle detected. Trying a different angle…")
                stalled = 0
                current = after
                continue
        else:
            change = delta(after.heading - current.heading)
            progress = abs(error) - abs(delta(error - change))
            if abs(change) >= 12:
                measured = max(45, min(360, abs(change) / seconds))
                turn_rate = .6*turn_rate + .4*measured if turned else measured
                turned = True
        stalled = stalled + 1 if progress <= 2 and not (crossed or reached) else 0
        if stalled >= 2:
            raise RuntimeError("No progress on the map. Move clear of obstacles and retry.")
        current = after
    raise RuntimeError("Stopped at the navigation limit. Check the route and retry.")
