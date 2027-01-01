"""Travel across a break in a tracked boundary using a local terrain map."""
import math
from collections import deque
from contextlib import ExitStack

import cv2 as cv
import numpy as np

from src import quest_vision as vision
from src.navigation.arrow import free_rays, path_heading
from src.navigation.camera import FloorCamera
from src.navigation.engine import delta
from src.navigation.local_map import FEET, FOCAL, HORIZON, LocalMap, Patrols, Plan, rotation
from src.navigation.rolling import RollingRoute, Travel, _entry_margin, _free
from src.navigation.walkable import bearing, walkable
from src.navigation.terrain import GRASS, PATH, BLOCKED, STREET, path_shoulder, segment
from src.utils import quest_reader as read, combat_reader as combat
from src.utils.logger import logger


class RouteLost(RuntimeError):
    """Terrain uncertainty after releasing movement, eligible for a fresh survey."""


def _frame(game, caption):
    frame = game.frame()
    if read.prompt_open(frame):
        return None
    if (read.dialogue_open(frame) or combat.choosing(frame)
            or not read.same_caption(caption, read.caption(frame))):
        raise RuntimeError("Quest navigation test interrupted")
    return frame


def floor_support(votes):
    # Both sides of the feet, excluding the wizard and quest arrow.
    floor = votes[:, :, PATH] + votes[:, :, GRASS]
    return min(float(floor[120:138, x:x+18].mean()) for x in (179, 232))


def _grass(votes):
    return min(float(votes[120:138, x:x+18, GRASS].mean()) for x in (179, 232))


def _grass_detour(votes):
    # Require a wide, continuous alternative on the same patch when
    # a near obstacle hides one side of the forward corridor.
    for sign in (-1, 1):
        # A trunk can be offset from the shoulders while its base
        # narrows the strip. Require grass right up to the open flank.
        view = votes[:, ::-sign]
        if (view[95:127, 243:263, BLOCKED].mean() > .80
                and view[103:128, 141:198, GRASS].mean() > .94
                and view[94:103, 164:198, GRASS].mean() > .84
                and _grass(votes) > .67):
            return sign
        wall = 232 if sign < 0 else 177
        start = 141 if sign < 0 else 232
        if (votes[87:99, wall:wall+21, BLOCKED].mean() > .55
                and votes[103:128, start:start+57, GRASS].mean() > .9
                and votes[90:103, start+12:start+42, GRASS].mean() > .85):
            return sign
    return 0


def _skirt_obstacle(game, caption, direction, deadline):
    # The opposite edge of a grass patch may be a wall or street.
    # Aim through the visible opening instead of turning perpendicular.
    frame = _frame(game, caption)
    if frame is None:
        return
    # Looking away from an obstacle is stationary. Patrols veto forward
    # movement below, after we have turned to see the whole approach.
    votes = segment(frame)
    if _grass_detour(votes) != direction:
        return
    turn = bearing(walkable(votes, {}), 38*direction, limit=58)
    if turn is None or turn*direction < 18:
        return
    logger.info("Passage following clear flank yaw=%s", turn)
    vision.report(frame, "Turning around obstacle", read.heading(frame), turn)
    game.hold("d" if direction > 0 else "a", abs(turn)/145)
    game.wait(.34)
    start = None
    wait_until = min(game.clock()+18, deadline)
    clear_since = None
    with ExitStack() as keys:
        while game.clock() < wait_until and (start is None or game.clock()-start < .52):
            frame = _frame(game, caption)
            if frame is None:
                return
            votes = segment(frame)
            support = min(votes[104:124, x:x+15, GRASS].mean() for x in (182, 232))
            # The obstacle can touch the trailing side of the avatar.
            # Require grass on the escape side and both strips ahead.
            x = 179 if direction < 0 else 232
            side = votes[120:138, x:x+18, GRASS].mean()
            if side < .76 or support < .70:
                break
            if _near_patrol(frame):
                if start is not None:
                    break
                clear_since = None
                game.wait(.14)
                continue
            if start is None:
                if clear_since is None:
                    clear_since = game.clock()
                if game.clock()-clear_since < .40:
                    continue
                logger.info("Passage flank support=%.2f side=%.2f", support, side)
                start = game.clock()
                keys.enter_context(game.pressed("w"))
            vision.report(frame, "Passing obstacle", read.heading(frame), 0)
            game.wait(.02)
    game.wait(.22)
    _face_goal(game, caption)


def _mixed_floor(votes):
    """Ground shared by a path and its grass verge, without a street between."""
    bands = [votes[101:122, x:x+16] for x in (181, 232)]
    return (max(b[:, :, GRASS].mean() for b in bands) > .75
            and max(b[:, :, PATH].mean() for b in bands) > .60
            and min(b[:, :, [PATH, GRASS]].sum(axis=2).mean() for b in bands) > .67)


def _grass_flank(votes, heading):
    """Stay on a clear grass strip while passing an obstacle on the goal side."""
    if heading is None or not 12 < abs(heading) <= 46:
        return False
    view = votes[:, ::1 if heading > 0 else -1]
    return (view[95:128, 258:282, BLOCKED].mean() > .58
            and min(view[y:y+8, x:x+14, GRASS].mean()
                    for y in (94, 102, 110, 118, 126) for x in (184, 232)) >= .82)


def follow_refuge(game, caption, frame, deadline, *, detour=True):
    """Use broad protected ground up to its lip before looking across."""
    first = segment(frame)
    mixed = _mixed_floor(first) and not combat.any_rank(frame)
    if not mixed and _grass(first) < .76 and not (detour and _grass(first) > .67 and _grass_detour(first)):
        return False
    game.wait(.10)
    frame = _frame(game, caption)
    if frame is None:
        return True
    near = segment(frame)
    if mixed and (not _mixed_floor(near) or combat.any_rank(frame)):
        return False
    if not mixed and _grass(near) < .76 and not (detour and _grass(near) > .67 and _grass_detour(near)):
        return False
    angle = read.heading(frame)
    if angle is None:
        raise RuntimeError("Quest arrow lost")
    if mixed and abs(angle) > 16:
        return False
    # Preserve a view across a lane when already at the lip.
    if (abs(angle) < 80 and near[80:102, 165:264, STREET].mean() > .42
            and near[54:78, :, PATH].mean() > .04):
        return True
    direction = _grass_detour(near)
    if detour and direction and game.clock()+3 < deadline:
        _skirt_obstacle(game, caption, direction, deadline)
        frame = _frame(game, caption)
        if frame is not None:
            follow_refuge(game, caption, frame, deadline, detour=False)
        return True
    flank = not mixed and _grass_flank(first, angle) and _grass_flank(near, angle)
    if abs(angle) > 12 and not flank:
        game.hold("d" if angle > 0 else "a", min(1.05, abs(angle)/145))
        game.wait(.35)
    logger.info("Quest following refuge")
    start = game.clock()
    walking = False
    direction = 0
    with ExitStack() as keys:
        while game.clock() < min(start+(.55 if flank else .65 if mixed else 4), deadline):
            frame = _frame(game, caption)
            if frame is None:
                return True
            heading = read.heading(frame)
            if heading is None or abs(heading) > (46 if flank else 25):
                break
            votes = segment(frame)
            if flank and not _grass_flank(votes, heading):
                break
            # Short, frequently refreshed lookahead. Keep both feet and
            # the ground ahead inside the same contiguous grass patch.
            support = min(float(votes[y:y+8, x:x+14, GRASS].mean())
                          for y in (94, 102, 110, 118) for x in (184, 232))
            verge = mixed and _mixed_floor(votes) and not combat.any_rank(frame)
            # A grass/path seam under one foot is safe when the entire
            # forward corridor still has grass support.
            grounded = _grass(votes) >= .6 or (floor_support(votes) >= .66 and not combat.any_rank(frame))
            if not verge and (not grounded or support < .57):
                direction = _grass_detour(votes)
                logger.info("Passage refuge edge support=%.2f", support)
                break
            if _near_patrol(frame):
                break
            vision.report(frame, "Following verge", heading, 0)
            if not walking:
                keys.enter_context(game.pressed("w"))
                walking = True
            game.wait(.02)
    if detour and direction and game.clock()+3 < deadline:
        game.wait(.22)
        frame = _frame(game, caption)
        if frame is not None and _grass_detour(segment(frame)) == direction:
            _skirt_obstacle(game, caption, direction, deadline)
    return True


def path_center(votes, row):
    """Estimate the middle of the nearest path band crossing a ground row."""
    data = votes[row-3:row+4]
    p = data[:, :, PATH].mean(axis=0)
    line = (p > .53).astype(np.uint8)
    runs = cv.morphologyEx(line[None, :], cv.MORPH_CLOSE, np.ones((1, 7), np.uint8))[0]
    left, right = 199, 231
    if runs[left-1] and runs[right]:
        runs[left:right] = 1
    changes = np.diff(np.r_[0, runs, 0])
    candidates = []
    for start, end in zip(np.flatnonzero(changes == 1), np.flatnonzero(changes == -1)):
        if end-start < 12 or end < 142 or start > 288:
            continue
        # One boundary hidden by the player. Infer only into its mask.
        if left-6 <= end <= left:
            end += 16
        if right <= start <= right+6:
            start -= 16
        mid = (start+end)/2-215
        candidates.append((abs(mid)-min(60, end-start)/3, mid))
    return min(candidates)[1] if candidates else None


