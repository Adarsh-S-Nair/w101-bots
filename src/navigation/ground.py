"""Estimate the limits of connected ground from relative inverse depth."""
from dataclasses import dataclass
from functools import lru_cache
import hashlib

import cv2
import numpy as np

from src import quest_vision as vision
from src.navigation.quest_route import Route
from src.navigation.surface import oblique_bank, inspection_angle, surface, Strip
from typing import Optional
from src.utils import combat_reader as combat, quest_reader as read
from tools.quest_depth import DIGEST, location
from src.utils.quest_reader import Edge


SIDE_TOLERANCE = 230


class DepthModel:
    def __init__(self, path):
        import onnxruntime as ort
        if hashlib.sha256(path.read_bytes()).hexdigest() != DIGEST:
            raise ValueError("Unexpected depth model checksum")
        options = ort.SessionOptions()
        options.intra_op_num_threads = 5
        self.session = ort.InferenceSession(str(path), options, providers=["CPUExecutionProvider"])
        self.name = self.session.get_inputs()[0].name

    def __call__(self, frame):
        # Spend the patch budget on nearby ground. Enemy checks still
        # use the entire original frame, including both peripheries.
        center = frame.shape[1]//2
        crop = cv2.resize(frame[:1200, center-1008:center+1008], (406, 238), interpolation=cv2.INTER_AREA)
        tensor = cv2.dnn.blobFromImage(crop, 1/255, swapRB=True)
        tensor -= np.array([.485, .456, .406], np.float32)[None, :, None, None]
        tensor /= np.array([.229, .224, .225], np.float32)[None, :, None, None]
        depth = self.session.run(None, {self.name: tensor})[0][0]
        return ground(cv2.resize(depth, (298, 182)), frame)


@lru_cache(maxsize=1)
def load_model():
    path = location()
    if path.is_file():
        try:
            return DepthModel(path)
        except (ValueError, OSError, ImportError, RuntimeError) as exc:
            raise RuntimeError("Quest depth unavailable") from exc


@dataclass(frozen=True)
class Scene:
    edges: tuple = ()
    clearance: bool = False
    landing: bool = False
    turn: int = 0
    tight_side: int = 0
    strip: Optional[Strip] = None
    strip_clear: bool = False
    join_side: int = 0
    shelf: int = 0
    short_clear: bool = False

    @property
    def approach_side(self):
        # A nearby side trending into the forward corridor, distinct
        # from a distant bank across open ground.
        if self.clearance and self.join_side and not self.landing:
            return self.join_side
        if self.clearance and not self.landing and len(self.edges) == 1:
            edge = self.edges[0]
            if (not edge.underfoot and SIDE_TOLERANCE <= edge.side*edge.offset <= 410
                    and -65 <= edge.side*edge.lookahead <= 180
                    and abs(edge.lookahead) <= abs(edge.offset)*.52):
                return edge.side
        return 0

    def reached(self, side=0):
        if (self.strip and abs(self.strip.offset) <= SIDE_TOLERANCE
                and (self.clearance or self.strip_clear)):
            return not side or self.strip.side == side
        if self.tight_side:
            return not side or self.tight_side == side
        return self.clearance and any(e.underfoot and (not side or side == e.side) for e in self.edges)

    @property
    def at_side(self):
        return self.reached()


def shelf_side(relief):
    """Identify a low diagonal ledge running alongside a raised bank."""
    mid = relief.shape[1]//2
    for side in (-1, 1):
        view = relief[:, ::side]
        # The ledge must have a flat top, a higher bank beyond it,
        # and end against the lower plane beside the avatar.
        if (np.mean(view[74:94, mid+46:mid+80] > .32) < .80 or
                np.mean(abs(view[107:130, mid+56:mid+110]-.23) < .085) < .88 or
                np.mean(abs(view[107:152, mid-80:mid-26]) < .12) < .87):
            continue
        rows = np.arange(110, 152)
        ledge = view[rows, mid+18:mid+108] > .16
        start = ledge.argmax(axis=1)+18
        line = np.polyfit(rows, start, 1)
        if (ledge.any(axis=1).all() and .65 < line[0] < 2 and
                np.percentile(abs(start-np.polyval(line, rows)), 85) < 9 and
                48 < np.polyval(line, 150) < 90):
            return side
    return 0


