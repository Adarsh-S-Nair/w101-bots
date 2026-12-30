"""Per-objective steering in screen space. Positive angles turn right."""
from collections import deque
from dataclasses import dataclass, field
from statistics import median

from src import quest_vision as vision
from src.utils import combat_reader as combat, quest_reader as read


@dataclass
class Route:
    side: int = 0
    last_seen: float = -1
    pivot: float = 0

    samples: deque = field(default_factory=lambda: deque(maxlen=3))
    trace: deque = field(default_factory=lambda: deque(maxlen=10))
    edge_only: bool = False
    strip: bool = False
    bypass: bool = False

    def steer(self, frame, now, heading, *, hunt_distance=None):
        edges, patrols = read.road_edges(frame), combat.patrols(frame)
        angle = self.choose(edges, patrols, now, heading)
        # At the far side of an intersection, several distant mobs
        # can share a single line of lettering. Close the viewing gap
        # along the current bearing only. Never chase a merged label.
        if (angle is None and not edges and hunt_distance is not None
                and 21 < hunt_distance <= 40 and abs(heading) <= 18
                and combat.distant_group(frame)):
            self.bypass = True
            angle = 0
        if self.edge_only and not self.strip:
            angle = None
        vision.route(frame, heading, angle, self.pivot)
        if not self.trace or now-self.trace[-1][0] >= .24 or angle is None:
            self.trace.append((round(now, 2), round(heading), self.side,
                               [(e.side, e.offset, e.lookahead, int(e.continuous))
                                for e in edges[:3]], patrols[:4],
                               None if angle is None else round(angle)))
        return angle

    def _course(self, edge, now, heading):
        # Drop a single spurious curb before it can reverse a turn.
        # Steering taps are separated by more than the sampling window,
        # so pre-turn observations cannot command a second correction.
        while self.samples and now-self.samples[0][0] > .24:
            self.samples.popleft()
        aim = edge.lookahead if edge.lookahead is not None else edge.offset
        self.samples.append((now, aim))
        aim = median(x for _, x in self.samples)
        if edge.lookahead is not None:
            # Perspective compresses distant horizontal displacements.
            angle = max(-22, min(22, aim/21))
        else:
            angle = max(-34, min(34, aim/29))
        # Avoid following a wall away from the objective, which would
        # immediately force the arrow controller to turn us back.
        if abs(heading) <= 45:
            angle = max(heading-45, min(heading+45, angle))
        return angle

    def choose(self, edges, patrols, now, heading):
        """Return a turn in degrees or None when forward motion is unsafe."""
        self.pivot = 0
        self.strip = self.bypass = False
        # Keep the wall on the same side, even if another path appears
        # nearer during a bend. An underfoot strip beats a distant guess.
        ahead = any(min(0, heading*29)-min(680, 16*h) <= x <= max(0, heading*29)+min(680, 16*h)
                    for x, h, *_ in patrols)
        if self.side and now - self.last_seen > 1.6 and not ahead:
            self.side = 0
            self.samples.clear()
        options = [edge for edge in edges if not self.side or edge.side == self.side]
        edge = min(options, key=lambda e: (not e.underfoot,
                   abs(e.offset) + (0 if e.paved else 140)), default=None)
        if edge:
            self.side, self.last_seen = edge.side, now
            self.strip = edge.continuous or (edge.underfoot and edge.paved)
            self.bypass = self.strip or abs(edge.offset) >= 160
            aim = edge.offset
        elif self.side and now-self.last_seen < .32 and not patrols:
            # Bridge a brief occlusion without replaying a steering tap.
            return 0
        elif self.side and (edges or ahead):
            return None
        else:
            aim = round(heading*29)

        for offset, height, *depth in patrols:
            # A broad safety margin for approaching or crossing patrols.
            # Never set out across a patrol to reach a better-looking edge.
            margin = min(680, 16*height)
            projected = edge.lookahead if edge and edge.lookahead is not None else aim
            if min(0, aim, projected)-margin <= offset <= max(0, aim, projected)+margin:
                # A far label can project across a bend. A strip seen
                # both at the feet and ahead is a short, verified step;
                # recheck each frame and stop if a patrol closes in.
                distant = height < 30 if not depth else height < 33 and depth[0] < 720
                if (edge and edge.continuous and distant
                        and (edge.underfoot or aim*edge.side >= 160)):
                    continue
                # An offset curb is close enough to merge onto while
                # steering away from a distant patrol. Keep at least
                # half the margin at the start and all of it at the aim.
                if (edge and edge.paved and distant and 160 <= aim*edge.side < 400
                        and offset*edge.side < -margin/2 and (aim-offset)*edge.side > margin):
                    continue
                # The avatar is still in the street. A distant patrol
                # projects into the forward cone. Check clearance at
                # the intended bearing before a stationary turn. Check
                # again from the new viewpoint before any forward step.
                if edge and edge.paved and not edge.underfoot and aim*edge.side >= 400:
                    clear_exit = (abs(heading) <= 20 and
                                  all(h < 32 and (aim-x)*edge.side > 12*h for x, h, *_ in patrols))
                    # When the objective and a fitted lane both wrap
                    # around the same corner, look through the turn.
                    # This only permits rotation, never a forward step.
                    corner = (edge.lookahead is not None and edge.lookahead*edge.side >= 320
                              and 20 < heading*edge.side <= 90)
                    if clear_exit or corner:
                        self.pivot = max(-24, min(24, aim/21))
                if not edge or not edge.underfoot or height >= 32 or (depth and not distant):
                    vision.blocked_by(1720+offset)
                    return None
                # Distant street patrols can overlap a sidewalk in projection.
                # Only pass on a verified strip continuing beneath the feet.
                if abs(aim) > 200 or not edge.paved:
                    vision.blocked_by(1720+offset)
                    return None

        if not edge:
            return heading
        return self._course(edge, now, heading)


@dataclass
class Pursuit:
    """Estimate a short lateral lead only from two post-turn observations."""
    x: int
    seen: float
    lead: float = 0
    turned: float = -1

    def update(self, x, sampled):
        dt = sampled-self.seen
        delta = x-self.x
        if self.seen > self.turned and .05 <= dt <= .45 and abs(delta) <= 280:
            self.lead = max(-120, min(120, .16*delta/dt))
        else:
            self.lead = 0
        self.x, self.seen = x, sampled

    def correction(self, center, now):
        if now-self.turned < .16 or self.seen <= self.turned:
            return 0
        error = self.x + self.lead - center
        return max(-.12, min(.12, error/5100)) if abs(error) > 140 else 0