def _band_center(votes, y):
    values = [path_center(votes, y+d) for d in (-4, 0, 4)]
    seen = [v for v in values if v is not None]
    if len(seen) < 2:
        return None
    if max(seen)-min(seen) <= 35:
        return float(np.median(seen))
    # The avatar mask can split a single visible ribbon in two.
    # Interpolate only if path pixels flank the mask on both sides.
    if min(seen) < 0 < max(seen) and min(
            votes[y-5:y+6, x:x+18, PATH].mean() for x in (179, 232)) > .48:
        return (min(seen)+max(seen))/2
    return None


def lane_steering(votes):
    centers = [_band_center(votes, y) for y in (125, 104, 88)]
    near, mid, far = centers
    if near is None or mid is None:
        return None
    if (far is None and abs(near) <= 16 and abs(mid) <= 21 and abs(mid-near) <= 15
            and floor_support(votes) > .72 and _grass(votes) < .2):
        # A post can hide the vanishing point without covering the
        # approaching lane. Follow only the continuous paved shoulder.
        view = votes if mid < 0 else votes[:, ::-1]
        if (view[94:114, 232:251, BLOCKED].mean() > .52
                and min(view[y:y+6, 182:199, PATH].mean() for y in range(94, 131, 6)) > .61):
            return .4*mid
    if far is None:
        # When hugging a wall the distant lane can disappear behind
        # the avatar. Require a broad strip converging toward the center.
        far = _band_center(votes, 96)
        path, wall = (232, 177) if near > 0 else (177, 232)
        if (far is None or not near or not 0 < mid/near < 1.1 or abs(far) > abs(mid)+4
                or votes[101:129, path:path+21, PATH].mean() < .75
                or votes[101:129, wall:wall+21, BLOCKED].mean() < .5):
            return None
    if abs(near) > 50 or abs(mid-near) > 48 or abs(far-mid) > 48:
        return None
    return float(np.clip(.20*mid+.46*far, -21, 21))


def _shadow_lane(votes, brighter):
    """Return fresh visual evidence and, only on a clear lane, a small correction."""
    # Only reinterpret uncertain texture. Keep observed street, high
    # confidence obstacles, and the unobserved avatar mask intact.
    recover = ((votes[:, :, STREET] < .52) & (votes[:, :, BLOCKED] < .80)
               & (votes[:, :, PATH] > 0) & (brighter[:, :, PATH] > .53)
               & (brighter[:, :, PATH] > votes[:, :, PATH]))
    adjusted = votes.copy()
    adjusted[recover] = brighter[recover]
    # Require a continuous strip immediately beside BOTH shoulders.
    # A single distant patch, a wall on one side or a break across the
    # lane cannot authorize an advance through the avatar mask.
    for x in (192, 231):
        band = adjusted[85:135, x:x+7]
        support = band[:, :, PATH].reshape(5, -1).mean(axis=1)
        if (support.min() < .28 or support.mean() < .42
                or brighter[85:135, x:x+7, PATH].mean() < .5
                or np.any((band[:, :, STREET]+band[:, :, BLOCKED]).mean(axis=1) > .85)):
            return adjusted, None
    # Both shoulders are on the path. Estimate its centre from the
    # difference in supported width on either side of the avatar. This
    # avoids switching between isolated hard-thresholded runs on a seam.
    widths = [adjusted[85:135, x:x+22, PATH].reshape(5, -1).sum(1)/10
              for x in (177, 231)]
    offsets = (widths[1]-widths[0])/2
    if np.ptp(offsets) > 10 or np.min(widths[0]+widths[1]) < 9:
        return adjusted, None
    return adjusted, float(.66*np.median(offsets))


def _near_lane(votes):
    """Follow converging paving when the horizon is behind a post or the hat."""
    side = path_shoulder(votes)
    if not side:
        return None
    view = votes[:, ::side]
    bands = [view[y:y+8, 231:248, PATH].mean() for y in (99, 107, 115, 123, 131)]
    centers = [_band_center(view, y) for y in (129, 117, 106)]
    if None in centers:
        return None
    near, mid, ahead = centers
    if min(bands) < .56 or near < 0:
        # A post beside the heel can narrow the trailing band without
        # closing the path. Require support at both feet, a broad lane
        # ahead and a gentle correction away from the street.
        if (min(bands[:-1]) < .70 or bands[-1] < .46 or not _short_lane(votes, side)
                or not (-9 <= near <= 8 and -3 <= mid <= 9 and 0 <= ahead <= 18)):
            return None
        return side*max(0., .18*mid+.34*ahead)
    if not (near <= 46 and -8 <= ahead <= 38 and abs(near-mid) < 23 and abs(mid-ahead) < 23):
        return None
    return side*min(16., .18*mid+.34*ahead)


def _near_center(votes):
    """Fit the braking corridor when the lane ends before the far band."""
    if floor_support(votes) < .55 or _obstructed(votes):
        return None
    centers = [_band_center(votes, y) for y in (128, 119, 111, 103, 96)]
    if None in centers or max(map(abs, centers)) > 24 or np.max(np.abs(np.diff(centers))) > 19:
        return None
    # Require both feet on the path and at least one continuous
    # shoulder extending beyond this stride in the direction of turn.
    bands = np.array([votes[98:134, x:x+16, PATH].reshape(6, -1).mean(1)
                      for x in (183, 231)])
    if bands[:, -2:].min() < .52:
        return None
    offset = float(np.median(centers[2:]))
    side = bands[0 if offset < 0 else 1]
    if side.min() < .52 or side.mean() < .70:
        return None
    return .5*offset


def _path_view(frame):
    votes = segment(frame)
    steer = lane_steering(votes)
    if steer is None:
        steer = _near_lane(votes)
    if steer is None:
        steer = _near_center(votes)
    if steer is None and floor_support(votes) >= .20 and _grass(votes) < .75:
        # This second exposure is local to lane following. It must not
        # change the evidence used for walls, crossings or the local map.
        brighter = segment(cv.convertScaleAbs(frame, alpha=1.23), observe=False)
        adjusted, steer = _shadow_lane(votes, brighter)
        vision.terrain(frame, adjusted)
        # Keep the original map for every other maneuver.
    return votes, steer


def _speaker_verge(votes):
    # At the end of a wall, the wall hides one shoulder while the
    # other looks down an unbroken grass verge. Never turn into the wall.
    for view in (votes, votes[:, ::-1]):
        if (min(view[y:y+8, 174:199, GRASS].mean() for y in (94, 102, 110, 118, 126)) > .80
                and view[102:118, 232:253, BLOCKED].mean() > .60
                and view[124:134, 232:253, GRASS].mean() > .40):
            return True
    return False


def _speaker_lane(frame, votes, close):
    # A name a few pixels left of centre need not imply a left turn.
    # The visible lane can be on the other shoulder alongside a wall.
    heading = read.heading(frame)
    if (heading is None and not close) or (heading is not None and abs(heading) > 24):
        return False
    # At close range the foreground speaker can occupy one whole
    # shoulder. Require depth clearance and an uninterrupted other side.
    if not close and (floor_support(votes) < .52 or _obstructed(votes)):
        return False
    if close and _speaker_verge(votes):
        return True
    rows = (102, 110, 118, 126) if close else (94, 102, 110, 118)
    return any(min(votes[y:y+8, x:x+16, PATH].mean() for y in rows) > .5
               and votes[rows[0]:rows[-1]+8, x:x+16, PATH].mean() > .58 for x in (182, 232))


def _straight_past_speaker(frame, votes, model, close=False, *, short=False):
    if not _speaker_lane(frame, votes, close):
        return False
    scene = model(frame)
    if (short and close and scene.short_clear and scene.strip_clear and scene.strip
            and scene.strip.inside and abs(scene.strip.aim) <= 65 and not scene.tight_side):
        return True
    return (scene.clearance and (close or scene.reached())
            and not scene.turn and not scene.tight_side)


def _look_past_speaker(game, frame, objective, name, deadline):
    """Only turn in place when a crowd hides the destination label."""
    heading = read.heading(frame)
    if heading is None:
        # The translucent raised arrow disappears over some outfits.
        # Require a full name or a matching badge and arrow direction.
        offset = read.peripheral_speaker(frame, objective) or read.peripheral_marker(frame)
        if offset is None:
            return False
        check = game.frame()
        other = read.peripheral_speaker(check, objective) or read.peripheral_marker(check)
        if other is None or abs(other-offset) > 45:
            return False
        again = math.degrees(math.atan2(other, FOCAL))
    else:
        if not 12 < abs(heading) <= 65:
            return False
        check = game.frame()
        again = read.heading(check)
        if again is None or abs(delta(again-heading)) > 4:
            return False
    if (combat.any_rank(check) or read.other_talk_prompt(check, objective) != name
            or read.objective(read.caption(check)) != objective or game.clock()+.8 > deadline):
        return False
    game.hold("d" if again > 0 else "a", abs(again)/145)
    game.wait(.30)
    return True


def _approach_arrow(frame, objective, distance):
    heading = read.heading(frame)
    if heading is None or abs(heading) > 12 or not 2 <= distance <= 16:
        return False
    remaining = read.distance(frame)
    if remaining is None and read.prompt_open(frame):
        remaining = read.raised_distance(frame)
    return (remaining is not None and abs(remaining-distance) <= 1
            and read.objective(read.caption(frame)) == objective)


