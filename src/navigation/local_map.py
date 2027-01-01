"""Quest-relative ground map, path search and short-horizon patrol prediction.

The positive y axis points toward the current marker. Lengths are in
camera-to-avatar ground distances, independent of the quest distance OCR.
Moving observers must recenter the grid before fusing the next view.
"""
from collections import deque
from dataclasses import dataclass
from heapq import heappop, heappush
import math

import cv2 as cv
import numpy as np

from src.navigation.terrain import BLOCKED, STREET, PATH, GRASS, segment
from src.utils import combat_reader as combat

PATROL_RADIUS = 1.03  # camera-to-avatar ground distances, before motion uncertainty
STEERING_RESERVE = .40  # travel during a capture and steering pulse
STEP = .10
CENTER = 40
SIZE = CENTER*2+1
# Fitted from stationary yaw and ground-feature correspondences at
# 3440x1440. Focal length is in screen pixels, not window width.
HORIZON, FEET, FOCAL = 370., 1100., 1192.
Y, X = (np.indices((SIZE, SIZE), dtype=np.float32) - CENTER)*STEP
RANGE = np.hypot(X, Y)


def rotation(heading):
    a = math.radians(heading)
    return math.cos(a), math.sin(a)


def project(x, row, heading):
    """Inverse perspective on the ground plane at the supported HUD scale."""
    k = (FEET-HORIZON)/max(45, row-HORIZON)
    lateral, ahead = (x-1720)*k/FOCAL, k-1
    c, s = rotation(heading)
    return lateral*c-ahead*s, lateral*s+ahead*c


@dataclass
class Track:
    x: float
    y: float
    last: float
    vx: float = 0.
    vy: float = 0.
    count: int = 1
    radius: float = PATROL_RADIUS
    # Only a confirmed stationary survey can extend an off-camera track.
    remember_until: float = -math.inf

    def predict(self, seconds):
        return self.x + self.vx*seconds, self.y + self.vy*seconds


