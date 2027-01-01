"""Quest arrow steering with a local collision check, independent of road type."""
import math
from dataclasses import dataclass
from itertools import groupby

import cv2 as cv
import numpy as np

from src import quest_vision as vision
from src.navigation import patrol_body, steering
from src.navigation.camera import (FloorCamera, FloorEstimator, PULSE_LIMIT, TURN_GAIN,
                                   YAW_RATE, steering_arc)
from src.navigation.engine import delta
from src.navigation.local_map import FOCAL, PATROL_RADIUS, STEERING_RESERVE, Patrols, rotation
from src.navigation.patrol_projection import compact_body, figure, moving_contact
from src.navigation.quest_route import Route
from src.navigation.rolling import Travel, _entry_margin
from src.navigation.terrain import BLOCKED, GRASS, PATH, STREET, segment
from src.utils import combat_reader as combat


def _ranks(frame):
    # Split subtitles share the original name image for glyph measurement.
    # Its total width describes the group, never each individual patrol.
    for _, group in groupby(combat.patrol_labels(frame, wide=True), key=lambda item: id(item[2])):
        members = list(group)
        for x, y, label in members:
            glyph = combat._label_height(label)
            yield x, y+len(label)-glyph, glyph, label.shape[1]/len(members)


def _can_range(x, y, h, camera):
    # Low ranks near the direction of travel keep the original close
    # contact bound. Off-axis labels can be stretched by perspective.
    limit = 2.5 if abs(x-1720) > 680 else 1.
    return 20 <= h <= 44 and y <= camera.horizon+limit*h


def patrol_zone(x, y, h, width, contact=None, camera=FloorCamera(), *, body_bottom=None,
                ground_contact=None):
    """Ground anchor, conservative depth row and radius for one ranked figure."""
    top = y + round(2.65*h)
    feet = y + round(6.6*h + 13*max(0, h-25) + 1.1*max(0, y-450))
    if contact is not None:
        feet = max(top+2*h, round(contact))
    # The collision check allows for a closer opponent when the camera
    # pitches. Anchor the projection at the visible feet, not that bound.
    anchor = feet
    if contact is None:
        # Peripheral labels stay large even for distant figures. Use the
        # position relative to the *current* horizon for the height offset.
        anchor = y + round(6.6*h + max(-65, min(210, .85*(y-camera.horizon))))
    # A small rank above the horizon can belong to a figure far down the
    # street. Its text stays readable as the body shrinks. Do not project
    # that minimum text size into a nearby obstacle. Keep the larger bound
    # for peripheral distortion, close ranks and any nearer foot evidence.
    distant = 400 <= x <= 3040 and h <= 32 and y+.35*h < camera.horizon
    bound = (6.35 if distant else 9)*h
    if (not distant and contact is None and 400 <= x <= 3040
            and 20 <= h <= 36 and y <= camera.horizon+.5*h):
        # At the horizon an overlap can add a few pixels to the glyph
        # height without any approach. Avoid magnifying that error again
        # through the near-rank growth term while the boots are occluded.
        feet = anchor
        bound = 7.35*h
    row = max(min(1439, max(feet, anchor)), camera.horizon+bound)
    if body_bottom is not None and y <= camera.horizon+.7*h:
        # Peripheral billboards enlarge with angle. Only compensate when a
        # compact body independently supports the range. Leave room below
        # the colored pixels for legs, a floating pose and a missed shadow.
        scale = max(25., h*FOCAL/math.hypot(FOCAL, x-1720))
        anchor = round(max(body_bottom+scale, contact or 0))
        row = math.ceil(max(anchor, body_bottom+1.8*scale, y+5.75*scale,
                            camera.horizon+6.35*scale))
    elif (ground_contact is not None and _can_range(x, y, h, camera)
          and 4*h <= ground_contact-y <= 7.5*h):
        # A visible silhouette or coherent foot motion has a direct floor
        # measurement. The large text-only bound must not displace it into
        # the foreground. Still reserve one glyph for obscured feet.
        scale = max(25., h*FOCAL/math.hypot(FOCAL, x-1720))
        anchor = round(max(ground_contact, contact or 0))
        row = math.ceil(max(anchor+.95*scale, camera.horizon+6.2*scale))
    extra = max(0, width-11*h)*(camera.feet-camera.horizon)/(2*FOCAL*(row-camera.horizon))
    return x, anchor, row, PATROL_RADIUS+extra