def _clear_verge(frame):
    """Check the forward footprint and grass shoulder without turning into a wall."""
    votes = segment(frame)
    for view in (votes, votes[:, ::-1]):
        if (min(view[y:y+8, 174:199, GRASS].mean() for y in (102, 110, 118, 126)) > .65
                and view[102:134, 174:199, GRASS].mean() > .80
                and view[102:126, 232:253, BLOCKED].mean() > .50):
            return free_rays(view, np.array([-4., 0.]), .70).all()
    return False


def approach_marked_speaker(game, frame, objective, name, distance, deadline, *, verge_offset=None):
    """Finish a short approach while the quest arrow is still visible."""
    verge = verge_offset is not None
    # At the end of a low wall the badge moves sideways rapidly. Keep
    # walking straight on the grass, never steer at the badge through stone.
    limit = (23 if distance <= 6 else 12) if verge else 7
    # The raised arrow can fade into the robe on alternating frames.
    # For this straight step only, the independently verified target
    # bearing can bridge a missing angle, never a conflicting one.
    def aligned(angle, tolerance):
        if angle is None:
            return verge and distance <= 6
        return abs(angle) <= tolerance

    maximum = (16 if verge else 9) if name else 6
    if not 2 <= distance <= maximum:
        return False
    # Verify the destination twice at rest. Never wait on OCR with W down.
    raised = name is not None
    header = frame[1140:1175, 1400:1980, 1] < 70 if raised else None
    for _ in range(2):
        heading = read.heading(frame)
        if (not aligned(heading, limit) or combat.any_rank(frame)
                or read.prompt_open(frame) != raised
                or (raised and read.other_talk_prompt(frame, objective) != name)):
            return False
        if verge:
            # A single faded digit on the robe can vanish or fluctuate
            # within the last few units. Use the verified name, bearing
            # and clear grass for a short step. Reject a longer reading.
            if not _clear_verge(frame) or read.objective(read.caption(frame)) != objective:
                return False
            remaining = read.distance(frame) or read.raised_distance(frame)
            if distance <= 6:
                if remaining is not None and not 2 <= remaining <= 6:
                    return False
            elif remaining is None or abs(remaining-distance) > 1:
                return False
            offset = read.speaker_offset(frame, objective)
            if (offset is None or abs(offset) > (300 if distance <= 6 else 160)
                    or abs(offset-verge_offset) > 45):
                return False
        elif not read.centered_quest_marker(frame, objective) or not _approach_arrow(frame, objective, distance):
            return False
        frame = game.frame()

    def valid(view):
        # The scroll can switch speakers without closing. Check the ink
        # before pressing W and during the approach without another OCR.
        if raised and np.count_nonzero((view[1140:1175, 1400:1980, 1] < 70) != header) > 100:
            return False
        angle = read.heading(view)
        return (aligned(angle, limit+3) and not combat.any_rank(view)
                and read.prompt_open(view) == raised and not read.dialogue_open(view))

    if game.clock()+.5 >= deadline or not valid(frame):
        return False
    end = min(deadline, game.clock()+min(.40, (distance-1)/12))
    with game.pressed("w"):
        while game.clock() < end:
            game.wait(.025)
            check = game.frame()
            if not valid(check):
                break
    game.wait(.20)
    return True


def pass_speaker(game, frame, objective, distance, deadline):
    """Walk past a positively identified different NPC without interacting."""
    if combat.any_rank(frame) or (distance is not None and not 2 <= distance < 32):
        return False
    name = read.other_talk_prompt(frame, objective)
    if not name:
        return False
    offset = read.speaker_offset(frame, objective)
    logger.info("Navigation target offset=%s", offset)
    if (distance is not None and 3 <= distance <= 16 and offset is not None
            and approach_marked_speaker(game, frame, objective, name, distance, deadline,
                                        verge_offset=offset)):
        return True
    if distance is None:
        # No estimate, no forward movement. Re-read the HUD after the look.
        return offset is None and _look_past_speaker(game, frame, objective, name, deadline)
    if offset is None and _look_past_speaker(game, frame, objective, name, deadline):
        frame = game.frame()
        if combat.any_rank(frame) or read.other_talk_prompt(frame, objective) != name:
            return False
        offset = read.speaker_offset(frame, objective)
    occluded = offset is None
    # A nearby NPC can hide a shoulder and clip the target's surname.
    # Require the centered quest badge and aligned arrow on two frames.
    if (7 <= distance <= 9 and (occluded or abs(offset) < 80)
            and read.centered_quest_marker(frame, objective)):
        return approach_marked_speaker(game, frame, objective, name, distance, deadline)
    if distance <= 4 or (distance <= 6 and (
            occluded or abs(offset) < 80 and read.centered_quest_marker(frame, objective))):
        return approach_marked_speaker(game, frame, objective, name, distance, deadline)
    if occluded:
        # A player label may cover the target until we pass the first
        # NPC. Only advance down verified paving along the quest arrow.
        if not _approach_arrow(frame, objective, distance):
            return False
        offset = 0
    # At close range the translucent arrow can disappear under a robe.
    # Steer by the target label only above a verified patch of path.
    angle = math.degrees(math.atan2(offset, FOCAL))
    x = 215+int(math.copysign(max(25, round(abs(offset)/8)), offset))
    votes = segment(frame)
    if distance <= 9 and abs(angle) <= 15 and _speaker_verge(votes):
        angle = 0.
    # A nearby character can hide one shoulder even when the actual
    # destination is further away. Only take the straight, depth-checked
    # lane if the destination label is centered and one side is paved.
    alongside = (distance <= 16 and abs(offset) <= 100
                 and any(min(votes[y:y+8, x:x+14, PATH].mean()
                             for y in range(95, 128, 8)) > .6 for x in (185, 231)))
    close = alongside or (distance <= 9 and (abs(offset) <= 100 or angle == 0.))
    straight = abs(angle) <= 7 and _speaker_lane(frame, votes, close)
    if occluded and not (straight and (alongside or distance <= 9)):
        return False
    if not straight and votes[94:114, x-8:x+8, PATH].mean() < .52:
        # A wall can separate the visible nameplate from the grass
        # approach. Continue on the verge until clear of its end.
        if (abs(angle) > 38 or distance > 12 or _grass(votes) < .75
                or min(votes[94:117, k:k+16, GRASS].mean() for k in (169, 242)) < .80):
            return False
        angle = 0.
    check = game.frame()
    if read.other_talk_prompt(check, objective) != name or combat.any_rank(check):
        return False
    if occluded:
        if not _approach_arrow(check, objective, distance):
            return False
    else:
        again = read.speaker_offset(check, objective)
        if again is None or abs(again-offset) > 45:
            return False
    logger.info("Quest passing unrelated speaker")
    if abs(angle) > 7:
        game.hold("d" if angle > 0 else "a", abs(angle)/145)
        game.wait(.25)
    # Idle NPC animations can briefly cover the approach. Stay at rest
    # until a fresh frame jointly confirms the lane and depth clearance.
    until = min(deadline, game.clock()+1.5)
    while game.clock() < until:
        check = game.frame()
        if not read.prompt_open(check) or combat.any_rank(check):
            return False
        if occluded and (read.other_talk_prompt(check, objective) != name
                         or not _approach_arrow(check, objective, distance)):
            return False
        if not straight or _straight_past_speaker(
                check, segment(check), game.ground_model, close, short=occluded and distance <= 9):
            break
        game.wait(.05)
    else:
        return False
    if game.clock() >= deadline:
        return False
    limit = (.30 if distance <= 9 else .40) if occluded else .55
    end = min(deadline, game.clock()+min(limit, (distance-2)/16))
    with game.pressed("w"):
        while game.clock() < end:
            check = game.frame()
            if not read.prompt_open(check) or combat.any_rank(check):
                break
            if straight and not _speaker_lane(check, segment(check), close):
                break
            if occluded:
                arrow = read.heading(check)
                if arrow is None or abs(arrow) > 18:
                    break
            vision.report(check, "Passing speaker", read.heading(check), 0)
            game.wait(.03)
    game.wait(.25)
    return True


def _supported_lane(votes, steer):
    if votes is None or steer is None or abs(steer) > 17:
        return False
    side = path_shoulder(votes)
    if side and 0 <= side*steer <= 15 and _near_lane(votes) is not None:
        return True
    center = _near_center(votes)
    if center is not None and abs(center-steer) <= 5:
        return True
    if (_wall_lane(votes) or _wall_lane(votes[:, ::-1])
            or floor_support(votes) > .72 and _grass(votes) < .2):
        return True
    # At a wall the trailing shoulder can sit on a dark seam. Require
    # paving along both sides of the robe and a centered bearing.
    if abs(steer) > 8 or _obstructed(votes) or floor_support(votes) < .45:
        return False
    shoulders = np.array([votes[98:134, x:x+14, PATH].reshape(3, -1).mean(1)
                          for x in (185, 231)])
    return shoulders.min() > .40 and shoulders.mean(1).max() > .75


def _edge_steer(frame, votes, model):
    """Recover the heading along a wall when the distant band disappears."""
    if model is None or not (_wall_lane(votes) or _wall_lane(votes[:, ::-1])):
        return None
    scene = model(frame)
    if not scene.clearance or scene.tight_side or scene.turn:
        return None
    for e in scene.edges:
        if (e.underfoot and e.continuous and e.lookahead is not None
                and abs(e.offset) <= 180 and abs(e.lookahead) <= 150
                and _wall_lane(votes[:, ::-e.side])):
            return float(np.clip(e.lookahead*.05, -7., 7.))


