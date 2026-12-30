"""Travel across a break in a tracked boundary using a local terrain map."""
import math
from collections import deque
from contextlib import ExitStack

import cv2 as cv
import numpy as np

from src.navigation.engine import delta
from src.navigation.local_map import FEET, FOCAL, HORIZON, LocalMap, Patrols, Plan, rotation
from src.navigation.terrain import GRASS, PATH, BLOCKED, STREET, segment
from src.utils import quest_reader as read, combat_reader as combat
from src.utils.logger import logger


def _frame(game, caption):
    frame = game.frame()
    if read.prompt_open(frame):
        return None
    if (read.dialogue_open(frame) or combat.choosing(frame)
            or not read.same_caption(caption, read.caption(frame))):
        raise RuntimeError("Quest navigation test interrupted")
    return frame


class Travel:
    """Measure translation from ground features during a straight approach."""
    def __init__(self, frame):
        self.last = self.crop(frame)

    @staticmethod
    def crop(frame):
        return cv.cvtColor(cv.resize(frame[600:1152, 520:2920], (600, 138),
                                     interpolation=cv.INTER_AREA), cv.COLOR_BGR2GRAY)

    def advance(self, frame):
        old, self.last = self.last, self.crop(frame)
        mask = np.zeros_like(old)
        mask[8:112, 70:255] = mask[8:112, 345:530] = 255
        points = cv.goodFeaturesToTrack(old, 140, .012, 7, mask=mask)
        if points is None or len(points) < 12:
            return None
        new, ok, error = cv.calcOpticalFlowPyrLK(old, self.last, points, None,
                                                 winSize=(19, 19), maxLevel=3)
        use = ((ok[:, 0] > 0) & (error[:, 0] < 27) & (new[:, 0, 1] < 135)
               & (new[:, 0, 1] >= 0))
        if use.sum() < 10:
            return None
        before = 600 + points[use, 0, 1]*4
        after = 600 + new[use, 0, 1]*4
        # Camera pitch changes at takeoff. Horizontal expansion around
        # the vanishing point is less sensitive than ground row shift.
        x0 = points[use, 0, 0]-300
        x1 = new[use, 0, 0]-300
        k = (FEET-HORIZON)/(before-HORIZON)
        expansion = k*(1-x0/np.where(abs(x1) > 12, x1, 1))
        left, right = expansion[x0 < -40], expansion[x0 > 40]
        if min(len(left), len(right)) >= 4:
            a, b = float(np.median(left)), float(np.median(right))
            if abs(a-b) < .13 and -.04 <= (a+b)/2 <= .55:
                return max(0., (a+b)/2)
        steps = k - (FEET-HORIZON)/(after-HORIZON)
        step = float(np.median(steps))
        if np.mean(abs(steps-step) < .09) >= .55 and -.04 <= step <= .55:
            return max(step, 0.)


def floor_support(votes):
    # Both sides of the feet, excluding the wizard and quest arrow.
    floor = votes[:, :, PATH] + votes[:, :, GRASS]
    return min(float(floor[120:138, x:x+18].mean()) for x in (179, 232))


def _grass(votes):
    return min(float(votes[120:138, x:x+18, GRASS].mean()) for x in (179, 232))


