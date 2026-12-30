"""Per-objective steering in screen space. Positive angles turn right."""
from dataclasses import dataclass

from src.utils import combat_reader as combat, quest_reader as read


@dataclass
class Route:
    side: int = 0
    last_seen: float = -1
    pivot: float = 0

    def steer(self, frame, now, heading):
        return self.choose(read.road_edges(frame), combat.patrols(frame), now, heading)

    def choose(self, edges, patrols, now, heading):
        """Return a turn in degrees or None when forward motion is unsafe."""
        self.pivot = 0
        # Keep the wall on the same side, even if another path appears
        # nearer during a bend. An underfoot strip beats a distant guess.
        ahead = any(min(0, heading*29)-min(500, 12*h) <= x <= max(0, heading*29)+min(500, 12*h)
                    for x, h in patrols)
        if self.side and now - self.last_seen > 1.6 and not ahead:
            self.side = 0
        options = [edge for edge in edges if not self.side or edge.side == self.side]
        edge = min(options, key=lambda e: (not e.underfoot,
                   abs(e.offset) + (0 if e.paved else 140)), default=None)
        if edge:
            self.side, self.last_seen = edge.side, now
            aim = edge.offset
        elif self.side and now-self.last_seen < .32 and not patrols:
            # Bridge a brief occlusion without replaying a steering tap.
            return 0
        elif self.side and (edges or ahead):
            return None
        else:
            aim = round(heading*29)

        for offset, height in patrols:
            # A broad safety margin for approaching or crossing patrols.
            # Never set out across a patrol to reach a better-looking edge.
            margin = min(500, 12*height)
            if min(0, aim)-margin <= offset <= max(0, aim)+margin:
                # An offset curb is close enough to merge onto while
                # steering away from a distant patrol. Keep at least
                # half the margin at the start and all of it at the aim.
                if (edge and edge.paved and height < 30 and 160 <= aim*edge.side < 400
                        and offset*edge.side < -margin/2 and (aim-offset)*edge.side > margin):
                    continue
                # The avatar is still in the street. A distant patrol
                # projects into the forward cone. Check clearance at
                # the intended bearing before a stationary turn. Check
                # again from the new viewpoint before any forward step.
                if (edge and edge.paved and not edge.underfoot and abs(aim) >= 400
                        and abs(heading) <= 20 and aim*edge.side > 0
                        and all(h < 32 and (aim-x)*edge.side > 12*h for x, h in patrols)):
                    self.pivot = max(-24, min(24, aim/29))
                if not edge or not edge.underfoot or height >= 32:
                    return None
                # Distant street patrols can overlap a sidewalk in projection.
                # Only pass on a verified strip continuing beneath the feet.
                if abs(aim) > 200 or not edge.paved:
                    return None

        if not edge:
            return heading
        return max(-34, min(34, aim/29))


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