def _depth_lane(frame, votes, steer, model):
    """Resolve a weak shoulder only when the independent depth edge agrees."""
    if model is None or steer is None or abs(steer) > 12 or floor_support(votes) < .4:
        return False
    for side in (1, -1):
        # The wall can cover part of the outer shoulder. The inner
        # shoulder must still connect the feet to the braking horizon.
        view = votes[:, ::side]
        strip = view[106:136, 181:199, PATH].reshape(5, -1).mean(1)
        if strip.min() < .36 or strip.mean() < .68 or np.count_nonzero(strip < .55) > 1:
            continue
        scene = model(frame)
        return (scene.clearance and not scene.tight_side and not scene.turn
                and any(e.side == side and e.underfoot and e.continuous
                        and e.lookahead is not None and abs(e.lookahead) <= 180
                        and abs(e.offset) <= 180 for e in scene.edges))
    return False


def _near_patrol(frame, width=940, depth=685):
    """Screen guard for maneuvers without a continuously tracked ground map."""
    blocked = None
    for x, y, label in combat.patrol_labels(frame, wide=True):
        if abs(x-1720) < width and y+14*label.shape[0] >= depth:
            if blocked is None or abs(x-1720) < abs(blocked-1720):
                blocked = x
    if blocked is not None:
        vision.blocked_by(blocked)
        vision.report(frame, "Avoiding patrol", read.heading(frame))
        return True
    return False


def _short_lane(votes, side):
    """Check the visible ground immediately outside both masked feet."""
    view = votes[:, ::side]
    if (view[106:126, 249:280, BLOCKED].mean() < .60
            or view[104:128, 95:150, STREET].mean() < .55):
        return False
    for x in (193, 231):
        bands = view[112:137, x:x+6, PATH].reshape(5, -1)
        if bands.mean(axis=1).min() < .50 or bands.mean() < .66:
            return False
    return True


def _inside_verge(votes, side):
    # The marker points through the wall. Look along the exposed side
    # when a sustained verge reaches from the feet past one shoulder.
    view = votes[:, ::side]
    for y in range(106, 136, 6):
        band = view[y:y+6]
        if (band[:, 232:255, BLOCKED].mean() < .62
                or band[:, 182:199, PATH:GRASS+1].sum(2).mean() < .55):
            return False
    return True


def around_corner(game, caption, frame, distance, model, deadline):
    """Clear a near wall end on the visible path before facing the marker."""
    angle = read.heading(frame)
    if angle is None or abs(angle) >= 95 or game.clock()+2 > deadline:
        return False
    bend = distance > 35
    if bend:
        if abs(angle) > 45 or lane_steering(segment(frame)) is not None:
            return False
        scene = model(frame)
        if not scene.turn:
            return False
        sign = -1 if scene.turn > 0 else 1
        if (not scene.short_clear and 0 < angle*sign <= 33
                and _inside_verge(segment(frame), sign) and not _near_patrol(frame)):
            # The caller allows one look per stretch of progress. Only
            # rotate here. Movement still needs a new depth and rank check.
            fresh = _frame(game, caption)
            if fresh is None:
                return True
            heading = read.heading(fresh)
            if (heading is not None and abs(delta(heading-angle)) <= 4
                    and _inside_verge(segment(fresh), sign) and not _near_patrol(fresh)):
                turn = -sign*min(14, abs(scene.turn))
                vision.report(fresh, "Inspecting verge", heading, turn)
                logger.info("Passage inspecting inside verge yaw=%.1f", turn)
                game.hold("d" if turn > 0 else "a", abs(turn)/145)
                game.wait(.24)
                return True
            return False
        if (scene.short_clear and _short_lane(segment(frame), sign)
                and not _near_patrol(frame)):
            fresh = _frame(game, caption)
            if fresh is None:
                return True
            heading = read.heading(fresh)
            if (heading is None or abs(delta(heading-angle)) > 5 or _near_patrol(fresh)
                    or not _short_lane(segment(fresh), sign)):
                return False
            confirmed = model(fresh)
            if not confirmed.short_clear or confirmed.turn*sign >= 0:
                return False
            logger.info("Quest clearing inside corner")
            vision.report(fresh, "Passing obstacle", heading, 0)
            start = game.clock()
            with game.pressed("w"):
                while game.clock()-start < .24:
                    check = _frame(game, caption)
                    if check is None or _near_patrol(check) or not _short_lane(segment(check), sign):
                        break
                    game.wait(.02)
            game.wait(.22)
            return True
    else:
        if abs(angle) <= 35:
            return False
        sign = 1 if angle > 0 else -1
    blocked = _near_patrol if bend else combat.any_rank
    for i in range(2):
        if i:
            frame = _frame(game, caption)
            if frame is None:
                return True
        if blocked(frame):
            return False
        votes = segment(frame)
        if bend:
            # The outer half must continue beyond the near wall. Don't
            # project a path around an obstruction into unseen street.
            middle = path_center(votes, 104)
            if middle is None or not 0 < -middle*sign < 36 or floor_support(votes) < .52:
                return False
        end = 123 if bend else 129
        wall, paving = (votes[106:end, x:x+22] for x in
                        ((232, 177) if sign > 0 else (177, 232)))
        if wall[:, :, BLOCKED].mean() < .50 or paving[:, :, PATH].mean() < .66:
            return False
    scene = model(frame)
    if scene.turn*sign >= 0:
        return False
    logger.info("Quest clearing inside corner")
    start = game.clock()
    with game.pressed("w"):
        game.hold("d" if sign < 0 else "a", min(abs(scene.turn), 12)/145)
        while game.clock()-start < min(.35 if bend else .49, (distance-6)/16):
            check = _frame(game, caption)
            if check is None or blocked(check):
                return True
            game.wait(.03)
    game.wait(.24)
    _face_goal(game, caption)
    return True


def _rounding_edge(votes, angle, steer):
    """An already centered path turning toward a nearly lateral objective."""
    if not 45 < abs(angle) <= 105 or not 2 < abs(steer) <= 15 or angle*steer <= 0:
        return False
    view = votes[:, ::1 if angle < 0 else -1]
    # Require a road inside the curve, a bank outside, and path touching
    # BOTH sides of the avatar below the point where the lane curves.
    if (view[97:120, 90:157, STREET].mean() < .60
            or view[100:130, 260:305, BLOCKED].mean() < .45
            or view[80:90, 177:198, PATH].mean() < .48):
        return False
    for x in (187, 231):
        if min(view[y:y+8, x:x+12, PATH].mean() for y in (110, 118, 126)) < .45:
            return False
    near, mid, far = (_band_center(view, y) for y in (125, 104, 88))
    return (None not in (near, mid, far) and abs(near) <= 15 and abs(mid) <= 18
            and -42 <= far <= -8 and near-far >= 10 and mid-far >= 6)


def _bend(votes, angle, steer):
    """A same-side lane curving back toward a marker across the road."""
    if angle is not None and steer is not None and _rounding_edge(votes, angle, steer):
        return True
    if (angle is None or steer is None or not 45 < abs(angle) <= 85
            or angle*steer <= 0 or abs(steer) > 15):
        return False
    side = path_shoulder(votes)
    if not side or side*angle >= 0:
        return False
    view = votes[:, ::side]
    # Require the lane to reach the opposite shoulder ahead and to
    # converge continuously across the masked body, not two islands.
    centers = [_band_center(view, y) for y in (125, 104, 88)]
    if None in centers:
        return False
    near, mid, far = centers
    return (0 < near <= 46 and -40 <= far < 0 and 0 < near-mid < 42 and 0 < mid-far < 42
            and view[84:96, 183:199, PATH].mean() > .55
            and view[96:108, 183:247, STREET].mean() < .16)


def on_bend(frame, angle, model):
    votes = segment(frame)
    if not _bend(votes, angle, lane_steering(votes)):
        return False
    return _bend_clear(frame, model)


def _bend_clear(frame, model):
    scene = model(frame)
    return scene.clearance and not scene.turn and not scene.tight_side


def _open_steer(frame, votes, angle, lane, model, *, boxes=None):
    """Short, continuously rechecked open-ground alternative to a lane."""
    if angle is None or abs(angle) > 40 or model is None:
        return None
    # An arrow through the street must never overrule an attached edge.
    if lane is not None or path_shoulder(votes):
        return None
    surface = votes[92:137, 162:268]
    if surface[:, :, STREET].mean() < .10 and surface[:, :, GRASS].mean() < .40:
        # A tile seam can disrupt the fitted centerline while both
        # shoulders remain on continuous paving. Require fresh evidence.
        if abs(angle) > 15 or any(
                votes[y:y+8, x:x+12, PATH].mean() < .63
                for y in (94, 102, 110, 118, 126) for x in (186, 232)):
            return None
    if boxes is None:
        boxes = {x: (y, label.shape[1], label.shape[0], False)
                 for x, y, label in combat.patrol_labels(frame, wide=True)}
    # Street shortcuts require an empty view. When patrols are present
    # only a mapped crossing with a landing and motion checks may depart.
    if boxes:
        return None
    room = walkable(votes, boxes)
    candidate = bearing(room, angle)
    if candidate is None or abs(angle-candidate) > 14:
        return None
    # A direct open approach has to be clear on the current heading
    # as well. Never start a sweeping turn through a blocked cell.
    if not room[109:138, 213:218].all():
        return None
    scene = model(frame)
    if not scene.clearance or scene.tight_side or scene.turn:
        return None
    return candidate