def follow_refuge(game, caption, frame, deadline):
    """Use broad protected ground up to its lip before looking across."""
    if _grass(segment(frame)) < .76:
        return False
    game.wait(.10)
    frame = _frame(game, caption)
    if frame is None or _grass(segment(frame)) < .76:
        return False
    angle = read.heading(frame)
    if angle is None:
        raise RuntimeError("Quest arrow lost")
    # Preserve a view across a lane when already at the lip.
    near = segment(frame)
    if (abs(angle) < 80 and near[80:102, 165:264, STREET].mean() > .42
            and near[54:78, :, PATH].mean() > .04):
        return True
    if abs(angle) > 12:
        game.hold("d" if angle > 0 else "a", min(1.15, abs(angle)/145))
        game.wait(.35)
    logger.info("Quest following refuge")
    start = game.clock()
    walking = False
    with ExitStack() as keys:
        while game.clock() < min(start+4, deadline):
            frame = _frame(game, caption)
            if frame is None:
                return True
            heading = read.heading(frame)
            if heading is None or abs(heading) > 25:
                break
            votes = segment(frame)
            # Short, frequently refreshed lookahead. Keep both feet and
            # the ground ahead inside the same contiguous grass patch.
            support = min(float(votes[y:y+8, x:x+14, GRASS].mean())
                          for y in (94, 102, 110, 118) for x in (184, 232))
            if _grass(votes) < .6 or support < .57:
                logger.info("Passage refuge edge support=%.2f", support)
                break
            if any(abs(x-1720) < 600 and y+12*label.shape[0] > 770
                   for x, y, label in combat._ranked(frame, wide=True)):
                break
            if not walking:
                keys.enter_context(game.pressed("w"))
                walking = True
            game.wait(.02)
    return True


def _free(patrols, start, end, now):
    # Resolve different plausible movement speeds. A missed frame,
    # disappearing label or uncertain first sighting cannot grant a gap.
    return min(patrols.margin(start, end, now, speed) for speed in (.72, 1., 1.4))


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


def lane_steering(votes):
    centers = [path_center(votes, y) for y in (125, 104, 88)]
    if any(v is None for v in centers):
        return None
    near, mid, far = centers
    if abs(near) > 50 or abs(mid-near) > 48 or abs(far-mid) > 48:
        return None
    return float(np.clip(.20*mid+.46*far, -21, 21))


def pass_speaker(game, frame, objective, distance, deadline):
    """Walk past a positively identified different NPC without interacting."""
    if combat.any_rank(frame) or not 4 < distance < 32:
        return False
    name = read.other_talk_prompt(frame, objective)
    if not name:
        return False
    offset = read.speaker_offset(frame, objective)
    logger.info("Navigation target offset=%s", offset)
    if offset is None:
        return False
    # At close range the translucent arrow can disappear under a robe.
    # Steer by the target label only above a verified patch of path.
    angle = math.degrees(math.atan2(offset, FOCAL))
    x = 215+int(math.copysign(max(25, round(abs(offset)/8)), offset))
    votes = segment(frame)
    if votes[94:114, x-8:x+8, PATH].mean() < .52:
        return False
    check = game.frame()
    again = read.speaker_offset(check, objective)
    if (again is None or abs(again-offset) > 45 or read.other_talk_prompt(check, objective) != name
            or combat.any_rank(check)):
        return False
    logger.info("Quest passing unrelated speaker")
    if abs(angle) > 7:
        game.hold("d" if angle > 0 else "a", abs(angle)/145)
        game.wait(.25)
    check = game.frame()
    if not read.prompt_open(check) or combat.any_rank(check):
        return False
    end = min(deadline, game.clock()+min(.55, (distance-2)/16))
    with game.pressed("w"):
        while game.clock() < end:
            check = game.frame()
            if not read.prompt_open(check) or combat.any_rank(check):
                break
            game.wait(.03)
    game.wait(.25)
    return True