def ground(depth, frame=None):
    """Fit the ground plane and trace its two lateral limits.

    In a perspective camera inverse depth varies linearly with image
    row on flat ground. Fit the far quantile, then find persistent raised
    surfaces connected to either side. Mask out the avatar throughout.
    """
    if depth.shape not in ((182, 448), (182, 298)) or not np.isfinite(depth).all():
        return Scene()
    # Project samples into the same coordinate system for full-width
    # depth replays and the tighter live field of view.
    inset = (448-depth.shape[1])//2
    d = cv2.GaussianBlur(depth, (7, 7), 2)
    y = np.arange(92, 175)
    floor = np.percentile(d[y], 18, axis=1)
    slope, bias = np.polyfit(y, floor, 1)
    span = slope * 80
    if span <= .05 or np.median(abs(floor - slope*y - bias)) > .10*span:
        return Scene()
    relief = (d - (np.arange(182)*slope+bias)[:, None])/span
    if frame is not None:
        vision.foreground(frame, relief)
    # Keep obstacles on the flanks of the wizard separate from the
    # distant boundary. Unknown or steep transitions interrupt travel.
    def clear_path(patch):
        return np.mean((patch > -.28) & (patch < .48)) > .87

    shoulders = [relief[107:151, x:x+29] for x in (168-inset, 251-inset)]
    clear = all(map(clear_path, shoulders))
    # A wall can fill one side of the view when the avatar runs too
    # close to it. Only suggest a stationary look away from that bank.
    tight_side = turn = 0
    for side, near, opposite in ((-1, *shoulders), (1, *reversed(shoulders))):
        flank = relief[107:151, ::-side][:, :197-inset]
        if clear_path(opposite) and np.mean(near > .48) > .2 and np.mean(flank > .32) > .80:
            turn = -side * 12
            # At arm's length the bank itself occupies a shoulder. A
            # line parallel to or receding from the avatar, with visible
            # floor separating the two, permits following it straight.
            view = relief[104:164, ::-side]
            wall = view[:, :214-inset] > .48
            boundary = np.argmax(~wall, axis=1)+inset
            rows = np.arange(len(boundary))
            good = (boundary >= 180) & (boundary <= 205)
            if good.mean() >= .85 and clear_path(view[:, 248-inset:296-inset]):
                line = np.polyfit(rows[good], boundary[good], 1)
                residual = abs(boundary[good]-np.polyval(line, rows[good]))
                if 0 <= line[0] <= .55 and np.percentile(residual, 90) < 4:
                    tight_side = side
    # A free-standing bank can be separated from the buildings behind
    # it by a gap. Require its inner face to persist from foreground to
    # distance, alongside a visible strip of floor. A single post, an
    # encroaching wall or an object projecting into the lane fails.
    if not clear and not tight_side:
        for side in (-1, 1):
            view = relief[98:161, ::-side]
            mid = view.shape[1]//2
            if (np.mean(view[:, mid-52:mid-40] > .48) > .90 and
                    np.mean(view[:, mid-81:mid-62] < .30) > .50 and
                    np.mean(abs(view[:, mid-26:mid-19]) < .30) > .95 and
                    clear_path(view[:, mid+24:mid+72])):
                wall = view[:, mid-60:mid-19] > .45
                offsets = np.max(np.where(wall, np.arange(-60, -19), -60), axis=1)
                if (np.all((-44 <= offsets) & (offsets <= -27)) and
                        np.ptp(offsets) <= 12 and offsets[:18].mean() <= offsets[-18:].mean()+6):
                    tight_side = side
    # At a corner the wall can run across the field of view and
    # stop touching the image margin. Inspect the open shoulder first.
    if not clear and not turn:
        for side, near, opposite in ((-1, *shoulders), (1, *reversed(shoulders))):
            if clear_path(opposite) and not clear_path(near) and np.mean(near > .32) > .20:
                turn = -side * 19
    edges = []
    for side in (-1, 1):
        half = relief[100:164:3, ::-side][:, :198-inset]
        # Work inward from each side. Require a wide bank of raised
        # pixels, so an isolated tree or a mob cannot define the route.
        # Low relief on sloping ground can merge into a wall and fill
        # the whole half-image. Seek a stronger silhouette only when
        # both shoulders still show open ground.
        threshold = .40 if clear and np.mean(half[:, -1] > .32) > .35 else .32
        bank = cv2.morphologyEx((half > threshold).astype(np.uint8),
                                cv2.MORPH_CLOSE, np.ones((3, 9), np.uint8))
        # A wall with recesses may touch the image margin only in the
        # distance. Follow its connected silhouette across rows.
        _, labels = cv2.connectedComponents(bank)
        touches = np.bincount(labels[:, 0])
        connected = np.flatnonzero(touches >= 5)
        mask = np.isin(labels, connected[connected != 0])
        extents = np.max(np.where(mask, np.arange(mask.shape[1])+1, 0), axis=1)+inset
        rows = np.arange(100, 164, 3)
        keep = (extents > 12+inset) & (extents < 197)
        if keep.sum() < 10 or np.ptp(rows[keep]) < 33:
            continue
        line = np.polyfit(rows[keep], extents[keep], 1)
        keep &= abs(extents-np.polyval(line, rows)) < 17
        if keep.sum() < 10 or np.ptp(rows[keep]) < 33:
            continue
        line = np.polyfit(rows[keep], extents[keep], 1)
        if not -2.8 < line[0] < .6:
            continue
        # Don't extrapolate a wall deep into the avatar's silhouette.
        # Shorten the lookahead and scale its clearance in perspective.
        ahead_row = max(109, rows[keep][0] - 9)
        near, far = 224 - np.polyval(line, [155, ahead_row])
        if not (34 <= near <= 192 and 22 <= far <= 175):
            continue
        # Stay inside the physical boundary with a perspective-scaled
        # clearance. All offsets use the original client coordinates.
        offset = round((near-74)*6.75*side)
        clearance = 34 + (ahead_row-109)*40/46
        aim = round((far-clearance)*6.75*side)
        vision.bank(frame, side, line, rows[keep])
        edges.append(Edge(side, offset, abs(offset) < SIDE_TOLERANCE, False, True, aim))
    # A broad surface beyond the visible floor provides a destination
    # for a short crossing. Empty sky or an unbounded plane cannot.
    ahead = relief[78:99, np.r_[157:199, 249:291]-inset]
    landing = (all(np.mean(part > .22) > .55 for part in np.hsplit(ahead, 2))
               and all(clear_path(relief[101:142, x:x+18]) for x in (183-inset, 247-inset)))
    path = surface(frame, relief) if frame is not None else None
    # A post alongside the wizard can be inside the wide crossing
    # envelope yet outside a well-defined path. Check the nearer flank
    # at each depth, including all of the opposite shoulder. This does
    # not clear the full corridor for crossings or joining from outside.
    strip_clear = False
    if path and abs(path.offset) <= 230 and abs(path.aim) <= 150:
        view = relief[:, ::-path.side]
        start, stop = (190, 205) if path.inside else (184, 199)
        strip_clear = (clear_path(view[106:151, start-inset:stop-inset])
                       and clear_path(view[106:151, 251-inset:280-inset]))
    elif not path and len(edges) == 1 and edges[0].underfoot and abs(edges[0].lookahead) <= 105:
        # A round bank can fill the wide shoulder even with enough
        # room directly ahead. Follow only a fitted, nearly parallel
        # bank with a clear inner corridor from near to far.
        view = relief[:, ::-edges[0].side]
        strip_clear = (np.mean(abs(view[101:152, 190-inset:203-inset]) < .32) > .96
                       and clear_path(view[101:152, 251-inset:280-inset]))
    join = 0
    if frame is not None and clear and not path and not landing and not any(e.underfoot for e in edges):
        join = oblique_bank(frame, relief)
    shelf = shelf_side(relief) if clear and not (landing or path or join or edges) else 0
    if frame is not None and clear and not (shelf or landing or path or join or edges):
        shelf = oblique_bank(frame, relief, adjacent=True)
    # A side obstruction can occupy the broad lookahead while the
    # near ground beside both feet remains level. Never grant general
    # clearance from this narrow, short-range measurement.
    mid = relief.shape[1]//2
    short = bool(turn and all(np.mean(abs(relief[135:166, mid+x:mid+x+5]) < .36) > .96
                              for x in (-26, 21)))
    return Scene(tuple(edges), bool(clear), bool(landing), turn, tight_side, path, bool(strip_clear),
                 join, shelf, short)