class MotionFloor:
    """Locate the lower edge of moving figures below rank labels at rest."""
    def __init__(self):
        self.views = deque(maxlen=5)
        self.heading = None
        self.offsets = []
        self.contacts = deque(maxlen=64)
        self.sizes = deque(maxlen=64)

    def update(self, frame, heading, now):
        if (self.heading is not None and abs(heading-self.heading) > 2
                or self.views and now-self.views[-1][0] > .6):
            self.views.clear()
            self.offsets.clear()
            self.contacts.clear()
            self.sizes.clear()
        self.heading = heading
        view = cv.cvtColor(cv.resize(frame[:1200], (860, 300), interpolation=cv.INTER_AREA),
                           cv.COLOR_BGR2GRAY)
        mask = None
        if len(self.views) >= 2 and now-self.views[0][0] >= .25:
            # Moving pixels from both a recent and an older comparison
            # suppress the trail behind the current figure.
            a = cv.absdiff(view, self.views[0][1])
            b = cv.absdiff(view, self.views[-1][1])
            mask = ((a > 24) & (b > 13)).astype(np.uint8)
        self.views.append((now, view))
        return mask

    @staticmethod
    def feet(mask, x, y, h, *, above_hat=False):
        if mask is None or (abs(x-1720) < 180 and not above_hat):
            return None
        top = (y+2*h)//4
        bottom = min(300, (y+17*h)//4)
        low = above_hat and y > 350
        # Keep the narrow central crop away from the wizard's hat.
        radius = min(40, 2*h) if low else 3*h
        left, right = max(0, (x-radius)//4), (x+radius)//4
        patch = mask[top:bottom, left:right]
        rows = np.flatnonzero(patch.sum(axis=1) >= max(2, h//10))
        if len(rows) < h*(.32 if low else .48) or rows[0] > h*.6:
            return None
        # Require coherent motion reaching down through the figure.
        last = rows[np.argmax(np.diff(rows) > h*.27)] if np.any(np.diff(rows) > h*.27) else rows[-1]
        measured = (top+last+1)*4
        # The wizard's own motion must not stand in for a patrol.
        if low:
            if abs(x-1720) < 100 or measured >= 600:
                return None
        elif above_hat and abs(x-1720) < 180 and measured >= 530:
            return None
        minimum = 4.5 if low else 5
        if not y+minimum*h < measured < y+17*h:
            return None
        return measured + .45*h

    def lane_row(self, mask, x, y, h, w, now, moving):
        """Near bound for small ranks over a continuously observed lane.

        Keep measured foot contacts distinct from partial silhouettes. At
        the center the avatar cuts off the lower body. Require motion in
        the gap below the subtitle and above the hat, then reserve another
        three label heights below the occlusion, never the hat as feet.
        """
        if not (20 <= h <= 28 and 4*h <= w <= 11*h and y <= 445):
            return None
        row = self.feet(mask, x, y, h, above_hat=True)
        if row is None and mask is not None and abs(x-1720) < 100 and h <= 26:
            top, hat = (y+3*h)//4, 131
            patch = mask[top:hat, (x-40)//4:(x+40)//4]
            rows = np.flatnonzero(patch.sum(axis=1) >= 2)
            if len(rows) >= 3 and rows[-1]+top >= hat-3 and rows[0]*4 <= 2*h:
                row = hat*4 + 3*h
        if row is not None:
            self.contacts.append((now, x, y, h, w, row))
        recent = [(at, foot) for at, px, py, height, width, foot in self.contacts
                  if 0 <= now-at <= 1.25 and abs(x-px) < 3*h and abs(height-h) <= 2
                  and abs(width-w) < .1*w and (-h <= py-y <= (5*h if moving else h))]
        if len({at for at, _ in recent}) < 3 or now-recent[-1][0] > .65:
            return None
        rows = [foot for _, foot in recent]
        if max(rows)-min(rows) > 1.5*h:
            return None
        return max(rows)

    def size_limit(self, x, y, label, now, heading=0., moving=False):
        """Estimate a near bound when the avatar or effects hide the feet.

        Use only intact small lines with stable apparent size. Across the
        stationary captures the ground offset of a distant rank is about
        5-6 glyph heights. Reserve 6.5 and also enforce the independent
        inverse-depth bound in Patrols. Large and joined ranks stay unknown.
        """
        h, w = label.shape
        if not (20 <= h <= 28 and 5*h <= w <= 11*h and 200 <= y <= 475):
            return None
        stats = cv.connectedComponentsWithStats(label)[2][1:]
        if np.count_nonzero(stats[:, cv.CC_STAT_HEIGHT] >= .65*h) < 4:
            return None
        # Match by bearing during steering. Camera pitch can lift the
        # label at takeoff. Retain the nearer stationary bound then.
        bearing = math.degrees(math.atan2(x-1720, FOCAL))-heading
        self.sizes.append((now, bearing, y, h, w))
        samples = [(at, py, height) for at, angle, py, height, width in self.sizes
                   if 0 <= now-at <= 1.3 and abs(angle-bearing) <= 4
                   and -h <= py-y <= (4*h if moving else h)
                   and abs(height-h) <= 3 and abs(width-w) <= .05*w]
        if len({at for at, _, _ in samples}) < 3 or now-samples[0][0] < .25:
            return None
        # The rank detector pads every line by one pixel above and
        # below. Use ink height, not the padded extraction rectangle.
        return max(py+1+6.5*(height-2) for _, py, height in samples)

    def measured_limit(self, x, y, h, now):
        """Upper foot row for display after repeated stationary observations."""
        samples = [(at, offset) for at, px, py, height, offset in self.offsets
                   if 0 <= now-at <= .75 and abs(x-px) < 3*h
                   and abs(y-py) < h and abs(h-height) <= 3]
        if len({at for at, _ in samples}) < 2:
            return None
        offsets = [offset for _, offset in samples]
        if max(offsets)-min(offsets) <= 1.5:
            return y + h*(max(offsets)+1.)

    def _shifted_row(self, x, y, h, now):
        # At takeoff the camera can pitch up by several label heights.
        # Carry a repeatedly measured contact through that jump using
        # apparent size. Never transfer it to a larger or ambiguous rank.
        matches = [(at, py, height, py + height*offset)
                   for at, px, py, height, offset in self.offsets
                   if 0 <= now-at <= 1.25 and abs(x-px) < 3*h
                   and 1.5*h <= py-y <= 6*h and abs(height-h) <= 3]
        if len({m[0] for m in matches}) < 3:
            return None
        rows = [row for _, _, _, row in matches]
        if max(rows)-min(rows) > 2*h:
            return None
        # Use the nearer estimate, allowing for growth during the step.
        return max(max(rows), HORIZON + (np.median(rows)-HORIZON)
                   * max(1., h/np.median([m[2] for m in matches])) + .5*h)

    def ground_row(self, mask, x, y, h, now, *, walking=False):
        # Reuse recent offsets while walking, when differencing would
        # attribute the whole background to a moving figure.
        measured = self.feet(mask, x, y, h)
        self.offsets = [o for o in self.offsets if now-o[0] < 1.25]
        if measured is not None:
            self.offsets.append((now, x, y, h, (measured-y)/h))
        nearby = [o[-1] for o in self.offsets
                  if abs(x-o[1]) < 5*h and abs(y-o[2]) < 1.5*h and abs(h-o[3]) < 5]
        if walking and not nearby:
            shifted = self._shifted_row(x, y, h, now)
            if shifted is not None:
                return shifted
        return y + h*(float(np.median(nearby)) if nearby else 11.5)


class Patrols:
    """Associate all visible ranks, including the periphery, in ground space."""
    def __init__(self):
        self.motion = MotionFloor()
        self.tracks = []
        self.last = None

    def observe(self, frame, heading, now, position=(0., 0.), *, moving=False, lane=False):
        observations = []
        moving = moving or position != (0., 0.)
        mask = None if moving else self.motion.update(frame, heading, now)
        labels = tuple(combat.patrol_labels(frame, wide=True))
        for x, y, label in labels:
            h, w = label.shape
            # Two rows of overlapping lettering can produce a box twice
            # the glyph height. Use the visible letters for the offset
            # but retain the full width for the hazard envelope.
            if h > 36:
                heights = cv.connectedComponentsWithStats(label)[2][1:, cv.CC_STAT_HEIGHT]
                glyphs = heights[(heights > .38*h) & (heights <= h)]
                if len(glyphs) >= 5 and np.median(glyphs) < .75*h:
                    h = int(np.percentile(glyphs, 70))
            # Project labels toward their feet. Merged ranks occupy a
            # wider area. Keep a margin for animation and perspective.
            row = min(1190, self.motion.ground_row(mask, x, y, h, now,
                                                   walking=moving))
            if lane:
                # Lane tracking alone can use partial contacts. Crossings
                # and landings require ordinary ground measurements.
                bound = self.motion.lane_row(mask, x, y, label.shape[0], w, now, moving)
                size = self.motion.size_limit(x, y, label, now, heading, moving)
                if bound is not None or size is not None:
                    # A closer measured figure always wins. Never mistake
                    # an unmeasured 11.5-height fallback for a contact.
                    near = [py+height*offset for at, px, py, height, offset in self.motion.offsets
                            if 0 <= now-at <= .75 and abs(x-px) < 3*h and abs(y-py) < h
                            and abs(h-height) <= 3]
                    row = max(bound if bound is not None else size, max(near, default=0))
                # A high nameplate after a camera pitch change must not
                # send a large nearby figure to the far horizon.
                row = min(1190, max(row, HORIZON + 9*label.shape[0]))
            u, v = project(x, row, heading)
            width = max(0, w-7*h)*(FEET-HORIZON)/max(45, row-HORIZON)/FOCAL
            observations.append((u+position[0], v+position[1], PATROL_RADIUS+width/2))
        self.update(observations, now)
        return labels

    def update(self, observations, now):
        """Update associations and return the matching track for each observation."""
        if self.last is not None and now < self.last:
            self.tracks.clear()
        self.last = now
        self.tracks = [t for t in self.tracks if now-t.last <= .85 or now < t.remember_until]
        pairs = []
        for i, track in enumerate(self.tracks):
            dt = now-track.last
            for j, obs in enumerate(observations):
                d = math.dist(track.predict(dt), obs[:2])
                # A long look away can hide several similar enemies.
                # Never assign an old velocity to a newly seen body.
                if .025 <= dt <= .85 and d < .22 + .85*dt:
                    pairs.append((d, i, j))
        used, matched = set(), {}
        for _, i, j in sorted(pairs):
            if i in used or j in matched:
                continue
            used.add(i)
            t = self.tracks[i]
            matched[j] = t
            x, y, radius = observations[j]
            dt = now-t.last
            gain = min(.55, dt/(.60+dt))
            t.vx += gain*(np.clip((x-t.x)/dt, -1., 1.)-t.vx)
            t.vy += gain*(np.clip((y-t.y)/dt, -1., 1.)-t.vy)
            t.x, t.y, t.last, t.radius = .7*x+.3*t.x, .7*y+.3*t.y, now, radius
            t.count += 1
        for j, (x, y, radius) in enumerate(observations):
            if j not in matched:
                matched[j] = Track(x, y, now, radius=radius)
                self.tracks.append(matched[j])
        return [matched[j] for j in range(len(observations))]

    def margin(self, start, end, now, speed):
        """Closest predicted separation over the entire swept segment."""
        if self.last is None or not 0 <= now-self.last <= .65:
            return -math.inf
        duration = math.dist(start, end)/speed
        best = math.inf
        for t in self.tracks:
            age = now-t.last
            tx, ty = t.predict(age)
            dx, dy = tx-start[0], ty-start[1]
            vx = t.vx*duration - (end[0]-start[0])
            vy = t.vy*duration - (end[1]-start[1])
            u = max(0., min(1., -(dx*vx+dy*vy)/max(1e-6, vx*vx+vy*vy)))
            uncertainty = .20 if t.count < 3 else .08
            radius = t.radius + .25*age + uncertainty*duration*u
            best = min(best, math.hypot(dx+u*vx, dy+u*vy)-radius)
        return best


@dataclass(frozen=True)
class Plan:
    points: tuple
    exposure: float

    @property
    def end(self):
        return self.points[-1]

    @property
    def bearing(self):
        return math.degrees(math.atan2(*self.end))


class LocalMap:
    def __init__(self):
        self.votes = np.zeros((SIZE, SIZE, 4), np.float32)
        self.samples = np.zeros_like(X)
        self.last = None

    def observe(self, frame, heading, now):
        self.integrate(segment(frame), heading, now)

    def integrate(self, votes, heading, now):
        c, s = rotation(heading)
        ahead = Y*c - X*s
        k = 1/np.maximum(1+ahead, .5)
        col = (1720 + FOCAL*(X*c+Y*s)*k)/8
        row = (HORIZON + (FEET-HORIZON)*k)/8
        # At the tip of the hat only, interpolate between matching
        # flanks before perspective magnifies the occlusion. A mixed
        # or blocked flank leaves the cell unknown.
        votes = votes.copy()
        tip = votes[67:74]
        left = tip[:, 205:208].mean(axis=1)
        right = tip[:, 222:225].mean(axis=1)
        both = (left[:, 2:].sum(axis=1) > .70) & (right[:, 2:].sum(axis=1) > .70)
        tip[both, 208:222] = ((left[both]+right[both])/2)[:, None, :]
        view = cv.remap(votes, col, row, cv.INTER_LINEAR)
        view[(view.sum(axis=2) < .65) | (ahead < 0) | (RANGE > 3.85) | (col < 9) | (col > 421)] = 0
        if self.last is not None:
            decay = math.exp(-max(0., now-self.last)/2)
            # A turn can put the chosen landing behind the avatar. Keep
            # that stationary observation until translation, while visible
            # cells favor new frames over transient foreground clutter.
            visible = view.sum(axis=2) > .5
            self.samples[visible] *= decay
            self.votes[visible] *= decay
        self.last = now
        self.votes += view
        self.samples += view.sum(axis=2)
        return view

    def layers(self):
        p = self.votes / np.maximum(.01, self.samples[:, :, None])
        known = self.samples >= .65
        blocked = known & (p[:, :, BLOCKED] > .55)
        # Fill the narrow shadow hidden by the avatar only between
        # observed floor samples.
        open_cell = known & ~blocked & (p[:, :, BLOCKED] < .42)
        # A tile straddling two materials can look like a low-confidence
        # obstacle. Require confident grass and street on opposing sides
        # of that single tile. It remains exposed, never a landing.
        grass = (p[:, :, GRASS] > .75) & known
        road = (p[:, :, STREET] > .75) & known
        seam = np.zeros_like(known)
        for axis in (0, 1):
            # Max across each three-cell flank, so a diagonal boundary
            # still works when one neighbor is obscured by the wizard.
            kernel = np.ones((1, 3) if axis == 0 else (3, 1), np.uint8)
            g = cv.dilate(grass.astype(np.uint8), kernel).astype(bool)
            r = cv.dilate(road.astype(np.uint8), kernel).astype(bool)
            if axis == 1:
                g, r = g.T, r.T
            edge = seam if axis == 0 else seam.T
            edge[1:-1] |= (g[:-2] & r[2:]) | (g[2:] & r[:-2])
        open_cell |= (seam & known & (p[:, :, BLOCKED] < .50)
                      & (p[:, :, STREET] > .06) & (p[:, :, GRASS] > .15))
        bridge = cv.morphologyEx(open_cell.astype(np.uint8), cv.MORPH_CLOSE,
                                 cv.getStructuringElement(cv.MORPH_ELLIPSE, (11, 11))) > 0
        walk = (open_cell | (bridge & ~known & (RANGE < 2.85))) & ~blocked
        safe = (known & ((p[:, :, GRASS] + p[:, :, PATH]) > .68)
                & (p[:, :, STREET] < .20) & walk)
        # Interpolate only narrow gaps inside a supported landing.
        # Never overwrite an observed street or a visible obstruction.
        joined = cv.morphologyEx(safe.astype(np.uint8), cv.MORPH_CLOSE,
                                 cv.getStructuringElement(cv.MORPH_ELLIPSE, (9, 9)))
        safe |= (~known & (joined > 0) & (bridge > 0) & (RANGE < 3.3))
        walk |= safe
        width = cv.distanceTransform(safe.astype(np.uint8), cv.DIST_L2, 5)
        wall = cv.dilate(blocked.astype(np.uint8), np.ones((3, 3), np.uint8))
        walk &= wall == 0
        walk[RANGE < .17] = True
        return walk, width, p

    def clear_segment(self, target):
        return self._clear_segment(target, *self.layers()[:2])

    @staticmethod
    def _clear_segment(target, walk, width):
        x, y = (CENTER+int(round(v/STEP)) for v in target)
        if not (0 < x < SIZE-1 and 0 < y < SIZE-1 and width[y, x] >= 2):
            return False
        count = int(math.hypot(*target)/STEP*3)+2
        ys, xs = (np.rint(np.linspace(CENTER, v, count)).astype(int) for v in (y, x))
        return bool(walk[ys, xs].all())

    def aligned_landing(self, target, heading):
        """Check the forward ray after turning in place.

        A diagonal can enter and leave a landing cell between two full
        grid steps. Sample at quarter steps using a single map snapshot.
        """
        walk, width, _ = self.layers()
        length = math.hypot(*target)
        c, s = rotation(heading)
        for i in sorted(range(-8, 13), key=abs):
            d = length + i*STEP/4
            point = -s*d, c*d
            if (d <= 3.75 and math.dist(target, point) < .55
                    and self._clear_segment(point, walk, width)):
                return point

    def crossing(self, goal, *, onto_grass=False):
        """Rank unobstructed rays ending well inside a separate path.

        A path search can prefer a corner of the landing that needs
        another turn halfway across the street. Evaluate direct crossings
        together so we can choose the interior of the widest approach.
        """
        walk, width, p = self.layers()
        material = GRASS if onto_grass else PATH
        landing = (width >= 2) & (p[:, :, material] > .58)
        if onto_grass:
            # Require progress and a broad patch across the road. A thin
            # strip at a wall or on our own bank is not a refuge.
            landing &= (width >= 3) & (Y > .9) & (np.hypot(X, goal-Y) < goal-.5)
        ys, xs = np.where(landing & (Y > .35) & (RANGE > .9) & (RANGE < min(goal, 3.75)))
        if not len(ys):
            return None
        rays = np.linspace(0., 1., 96)
        i, j = (np.rint(CENTER + (axis[:, None]-CENTER)*rays).astype(int)
                for axis in (ys, xs))
        distance = RANGE[ys, xs]
        street = p[i, j, STREET]
        exposed = ((width[i, j] < 1) | (street > .5)).mean(axis=1)*distance
        valid = (walk[i, j].all(axis=1) & ((street > .5).mean(axis=1) > .08)
                 & (exposed > .30) & (exposed <= 3.45))
        if onto_grass:
            valid &= (street > .5).mean(axis=1)*distance > .35
        if not valid.any():
            return None
        x, y = X[ys, xs], Y[ys, xs]
        interior = cv.blur((width >= 2).astype(np.float32), (7, 7))[ys, xs]
        scores = (2*distance + np.hypot(x, goal-y) + .8*exposed
                  - 1.6*interior - .4*np.minimum(width[ys, xs], 4))
        k = np.argmin(np.where(valid, scores, np.inf))
        return Plan(((float(x[k]), float(y[k])),), float(exposed[k]))

    def plan(self, goal, *, max_exposure=3.45, survey=False):
        """Search connected observed terrain, charging extra for exposed travel.

        Use a virtual exit at each supported interior cell and an optimistic
        distance from there to the quest. Unknown space cannot be traversed.
        """
        walk, width, p = self.layers()
        refuge = (width >= 2.0) & walk & (Y > .35) & (RANGE < min(3.75, goal+.2))
        if not refuge.any():
            return None
        # Account for the wizard's footprint even on diagonal moves.
        cost = np.where(width >= 1, 1., 1.7) + p[:, :, BLOCKED]*3
        h = np.hypot(X, goal-Y)
        start = (CENTER, CENTER)
        queue = [(goal, 0., start)]
        dist, parent, exposure = {start: 0.}, {}, {start: 0.}
        best, end = math.inf, None
        while queue:
            estimate, total, node = heappop(queue)
            if estimate > best:
                break
            if total > dist[node]:
                continue
            y, x = node
            if refuge[node]:
                # Prefer broad landings and progress along the objective.
                score = total + float(h[node]) + 1.7/width[node] + abs(X[node])*.16
                if score < best:
                    best, end = score, node
            for dy, dx in ((1,0), (1,-1), (1,1), (0,-1), (0,1), (-1,-1), (-1,1), (-1,0)):
                nxt = (y+dy, x+dx)
                if not walk[nxt] or (dy and dx and (not walk[y+dy, x] or not walk[y, x+dx])):
                    continue
                length = STEP*(1.414 if dx and dy else 1)
                road = exposure[node] + (length if width[nxt] < 1 else 0.)
                value = total + length*cost[nxt]
                if road > max_exposure or value >= dist.get(nxt, math.inf):
                    continue
                dist[nxt], parent[nxt], exposure[nxt] = value, node, road
                heappush(queue, (value+float(h[nxt]), value, nxt))
        if end is None:
            return None
        path = [end]
        while path[-1] != start:
            path.append(parent[path[-1]])
        # Only commit to a directly visible waypoint. Never cut a
        # corner or stop at an intermediate point in an exposed lane.
        for node in path[:-1]:
            if not refuge[node]:
                continue
            y, x = node
            count = 2*max(abs(y-CENTER), abs(x-CENTER))+1
            ys, xs = (np.rint(np.linspace(CENTER, v, count)).astype(int) for v in node)
            if survey or (walk[ys, xs].all() and self.clear_segment((X[node], Y[node]))):
                points = tuple((float(X[j]), float(Y[j])) for j in reversed(path[path.index(node):]))
                return Plan(points, exposure[node])
        return None