def around_corner(game, caption, frame, distance, model, deadline):
    """Clear a near wall end on the visible path before facing the marker."""
    angle = read.heading(frame)
    if (angle is None or not 35 < abs(angle) < 95 or combat.any_rank(frame)
            or game.clock()+2 > deadline):
        return False
    sign = 1 if angle > 0 else -1
    for i in range(2):
        if i:
            frame = _frame(game, caption)
            if frame is None:
                return True
        if combat.any_rank(frame):
            return False
        votes = segment(frame)
        wall, paving = (votes[106:129, x:x+22] for x in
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
        while game.clock()-start < min(.49, (distance-6)/16):
            check = _frame(game, caption)
            if check is None or combat.any_rank(check):
                return True
            game.wait(.03)
    game.wait(.24)
    _face_goal(game, caption)
    return True


def follow_path(game, caption, frame, distance, deadline):
    """Follow a contiguous path without releasing forward at gentle bends."""
    angle = read.heading(frame)
    votes = segment(frame)
    steer = lane_steering(votes)
    if angle is not None and steer is None and 24 < abs(angle) < 90:
        # Arriving at the inside corner, the next span may be nearly
        # perpendicular to our view. Turn once on confirmed paving.
        remaining = path_ahead(votes)
        if floor_support(votes) >= .55 or (remaining is not None and remaining < .30):
            _face_goal(game, caption)
            return True
    if angle is None or steer is None or abs(delta(angle-steer)) > 62:
        return False
    started = game.clock()
    last = started
    pending = 0.
    logger.info("Quest following mapped path")
    with ExitStack() as keys:
        walking = False
        while game.clock() < min(deadline, started+min(7., (distance-10)/16)):
            frame = _frame(game, caption)
            if frame is None:
                return True
            now = game.clock()
            angle = read.heading(frame)
            steer = lane_steering(segment(frame))
            if (angle is None or steer is None or abs(delta(angle-steer)) > 70
                    or now-last > .5):
                break
            if any(abs(x-1720) < 620 and y+12*label.shape[0] > 775
                   for x, y, label in combat._ranked(frame, wide=True)):
                break
            logger.info("Passage lane heading=%.1f steer=%.1f", angle, steer)
            if not walking:
                keys.enter_context(game.pressed("w"))
                walking = True
            # The camera lags keyboard yaw by about one observation.
            # Deduct the pending correction before issuing another.
            correction = float(np.clip(.55*(steer-pending), -10., 10.))
            pending = 0.
            if abs(correction) > 3:
                game.hold("d" if correction > 0 else "a", abs(correction)/145)
                pending = correction
            last = now
            game.wait(.04)
    if walking:
        game.wait(.22)
    return walking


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


def _face_goal(game, caption):
    frame = _frame(game, caption)
    if frame is not None:
        angle = read.heading(frame)
        if angle is not None and abs(angle) > 14:
            game.hold("d" if angle > 0 else "a", min(.6, abs(angle)/145))
            game.wait(.32)


def finish_crossing(game, caption, frame, model, deadline):
    """Resume a visible, close landing after a stop in open ground."""
    votes = segment(frame)
    remaining = path_ahead(votes)
    if remaining is None or not .3 < remaining < 1.5 or floor_support(votes) > .35:
        return False
    scene = model(frame)
    if not scene.clearance or scene.turn or scene.tight_side:
        return False
    patrols = Patrols()
    for _ in range(4):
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
        if _free(patrols, (0., 0.), target, game.clock()) <= .06:
            return False
        game.wait(.09)
    _move(game, caption, frame, heading, target, patrols, deadline, model_clear=True)
    _face_goal(game, caption)
    return True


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
            logger.info("Passage motion=%.2f length=%.2f support=%.2f margin=%.2f",
                        travel, length, support, clearance)
            departed |= support < .42
            if departed and support >= .64 and travel > .25:
                reason = "landed"
                break
            if clearance <= 0 or game.clock()-stamp > .45:
                reason = "patrol or stale"
                break
            nearby = path_ahead(votes)
            if (gaps >= 3 or travel > length+.18) and (nearby is None or nearby >= 1.5):
                reason = "lost translation"
                break
            if (max(votes[95:118, x:x+14, BLOCKED].mean() for x in (185, 232)) > .52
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
        if reason == "lost translation" and not model_clear:
            return False
        raise RuntimeError("Quest waypoint unverified")
    logger.info("Quest reached waypoint")
    return True


def navigate_passage(game, caption, distance, model, deadline):
    """Choose a landing, face it once, then require a fresh safe corridor.

    Return False only when no mapped detour was found and no input was
    issued. Never fall through to old steering mid-crossing.
    """
    grid = LocalMap()
    patrols = Patrols()
    history = deque(maxlen=3)
    turned = False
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
        if plan is None or plan.exposure < .30 or math.hypot(*plan.end) > 3.75:
            clear_since = None
            observations = 0
            history.clear()
            if from_grass and not turned and stamp-first > 1.1:
                # Face the visible break once. Never rotate alternately
                # looking for a curb while already on a grass island.
                a, b = (votes[72:108, x:x+106, STREET].mean() for x in (65, 259))
                if (abs(heading) < 40 and votes[54:78, :, PATH].mean() < .1
                        and max(a, b) > .26 and abs(a-b) > .18):
                    game.hold("a" if a > b else "d", .41)
                    game.wait(.35)
                    turned = True
                    continue
                break
            if not turned and stamp-first > 6:
                return False
            if turned and stamp-first > 6 and aligned is None:
                break
            continue
        angle = delta(heading+plan.bearing)
        if aligned is None:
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
            continue
        c, s = rotation(heading)
        # Keep the same waypoint during the wait. Search only along the
        # actual heading within the landing previously chosen by A*.
        length = math.hypot(*aligned)
        target = next(((-s*d, c*d) for d in length+np.array([0., -.1, .1, -.2, .2, .3])
                       if math.dist(aligned, (-s*d, c*d)) < .55
                       and grid.clear_segment((-s*d, c*d))), None)
        if stamp-report > 1.5:
            margin = None if target is None else round(_free(patrols, (0., 0.), target, game.clock()), 2)
            logger.info("Passage heading=%.1f error=%.1f landing=%s tracks=%d margin=%s",
                        heading, angle, target is not None, len(patrols.tracks), margin)
            report = stamp
        if abs(angle) > 12 or target is None:
            if lost_since is None:
                lost_since = stamp
            elif not turned and stamp-lost_since > .8:
                # Replan if the deadband swallowed a necessary correction.
                aligned = None
                lost_since = None
                history.clear()
            elif stamp-lost_since > 3:
                break
            clear_since = None
            observations = 0
            continue
        lost_since = None
        margin = _free(patrols, (0., 0.), target, game.clock())
        # Moving silhouettes without a legible rank also interrupt
        # observation. Restrict this check to the intended passage.
        view = cv.resize(frame[390:935, 1200:2240], (130, 68), interpolation=cv.INTER_AREA)
        view = cv.cvtColor(view, cv.COLOR_BGR2GRAY)
        view[16:, 48:82] = 0
        motion = previous is None or np.mean(cv.absdiff(previous, view) > 28) > .024
        previous = view
        if motion or margin <= .06 or game.clock()-stamp > .42:
            if not warned:
                logger.info("Quest waiting for gap")
                warned = True
            clear_since = None
            observations = 0
            continue
        if clear_since is None or math.dist(anchor, target) > .35:
            clear_since, anchor, observations = stamp, target, 0
        observations += 1
        if observations < 4 or stamp-clear_since < 1.1:
            continue
        # Independent depth check before committing. Refresh the rank
        # observations after inference so a stale estimate cannot launch.
        scene = model(frame)
        if not scene.clearance or scene.tight_side or scene.turn:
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
        if (now-stamp > .75 or _free(patrols, (0., 0.), target, game.clock()) <= .06
                or game.clock()+4 > deadline):
            clear_since = None
            continue
        if _move(game, caption, frame, heading, target, patrols, deadline) is False:
            # Recover from camera zoom only after a full stop. Require
            # a new close landing, depth reading and patrol check. A
            # hazard stop never enters this branch.
            check = _frame(game, caption)
            if check is None:
                return True
            if game.clock()+4 < deadline and finish_crossing(game, caption, check, model, deadline):
                return True
            raise RuntimeError("Quest waypoint unverified")
        _face_goal(game, caption)
        return True
    if from_grass or turned or aligned is not None:
        raise RuntimeError("Quest passage blocked")
    return False
