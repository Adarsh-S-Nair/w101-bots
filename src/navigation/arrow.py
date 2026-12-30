"""Quest arrow steering with a local collision check, independent of road type."""
import math

import cv2 as cv
import numpy as np

from src import quest_vision as vision
from src.navigation.camera import (FloorCamera, FloorEstimator, PULSE_LIMIT, TURN_GAIN,
                                   YAW_RATE, steering_arc)
from src.navigation.engine import delta
from src.navigation.local_map import FOCAL, PATROL_RADIUS, STEERING_RESERVE, Patrols, rotation
from src.navigation.patrol_projection import compact_body, figure
from src.navigation.quest_route import Route
from src.navigation.rolling import Travel, _entry_margin
from src.navigation.terrain import BLOCKED, segment
from src.utils import combat_reader as combat


def patrol_zone(x, y, h, width, contact=None, camera=FloorCamera(), *, body_bottom=None):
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
    row = max(min(1439, max(feet, anchor)), camera.horizon+bound)
    if body_bottom is not None and y <= camera.horizon+.7*h:
        # Peripheral billboards enlarge with angle. Only compensate when a
        # compact body independently supports the range. Leave room below
        # the colored pixels for legs, a floating pose and a missed shadow.
        scale = max(25., h*FOCAL/math.hypot(FOCAL, x-1720))
        anchor = round(max(body_bottom+scale, contact or 0))
        row = math.ceil(max(anchor, body_bottom+1.8*scale, y+5.75*scale,
                            camera.horizon+6.35*scale))
    extra = max(0, width-11*h)*(camera.feet-camera.horizon)/(2*FOCAL*(row-camera.horizon))
    return x, anchor, row, PATROL_RADIUS+extra