def _correction(steer, pending, previous):
    """Damp one-frame reversals without carrying a turn into a new direction."""
    desired = float(np.clip(.55*(steer-pending), -10., 10.))
    if previous is not None and abs(previous) > 3 and previous*steer < 0 and abs(steer) <= 17:
        # The camera may be catching up with the last tap. Wait one
        # observation for a moderate reversal while the lane is clear.
        return 0.
    if desired*steer <= 0:
        return 0.
    return desired


def follow_shelter(game, caption, frame, distance, model, deadline):
    """Follow connected refuge before trying a separate landing or a flank."""
    initial = segment(frame)
    # A fitted narrow lane supplies a better center than the surrounding
    # grass. Keep its geometry and apply the moving patrol check there.
    if (floor_support(initial) < .60 or path_shoulder(initial)
            or lane_steering(initial) is not None or _near_lane(initial) is not None):
        return False
    route = RollingRoute()
    start = game.clock()
    moving = turned = sampled = False
    previous = None
    pending = 0.
    ready = None
    launch = None
    reason = "survey"
    survey_until = start+16
    with ExitStack() as keys:
        while game.clock() < min(deadline, survey_until):
            stamp = game.clock()
            if launch is not None and stamp-launch >= min(7., (distance-10)/16):
                reason = "progress check"
                break
            heading = read.heading(frame)
            if heading is None or abs(heading) > 75:
                reason = "heading"
                break
            votes = segment(frame)
            if floor_support(votes) < .60:
                reason = "edge"
                break
            if not route.observe(frame, votes, heading, stamp, moving):
                reason = "motion uncertain"
                break
            steer, target = route.choose(distance/12, game.clock(), aligned=turned or moving)
            if steer is None and target != "Patrol ahead":
                reason = target
                break
            align = steer is not None and (abs(steer) > 16 or not route.straight)
            if steer is None or (not align and not route.patrol_clear(steer, game.clock())):
                reason = "patrol"
                vision.report(frame, "Waiting for patrol", heading, patrols=route.patrols)
                if moving:
                    break
                # A veto must never grant a different planner permission
                # to step through the same patrol on this frame.
                ready = None
            elif not moving and (ready is None or abs(delta(steer-ready)) > 8):
                ready = steer
                vision.report(frame, "Checking route", heading, steer, patrols=route.patrols, end=target)
            elif align:
                if moving or turned or abs(steer) < 4 or game.clock()-stamp > .4:
                    reason = "realign"
                    break
                # Look once along a stable opening. Retain quest-relative
                # geometry, then require two new observations before W.
                logger.info("Quest shelter look=%.1f heading=%.1f", steer, heading)
                vision.report(frame, "Checking turn", heading, steer, patrols=route.patrols, end=target)
                route.course = delta(steer-heading)
                game.hold("d" if steer > 0 else "a", abs(steer)/145)
                game.wait(.31)
                turned = True
                survey_until = game.clock()+16
                ready = None
            else:
                if _obstructed(votes):
                    reason = "obstruction"
                    break
                if not moving:
                    scene = model(frame)
                    if not scene.clearance or scene.tight_side or scene.turn:
                        reason = "depth"
                        break
                vision.report(frame, "Following shelter", heading, steer, patrols=route.patrols, end=target)
                now = game.clock()
                if (now-stamp > .45 or now >= deadline or not route.patrol_clear(steer, now)
                        or _entry_margin(route.patrols, target, now) <= 0):
                    reason = "clearance"
                    break
                if not moving:
                    launch = now
                    survey_until = deadline
                    keys.enter_context(game.pressed("w"))
                    moving = True
                route.course = delta(steer-heading)
                correction = _correction(steer, pending, previous)
                pending = 0.
                previous = steer
                if abs(correction) > 3:
                    game.hold("d" if correction > 0 else "a", abs(correction)/145)
                    pending = correction
                logger.info("Quest shelter heading=%.1f steer=%.1f lookahead=%.2f tracks=%d",
                            heading, steer, math.hypot(*target), len(route.patrols.tracks))
            game.wait(.02 if moving else .07)
            sampled = True
            frame = _frame(game, caption)
            if frame is None:
                return True
        else:
            if not moving:
                raise RouteLost("Quest shelter blocked")
    logger.info("Quest shelter stop=%s moving=%s turned=%s", reason, moving, turned)
    if moving:
        game.wait(.18)
    return sampled


def _lane_turn(votes, angle, steer):
    """Allow a stationary correction only onto a connected, goalward path."""
    if (votes is None or angle is None or not 15 < abs(steer) <= 21
            or abs(angle-steer) >= abs(angle) or floor_support(votes) < .5):
        return False
    # The screen-space fit can point across a wall or at a disconnected
    # strip of paving. Require agreement in projected ground coordinates.
    bearing = path_heading(votes, FloorCamera())
    return (bearing is not None and abs(bearing-steer) <= 10
            and free_rays(votes, np.array([steer, bearing]), 1.1).all())


def follow_path(game, caption, frame, distance, deadline, *, lane_only=False):
    """Follow a contiguous path without releasing forward at gentle bends."""
    angle = read.heading(frame)
    votes, steer = _path_view(frame)
    model = getattr(game, "ground_model", None)
    if not lane_only and steer is None and votes is not None:
        steer = _edge_steer(frame, votes, model)
    direct = _open_steer(frame, votes, angle, steer, model)
    open_start = direct is not None
    if open_start:
        steer = direct
    if lane_only:
        if steer is None or (votes is None and _near_patrol(frame)):
            return False
        if abs(steer) > 15 and (open_start or not _lane_turn(votes, angle, steer)):
            return False
    if angle is not None and steer is None and 24 < abs(angle) < 90 and _grass(votes) < .55:
        # Arriving at the inside corner, the next span may be nearly
        # perpendicular to our view. Turn once on confirmed paving.
        remaining = path_ahead(votes)
        if floor_support(votes) >= .55 or (remaining is not None and remaining < .30):
            _face_goal(game, caption)
            return True
    bend = direct is None and not lane_only and _bend(votes, angle, steer)
    if bend and not _bend_clear(frame, game.ground_model):
        return False
    if angle is None or steer is None or (abs(delta(angle-steer)) > 62 and not bend):
        return False
    # Align before starting forward on a sharp bend. Accelerating while
    # still facing across the path can carry us into the street.
    if not lane_only and abs(steer) > 15:
        game.hold("d" if steer > 0 else "a", abs(steer)/145)
        game.wait(.3)
    started = game.clock()
    last = started
    pending = 0.
    previous = None
    # Reacquire a flickering lane here before switching to a different
    # planner. The budget is per stretch of path, not per missed frame.
    retries = 2
    recovered_motion = False
    aligned = False
    route = RollingRoute()
    waiting = False
    logger.info("Quest following mapped path")
    with ExitStack() as keys:
        walking = False
        # A goal well off to the side merits only a short advance.
        # The caller must verify progress before repeating this detour.
        budget = min(1.5 if bend else 7., (distance-10)/16)
        # Waiting for a gap costs wall time, not travel distance. Anchor
        # the movement budget to the first press, including any rechecks.
        limit = min(deadline, started+(budget if lane_only else 16.))
        launched = False
        confirmed_depth = None
        while game.clock() < limit:
            frame = _frame(game, caption)
            if frame is None:
                return True
            now = game.clock()
            angle = read.heading(frame)
            votes, steer = _path_view(frame)
            if angle is None or game.clock()-last > .5:
                break
            if not lane_only and steer is None and votes is not None:
                steer = _edge_steer(frame, votes, model)
            supported = _supported_lane(votes, steer)
            if not supported and votes is not None and steer is not None and not lane_only:
                # Reuse only stationary depth for an unchanged camera.
                # The current frame must still pass the terrain test.
                if (walking or confirmed_depth is None or now-confirmed_depth[0] > 1.2
                        or abs(delta(angle-confirmed_depth[1])) > 2):
                    confirmed_depth = None
                def depth(image):
                    nonlocal confirmed_depth
                    if confirmed_depth is None:
                        confirmed_depth = now, angle, model(image)
                    return confirmed_depth[2]
                supported = _depth_lane(frame, votes, steer, depth if model is not None else None)
            if votes is None:
                if _near_patrol(frame):
                    break
                boxes = {}
            else:
                # Keep ranging independent from terrain confidence. A
                # wisp over the paving must not replace a measured track
                # with a new estimated one every other frame.
                if not route.observe(frame, votes, angle, now, walking, lane=not lane_only):
                    logger.info("Passage lane lost motion estimate")
                    if not lane_only or not walking or recovered_motion:
                        break
                    # Stop before surveying again. Discard the unregistered
                    # ground map but keep recent patrols as a movement veto.
                    keys.close()
                    walking = False
                    recovered_motion = True
                    pending, previous = 0., None
                    patrols = route.patrols
                    route = RollingRoute()
                    route.patrols = patrols
                    game.wait(.22)
                    last = game.clock()
                    continue
                boxes = {x: (y, label.shape[1], label.shape[0], False)
                         for x, y, label in route.labels}
            direct = _open_steer(frame, votes, angle, steer, model, boxes=boxes)
            # A lost lane is not permission to enter a street. Only a
            # run begun on open ground can continue on it. A confirmed
            # stretch of paving may still bridge a missing centerline.
            if direct is not None and not open_start and (aligned or floor_support(votes) < .6):
                direct = None
            if steer is not None:
                open_start = False
            if direct is not None:
                if game.clock()-last > .5 or abs(direct) > 17:
                    break
                steer = direct
            # Recheck a sharp lane correction from rest before turning.
            sharp = lane_only and steer is not None and abs(steer) > 15
            if steer is None or (sharp and walking):
                keys.close()
                walking = False
                pending = 0.
                previous = None
                vision.report(frame, "Checking route", angle)
                if not retries:
                    break
                retries -= 1
                game.wait(.22 if sharp else .08)
                last = game.clock()
                continue
            if abs(delta(angle-steer)) > 70 and not (bend and _bend(votes, angle, steer)):
                break
            if sharp:
                if aligned or direct is not None or not _lane_turn(votes, angle, steer):
                    break
                aligned = True
                logger.info("Passage realigning with path steer=%.1f", steer)
                game.hold("d" if steer > 0 else "a", abs(steer)/145)
                game.wait(.3)
                last = game.clock()
                continue
            if votes is not None:
                # A lane fit can be more precise than the grid on narrow
                # paths. Blend only nearby, supported corrections. Never
                # let the map pull a valid path across a road or a wall.
                guide, _ = route.choose(distance/12, game.clock())
                if (guide is not None and route.straight and direct is None
                        and abs(guide-steer) <= 8 and abs(guide) <= abs(steer)):
                    steer = .75*steer + .25*guide
                route.course = delta(steer-angle)
                uncertain = bool(route.patrols.tracks) and not supported and not lane_only
                if uncertain or not route.patrol_clear(steer, game.clock()):
                    vision.report(frame, "Checking lane" if uncertain else "Patrol ahead", angle, patrols=route.patrols)
                    if not waiting:
                        logger.info("Passage lane patrol hold moving=%s supported=%s tracks=%d",
                                    walking, supported, len(route.patrols.tracks))
                    # A transient obstruction cannot grant a stride, but
                    # keep observing the same lane until the view clears.
                    waiting = True
                    if not walking and not open_start and not lane_only:
                        last = game.clock()
                        game.wait(.04)
                        continue
                    break
            waiting = False
            vision.report(frame, "Following open ground" if direct is not None else "Following path",
                          angle, steer, patrols=route.patrols if route.patrols.tracks else None)
            logger.info("Passage lane heading=%.1f steer=%.1f", angle, steer)
            # Time between accepted observations includes the key press
            # and the next inference. Counting the previous inference
            # twice made open-ground steering stop after one frame.
            accepted = game.clock()
            if accepted-last > .5 or accepted-now > .5 or accepted >= limit:
                break
            if not walking:
                if not launched:
                    limit = min(deadline, accepted+budget)
                    launched = True
                confirmed_depth = None
                keys.enter_context(game.pressed("w"))
                walking = True
            # The camera lags keyboard yaw by about one observation.
            # Deduct the pending correction before issuing another.
            correction = _correction(steer, pending, previous)
            previous = steer
            pending = 0.
            if abs(correction) > 3:
                game.hold("d" if correction > 0 else "a", abs(correction)/145)
                pending = correction
            last = accepted
            # On slower frames the capture and depth check already
            # provide the steering interval. Keep polling for patrols.
            game.wait(max(.005, .04-(accepted-now)))
    if walking:
        game.wait(.22)
    # Even a rejected second observation supersedes the caller's frame.
    # Start the next depth check from rest on a fresh capture.
    return True