class Crossing:
    """Only arm at rest, on a stable view of an empty short corridor."""
    def __init__(self):
        self.reset()

    def reset(self):
        self.since = self.last = self.reference = self.started = None
        self.count = 0
        self.approach = 0

    def check(self, scene, heading, occupied, now, view):
        if (occupied or not scene.clearance
                or (not scene.approach_side and (not scene.landing or abs(heading) > 15))
                or (self.count and self.approach != scene.approach_side)
                or (self.last is not None and now-self.last > .85)):
            self.reset()
            return False
        self.last = now
        self.approach = scene.approach_side
        if self.started is not None:
            if now-self.started > 1.25:
                self.reset()
                return False
            return True
        if self.reference is not None:
            # Motion in the middle ground resets the observation window,
            # even for an unlabelled figure. Exclude the wizard and HUD.
            delta = cv2.absdiff(view, self.reference)
            if cv2.countNonZero(cv2.inRange(delta, 26, 255)) > .012*delta.size:
                self.reset()
                return False
        if self.since is None:
            self.since, self.reference = now, view.copy()
        self.count += 1
        if self.count >= 4 and now-self.since >= 1.1:
            self.started = now
            return True
        return False


class StationarySurvey:
    """Remember rejected bearings until the next forward movement."""

    def __init__(self):
        self.departures = []

    @staticmethod
    def separation(a, b):
        return abs((a-b+180) % 360 - 180)

    def allow(self, heading, turn, *, open_ground=False):
        # A normal inspection holds a key for abs(turn)/190 seconds.
        # Measured yaw is about 145 degrees/s. Reject a repeat or
        # reversal into a previously rejected view, allowing for lag.
        target = heading - turn*145/190
        # In an empty view, sweeping back across the same arc adds
        # no route evidence. A newly seen boundary can still steer.
        if open_ground and any((heading-old)*turn > 0 and abs(heading-old) < 180
                               for old in self.departures):
            return False
        if len(self.departures) >= 5 or any(
                self.separation(heading, old) < 5 or
                self.separation(target, old) <= max(8, .20*abs(turn))
                for old in self.departures):
            return False
        self.departures.append(heading)
        return True