def path_heading(votes, camera):
    """Estimate the bearing of a sustained strip of path next to the wizard."""
    ahead = np.array([.22, .40, .65, .90, 1.15, 1.40])[:, None]
    across = np.linspace(-1.5, 1.5, 121)[None, :]
    x, y = camera.pixel(across, ahead)
    section = cv.blur(votes, (7, 5))[np.rint(y/8).astype(int), np.rint(x/8).astype(int)]
    path = section[:, :, PATH] > .48
    road = section[:, :, STREET] > .50
    if road.sum() < 45 or not path[:2, 49:72].any():
        return None
    # Join a strip split by the avatar, but never bridge observed street.
    covered = section.sum(axis=2) < .35
    join = cv.morphologyEx(path.astype(np.uint8), cv.MORPH_CLOSE, np.ones((1, 21), np.uint8))
    strip = path | (covered & (join > 0))
    _, labels, stats, _ = cv.connectedComponentsWithStats(strip.astype(np.uint8))
    options = []
    for i, (_, _, _, depth, area) in enumerate(stats[1:], 1):
        if depth < 5 or area < 34:
            continue
        rows, cols = np.nonzero(labels == i)
        near = cols[rows < 2]
        if any(np.min(abs(cols[rows == k]-60), initial=121) > 13 for k in (0, 1)):
            continue
        edge = near[np.argmin(abs(near-60))]
        gap = section[:2, min(edge, 60):max(edge, 60)+1]
        # A thin seam at the edge is common. Reject a separate lane or
        # intervening wall; the collision probes still check every turn.
        if (gap[:, :, STREET]+gap[:, :, BLOCKED]).sum(axis=1).min() > 4:
            continue
        # A wide jump between rows can join two unrelated strips in
        # the coarse grid. Require a continuous center across depth.
        centers = [np.median(cols[rows == k]) for k in np.unique(rows)]
        if max(abs(np.diff(centers))) > 13:
            continue
        # Carry the observed width in ground coordinates into rows where
        # the avatar hides one edge. Otherwise we steer at the visible
        # sliver of paving next to the wall instead of the path center.
        width = min(28, max(np.bincount(rows[rows <= 2])))
        angles = []
        for k in range(2, len(ahead)):
            band = cols[rows == k]
            if len(band) < 4:
                continue
            mid = (band[0]+band[-1])/2
            if covered[k, 60] and (band[-1] < 60 or band[0] > 60):
                hidden = np.flatnonzero(covered[k, 40:81])+40
                edge = band[-1] if mid < 60 else band[0]
                if min(abs(hidden-edge)) <= 4:
                    missing = min(len(hidden), max(0, width-len(band)))
                    mid += np.sign(60-mid)*missing/2
            angles.append(math.degrees(math.atan2((mid-60)*.025, ahead[k, 0])))
        if len(angles) >= 3:
            options.append((area, float(np.median(angles))))
    if options:
        return max(options)[1]


@dataclass(frozen=True)
class Curb:
    angle: float
    offset: float
    side: int

    @property
    def turn(self):
        return self.angle + math.degrees(math.atan2(self.offset - self.side*.34, .92))


def find_curb(frame, votes, camera):
    """Fit the gold border in ground space. Require paving opposite the street."""
    im = cv.resize(frame[480:1256], (860, 194), interpolation=cv.INTER_AREA)
    hsv = cv.cvtColor(im, cv.COLOR_BGR2HSV)
    gold = cv.inRange(hsv, (12, 125, 92), (27, 255, 255))
    gold = cv.morphologyEx(gold, cv.MORPH_CLOSE, np.ones((3, 3), np.uint8))
    angles = np.radians(np.arange(-85, 86, 2))
    c, s = np.cos(angles), np.sin(angles)
    best, curb = .22, None
    for comp in cv.findContours(gold, cv.RETR_EXTERNAL, cv.CHAIN_APPROX_NONE)[0]:
        if len(comp) < 115:
            continue
        x, y = comp[:, 0, :].astype(float).T
        depth = (camera.feet-camera.horizon)/np.maximum(45., 482+4*y-camera.horizon)
        across = (4*x+2-1720)*depth/FOCAL
        ahead = (depth-1)/camera.cosine
        use = (ahead > -.22) & (ahead < 1.65) & (abs(across) < 1.4)
        if use.sum() < 45:
            continue
        u, v = across[use, None], ahead[use, None]
        projection = u*c-v*s
        offsets = np.median(projection, axis=0)
        residual = abs(projection-offsets)
        near = residual < .085
        score = np.maximum(0, 1-residual/.12).mean(axis=0)
        i = score.argmax()
        if near[:, i].mean() < .60 or abs(offsets[i]) > .78:
            continue
        along = (u[:, 0]*s[i]+v[:, 0]*c[i])[near[:, i]]
        start, end = along.min(), along.max()
        if end-start < .49 or start > .98 or end < .38:
            continue
        distances = np.linspace(max(0., start), end, 16)
        for side in (-1, 1):
            offset = offsets[i]*side
            if offset < -.08:
                continue
            probes = offsets[i]+side*np.array([-.49, -.36, -.13, .20, .33, .48])[:, None]
            px, py = camera.pixel(probes*c[i]+distances*s[i], distances*c[i]-probes*s[i])
            samples = votes[np.rint(py/8).astype(int).clip(0, 179), np.rint(px/8).astype(int).clip(0, 429)]
            paving = samples[:3, :, PATH].mean()
            street = samples[3:, :, STREET].mean()
            quality = (end-start)*score[i]*(paving+street)
            if paving > .12 and street > .28 and quality > best:
                best = quality
                curb = Curb(math.degrees(angles[i]), offsets[i], side)
    return curb


def sidewalk_tangent(votes, camera):
    """Direction of a sidewalk viewed obliquely across the curb.

    A ray to the strip center oversteers when standing on its outer
    edge. Fit the change in center instead. Used for a look only.
    """
    depths = np.array([.10, .22, .40, .60, .80, 1.])
    across = np.linspace(-1.4, 1.4, 113)
    x, y = camera.pixel(across, depths[:, None])
    bands = cv.blur(votes, (7, 5))[np.rint(y/8).astype(int), np.rint(x/8).astype(int)]
    path = (bands[:, :, PATH] > .48).astype(np.uint8)
    path = cv.morphologyEx(path, cv.MORPH_CLOSE, np.ones((1, 5), np.uint8))
    n, labels = cv.connectedComponents(path)
    for i in range(1, n):
        rows = [across[row == i] for row in labels]
        if any(len(row) < 6 for row in rows[:5]) or min(abs(rows[0])) > .21:
            continue
        centers = np.array([row.mean() for row in rows if len(row) >= 6])
        d = depths[:len(centers)]
        slope, offset = np.polyfit(d, centers, 1)
        if abs(offset) > .42 or np.max(abs(centers-offset-slope*d)) > .13:
            continue
        angle = math.degrees(math.atan(slope))
        if 25 <= abs(angle) <= 62 and (bands[:, across*np.sign(angle) < -.1, STREET] > .5).mean() > .35:
            return angle