def path_ahead(votes):
    """Range to a continuous path under both sides of the avatar."""
    bands = [votes[78:135, x:x+16, PATH].mean(axis=1) for x in (175, 235)]
    support = np.minimum(*bands)
    rows = np.flatnonzero(np.convolve(support, np.ones(5)/5, mode="valid") > .63)
    if not rows.size:
        # At an oblique corner the band is higher on one side of the
        # avatar. Require two broad strips that touch across its mask.
        spans = [np.flatnonzero(np.convolve(b, np.ones(8)/8, mode="valid") > .69)
                 for b in bands]
        if all(len(span) >= 4 for span in spans):
            a, b = spans
            i, j = np.unravel_index(np.argmin(abs(a[:, None]-b)), (len(a), len(b)))
            if abs(a[i]-b[j]) <= 10:
                rows = [(a[i]+b[j])/2+1.5]
    if len(rows):
        return (FEET-HORIZON)/((80+rows[-1])*8-HORIZON)-1


def _side_path(votes):
    """Find an adjacent path that runs from beside us into our field of view."""
    if floor_support(votes) > .3:
        return None
    near, mid, far = (_band_center(votes, y) for y in (114, 104, 96))
    if None in (near, mid, far):
        return None
    side = 1 if near > 0 else -1
    if not (40 < abs(near) < 100 and 16 < mid*side < abs(near)
            and -8 < far*side < mid*side and abs(mid-near) < 56):
        return None
    # Patterned paving can lose the street vote. Accept a look toward
    # an unbroken, wide path beside us instead. This only authorizes
    # yaw. The new view still has to pass the landing and patrol checks.
    street = 99 if side > 0 else 289
    if votes[94:120, street:street+42, STREET].mean() < .56:
        foot = _band_center(votes, 126)
        if foot is None or not 0 < side*(foot-near) < 52:
            return None
        rows = np.arange(96, 127)
        centers = np.interp(rows, (96, 104, 114, 126), (far, mid, near, foot))
        for y, offset in zip(rows, centers):
            col = 215 + round(offset)
            if votes[y-1:y+2, col-10:col+10, PATH].mean() < .68:
                return None
    x = 232 if side > 0 else 176
    if votes[95:112, x:x+22, PATH].mean() < .65:
        return None
    return side*min(44., math.degrees(math.atan2(abs(mid)*8*(FEET-HORIZON),
                                                  FOCAL*(FEET-104*8))))


def rejoin_path(game, caption, frame, model, deadline):
    """Look toward a close side path, then require a fresh landing and patrol check."""
    turn = _side_path(segment(frame))
    if turn is None or game.clock()+3 > deadline:
        return False
    fresh = _frame(game, caption)
    if fresh is None:
        return True
    check = _side_path(segment(fresh))
    if check is None or abs(check-turn) > 5:
        return False
    vision.report(fresh, "Inspecting side", read.heading(fresh), turn)
    logger.info("Passage inspecting adjacent path yaw=%.1f", turn)
    game.hold("d" if turn > 0 else "a", abs(turn)/145)
    game.wait(.34)
    fresh = _frame(game, caption)
    # A yaw can reveal that the path is already beside our feet.
    # Re-evaluate on the next frame rather than starting a crossing.
    if fresh is not None and on_bend(fresh, read.heading(fresh), model):
        logger.info("Navigation found a connected bend after inspection")
        return True
    if fresh is not None:
        votes, steer = _path_view(fresh)
        if steer is not None and _wall_lane(votes[:, ::1 if steer > 0 else -1]):
            # The turn exposed a path alongside the wall. Return to the
            # normal lane and patrol checks without pressing forward here.
            return True
    if fresh is not None and not finish_crossing(game, caption, fresh, model, deadline, adjacent=True):
        raise RouteLost("Quest adjacent path unverified")
    return True


def _diagonal_flank(view):
    """Can we look along a broad verge curving out of the forward view?"""
    if (view[93:109, 68:140, STREET].mean() < .65
            or view[99:109, 240:282, STREET].mean() < .50):
        return False
    # A zoomed camera can put the far end outside the vertical probe.
    # Require a single connected surface with room for both shoulders,
    # from beside the robe to beyond the outside of the bend.
    strip = view[96:139, 231:401]
    ground = strip[:, :, PATH] + strip[:, :, GRASS]
    wide = cv.erode((ground > .55).astype(np.uint8), np.ones((3, 15), np.uint8))
    _, labels = cv.connectedComponents(wide, connectivity=4)
    near = np.bincount(labels[28:40, :40].ravel())
    far = np.bincount(labels[:12, 90:].ravel())
    return any(near[i] >= 120 and far[i] >= 200 for i in range(1, min(len(near), len(far))))


def _side_landing(votes, angle):
    """A path across the feet turns out of sight at a wall after a short crossing."""
    if angle is None or not 48 <= abs(angle) <= 106:
        return False
    view = votes[:, ::1 if angle > 0 else -1]
    return (view[97:116, 175:253, BLOCKED].mean() > .35
            and view[116:129, 284:350, PATH].mean() > .70
            and view[132:141, 231:247, PATH].mean() > .45
            and min(view[131:141, x:x+16, PATH].mean() for x in range(247, 343, 16)) > .72)


def _wall_lane(view):
    """A continuous strip immediately alongside, with a wall on the other side."""
    if view[96:132, 180:199, BLOCKED].mean() < .52:
        return False
    # Require attached paving all the way from the feet to the elbow.
    return min(view[y:y+6, 231:251, PATH].mean() for y in (111, 117, 123, 129)) >= .61


def _corner_path(view):
    # Inside of a tight corner: the paving runs from the shoulder to
    # the far side of the image, with a wall closing the current heading.
    if _wall_lane(view) and view[96:110, 268:304, PATH].mean() > .64:
        return True
    if (view[98:118, 173:199, BLOCKED].mean() < .50 or
            view[120:137, 231:256, PATH].mean() < .72):
        return False
    band = view[81:138, 231:410, PATH]
    # Bridge short seams between paving slabs for a stationary look only.
    path = cv.morphologyEx((band > .5).astype(np.uint8), cv.MORPH_CLOSE, np.ones((5, 5), np.uint8))
    broad = cv.erode(path, np.ones((3, 5), np.uint8))
    _, labels = cv.connectedComponents(broad, connectivity=4)
    near = np.bincount(labels[39:, :25].ravel())
    far = np.bincount(labels[:16, 90:].ravel())
    return any(near[i] > 110 and far[i] > 140 for i in range(1, min(len(near), len(far))))