def free_rays(votes, turns, distance, camera=FloorCamera()):
    """Check the footprint against solid objects. Street, path and grass all count."""
    t = np.radians(turns[:, None])
    step = np.linspace(.1, distance, 16)
    return _free_paths(votes, np.sin(t)*step, np.cos(t)*step, camera)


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
    """Prefer the marker. Depart from it only for a predicted intercept or wall."""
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
        self.patrols = Patrols()
        self.estimator = FloorEstimator()
        self.camera = FloorCamera()
        self.bend = 0.
        self.pivot_urgent = False
        self.course = None
        self.flow = None
        self.heading = None
        self.reason = None
        self.contacts = []
        self.figures = []
        self.sweeps = []
        self.detour = 0.
        self.detour_until = 0.
        self.detour_travel = 0.

    @property
    def heading_limit(self):
        # Crossing perpendicular to the arrow is normal during a dodge.
        return 120 if self.detour else 90

    def start_detour(self, bearing, now):
        """Keep the chosen passing side when a turn takes a patrol offscreen."""
        if self.detour or abs(bearing) < 25:
            return
        self.detour = math.copysign(75., bearing)
        self.detour_travel = 0.
        self.detour_until = now+3.5

    def update_detour(self, now, travel=0.):
        if not self.detour:
            return
        self.detour_travel += travel
        if now >= self.detour_until or self.detour_travel >= 1.35:
            self.detour = 0.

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
        self.contacts = [entry for entry in self.contacts if 0 <= now-entry[0] < .65]
        self.heading = heading
        self.camera = camera
        observations, zones = [], []
        self.figures = []
        c, s = rotation(heading)
        contacts = []
        for x, y, label in combat.patrol_labels(frame, wide=True):
            h, w = label.shape
            glyph = combat._label_height(label)
            y += h-glyph
            measured = patrols.motion.feet(mask, x, y, glyph)
            if measured is not None:
                contacts.append((now, x, y, glyph, measured-y))
            # Retain a recent foot measurement through gaps in the motion
            # mask. Never let a smoothed drawing move a hazard farther away.
            nearby = [offset for _, px, py, ph, offset in self.contacts
                      if abs(px-x) < 2*glyph and abs(py-y) < .65*glyph and abs(ph-glyph) <= 3]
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
            if outline:
                self.figures.append(outline)
            # Motion measurements are preferable to partial boot contours.
            # Keep the nearest depth for collision checks regardless of paint.
            if measured is not None and abs(gy-anchor) < 2*glyph:
                gy = anchor
            row = max(row, gy)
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

    def _avoid(self, votes, heading, now, moving):
        """Compare the swept running curves, including observation latency."""
        turns = np.arange(-76., 77., self.resolution)
        turns = turns[(abs(turns) > 8) | (turns == 0)]
        if self.detour:
            # Only accept a freshly checked exit on the committed side.
            # Reversing into a lost label is not evidence of a clear road.
            turns = turns[abs(turns-heading-self.detour) <= 32]
        else:
            turns = turns[abs(turns-heading) <= 78]
        if not len(turns):
            return None
        side, forward, times = steering_arc(turns, (.72, 1., 1.4), running=moving)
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
                static = np.hypot(track.x-x, track.y-y)-track.radius-STEERING_RESERVE
                gap = np.minimum(gap, static)
            margin = np.minimum(margin, gap.min(axis=(0, 2)))
        valid = clear & (margin > .025)
        # All curves start at Adam's feet. If waiting there is the danger,
        # don't reject a safe escape just because it shares that origin.
        escape = waiting < STEERING_RESERVE and not np.any(valid & (braking > .025))
        if escape:
            valid &= landing > .025
        else:
            valid &= braking > .025
        margin = np.minimum(margin, landing if escape else braking)
        if valid.any():
            cost = abs(turns-heading-self.detour) + 40*np.maximum(0., .55-margin)
            if self.course is not None:
                cost += .18*abs(turns-heading-self.course)
            return float(turns[np.argmin(np.where(valid, cost, np.inf))])
        if moving:
            return None
        # When even the start of the curve is unsafe, face a promising
        # gap at rest. This never authorizes forward motion by itself.
        sides = turns[abs(turns) >= 28]
        open_side = free_rays(votes, sides, 1.45, self.camera)
        options = []
        # When a patrol is already close, bias the look toward a clear
        # lateral exit rather than a small correction back into its path.
        urgent = any(math.hypot(*t.predict(now-t.last+self.forecast))-t.radius < .9
                     for t in self.patrols.tracks)
        for angle in sides[open_side]:
            gap = self._clearance(heading-angle, .45, now)
            if gap > 0:
                # Prefer a view that could sustain a full stride.
                reach = self._clearance(heading-angle, 1.3, now)
                target = self.detour or (math.copysign(75., angle-heading) if urgent else 0.)
                cost = abs(angle-heading-target) - 65*min(.55, gap)
                options.append((reach <= 0, cost, float(angle)))
        if options:
            self.pivot = min(options)[-1]
            # Looking down a clear corridor is not a commitment to run
            # sideways. Only preserve the side for an imminent intercept.
            self.pivot_urgent = urgent

    def choose_turn(self, votes, heading, now, *, moving=False):
        self.pivot = 0.
        self.pivot_urgent = False
        self.update_detour(now)
        if self.patrols.tracks or self.detour:
            return self._avoid(votes, heading, now, moving)
        turns = self.turns
        # Forward stays down during the turn. Check the whole first stride,
        # from the old bearing through the maximum yaw of one key pulse.
        # A clear final bearing alone could cut through the inside corner.
        stride = .45
        limit = self.pulse_limit*self.yaw_rate
        sweep = turns[abs(turns) < limit+self.resolution]
        clear = free_rays(votes, sweep, stride, self.camera)
        for i, angle in enumerate(sweep):
            clear[i] &= self._clearance(heading-angle, stride, now) > 0
        if not clear[len(sweep)//2]:
            return None
        pulses = np.clip(turns*self.gain, -limit, limit)
        left = max(sweep[~clear & (sweep < 0)], default=-np.inf)
        right = min(sweep[~clear & (sweep > 0)], default=np.inf)
        safe = (pulses >= left+self.resolution) & (pulses <= right-self.resolution)
        for reach in (1.45, .95, .65):
            valid = safe & free_rays(votes, turns, reach, self.camera)
            score = abs(turns-heading)
            if self.course is not None:
                score += .18*np.abs(turns-heading-self.course)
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
                return best[1]

    def steer(self, frame, now, heading, *, hunt_distance=None, moving=True):
        self.pivot = 0.
        zones = self.observe(frame, now, heading, moving)
        if zones is None:
            self.reason = "Stale view"
            return None
        votes = segment(frame, observe=False)
        turn = self.choose_turn(votes, heading, now, moving=moving)
        self.reason = "Following quest" if turn is not None else "Checking route"
        if self.pivot:
            self.reason = "Looking for a gap"
        if turn is not None:
            self.course = delta(turn-heading)
            if (abs(self.course) >= 42 and abs(turn) > 8 and
                    any(math.hypot(t.x, t.y)-t.radius < 1.2 for t in self.patrols.tracks)):
                self.start_detour(self.course, now)
        vision.report(frame, self.reason, heading, turn, patrols=self.patrols, zones=zones,
                      camera=self.camera, ground=votes, running=moving,
                      figures=self.figures, sweeps=self.sweeps)
        return turn