class GroundRoute(Route):
    """Use geometry for travel and a separate, time-limited crossing decision."""
    # Detours can briefly put the objective abeam. This applies only
    # while actually following a nearby side, never to a crossing.
    @property
    def heading_limit(self):
        return 150 if self.detour else 100

    def __init__(self, model):
        super().__init__(edge_only=True)
        self.model = model
        self.approaching = False
        self.detour = False
        self.crossing = Crossing()
        self.observing = False
        self.scanned = False
        self.look_side = 0
        self.tangent = 0
        self.open_views = 0
        self.checked_goal = False
        self.peripheral = 0
        self.probe = False
        self.shelf = 0
        self.blocked_aim = None
        self.survey = StationarySurvey()
        self.open_ground = False
        self.block_reason = "Quest route unverified"

    def moved(self):
        self.survey = StationarySurvey()
        self.checked_goal = False
        self.open_views = self.look_side = self.tangent = 0

    def approach(self, game, frame, objective, heading, *, nearby=False):
        """Verify the visible destination across clear ground from rest."""
        self.approaching = False
        if (abs(heading) > 18 or combat.any_rank(frame) or
                not read.visible_speaker(frame, objective, nearby=nearby)):
            return False
        first = game.clock()
        reference = None
        for i in range(5):
            if i:
                game.wait(.15)
                frame = game.frame()
                if (not read.same_caption(caption, read.caption(frame)) or
                        read.prompt_open(frame) or read.dialogue_open(frame)):
                    return False
            else:
                caption = read.caption(frame)
            scene = self.model(frame)
            if not self._open_to_target(frame, scene):
                return False
            patch = cv2.resize(frame[280:820, 150:3290], (320, 56), interpolation=cv2.INTER_AREA)
            view = cv2.cvtColor(patch, cv2.COLOR_BGR2GRAY)
            view[23:, 145:175] = 0
            if reference is None:
                reference = view
            elif np.mean(cv2.absdiff(view, reference) > 25) > .012:
                return False
            if i >= 3 and game.clock()-first >= 1.1:
                self.crossing.reset()
                self.pivot = self.bend = 0
                self.strip = self.detour = False
                self.approaching = True
                return True
        return False

    @staticmethod
    def _open_to_target(frame, scene):
        return (scene.clearance and not scene.landing and not scene.approach_side
                and not combat.any_rank(frame) and next(read.friendly_labels(frame), None) is not None)

    def inspect_side(self, heading):
        # When looking out across an unbounded patch of ground, try
        # the tangent closer to the marker. Never walk on this guess.
        # Permit a second, smaller look when a close band still lies
        # outside the depth view. Never oscillate or chain broad scans.
        second = (self.scanned and self.look_side*self.peripheral > 0
                  and abs(self.peripheral) < 50 and abs(heading) < 65)
        if self.shelf or self.open_views < 2 or abs(heading) > self.heading_limit or self.checked_goal:
            return 0
        # Wide looks often stop short. Close the remaining angle from
        # the observed marker instead of replaying a timed quarter turn.
        if self.tangent and self.scanned:
            target, self.tangent = self.tangent, 0
            delta = heading-target
            if 12 < abs(delta) < 60 and target*delta < 0:
                self.open_views = 0
                return delta*1.30
        if self.scanned and not second:
            if abs(heading) < 30 or self.open_views < 3:
                return 0
            # Exhausted the local views. Inspect the goal once from
            # rest. Require entirely fresh evidence before any step.
            self.checked_goal = True
            self.look_side = self.open_views = 0
            self.samples.clear()
            self.crossing.reset()
            return max(-112, min(112, 1.32*heading))
        self.scanned = True
        self.look_side = 0 if second or abs(self.peripheral) >= 50 else self.peripheral
        self.open_views = 0
        self.samples.clear()
        self.crossing.reset()
        if self.peripheral:
            side = 1 if self.peripheral > 0 else -1
            if self.side in (0, side):
                limit = max(0, 94-abs(heading))*1.2 if side*heading < -40 else 95
                if abs(self.peripheral) == 95 and abs(heading) <= 30:
                    self.tangent = -side*95
                return side*min(abs(self.peripheral), limit)
        # A full quarter turn from a bend can point straight out into
        # traffic. Inspect the objective first, preserving the bank we
        # followed. Only a fresh search lacks a known side.
        if self.side:
            return max(-44, min(44, heading*1.25)) if abs(heading) >= 12 else self.side*25
        if 20 <= abs(heading) <= 60:
            return heading*1.30
        # No bank, surface or marker offset to investigate.
        return 0

    def steer(self, frame, now, heading, *, hunt_distance=None, scene=None):
        if scene is None:
            scene = self.model(frame)
        if self.approaching:
            angle = heading if abs(heading) <= 22 and self._open_to_target(frame, scene) else None
            vision.report(frame, "Approaching NPC" if angle is not None else "Checking approach", heading, angle)
            return angle
        patrols = combat.patrols(frame)
        self.observing = self.strip = self.bypass = False
        self.pivot = 0
        angle = None
        self.bend = 0
        self.probe = False
        self.shelf = scene.shelf if -105 <= heading*scene.shelf <= -55 else 0
        local = [edge for edge in scene.edges if edge.underfoot]
        occupied = bool(patrols) or (self.crossing.started is not None and combat.any_rank(frame))
        self.block_reason = "Quest route unverified"
        self.open_ground = scene.clearance and not (
            scene.edges or scene.strip or scene.tight_side or scene.approach_side or scene.landing or scene.shelf)
        if self.open_ground:
            self.block_reason += " - no landing"
        elif occupied and (scene.landing or scene.approach_side):
            self.block_reason += " - patrol"
        prior_aim = self.blocked_aim
        self.blocked_aim = None
        if self.crossing.started is not None and occupied:
            self.crossing.reset()
        elif (not scene.clearance and not scene.strip_clear and not scene.tight_side and scene.turn
              and scene.turn*heading > 0 and abs(heading) > 5):
            self.crossing.reset()
            self.pivot = scene.turn
        elif (scene.strip and not scene.clearance and not scene.strip_clear
              and scene.strip.support >= 16 and abs(scene.strip.offset) <= SIDE_TOLERANCE
              and self.side in (0, scene.strip.side) and abs(heading) >= 15
              and heading*scene.strip.aim > 0 and abs(scene.strip.aim) > 150):
            # The bank wraps across a shoulder. Inspect the bend at
            # rest when the projected path agrees with the marker.
            self.crossing.reset()
            self.pivot = max(-22, min(22, scene.strip.aim/12))
        elif (scene.strip and (scene.clearance or scene.strip_clear) and self.side in (0, scene.strip.side)
              and self.crossing.started is None):
            path = scene.strip
            self.crossing.reset()
            # Stay on a verified bend even when the objective points
            # across the road. The distance budget bounds the detour.
            self.detour = True
            self.side, self.last_seen = path.side, now
            aim = path.aim + (.55 if path.inside else .35)*path.offset
            correction = max(-35, min(35, aim/16))
            # Steer through an observed bend only on the full clear
            # corridor. A partial flank or large turn still needs a look.
            rolling = (scene.clearance and path.support >= 16 and abs(path.offset) <= 300
                       and abs(correction) <= 24 and abs(heading) <= self.heading_limit)
            if abs(correction) > 10 and not rolling:
                self.pivot = correction
            elif abs(path.offset) <= 350 and abs(heading) <= self.heading_limit:
                edge = Edge(path.side, path.offset, True, False, True, path.aim)
                if self.choose([edge], patrols, now, heading) is not None:
                    angle = correction
                    if rolling:
                        self.bend = angle
        elif (scene.tight_side and not patrols and not combat.any_rank(frame)
                and self.side in (0, scene.tight_side) and abs(heading) <= self.heading_limit):
            self.crossing.reset()
            self.side, self.last_seen = scene.tight_side, now
            self.strip = self.bypass = True
            angle = 0
        elif local and (scene.clearance or (not scene.strip and scene.strip_clear)):
            self.crossing.reset()
            angle = self.choose(local, patrols, now, heading)
            self.probe = not scene.clearance and abs(heading) > 15
            if not self.strip or abs(heading) > self.heading_limit:
                angle = None
        elif (not patrols and ((scene.approach_side and self.side in (0, scene.approach_side))
                              or (scene.clearance and scene.landing and abs(heading) <= 15))):
            patch = cv2.resize(frame[280:820, 150:3290], (320, 56), interpolation=cv2.INTER_AREA)
            view = cv2.cvtColor(patch, cv2.COLOR_BGR2GRAY)
            view[23:, 145:175] = 0
            ranked = occupied or (self.crossing.started is None and combat.any_rank(frame))
            if self.crossing.check(scene, heading, ranked, now, view):
                self.bypass = True
                angle = 0
            else:
                self.observing = self.crossing.since is not None
        elif (scene.clearance and len(scene.edges) == 1 and not scene.landing
              and abs(scene.edges[0].offset) < 500
              and all(h < 36 and y < 780 for _, h, y in patrols)):
            # Distant ranks can overlap a boundary in projection.
            # Only rotate in place. Recheck before any forward step.
            self.crossing.reset()
            edge = scene.edges[0]
            if (not self.side or edge.side == self.side) and edge.side*edge.lookahead > 105:
                # A label in the center calls for a second consistent
                # bearing before rotating. It still blocks travel.
                self.blocked_aim = (now, edge.lookahead)
                stable = (prior_aim is not None and .08 <= now-prior_aim[0] <= .8
                          and abs(prior_aim[1]-edge.lookahead) < 65)
                if stable or all(abs(x) > 6*h for x, h, _ in patrols):
                    self.blocked_aim = None
                    self.pivot = max(-22, min(22, edge.lookahead/21))
        else:
            self.crossing.reset()
        # A bank observed from the side after rejoining is a wall to
        # turn alongside, not a reason to keep rotating away from the
        # goal. Recover a forward view before evaluating a new step.
        if (angle is None and scene.clearance and not self.shelf and not self.observing
                and abs(heading) >= 80 and self.pivot*heading <= 0
                and ((self.scanned and self.side) or abs(heading) > self.heading_limit)):
            self.pivot = np.sign(heading)*min(100, (abs(heading)-40)*1.2)
            self.blocked_aim = None
        if (angle is None and not self.pivot and scene.clearance and not scene.edges
                and not scene.landing and not scene.tight_side and not scene.approach_side):
            self.open_views += 1
            self.peripheral = inspection_angle(frame) if frame is not None else 0
        else:
            self.open_views = 0
            self.peripheral = 0
        if angle is not None and self.strip:
            self.scanned = self.checked_goal = False
            self.look_side = self.tangent = 0
        if angle is not None and self.strip and not self.bend and abs(angle) > 10:
            self.pivot = angle
        # Pass the exact underfoot fit used to steer, including when
        # only the depth edge survived. A distant strip is not our lane.
        fit = None
        if angle is not None and self.strip:
            if scene.strip and scene.strip.side == self.side:
                fit = scene.strip
            else:
                edge = next((e for e in local if e.side == self.side), None)
                if edge is not None and edge.lookahead is not None:
                    fit = Strip(edge.side, edge.offset, edge.lookahead, 0)
        vision.route(frame, heading, angle, self.pivot, fit)
        self.trace.append((round(now, 2), round(heading), self.side,
                           [(e.side, e.offset, e.lookahead) for e in scene.edges],
                           patrols[:4], scene.clearance, scene.landing, scene.strip,
                           scene.approach_side, self.crossing.count, self.pivot,
                           None if angle is None else round(angle)))
        return angle