def _lateral_path(view):
    # A turn toward the arrow can put the path almost perpendicular to
    # the camera. Inspect it only if it connects back to the near edge.
    return (view[75:100, 90:147, STREET].mean() > .50
            and min(view[132:141, x:x+20, PATH].mean() for x in range(260, 380, 20)) > .65
            and min(view[y:y+10, 361:395, PATH].mean() for y in range(90, 140, 10)) > .75)


def _flank(votes):
    # The camera can zoom up against a wall, moving the path entirely
    # outside lane_steering's near band. Look for a connected flank with
    # street on the opposite side. This observation only permits yaw.
    if lane_steering(votes) is not None:
        return 0
    for sign in (1, -1):
        view = votes[:, ::sign]
        # A protruding wall can cover one foot. Look along the
        # continuous lane between the obstruction and the street.
        # Only rotate here. Recheck depth and patrols after the turn.
        if (view[104:124, 295:350, STREET].mean() > .65
                and (min(view[y:y+8, 176:198, BLOCKED].mean() for y in (106, 114)) > .75
                     or (view[106:126, 150:181, BLOCKED].mean() > .62
                         and view[121:136, 182:199, PATH].mean() < .36))
                and min(view[y:y+8, 231:253, PATH].mean() for y in (106, 114, 122)) > .72):
            return sign
        if (view[93:109, 68:140, STREET].mean() > .65
                and min(view[y:y+8, 268:310, PATH].mean() for y in (102, 110, 118, 126)) > .68):
            return sign
        if _diagonal_flank(view) or _lateral_path(view):
            return sign
    return 0


def _oblique_shoulder(votes):
    """Look along an attached lane that runs out of the forward view."""
    side = path_shoulder(votes)
    if not side:
        return 0
    view = votes[:, ::side]
    # The heel may be split by the avatar. Require broad connected
    # paving on the same side and agreement ahead of the mask.
    if min(view[y:y+8, 231:258, PATH].mean() for y in (100, 108, 116, 124)) < .65:
        return 0
    mid, far = (_band_center(view, y) for y in (117, 106))
    if mid is None or far is None or min(mid, far) < 28 or abs(mid-far) > 16:
        return 0
    return side


def inspect_flank(game, caption, frame, angle):
    votes = segment(frame)
    side = 1 if angle > 0 else -1
    corner = 32 <= abs(angle) <= 110 and _corner_path(votes[:, ::side])
    shoulder = _oblique_shoulder(votes) if not corner and abs(angle) < 60 else 0
    if not corner and not shoulder and abs(angle) > 24:
        return False
    direction = side if corner else shoulder or _flank(votes)
    if not direction:
        return False
    game.wait(.1)
    fresh = _frame(game, caption)
    if fresh is None:
        return True
    heading = read.heading(fresh)
    check = segment(fresh)
    if shoulder:
        consistent = _oblique_shoulder(check) == direction
    else:
        consistent = _corner_path(check[:, ::direction]) if corner else _flank(check) == direction
    if heading is None or abs(delta(heading-angle)) > 5 or not consistent:
        return False
    diagonal = _diagonal_flank(votes[:, ::direction]) and _diagonal_flank(segment(fresh)[:, ::direction])
    lateral = _lateral_path(votes[:, ::direction]) and _lateral_path(segment(fresh)[:, ::direction])
    turn = (23 if shoulder else 43 if corner else 68 if lateral else 48 if diagonal else 30) * direction
    vision.report(fresh, "Inspecting path", heading, turn)
    logger.info("Passage inspecting flank yaw=%d", turn)
    game.hold("d" if turn > 0 else "a", abs(turn)/145)
    game.wait(.3)
    return True


def face_start(game, caption, heading, original=None):
    """Orient once before evaluating the terrain in a new route's field of view."""
    if abs(heading) <= 24 or (original is not None and _grass_flank(segment(original), heading)):
        return False
    game.wait(.12)
    frame = _frame(game, caption)
    if frame is None:
        return True
    angle = read.heading(frame)
    if angle is None or abs(delta(heading-angle)) > 6:
        return True
    # When already on a lane with the goal behind, look back down the
    # same lane instead of pointing diagonally through a patrol square.
    facing_back = original is not None and abs(angle) > 110 and all(
        path_shoulder(segment(view)) or lane_steering(segment(view)) is not None
        for view in (original, frame))
    turn = 176 if facing_back else min(152, abs(angle))
    vision.report(frame, "Turning toward quest", angle, math.copysign(turn, angle))
    logger.info("Passage orienting toward objective heading=%.1f turn=%.1f", angle, turn)
    game.hold("d" if angle > 0 else "a", min(1.05, turn/145))
    game.wait(.35)
    if facing_back:
        fresh = _frame(game, caption)
        actual = None if fresh is None else read.heading(fresh)
        if actual is not None:
            remaining = delta(actual - delta(angle-math.copysign(turn, angle)))
            if 9 < abs(remaining) < 50:
                game.hold("d" if remaining > 0 else "a", abs(remaining)/145)
                game.wait(.26)
    return True


def _face_goal(game, caption):
    frame = _frame(game, caption)
    if frame is not None:
        angle = read.heading(frame)
        if angle is not None and abs(angle) > 14:
            game.hold("d" if angle > 0 else "a", min(.6, abs(angle)/145))
            game.wait(.32)


def finish_crossing(game, caption, frame, model, deadline, *, adjacent=False):
    """Resume a visible, close landing after a stop in open ground."""
    votes = segment(frame)
    remaining = path_ahead(votes)
    if not adjacent:
        # Thin path shadows and camera zoom can resemble a gap. Require
        # visible street under both flanks before resuming a crossing.
        if min(votes[110:130, x:x+22, STREET].mean() for x in (176, 232)) < .40:
            return False
    lower, upper = (.10, .85) if adjacent else (.30, 1.5)
    if remaining is None or not lower < remaining < upper or floor_support(votes) > .35:
        return False
    scene = model(frame)
    if not scene.clearance or scene.turn or scene.tight_side:
        return False
    patrols = Patrols()
    for observation in range(4):
        frame = _frame(game, caption)
        if frame is None:
            return True
        now = game.clock()
        heading = read.heading(frame)
        length = path_ahead(segment(frame))
        if heading is None or length is None or abs(length-remaining) > .25:
            return False
        c, s = rotation(heading)
        target = -s*length, c*length
        patrols.observe(frame, heading, now)
        if _entry_margin(patrols, target, game.clock()) <= 0:
            return False
        if observation < 3:
            game.wait(.09)
    _move(game, caption, frame, heading, target, patrols, deadline, model_clear=True)
    _face_goal(game, caption)
    return True


def _obstructions(votes):
    wide = not votes[95:118, 184:246].any()
    return [(x*8, 95*8, 14*8, 23*8) for x in ((170, 246) if wide else (185, 232))
            if votes[95:118, x:x+14, BLOCKED].mean() > .52]


def _obstructed(votes):
    return bool(_obstructions(votes))


def _move(game, caption, frame, heading, target, patrols, deadline, *, model_clear=False):
    """Hold W continuously while measuring progress to a verified landing."""
    flow = Travel(frame)
    start = last = game.clock()
    length = math.hypot(*target)
    c, s = rotation(heading)
    travel = 0.
    gaps = 0
    rates = deque(maxlen=4)
    departed = floor_support(segment(frame)) < .50
    logger.info("Quest crossing to waypoint")
    reason = "time"
    with game.pressed("w"):
        while game.clock() < min(deadline, start+min(4.8, length/.70+.25)):
            game.wait(.025)
            frame = _frame(game, caption)
            if frame is None:
                return True
            stamp = game.clock()
            if stamp-last > .50:
                reason = "stale"
                break
            moved = flow.advance(frame)
            if moved is None:
                gaps += 1
                if rates and gaps <= 2:
                    travel += float(np.median(rates))*(stamp-last)
            else:
                if moved > .03 and stamp > last:
                    rates.append(min(1.4, moved/(stamp-last)))
                travel += moved
                gaps = 0
            last = stamp
            position = -s*travel, c*travel
            patrols.observe(frame, heading, stamp, position)
            votes = segment(frame)
            support = floor_support(votes)
            clearance = _free(patrols, position, target, game.clock())
            vision.report(frame, "Crossing" if clearance > 0 else "Patrol in crossing", heading, 0,
                          crossing=max(0., length-travel) if clearance > 0 else 0.)
            logger.info("Passage motion=%.2f length=%.2f support=%.2f margin=%.2f",
                        travel, length, support, clearance)
            departed |= support < .42
            # Zoom can erase optical flow at the far edge. Stop on a
            # strong floor transition before running across a narrow path.
            if departed and support >= .64 and (travel > .25 or
                                                (support >= .90 and stamp-start > .4)):
                reason = "landed"
                break
            if clearance <= 0 or game.clock()-stamp > .45:
                reason = "patrol" if clearance <= 0 else "stale"
                break
            nearby = path_ahead(votes)
            if (gaps >= 3 or travel > length+.18) and (nearby is None or nearby >= 1.5):
                reason = "lost translation"
                break
            if (_obstructed(votes)
                    and (nearby is None or nearby > 1.1 or not model_clear)):
                reason = "obstruction"
                break
    game.wait(.18)
    frame = _frame(game, caption)
    if frame is None:
        return True
    support = floor_support(segment(frame))
    logger.info("Passage stop=%s travel=%.2f support=%.2f", reason, travel, support)
    if not departed or support < .55:
        if reason == "patrol":
            if not departed and support >= .80 and travel < .25 and not model_clear:
                # Still on the launch bank. Discard the target and require
                # a complete new survey with the normal stall limit.
                raise RouteLost("Quest patrol blocked before departure")
            raise RuntimeError("Quest crossing interrupted by patrol")
        if reason == "landed" and departed and _side_landing(segment(frame), read.heading(frame)):
            # Only return to the caller's stationary turn. A new motion
            # still needs a fresh view of the path and patrol checks.
            logger.info("Quest reached side path at wall")
            return True
        if reason in ("landed", "obstruction"):
            # At a wall the forward strip can already be beyond the path
            # after stopping. Re-survey from rest without repeating W.
            raise RouteLost(f"Quest crossing needs a fresh view ({reason})")
        if reason == "lost translation":
            if not model_clear:
                return False
            raise RouteLost("Quest waypoint unverified")
        raise RuntimeError("Quest waypoint unverified")
    logger.info("Quest reached waypoint")
    return True