def free_rays(votes, turns, distance, camera=FloorCamera()):
    """Check the footprint against solid objects. Street, path and grass all count."""
    t = np.radians(turns[:, None])
    step = np.linspace(.1, distance, 16)
    return _free_paths(votes, np.sin(t)*step, np.cos(t)*step, camera)


def _look_around_wall(votes, camera, heading):
    """Pick a view along a visible flank. This never authorizes a step."""
    # At a facade the normal first-stride test correctly fails in every
    # direction. Inspect the floor to either side independently of that
    # forward footprint. Discount isolated gaps between solid objects.
    angles = np.arange(-90, 91, 5)
    angles = angles[np.abs(angles) >= 45]
    theta = np.radians(angles[:, None])
    reach = np.linspace(.25, .95, 9)
    x, y = camera.pixel(np.sin(theta)*reach, np.cos(theta)*reach)
    ground = cv.blur(votes[:, :, 1:].sum(axis=2), (9, 5))
    strip = ground[np.rint(y/8).astype(int), np.rint(x/8).astype(int)]
    valid = (strip[:, :4].mean(axis=1) > .48) & (strip[:, 4:].mean(axis=1) > .44)
    # Look down the middle of a gap, not at the first ray that just
    # grazes the corner. A lone sliver of floor isn't a detour.
    valid = cv.erode(valid.reshape(2, -1).astype(np.uint8), np.ones((1, 3), np.uint8),
                     borderType=cv.BORDER_CONSTANT, borderValue=0).ravel().astype(bool)
    valid &= np.abs(angles-heading) <= 110
    score = np.abs(angles-heading) + .8*(90-np.abs(angles)) - 55*strip.mean(axis=1)
    if valid.any():
        # A useful flank can lie just behind the goal's perpendicular.
        # Keep the goal in the forward half so orientation won't undo the look.
        angle = angles[np.argmin(np.where(valid, score, np.inf))]
        return float(np.clip(angle, heading-82, heading+82))
    # A nearby wall can obscure the first part of a lateral exit. Turn
    # to inspect the visible far end, then check the first stride anew.
    side = np.sign(heading)
    if abs(heading) >= 15 and np.max(strip[angles*side >= 55, -3:].mean(axis=1)) > .57:
        return float(side*max(65, abs(heading)))
    return 0.


def _sidewalk_turn(votes, heading):
    """When pressed against a wall, look along the paving at our feet."""
    left, right = (slice(171, 201), slice(230, 260))
    wall = [votes[106:128, side, BLOCKED].mean() for side in (left, right)]
    paving = [votes[141:150, side, PATH].mean() for side in (left, right)]
    if min(wall) > .65 and min(paving) > .40 and abs(heading) >= 25:
        # Looking straight at a facade. A normal forward probe can't
        # see the sidewalk continuing perpendicular to the view.
        return math.copysign(95., heading)
    for side, angle in enumerate((40., -40.)):
        if (wall[side] > .65 and paving[side] < .20 and paving[1-side] > .80
                and wall[1-side] < .40 and abs(heading-angle) < 60):
            return angle
    return 0.


def _free_paths(votes, lateral, ahead, camera):
    # Keep the avatar mask unknown. Require observed ground alongside
    # the mask, and reject obstacles in the actual direction of travel.
    known = votes.sum(axis=2)
    solid = votes[:, :, BLOCKED]
    floor = known-solid
    if min(np.maximum(floor[y:y+8, 165:199].mean(), floor[y:y+8, 231:265].mean())
           for y in (99, 110, 121)) < .30:
        return np.zeros(lateral.shape[:-1], bool)
    blocked = cv.blur(solid, (7, 5)) > .62
    depth = 1 + ahead*camera.cosine
    x, y = camera.pixel(lateral, ahead)
    row = np.rint(y/8).astype(int)
    col = np.rint(x/8).astype(int)
    pad = np.rint(13/depth).astype(int)
    wall = cv.dilate(blocked.astype(np.uint8), np.ones((3, 9), np.uint8))
    return ~np.any(wall[row, col] | wall[row, col-pad] | wall[row, col+pad], axis=-1).astype(bool)