def _landing_adjustment(grid, original, fresh, heading):
    if fresh is None or math.dist(original, fresh.end) > 1.0:
        return None
    angle = delta(heading+fresh.bearing)
    if 4 <= abs(angle) <= 14 and grid.clear_segment(fresh.end):
        return angle


def navigate_passage(game, caption, distance, model, deadline):
    """Choose a landing, align at rest, then require a fresh safe corridor.

    Return False only when no mapped detour was found and no input was
    issued. Never fall through to old steering mid-crossing.
    """
    grid = LocalMap()
    patrols = Patrols()
    history = deque(maxlen=3)
    turned = corrected = False
    first = game.clock()
    aligned = clear_since = lost_since = None
    anchor = None
    observations = 0
    warned = False
    report = first
    previous = None
    goal = distance/12
    from_grass = None
    logger.info("Quest mapping passage")
    # Allow a full patrol cycle on busy crossings without pivoting.
    while game.clock() < min(deadline, first+48):
        frame = _frame(game, caption)
        if frame is None:
            return True
        stamp = game.clock()
        heading = read.heading(frame)
        if heading is None:
            raise RuntimeError("Quest arrow lost")
        votes = segment(frame)
        grid.integrate(votes, heading, stamp)
        if from_grass is None:
            from_grass = _grass(votes) > .68
        patrols.observe(frame, heading, stamp)
        if aligned is None:
            plan = grid.crossing(goal) if from_grass else grid.plan(goal, survey=True)
            if not from_grass and plan is not None and abs(delta(heading+plan.bearing)) < 26:
                # Prefer staying on the current bearing when it reaches
                # the same broad landing without a longer crossing.
                c, s = rotation(heading)
                length = math.hypot(*plan.end)
                straight = (-s*length, c*length)
                if grid.clear_segment(straight) and all(
                        grid.clear_segment(((1-t)*plan.end[0]+t*straight[0],
                                            (1-t)*plan.end[1]+t*straight[1]))
                        for t in (.25, .5, .75)):
                    plan = Plan((straight,), plan.exposure)
            if plan is not None and not grid.clear_segment(plan.end):
                plan = None if from_grass else grid.plan(goal)
            if not from_grass and (plan is None or plan.exposure < .30):
                # The cheapest refuge may be the very path we're standing
                # on. Search for a separate landing before declaring a stall.
                plan = grid.crossing(goal, onto_grass=True)
        if plan is None or plan.exposure < .30 or math.hypot(*plan.end) > 3.75:
            vision.report(frame, "Finding landing", heading)
            clear_since = None
            observations = 0
            history.clear()
            if from_grass and not turned and stamp-first > 3:
                # Street coverage by itself is never a reason to turn.
                # Connected refuge was evaluated before this survey.
                break
            if not turned and stamp-first > 6:
                return False
            if turned and stamp-first > 6 and aligned is None:
                break
            continue
        angle = delta(heading+plan.bearing)
        if aligned is None:
            vision.report(frame, "Checking crossing", heading, angle, patrols=patrols, end=plan.end)
            history.append(plan)
            if len(history) < 3 or max(math.dist(p.end, plan.end) for p in history) > .45:
                continue
            logger.info("Passage candidate=%s correction=%.1f exposure=%.2f",
                        np.round(plan.end, 2), angle, plan.exposure)
            if abs(angle) > 65:
                if turned:
                    break
                return False
            if abs(angle) > 3:
                game.hold("d" if angle > 0 else "a", abs(angle)/145)
                turned = True
                game.wait(.33)
            aligned = plan.end
            history.clear()
            continue
        target = grid.aligned_landing(aligned, heading)
        if stamp-report > 1.5:
            margin = None if target is None else round(_entry_margin(patrols, target, game.clock()), 2)
            logger.info("Passage heading=%.1f error=%.1f landing=%s tracks=%d entry_margin=%s",
                        heading, angle, target is not None, len(patrols.tracks), margin)
            report = stamp
        if abs(angle) > 12 or target is None:
            vision.report(frame, "Rechecking landing", heading, angle, patrols=patrols, end=target)
            if lost_since is None:
                lost_since = stamp
            elif not turned and stamp-lost_since > .8:
                # Replan if the deadband swallowed a necessary correction.
                aligned = None
                lost_since = None
                history.clear()
            elif turned and from_grass and not corrected and .6 < stamp-lost_since < 4.0:
                # The turn revealed the landing behind the avatar or a
                # blocked approach. Allow one small adjustment at rest
                # after a consistent fresh survey. Never pivot in transit.
                fresh = grid.crossing(goal)
                adjust = _landing_adjustment(grid, aligned, fresh, heading)
                if adjust is None:
                    history.clear()
                else:
                    history.append(fresh)
                    if len(history) == 3 and all(math.dist(q.end, fresh.end) < .30 for q in history):
                        logger.info("Passage refining landing correction=%.1f", adjust)
                        game.hold("d" if adjust > 0 else "a", abs(adjust)/145)
                        game.wait(.33)
                        corrected = True
                        plan = fresh
                        aligned = plan.end
                        lost_since = None
                        previous = None
            elif (from_grass and stamp-lost_since > 1 and _grass_flank(votes, heading)
                  and not _near_patrol(frame)):
                # The distant landing vanished after the turn. Reposition
                # only inside the grass and discard the whole crossing plan.
                return follow_refuge(game, caption, frame, deadline, detour=False)
            elif stamp-lost_since > 3:
                break
            clear_since = None
            observations = 0
            continue
        lost_since = None
        history.clear()
        margin = _entry_margin(patrols, target, game.clock())
        # Moving silhouettes without a legible rank also interrupt
        # observation. Restrict this check to the intended passage.
        view = cv.resize(frame[390:935, 1200:2240], (130, 68), interpolation=cv.INTER_AREA)
        view = cv.cvtColor(view, cv.COLOR_BGR2GRAY)
        view[16:, 48:82] = 0
        motion = previous is None or np.mean(cv.absdiff(previous, view) > 28) > .024
        previous = view
        # Apply the same obstruction veto while standing on the edge
        # that we will use on the first moving frame.
        obstacles = _obstructions(votes)
        stale = game.clock()-stamp > .42
        if motion or obstacles or margin <= 0 or stale:
            if stale:
                reason = "Refreshing view"
            elif margin <= 0:
                reason = "Patrol in crossing"
            else:
                reason = "Terrain blocked" if obstacles else "Motion ahead"
            vision.report(frame, reason, heading, patrols=patrols, end=target, obstacles=obstacles)
            if not warned:
                logger.info("Quest waiting for gap")
                warned = True
            clear_since = None
            observations = 0
            continue
        vision.report(frame, "Checking gap", heading, angle, patrols=patrols, end=target)
        if clear_since is None or math.dist(anchor, target) > .35:
            clear_since, anchor, observations = stamp, target, 0
        observations += 1
        if observations < 4 or stamp-clear_since < 1.1:
            continue
        # Independent depth check before committing. Refresh the rank
        # observations after inference so a stale estimate cannot launch.
        scene = model(frame)
        if not scene.clearance or scene.tight_side or scene.turn:
            vision.report(frame, "Depth blocked", heading, patrols=patrols, end=target)
            clear_since = None
            continue
        frame = _frame(game, caption)
        if frame is None:
            return True
        now = game.clock()
        bearing = read.heading(frame)
        if bearing is None or abs(delta(bearing-heading)) > 4:
            raise RuntimeError("Quest arrow lost")
        patrols.observe(frame, heading, now)
        if (_obstructed(segment(frame)) or now-stamp > .75
                or _entry_margin(patrols, target, game.clock()) <= 0
                or game.clock()+4 > deadline):
            clear_since = None
            continue
        if _move(game, caption, frame, heading, target, patrols, deadline) is False:
            # Recover from camera zoom only after a full stop. Require
            # a new close landing, depth reading and patrol check. A
            # hazard stop never enters this branch.
            for _ in range(3):
                game.wait(.16)
                check = _frame(game, caption)
                if check is None:
                    return True
                if game.clock()+4 < deadline and finish_crossing(game, caption, check, model, deadline):
                    return True
            raise RouteLost("Quest waypoint unverified")
        _face_goal(game, caption)
        return True
    if from_grass or turned or aligned is not None:
        raise RouteLost("Quest passage blocked")
    return False