class ArrowRoute(Route):
    """Rank feasible turns toward the marker using terrain and patrol motion."""
    resolution = 4.
    forecast = .85
    turns = np.arange(-60., 61., resolution)
    # One steering pulse, then a fresh look before turning any farther.
    yaw_rate = YAW_RATE
    pulse_limit = PULSE_LIMIT
    gain = TURN_GAIN

    def pulse(self, angle):
        return min(self.pulse_limit, self.gain*abs(angle)/self.yaw_rate)

    def __init__(self):
        super().__init__()
        # Decode once before the first timed capture. Loading a forest
        # during a stride can exhaust the 400 ms freshness budget.
        steering.model()
        patrol_body.model()
        self.patrols = Patrols()
        self.estimator = FloorEstimator()
        self.camera = FloorCamera()
        self.bend = 0.
        self.pivot_urgent = False
        self.approaching = False
        self.path_course = None
        self.path_seen = 0.
        self.patrol_seen = -math.inf
        self.edge_course = None
        self.edge_seen = -math.inf
        self.course = None
        self.flow = None
        self.heading = None
        self.reason = None
        self.contacts = []
        self.figures = []
        self.visible = []
        self.sweeps = []
        self.detour = 0.
        self.crossing = False
        self.detour_until = 0.
        self.detour_travel = 0.
        self.surveyed = False
        self.start_candidate = None
        self.sidewalk_until = -math.inf
        self.on_bend = False
        self.sidewalk_pivot = False
        self.curb = None
        self.curb_seen = -math.inf

    def survey_view(self, frame, heading, now, *, confirmed):
        """Observe in the quest coordinate system without committing a turn."""
        zones = self.observe(frame, now, heading, moving=False)
        if confirmed:
            for track in self.patrols.tracks:
                if track.last == now and track.count >= 2:
                    # Cover the opposite look and return to the route.
                    # Age and uncertainty still grow from the real capture.
                    track.remember_until = now+3.
            # Only the second frame is current when the pair is accepted.
            vision.report(frame, "Checking patrols", heading, patrols=self.patrols,
                          camera=self.camera, zones=zones, sweeps=self.sweeps)

    def confirm_start(self, heading, turn, now):
        """Require agreement in world space before pressing W around traffic."""
        previous = self.start_candidate
        self.start_candidate = None
        if turn is None:
            return False
        if self.approaching or (not self.patrols.tracks and now-self.patrol_seen >= 1.6):
            return True
        course = delta(turn-heading)
        if previous is not None:
            at, prior = previous
            if .08 <= now-at <= .8 and abs(delta(course-prior)) <= 15:
                return True
        self.start_candidate = (now, course)
        return False

    @property
    def heading_limit(self):
        # Crossing perpendicular to the arrow is normal during a dodge.
        return 145 if self.on_bend else 120 if self.detour else 90

    def face_route(self, frame, heading, now, *, losing_ground=False):
        """Choose a stationary look before the first running stride."""
        if self.detour or self.approaching:
            return delta(heading+self.detour)
        if not (0 <= now-self.patrol_seen < 1.6 or combat.any_rank(frame)):
            return heading
        # Facing a wall at the edge of the path, the quest marker can
        # point across traffic. Align with visible paving first and
        # require a new observation before taking a step.
        votes = segment(frame, observe=False)
        path = path_heading(votes, self.estimator.estimate(frame, now, False))
        if (path is not None and abs(path) <= 30 and self._attached(votes)
                and abs(heading-path) >= (92 if losing_ground else 100)):
            # The sidewalk has bent away from the goal. Inspect its
            # reverse direction instead of pivoting into the traffic.
            return delta(path+180.)
        if path is not None and 12 <= abs(path) <= 48 and abs(heading-path) <= 80:
            return path
        return heading

    def blocked_look(self, frame, heading):
        """Suggest a stationary look after repeated failed sidewalk probes."""
        if self.approaching or self.detour or abs(heading) > 40:
            return None
        votes = segment(frame, observe=False)
        for sign in (-1, 1):
            view = votes if sign < 0 else votes[:, ::-1]
            # The robe can hide a low wall directly in front. Look down
            # the adjacent paving when the opposite shoulder is solid.
            if (view[110:133, 230:260, BLOCKED].mean() > .7
                    and view[110:133, 141:171, PATH].mean() > .78):
                return sign*28., False
            # On a broad grass island with an obstacle on one side and
            # traffic blocking the other, inspect the opposite way around
            # the obstacle. A new view must still pass the full forecast.
            if (self.surveyed and self.patrols.tracks and abs(heading) <= 30
                    and view[86:106, 135:185, BLOCKED].mean() > .60
                    and view[86:106, 245:295, STREET].mean() > .48
                    and min(view[122:137, x:x+50, GRASS].mean() for x in (135, 245)) > .78):
                return heading+sign*108., True
        if not self.curb or not self.surveyed or not self.patrols.tracks:
            return None
        # Only consider a crossing where the sidewalk actually runs out.
        # Require a substantial grass landing beyond a visible street.
        sign = self.curb.side
        view = votes if sign < 0 else votes[:, ::-1]
        end = view[77:87, 170:267]
        if (end[:, :30, STREET].mean() < .5 or end[:, -30:, STREET].mean() < .3
                or max(end[:, :30, PATH].mean(), end[:, -30:, PATH].mean()) > .3
                or view[95:130, 130:160, STREET].mean() < .75):
            return None
        grass = (view[55:82, :175, GRASS] > .60).astype(np.uint8)
        for x, y, w, h, area in cv.connectedComponentsWithStats(grass)[2][1:]:
            if area < 200 or w < 28 or h < 6:
                continue
            # Aim from the wizard's feet. A ray from the camera cuts
            # inside the landing and can run straight into a sign.
            for fraction in (.5, .25, .75):
                col = 1720+sign*8*(215-x-w*fraction)
                lateral, ahead = self.camera.ground(col, 8*(55+y+h))
                angle = math.degrees(math.atan2(lateral, ahead))
                if (abs(angle-heading) <= 65 and abs(angle) >= 28
                        and free_rays(votes, np.array([angle]), 1.45, self.camera)[0]):
                    return angle, True

    def inspect_crossing(self, bearing, now):
        """Hold the landing direction while checking for a full safe stride."""
        self.detour = bearing
        self.detour_travel = 0.
        self.detour_until = now+12.
        self.crossing = True

    def start_detour(self, bearing, now):
        """Keep the chosen passing side when a turn takes a patrol offscreen."""
        if self.detour or abs(bearing) < 25:
            return
        self.detour = math.copysign(75., bearing)
        self.crossing = False
        self.detour_travel = 0.
        self.detour_until = now+3.5

    def update_detour(self, now, travel=0.):
        if not self.detour:
            return
        self.detour_travel += travel
        if now >= self.detour_until or self.detour_travel >= 1.35:
            self.detour = 0.
            self.crossing = False

    def observe(self, frame, now, heading, moving):
        patrols = self.patrols
        mask = None
        if not moving:
            self.flow = Travel(frame)
            mask = patrols.motion.update(frame, heading, now)
            # After releasing W the camera can still be pitching. Broad
            # background motion is not a measurement of a patrol's boots.
            if mask is not None and mask.mean() > .10:
                mask = None
                patrols.motion.views.clear()
        else:
            patrols.motion.views.clear()
            dt = now-patrols.last
            if not 0 < dt <= .55:
                return None
            change = delta(heading-self.heading)
            step = self.flow.advance(frame)
            # Count only travel across the original heading, toward the
            # selected side. Use the slow running estimate during a turn.
            travel = .72*dt if step is None or abs(change) > 10 else min(step, dt)
            c, s = rotation(self.heading + change/2)
            across = -s*math.copysign(1., self.detour)
            self.update_detour(now, max(0., travel)*max(0., across))
            if step is None or abs(change) > 10 or step > 1.6*dt+.07:
                # A turn spoils optical flow. Keep the near bound for
                # prior contacts until fresh observations supersede them.
                step = 1.4*dt
            for track in patrols.tracks:
                track.x += s*step
                track.y -= c*step
        camera = self.estimator.estimate(frame, now, moving)
        if (moving or self.heading is None or abs(delta(heading-self.heading)) > 2
                or abs(camera.horizon-self.camera.horizon) > 15):
            self.contacts.clear()
            mask = None
        self.contacts = [entry for entry in self.contacts if 0 <= now-entry[0] < 1.]
        self.heading = heading
        self.camera = camera
        observations, zones = [], []
        self.figures = []
        self.visible = []
        c, s = rotation(heading)
        contacts = []
        for x, y, glyph, w in sorted(_ranks(frame), key=lambda rank: rank[1]):
            # A fairy's red wing can pass the two-row text detector. Only
            # suppress a narrow fragment embedded in a previously measured
            # body. Adjacent nameplates and merged groups still count.
            if w < 4*glyph and any(cv.pointPolygonTest(np.int32(poly), (float(x), float(y+glyph/2)),
                                                       False) >= 0 for poly in self.figures):
                continue
            measured = patrols.motion.feet(mask, x, y, glyph)
            high = _can_range(x, y, glyph, camera)
            motion = moving_contact(mask, x, y, glyph) if high else None
            if motion is not None:
                measured = max(measured or 0, motion)
            if measured is not None:
                contacts.append((now, x, y, glyph, measured-y))
            # Retain a recent foot measurement through gaps in the motion
            # mask. Never let a smoothed drawing move a hazard farther away.
            nearby = [offset for _, px, py, ph, offset in self.contacts
                      if abs(px-x) < 2*glyph and abs(py-y) < .65*glyph
                      and (abs(ph-glyph) <= 3 or (high and abs(ph-glyph) <= .2*glyph))]
            body = (compact_body(frame, x, y, glyph)
                    if y <= self.camera.horizon+.7*glyph else None)
            _, anchor, row, radius = patrol_zone(
                x, y, glyph, w, measured, self.camera, body_bottom=body[1] if body else None)
            if nearby:
                prior = round(y+np.median(nearby))
                if measured is None or abs(prior-anchor) < 2*glyph:
                    anchor = prior if measured is None else round(.6*anchor+.4*prior)
                    row = max(row, anchor)
            if body:
                gx, _, outline = body
                gy = anchor
            else:
                gx, gy, outline = figure(frame, x, y, glyph, anchor)
                if high:
                    ground = measured
                    if nearby:
                        ground = max(ground or 0, prior)
                    if outline:
                        _, top, width, height = cv.boundingRect(np.asarray(outline, np.int32))
                        if (top-y < 4*glyph and 1.3*glyph <= height <= 4.5*glyph
                                and width <= 4.5*glyph and abs(gx-x) <= 1.65*glyph
                                and abs(gy-(top+height)) < glyph):
                            ground = max(ground or 0, gy)
                            # Retain direct observations across a merged
                            # label or a briefly occluded leg. Never renew
                            # the timestamp from a cached contact.
                            if measured is None and not moving:
                                contacts.append((now, x, y, glyph, gy-y))
                        elif top-y > 4.5*glyph and width > 4.5*glyph:
                            # A broad shape starting well below the rank
                            # is commonly a foreground parapet or a sign.
                            gx, gy, outline = x, anchor, []
                    if ground is not None and 4*glyph <= ground-y <= 7.5*glyph:
                        _, anchor, row, radius = patrol_zone(
                            x, y, glyph, w, measured, camera, ground_contact=ground)
                        gy = anchor
            if outline:
                self.figures.append(outline)
            # Motion measurements are preferable to partial boot contours.
            # Keep the nearest depth for collision checks regardless of paint.
            if measured is not None and abs(gy-anchor) < 2*glyph:
                gy = anchor
            row = max(row, gy)
            # A confirmed body gives the depth even when a distant name
            # remains large or a contour has snapped to a foreground wall.
            # Never discard closer motion evidence or a grouped label.
            localized = patrol_body.contact(frame, x, y, glyph)
            if localized is not None:
                foot, bound = localized
                gx, gy = x, max(foot, measured or 0)
                # Tall overlapping red names require independent paired
                # rows and a visible body before contact accepts them.
                height = glyph if glyph <= 44 else round(.6*glyph)
                row = max(bound, gy, self.camera.horizon+6.2*height)
                if w > 11*glyph or y > self.camera.horizon+5*glyph:
                    row = max(row, anchor)
            # Text-only bounds remain collision hazards. Do not draw an
            # estimated footprint under a banner, stray rank or hidden body.
            if measured is not None or outline or localized is not None:
                self.visible.append(len(zones))
            zones.append((gx, gy, row, radius))
            lateral, ahead = self.camera.ground(x, row)
            observations.append((lateral*c-ahead*s, lateral*s+ahead*c, radius))
        self.contacts.extend(contacts)
        matched = patrols.update(observations, now)
        self.sweeps = [((t.vx*c+t.vy*s)*self.forecast, (t.vy*c-t.vx*s)*self.forecast)
                       if t.count >= 2 and math.hypot(t.vx, t.vy) > .10 else (0., 0.)
                       for t in matched]
        return zones

    def _clearance(self, heading, distance, now):
        c, s = rotation(heading)
        margin = _entry_margin(self.patrols, (-s*distance, c*distance), now)
        # Changes in camera pitch can briefly look like a retreating patrol.
        # Require a gap even if it stays put. A shorter terrain probe cannot
        # shorten the patrol lookahead and authorize walking into its path.
        reach = distance if distance <= .45 else max(1.3, distance)
        for track in self.patrols.tracks:
            if track.last != now:
                continue
            along = min(reach, max(0., -s*track.x+c*track.y))
            gap = math.hypot(track.x+s*along, track.y-c*along)
            # Reserve one capture and steering pulse at running speed.
            margin = min(margin, gap-track.radius-STEERING_RESERVE)
        return margin

    @staticmethod
    def _attached(votes):
        return any(votes[106:136, x:x+17, PATH].reshape(3, -1).mean(1).min() > .5
                   for x in (182, 231))

    def _edge(self, votes, heading, now, lane):
        """Remember the direction along the bank during a brief look sideways."""
        if self.approaching:
            return None
        if any(t.last == now for t in self.patrols.tracks):
            self.patrol_seen = now
        elif not self.on_bend and not 0 <= now-self.patrol_seen < 1.6:
            return None
        # Wisps can hide the far path while a continuous shoulder is still
        # visible next to the robe. Don't infer a lane from a distant strip.
        if (self.curb or self._attached(votes)) and abs(heading) <= self.heading_limit:
            self.edge_seen = now
            self.edge_course = (lane if lane is not None else 0.)-heading
        if self.edge_course is not None and 0 <= now-self.edge_seen < 1.6:
            return delta(heading+self.edge_course)
        return None

    def _cost(self, votes, heading, now, turns, preferred, lane):
        if self.detour or self.approaching or not self.forecast:
            return abs(turns-preferred)
        scores = steering.rank(votes, self.camera, heading, turns, self.patrols.tracks, now, lane)
        return steering.turn_cost(turns, preferred, scores, traffic=bool(self.patrols.tracks))

    def _avoid(self, votes, heading, now, moving, preferred, lane, edge=None, *, short=False):
        """Compare the swept running curves, including observation latency."""
        turns = np.arange(-76., 77., self.resolution)
        turns = turns[(abs(turns) > 8) | (turns == 0)]
        if self.detour:
            # Only accept a freshly checked exit on the committed side.
            # Reversing into a lost label is not evidence of a clear road.
            turns = turns[abs(turns-heading-self.detour) <= 32]
        else:
            # Don't force a turn into the street just because a straight
            # stride on a visible sidewalk is nearly perpendicular.
            limit = max(78, min(95, abs(heading))) if edge is not None else 78
            if self.on_bend:
                limit = self.heading_limit
            turns = turns[abs(turns-heading) <= limit]
        if short:
            turns = turns[abs(turns-edge) <= 20]
        if not len(turns):
            return None
        side, forward, times = steering_arc(turns, (.72, 1., 1.4), running=moving)
        if short:
            # Re-evaluate a bend before its far end comes into play.
            # .85 covers the maximum travel between fresh frames (.55 s
            # at 1.4 units/s). Keep the full post-braking forecast.
            side, forward, times = (values[..., :18] for values in (side, forward, times))
        clear = _free_paths(votes, side[..., 2:], forward[..., 2:], self.camera).all(axis=0)
        c, s = rotation(heading)
        x, y = side*c-forward*s, side*s+forward*c
        margin = np.full(len(turns), np.inf)
        braking = np.full(len(turns), np.inf)
        landing = np.full(len(turns), np.inf)
        waiting = math.inf
        for track in self.patrols.tracks:
            age = now-track.last
            tx, ty = track.predict(age+times)
            uncertainty = .20 if track.count < 3 else .08
            gap = np.hypot(tx-x, ty-y)-track.radius-.25*age-uncertainty*times-.21
            # An otherwise clear landing is unsafe if a patrol can reach it
            # while we pause for the next view. Check the closest point
            # along its predicted motion after every possible braking point.
            speed2 = track.vx**2 + track.vy**2
            if track.count >= 2 and speed2 > .01:
                lead = np.clip(((x-tx)*track.vx+(y-ty)*track.vy)/speed2, 0., self.forecast)
                closest = np.hypot(tx+track.vx*lead-x, ty+track.vy*lead-y)
                stopped = closest-track.radius-.25*age-uncertainty*(times+lead)-.21
                waiting = min(waiting, stopped[0, 0, 0])
                braking = np.minimum(braking, stopped.min(axis=(0, 2)))
                landing = np.minimum(landing, stopped[:, :, -1].min(axis=0))
            if age == 0:
                static = np.hypot(track.x-x, track.y-y)-track.radius
                reserve = STEERING_RESERVE
                if edge is not None and self.edge_seen == now:
                    # Forward latency only closes a gap if the stride
                    # approaches the body. Keep the full moving forecast
                    # and braking veto even when passing a flank.
                    opening = (static >= static[..., :1]).all(axis=(0, 2))
                    reserve = np.where(opening & (abs(turns-edge) <= 20),
                                       .21, STEERING_RESERVE)[None, :, None]
                gap = np.minimum(gap, static-reserve)
            margin = np.minimum(margin, gap.min(axis=(0, 2)))
        valid = clear & (margin > .025)
        if self.curb and edge is not None:
            # Reject arcs that would run over the measured curb or veer
            # off the opposite shoulder to manufacture extra clearance.
            curb = self.curb
            ca, sa = rotation(curb.angle)
            inset = curb.side*(curb.offset-side*ca+forward*sa)
            valid &= inset.min(axis=(0, 2)) >= min(.12, curb.side*curb.offset-.015)
            valid &= abs(turns-edge) <= 14
        # All curves start at Adam's feet. If waiting there is the danger,
        # don't reject a safe escape just because it shares that origin.
        escape = waiting < STEERING_RESERVE and not np.any(valid & (braking > .025))
        if escape:
            valid &= landing > .025
        else:
            valid &= braking > .025
        nearest = min((math.hypot(*t.predict(now-t.last+self.forecast))-t.radius
                       for t in self.patrols.tracks), default=math.inf)
        if edge is not None and not escape and nearest > .70:
            # Keep the observed sidewalk course without making the whole
            # inferred patrol area a hard obstacle.
            valid &= abs(turns-edge) <= 34
            if abs(edge) > 48:
                # A wide look has already turned us away from the path.
                # Face back along it before W can carry us into the road.
                valid[:] = False
        margin = np.minimum(margin, landing if escape else braking)
        # Don't abandon the path for a sharp turn out into the street
        # just because the far end of a stride is temporarily blocked.
        # Leave all exits available when waiting itself is dangerous.
        stay = lane is not None and waiting >= STEERING_RESERVE and nearest > .70
        urgent = nearest < .9 and not stay
        if stay:
            valid &= abs(turns-lane) <= 32
            if not moving and valid.any() and margin[valid].max() < .10:
                # From rest, wait for a better view instead of squeezing
                # between the wall and a marginal, possibly stale track.
                return None
        if valid.any():
            cost = self._cost(votes, heading, now, turns, preferred, lane)
            cost += 40*np.maximum(0., .55-margin)
            if self.course is not None:
                cost += .18*abs(turns-heading-self.course)
            return float(turns[np.argmin(np.where(valid, cost, np.inf))])
        if short:
            return None
        if (edge is not None and self.edge_seen == now and abs(edge) <= 40
                and not self.detour and not escape and waiting >= STEERING_RESERVE):
            # Only shorten the stride along a currently observed sidewalk.
            # Never initiate a street crossing on a shorter lookahead.
            step = self._avoid(votes, heading, now, moving, edge, lane, edge, short=True)
            if step is not None:
                return step
        if moving:
            return None
        if now-self.curb_seen < 1.25 and edge is not None:
            return None
        # When even the start of the curve is unsafe, face a promising
        # gap at rest. This never authorizes forward motion by itself.
        sides = turns[abs(turns) >= 28]
        if edge is not None and not escape:
            sides = sides[abs(sides-edge) <= 34]
            if not len(sides):
                return None
        open_side = free_rays(votes, sides, 1.45, self.camera)
        options = []
        # When a patrol is already close, bias the look toward a clear
        # lateral exit rather than a small correction back into its path.
        for angle in sides[open_side]:
            if stay and abs(angle-lane) > 32:
                continue
            gap = self._clearance(heading-angle, .45, now)
            if gap > 0:
                # Prefer a view that could sustain a full stride.
                reach = self._clearance(heading-angle, 1.3, now)
                aim = preferred
                if urgent and not self.detour:
                    aim = heading + math.copysign(75., angle-heading)
                cost = abs(angle-aim) - 65*min(.55, gap)
                options.append((reach <= 0, cost, float(angle)))
        if options:
            self.pivot = min(options)[-1]
            # Looking down a clear corridor is not a commitment to run
            # sideways. Only preserve the side for an imminent intercept.
            self.pivot_urgent = urgent and (edge is None or escape)

    def choose_turn(self, votes, heading, now, *, moving=False):
        self.pivot = 0.
        self.pivot_urgent = False
        self.update_detour(now)
        self.on_bend = (not self.approaching and not self.detour and now-self.curb_seen < 1.25)
        self.sidewalk_pivot = False
        if self.curb and not self.approaching and not self.detour:
            turn = self.curb.turn
            if abs(delta(heading-turn)) > 145:
                self.curb = None
            elif abs(turn) > (44 if moving else 29):
                if not moving:
                    self.pivot = float(np.clip(turn, -90, 90))
                    self.sidewalk_pivot = True
                return None
            else:
                self.curb_seen = now
                self.sidewalk_until = max(self.sidewalk_until, now+1.25)
        if not moving and not self.approaching and not self.detour:
            look = _sidewalk_turn(votes, heading)
            if look and self._clearance(heading-look, .45, now) > .20:
                self.pivot = look
                return None
        # Prefer staying on an adjacent path while making quest progress.
        # Keep world tracking, collision tests and final approach on the
        # true quest bearing. A path is never clearance to pass a patrol.
        preferred = heading+self.detour
        lane = None
        if not self.detour and not self.approaching:
            path = path_heading(votes, self.camera)
            # The arrow can swing past perpendicular as a waypoint changes.
            # A patrol slipping out of view must not cancel the sidewalk
            # mid-stride and trigger a U-turn across the curb.
            if self.curb:
                path = self.curb.turn
                self.on_bend = True
            elif self.surveyed and (now < self.sidewalk_until or self.patrols.tracks
                                    or now-self.patrol_seen < 1.6):
                if not moving and now >= self.sidewalk_until:
                    tangent = sidewalk_tangent(votes, self.camera)
                    if tangent is not None and abs(heading-tangent) <= 115:
                        self.pivot = tangent
                        self.sidewalk_pivot = True
                        self.patrol_seen = now
                        return None
                if self._attached(votes) and (path is None or abs(path) < 40):
                    self.on_bend = now < self.sidewalk_until or abs(heading-(path or 0)) <= 90
            if path is not None:
                self.path_course = path-heading
                self.path_seen = now
            elif self.path_course is not None and 0 <= now-self.path_seen < .8:
                # Retain a preference across a few frames of camera pitch.
                # Never reuse clearance, or follow an edge out of the view.
                path = heading+self.path_course
            # The marker can point diagonally across a busy bend while
            # the sidewalk still makes progress toward the destination.
            limit = self.heading_limit if self.on_bend else 85 if self.patrols.tracks else 45
            if path is not None and abs(path-heading) <= limit and abs(path) <= 48:
                lane = path
                # Do not turn a slight bias from an occluded path into
                # a full steering pulse when the arrow already follows it.
                if abs(lane-heading) > 10:
                    preferred = .8*lane+.2*heading
        else:
            self.path_course = None
        # The departure curb is not a lane to follow across a junction.
        # With no edge the short sidewalk probe is also unavailable.
        edge = None if self.crossing and self.detour else self._edge(votes, heading, now, lane)
        if self.patrols.tracks or self.detour or edge is not None:
            if edge is not None and not self.detour and (self.curb or abs(edge-heading) > 35):
                preferred = edge
            if edge is not None and self.detour and abs(delta(preferred-edge)) > 34:
                self.detour = 0.
                preferred = edge
            return self._avoid(votes, heading, now, moving, preferred, lane, edge)
        turns = self.turns
        # Forward stays down during the turn. Check the whole first stride,
        # from the old bearing through the maximum yaw of one key pulse.
        # A clear final bearing alone could cut through the inside corner.
        stride = .45
        limit = self.pulse_limit*self.yaw_rate
        sweep = turns[abs(turns) < limit+self.resolution]
        clear = free_rays(votes, sweep, stride, self.camera)
        terrain_turn_blocked = not clear[sweep*heading > 0].all()
        for i, angle in enumerate(sweep):
            clear[i] &= self._clearance(heading-angle, stride, now) > 0
        if not clear[len(sweep)//2]:
            if not moving and not self.approaching:
                self.pivot = _look_around_wall(votes, self.camera, heading)
            return None
        pulses = np.clip(turns*self.gain, -limit, limit)
        left = max(sweep[~clear & (sweep < 0)], default=-np.inf)
        right = min(sweep[~clear & (sweep > 0)], default=np.inf)
        safe = (pulses >= left+self.resolution) & (pulses <= right-self.resolution)
        score = self._cost(votes, heading, now, turns, preferred, lane)
        if self.course is not None:
            score += .18*np.abs(turns-heading-self.course)
        for reach in (1.45, .95, .65):
            valid = safe & free_rays(votes, turns, reach, self.camera)
            best = None
            for i in np.argsort(score):
                if not valid[i] or abs(turns[i]-heading) > 78:
                    continue
                if best is not None and score[i] > best[0]:
                    break
                margin = self._clearance(heading-turns[i], reach, now)
                if margin <= 0:
                    continue
                cost = score[i] + 32*max(0., .55-margin)
                if best is None or cost < best[0]:
                    best = cost, float(turns[i])
            if best is not None:
                # The narrow strip hidden behind the wizard may be the
                # only feasible ray. Don't drive straight past a corner
                # when we need a large turn and can't steer into it.
                if (not moving and not self.approaching
                        and terrain_turn_blocked and lane is None and abs(heading) >= 28 and abs(best[1]) <= 8):
                    self.pivot = float(heading)
                    return None
                return best[1]
        if not moving and not self.approaching:
            self.pivot = _look_around_wall(votes, self.camera, heading)

    def steer(self, frame, now, heading, *, hunt_distance=None, moving=True, confirm=False):
        self.pivot = 0.
        zones = self.observe(frame, now, heading, moving)
        if zones is None:
            self.reason = "Stale view"
            return None
        votes = segment(frame, observe=False)
        self.curb = None
        if not self.approaching and (self.patrols.tracks or self.surveyed):
            self.curb = find_curb(frame, votes, self.camera)
        turn = self.choose_turn(votes, heading, now, moving=moving)
        self.reason = "Following quest" if turn is not None else "Checking route"
        if confirm and not moving and not self.confirm_start(heading, turn, now):
            if turn is not None:
                self.reason = "Confirming patrol gap"
            turn = None
        if self.pivot:
            self.reason = "Looking for a gap"
        if turn is not None:
            self.course = delta(turn-heading)
            if (self.edge_seen != now and abs(self.course) >= 42 and abs(turn) > 8 and
                    any(math.hypot(t.x, t.y)-t.radius < 1.2 for t in self.patrols.tracks)):
                self.start_detour(self.course, now)
        # A pivot can change the scene by 75 degrees between two frames.
        # Clear screen-space paint before the turn, retaining world tracks.
        visible = [] if self.pivot else self.visible
        vision.report(frame, self.reason, heading, turn, patrols=self.patrols,
                      zones=[zones[i] for i in visible],
                      camera=self.camera, ground=votes, running=moving,
                      figures=self.figures, sweeps=[self.sweeps[i] for i in visible])
        return turn
