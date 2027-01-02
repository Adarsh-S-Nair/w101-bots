"""Follow successive Quest Helper objectives with continuous guarded steering."""
from concurrent.futures import ThreadPoolExecutor

import cv2

from src import quest_vision as vision
from src.automation.quest_preparation import intercept, prepare
from src.automation.quest_realms import choose_realm
from src.encounters import encounter
from src.core.action_result import ActionResult
from src.core.automation_base import AutomationBase
from src.navigation import NavigationGame
from src.navigation.quest_route import Pursuit, Route
from src.navigation.arrow import ArrowRoute
from src.navigation.engine import delta
from src.navigation.ground import DepthModel, GroundRoute, load_model
from src.navigation.passage import (
    RouteLost, approach_marked_speaker, around_corner, face_start, finish_crossing,
    follow_path, follow_refuge, follow_shelter,
    inspect_flank, navigate_passage, on_bend, pass_speaker, rejoin_path,
)
from src.navigation.terrain import MODEL as TERRAIN_MODEL
from src.quest_combat import ATTACKS
from src.utils import combat_reader as combat
from src.utils import pve_reader, quest_reader as read
from src.utils.garden_reentry import spellbook_scale
from src.utils.garden_cursor import InputStop
from src.utils.local_ocr import OcrUnavailable
from src.utils.logger import logger


class QuestGame(NavigationGame):
    owns_captures = True
    allowed_keys = ("c", "p", "q", "a", "d", "w", "x", " ")

    def frame(self):
        # Desktop screenshots can include our translucent route overlay.
        # Read the game's own client surface between the same input guards.
        from src.utils.game_capture import capture_client
        self.wait(0)
        pixels = capture_client(self.window, (0, 0, *self.area[2:]))
        self.wait(0)
        return pixels.copy()

    def tap(self, key):
        self.hold(key, .045 if key == " " else .065)
        self.wait(.13 if key == " " else .55)

    def combat_click(self, point, verify, *, deck=False):
        import pyautogui
        import win32gui
        target = self.area[0]+point[0], self.area[1]+point[1]
        # On multi-monitor desktops the initial pointer can be outside
        # the client. Enter at a neutral point in one guarded move so no
        # intermediate sample lands on another window. Never click there.
        left, top, width, height = self.area
        x, y = win32gui.GetCursorPos()
        if not (left <= x < left+width and top <= y < top+height):
            self.move((left+width//2, top+310), seconds=0)
        self.move(target, seconds=.055 if deck else .16)
        if not verify(self.frame()) or win32gui.WindowFromPoint(target) != self.window:
            raise RuntimeError("Quest deck changed" if deck else "Quest combat changed")
        self.wait(0)
        pyautogui.click(_pause=False)
        if not deck:
            self.move((self.area[0]+1720, self.area[1]+310), seconds=.15)

    def enable(self):
        import pyautogui
        import win32api
        import win32con
        if any(win32api.GetAsyncKeyState(k) & 0x8000 for k in (
                win32con.VK_CONTROL, win32con.VK_MENU, win32con.VK_SHIFT,
                win32con.VK_LWIN, win32con.VK_RWIN, ord("T"))):
            raise RuntimeError("Release the keyboard and retry.")
        self.wait(0)
        pyautogui.hotkey("ctrl", "t", _pause=False)
        self.wait(.6)

    def idle_after_failure(self):
        """One guarded Ctrl+D after the route has fully released its keys."""
        import win32api
        from src.launcher_exit import _press
        if self._forward:
            return
        for delay in (.12, .18):
            self.wait(delay)
            # Passive interaction scrolls (including reagents) do not consume
            # Ctrl+D. Still require a world view with no combat or open book.
            if not _can_exit(self.frame(), allow_prompt=True):
                return
        if any(win32api.GetAsyncKeyState(ord(k)) & 0x8000 for k in "WASD"):
            return
        _press(self, "D", ctrl=True)
        logger.info("Quest failed in world, sent Ctrl+D")

    def realms(self):
        from src.launcher_exit import _press
        _press(self, "M", ctrl=True)
        self.wait(.6)

    def select(self, card):
        import pyautogui
        import win32gui
        target = self.area[0] + card.x, self.area[1] + card.y + 140
        self.move(target, seconds=.2)
        self.wait(.15)
        if read.journal(self.frame()) != card or win32gui.WindowFromPoint(target) != self.window:
            raise RuntimeError("Quest journal changed")
        self.wait(0)
        pyautogui.click(_pause=False)
        self.wait(.5)
        self.move((self.area[0]+1710, self.area[1]+715), seconds=.15)
        self.wait(.25)


def _world(frame):
    return (frame.shape[:2] in ((1440, 3439), (1440, 3440)) and
            spellbook_scale(frame[1190:, 3160:]) is not None and not read.journal_open(frame))


def _start(game):
    frame = game.frame()
    if read.dialogue_open(frame):
        return frame
    if pve_reader.deck_open(frame):
        game.tap("p")
        frame = game.frame()
        if pve_reader.deck_open(frame):
            raise RuntimeError("Quest deck changed")
    elif pve_reader.book_open(frame):
        game.tap("c")
        frame = game.frame()
        if pve_reader.book_open(frame):
            raise RuntimeError("Quest world unavailable")
    if read.journal_open(frame):
        game.tap("q")
        frame = game.frame()
    # Leave a visible objective alone. Don't toggle the helper just because
    # OCR failed or the arrow was briefly covered.
    for attempt in range(3):
        if attempt:
            game.wait(.25)
            frame = game.frame()
        if not _world(frame):
            raise RuntimeError("Quest world unavailable")
        if cv2.countNonZero(read.caption(frame)) > 150 or read.heading(frame) is not None:
            return frame

    logger.info("Quest journal check")
    game.tap("q")
    page = game.frame()
    card = read.journal(page)
    if not card:
        if read.journal_open(page):
            game.tap("q")
        raise RuntimeError("Quest card unverified")
    if not card.tracked:
        game.select(card)
    if read.journal(game.frame()) != read.Card(card.kind, card.x, card.y, True):
        raise RuntimeError("Quest tracking unverified")
    game.tap("q")
    frame = game.frame()
    if not _world(frame):
        raise RuntimeError("Quest world unavailable")
    if cv2.countNonZero(read.caption(frame)) <= 150 and read.heading(frame) is None:
        logger.info("Quest helper enable")
        game.enable()
        frame = game.frame()
    return frame


MOVING_TURN_LIMIT = 45
PURSUIT_WIDTH = 850


def _patrol_edge(frame, close):
    edge = read.travel_edge(frame)
    if edge is None or abs(edge) >= 160:
        return edge
    # Zero is a valid steering correction on a straight sidewalk. Confirm
    # it independently at the feet before walking past a distant nameplate.
    if not close and read.sidewalk_underfoot(frame, edge):
        return edge


def _walk(game, caption, distance, deadline, *, leaving_prompt=False, tracker=None, route=None, stand_off=0,
          prompt_title=None):
    """Keep forward held through cleared bends. Check the HUD while OCR runs."""
    start = game.clock()
    # Close in on foot at roughly ten units per second. Leave a little
    # braking room for the next capture, especially after a slow OCR read.
    def approach_limit(sampled, remaining):
        if stand_off:
            # Slow down before the reserved zone. Renew only on fresh
            # measurements, leaving room for one depth inference.
            if remaining is None or remaining <= stand_off:
                return sampled
            return sampled + (remaining-stand_off+2)/16
        if remaining is None:
            return sampled + .15
        return sampled + max(0, remaining-3) * (.08 if remaining <= 6 else .1)

    # Run nameplate OCR alongside distance OCR. A patrol appearing ahead
    # can take over steering without a key-up and a second stationary scan.
    hunting = not leaving_prompt and tracker is not None
    blocked = hunting and tracker.blocked
    scan = None
    next_scan = start
    end = min(deadline, approach_limit(start, distance))
    last_steer = start - 1
    best = distance
    route = route or Route()
    arrow = isinstance(route, ArrowRoute)
    missed_distance = False
    progress = start
    pending = None
    # Key-up must precede waiting for a slow OCR process on every exit path.
    with ThreadPoolExecutor(max_workers=2 if hunting else 1) as pool, game.pressed("w"):
        # Begin the turn together with forward motion instead of
        # spending the first inference interval going straight.
        bend = getattr(route, "bend", 0)
        if abs(bend) > 5 and end-start > .30 and distance and distance > 6:
            game.hold("d" if bend > 0 else "a", route.pulse(bend) if arrow else .8*abs(bend)/150)
            route.samples.clear()
            last_steer = game.clock()
        while game.clock() < end:
            game.wait(min(.04, max(0, end-game.clock())))
            if game.clock() >= end:
                break
            frame = game.frame()
            if not _world(frame) or read.dialogue_open(frame) or (hunting and combat.choosing(frame)):
                break
            # An unrelated prompt may linger as we leave the previous NPC.
            if read.prompt_open(frame) != leaving_prompt or not read.same_caption(caption, read.caption(frame)):
                break
            # Never wait for prompt OCR while W is down.
            if prompt_title is not None and read.prompt_title_ink(frame) != prompt_title:
                break
            if hunting:
                now = game.clock()
                if scan is not None and scan.done():
                    target = scan.result()
                    blocked = tracker.blocked
                    scan = None
                    if target is not None and now-scanned_at < .45:
                        confirmed = tracker.confirm(frame, target)
                        if confirmed is not None:
                            if abs(confirmed-frame.shape[1]//2) <= PURSUIT_WIDTH:
                                logger.info(f"Quest approaching {tracker.enemy.name}")
                                _pursue(game, caption, confirmed, pool, deadline, now, tracker)
                            return confirmed
                        break
                if scan is None and now >= next_scan and end-now > .2:
                    scanned_at = now
                    next_scan = now + .15
                    scan = pool.submit(tracker.locate, frame)
            if arrow:
                route.update_detour(game.clock())
            angle = read.heading(frame)
            if angle is None or abs(angle) > getattr(route, "heading_limit", MOVING_TURN_LIMIT):
                break

            now = game.clock()
            if pending is not None and pending.done():
                remaining = pending.result()
                pending = None
                if stand_off:
                    # A blurred digit during a turn doesn't renew the walking
                    # window. Allow one miss far from the destination while
                    # the arrow, caption and collision checks are still live.
                    if remaining is None:
                        if not arrow or missed_distance or best <= stand_off+12:
                            break
                        missed_distance = True
                    elif remaining <= stand_off:
                        break
                    else:
                        missed_distance = False
                        game.progress(remaining)
                if remaining is not None:
                    limit = approach_limit(sampled, remaining)
                    if best is None or remaining < best:
                        # Renew the walking window only on measured progress.
                        # Slow stretches no longer force a stop at the old ETA.
                        end = min(deadline, limit)
                        best, progress = remaining, now
                    elif remaining > best + (6 if arrow and (route.detour or route.on_bend) else 3):
                        break
            # Lateral clearance can briefly leave the quest distance flat.
            # Keep all scene, collision and deadline checks active.
            if now >= end or now-progress >= (2.6 if arrow and (route.detour or route.on_bend) else 1.25):
                break
            if pending is None and end-now > .24:
                sampled = now
                pending = pool.submit(read.distance, frame)
            if (arrow or route.edge_only or not leaving_prompt) and (
                    best is None or best > 6 or blocked or arrow):
                if hunting and best is not None and best <= 13:
                    break
                # Check the actual corridor on every frame, even while
                # name OCR is pending or steering is on cooldown.
                if arrow and best is not None:
                    route.approaching = best <= 15
                angle = route.steer(frame, now, angle, hunt_distance=best if hunting else None)
                if angle is None or (arrow and game.clock()-now > .4):
                    break
                if getattr(route, "probe", False) or (blocked and not route.bypass):
                    break
            cooldown = .08 if arrow and (abs(angle) > 28 or route.patrols.tracks) else .25
            if abs(angle) > (5 if route.strip else 8) and now-last_steer >= cooldown and end-now > .15:
                gain = .80 if getattr(route, "bend", 0) else .60 if route.strip else .75
                pulse = route.pulse(angle) if arrow else min(.15, gain*abs(angle)/150)
                game.hold("d" if angle > 0 else "a", pulse)
                route.samples.clear()
                last_steer = game.clock()


def _same_page(previous, current):
    return (previous is not None and current is not None and previous.shape == current.shape and
            cv2.countNonZero(cv2.absdiff(previous, current)) < 120)


def _conversation(game, speaker=None):
    """Advance each confirmed page once, including an already-open conversation."""
    logger.info("Quest reading dialogue")
    previous = None
    returned = 0
    pages = 0
    labels = {}
    last_page = game.clock()
    # A zone change after Accept can take longer than a normal page turn.
    while game.clock() - last_page < 60:
        frame = game.frame()
        opened = read.dialogue_open(frame)
        if (previous is None or opened) and game.clock() - last_page >= 8:
            break
        if not opened:
            if previous is not None and _world(frame) and cv2.countNonZero(read.caption(frame)) > 150:
                returned += 1
                if returned >= 3:
                    logger.info("Quest dialogue complete")
                    return
            else:
                returned = 0
            game.wait(.08 if previous is not None else .2)
            continue
        returned = 0
        ink = read.dialogue_ink(frame)
        if ink is None or _same_page(previous, ink):
            game.wait(.07)
            continue
        if not read.dialogue_action(frame, speaker if previous is None else None, labels):
            game.wait(.2)
            continue
        # Keep two captures distinct even on an OCR cache hit.
        game.wait(.04)
        # A page transition or delayed game response must not consume another
        # Space. Compare the text and button again after recognition.
        if not _same_page(ink, read.dialogue_ink(game.frame())):
            game.wait(.15)
            continue
        if pages >= 60:
            break
        game.tap(" ")
        previous = ink
        pages += 1
        last_page = game.clock()
    raise RuntimeError("Quest dialogue unverified")


def _talk(game, frame, objective, speaker):
    distance = read.distance(frame)
    angle = read.heading(frame)
    # Already in interaction range. Take just one final approach when facing
    # the target. The arrow can vanish completely at the wizard's feet.
    if distance is not None and 2 < distance <= 6 and angle is not None and abs(angle) <= 20:
        game.hold("w", .09 * (distance-2))
        game.wait(.2)
    fresh = game.frame()
    if (not _world(fresh) or read.objective(read.caption(fresh)) != objective or
            read.talk_target(fresh, objective) != speaker):
        raise RuntimeError("Quest talk unverified")
    if getattr(game, "recent_battle", None):
        prepare(game, objective, at_npc=True)
        fresh = game.frame()
        if (not _world(fresh) or read.objective(read.caption(fresh)) != objective or
                read.talk_target(fresh, objective) != speaker):
            raise RuntimeError("Quest talk unverified")
    logger.info("Quest starting dialogue")
    game.tap("x")
    _conversation(game, speaker)


def _confirmed_attack(game, frame, battle):
    """Require two matching reads, allowing the deal and countdown to settle."""
    # Capture and input stay on this thread. Only immutable frame reads overlap.
    with ThreadPoolExecutor(max_workers=4) as pool:
        return _read_attack(game, frame, battle, pool)


def _read_attack(game, frame, battle, pool):
    images = battle.images if battle else None
    previous = None
    failure = "Quest combat unverified"
    deadline = game.clock() + 9
    for attempt in range(6):
        if attempt:
            game.wait(.15)
            frame = game.frame()
        if not combat.choosing(frame) or game.clock() >= deadline:
            break
        counts_read = (pool.submit(combat.counter, frame, previous[1].centers)
                       if battle and previous and combat.centers(frame) == previous[1].centers else None)
        turn = combat.read_turn(frame, images, previous=previous, pool=pool,
                                expected=battle.enemy if battle else None)
        if not turn:
            # Check for a different patrol only on a failed opening read.
            # Re-read the replacement twice before allowing any clicks.
            if battle and not previous and attempt < 2:
                alternate = intercept(battle, frame)
                if alternate:
                    game.battle = battle = alternate
            previous = None
            failure = "Quest combat unverified"
            continue
        move = turn.plan(battle)
        if not move:
            previous = None
            failure = "Quest no attack"
            continue
        stable = previous is not None and previous[1] == turn
        previous = (frame, turn)
        if not stable:
            failure = "Quest combat unstable"
            continue
        if battle:
            counts = counts_read.result() if counts_read else combat.counter(frame, turn.centers)
            if not counts and battle.require_counter:
                failure = "Quest combat unverified"
                continue
            if counts and (counts[1] != battle.size or counts[0] + len(turn.centers) > battle.size):
                raise RuntimeError("Quest deck changed")
        x = turn.centers[move.card]
        # Check time after OCR. A blank read during a digit transition is
        # inconclusive. A positive, short countdown ends the attempt.
        seconds = combat.time_left(game.frame())
        if not seconds:
            failure = "Quest combat timer unreadable"
            continue
        if seconds < 6:
            raise RuntimeError("Quest combat timer low")
        if not combat.same_card(frame, game.frame(), x):
            previous = None
            failure = "Quest combat card moved"
            continue
        return turn, move, x, frame
    raise RuntimeError(failure)


def _combat_turn(game, frame):
    """Commit one card. Never click again until this selection phase has ended."""
    logger.info("Quest checking hand")
    battle = getattr(game, "battle", None)
    turn, move, x, reference = _confirmed_attack(game, frame, battle)
    battle = getattr(game, "battle", None)
    attack = (battle.spells if battle else ATTACKS)[turn.names[move.card]]
    if turn.enemy.threat is not None and turn.health <= turn.enemy.threat:
        logger.info("Quest combat danger")
    if battle:
        battle.observe(turn.health)
    logger.info(f"Quest playing attack {attack.name} hp={turn.enemy.health} pips={turn.enemy.pips} enemy={turn.enemy.name}")
    game.combat_click((x, 711), lambda current: combat.choosing(current)
                      or combat.hovered_card(reference, current, x))
    if battle:
        battle.mana -= attack.cost
    if not attack.area:
        deadline = game.clock() + 3
        while game.clock() < deadline:
            game.wait(.12)
            selected = game.frame()
            if not combat.targeting(selected, x):
                continue
            if combat.centers(selected) != turn.centers:
                raise RuntimeError("Quest combat card moved")
            with ThreadPoolExecutor(max_workers=1) as pool:
                countdown = pool.submit(combat.time_left, selected)
                enemy = combat.opponent(selected, battle.enemy if battle else None)
            if enemy is None:
                continue
            if enemy != turn.enemy:
                raise RuntimeError("Quest combat changed")
            seconds = countdown.result()
            if not seconds:
                continue
            if seconds < 2:
                raise RuntimeError("Quest combat timer low")
            game.combat_click((1215, 414), lambda image: combat.highlighted(image, x))
            break
        else:
            raise RuntimeError("Quest target unverified")

    # A dim Pass button also appears while targeting. Require the card row
    # to disappear before arming a new turn, even after a fizzle.
    deadline = game.clock() + 40
    absent = 0
    while game.clock() < deadline:
        game.wait(.25)
        frame = game.frame()
        if not combat.choosing(frame) and not combat.centers(frame):
            absent += 1
            if absent >= 3:
                if battle and battle.model:
                    battle.model.arm(turn)
                return
        else:
            absent = 0
    raise RuntimeError("Quest combat changed")


def _pursue(game, caption, target, pool, deadline, seen, tracker):
    """Steer under one forward hold while a fresh nameplate stays in view."""
    end = min(deadline, game.clock() + 8)
    scan = None
    misses = 0
    pursuit = Pursuit(target, seen)
    while game.clock() < min(end, pursuit.seen + .55):
        game.wait(.04)
        frame = game.frame()
        if (not _world(frame) or combat.choosing(frame) or read.dialogue_open(frame)
                or read.prompt_open(frame) or not read.same_caption(caption, read.caption(frame))):
            return
        now = game.clock()
        if scan is not None and scan.done():
            visible = scan.result()
            scan = None
            if visible is None:
                misses += 1
                if tracker.blocked or misses >= 2:
                    return
            else:
                pursuit.update(visible, sampled)
                misses = 0
        if now >= min(end, pursuit.seen + .55):
            return
        center = frame.shape[1]//2
        if abs(pursuit.x-center) > PURSUIT_WIDTH:
            return
        vision.report(frame, "Tracking quest mob", target=pursuit.x)
        correction = pursuit.correction(center, now)
        if not misses and correction:
            game.hold("d" if correction > 0 else "a", abs(correction))
            pursuit.turned = game.clock()
            continue
        if scan is None and now-pursuit.seen >= .08:
            sampled = now
            scan = pool.submit(tracker.locate, frame, pursuit.x)


def _approach_mob(game, caption, target, deadline, seen, tracker):
    frame = game.frame()
    if (not _world(frame) or combat.choosing(frame) or read.dialogue_open(frame)
            or read.prompt_open(frame) or not read.same_caption(caption, read.caption(frame))
            or game.clock() >= min(deadline, seen + .55)):
        return
    target = tracker.confirm(frame, target)
    if target is None:
        return
    offset = target - frame.shape[1]//2
    if abs(offset) > PURSUIT_WIDTH:
        game.hold("d" if offset > 0 else "a", min(.18, abs(offset)/5100))
        return
    with ThreadPoolExecutor(max_workers=1) as pool, game.pressed("w"):
        _pursue(game, caption, target, pool, deadline, seen, tracker)


def _can_exit(frame, *, allow_talk=False, allow_chest=False, allow_prompt=False):
    return (_world(frame) and not combat.choosing(frame) and not read.dialogue_open(frame)
            and not pve_reader.book_open(frame) and not pve_reader.deck_open(frame)
            and (allow_prompt or not read.prompt_open(frame) or (allow_talk and read.talk_hint(frame))
                 or (allow_chest and read.chest_prompt(frame))))


def _exit_hazard(frame):
    # Crossing an exposed lane needs more room than staying on paving.
    # A lateral approach can close several hundred pixels in one step.
    return any(abs(x) < 600 and (height >= 31 or extent >= 700)
               for x, height, extent in combat.patrols(frame))


def _toward_curb(game, frame, curb, deadline):
    """Face a transverse curb, then close the distance under visual feedback."""
    aim, depth = curb
    for _ in range(2):
        if abs(aim) <= 380:
            break
        game.hold("d" if aim > 0 else "a", min(.34, abs(aim)/3500))
        game.wait(.09)
        frame = game.frame()
        if not _can_exit(frame):
            return
        view = read.crossing(frame)
        if not view:
            return
        aim, depth = view
    if abs(aim) > 520 or game.clock() >= deadline:
        return

    if _exit_hazard(frame) or read.inside_curb(frame) is not None:
        return
    game.wait(.08)
    check = game.frame()
    if not _can_exit(check) or _exit_hazard(check) or read.inside_curb(check) is not None:
        return
    last_seen = game.clock()
    high = depth
    progress = last_seen
    with game.pressed("w"):
        while game.clock() < deadline:
            game.wait(.05)
            current = game.frame()
            if not _can_exit(current) or _exit_hazard(current):
                return
            if high > 780 and read.paving_at_feet(current):
                return True
            curb = read.crossing(current)
            if curb and curb[1] >= high-100 and abs(curb[0]) < 760:
                last_seen = game.clock()
                if curb[1] > high+20:
                    high, progress = curb[1], last_seen
            # The wizard occludes the curb just as the feet cross it.
            grace = .32 if high > 780 else .14
            if game.clock()-last_seen > grace or game.clock()-progress > .95:
                break
    logger.info("Quest curb approach depth=%d peak=%d", depth, high)
    return high > 780


def _step_to_bank(game, route, caption, side):
    """One short return onto an adjacent ledge, never across an open lane."""
    start = game.clock()
    reference = None
    for i in range(6):
        frame = game.frame()
        if (not _can_exit(frame) or not read.same_caption(caption, read.caption(frame))
                or combat.near_lane_rank(frame) or route.model(frame).shelf != side):
            return False
        view = cv2.resize(frame[280:860, 930:2510], (160, 58), interpolation=cv2.INTER_AREA)
        view = cv2.cvtColor(view, cv2.COLOR_BGR2GRAY)
        view[23:, 65:95] = 0
        if reference is None:
            reference = view
        elif cv2.countNonZero(cv2.inRange(cv2.absdiff(view, reference), 26, 255)) > .012*view.size:
            return False
        if i >= 3 and game.clock()-start >= 1.1:
            break
        game.wait(.13)
    else:
        return False
    logger.info("Quest returning to edge")
    stop = game.clock()+.36
    with game.pressed("w"):
        while game.clock() < stop:
            game.wait(.03)
            frame = game.frame()
            if (not _can_exit(frame) or not read.same_caption(caption, read.caption(frame))
                    or combat.near_lane_rank(frame)):
                break
    route.crossing.reset()
    route.samples.clear()
    route.side = side
    route.last_seen = game.clock()
    route.scanned = True
    game.wait(.12)
    return True


def _rejoin_side(game, route):
    """One short correction on a stable approach. Always stop and remeasure."""
    gate = route.crossing
    if not gate.approach or gate.started is None or game.clock()-gate.started > .55:
        raise RuntimeError("Quest route unverified")
    logger.info("Quest returning to edge")
    side = gate.approach
    gate.reset()
    stop = game.clock() + .32
    with game.pressed("w"):
        while game.clock() < stop:
            game.wait(.035)
            frame = game.frame()
            if not _can_exit(frame) or combat.any_rank(frame):
                break
    game.wait(.12)
    frame = game.frame()
    if _can_exit(frame) and not route.model(frame).reached(side):
        raise RuntimeError("Quest route unverified")


def _depth_exit(game, frame, model):
    """Scan in place before taking a single verified exit from a duel."""
    route = GroundRoute(model)
    direction = "a" if (read.heading(frame) or 0) < 0 else "d"
    deadline = game.clock() + 6
    moved = False
    while game.clock() < deadline and _can_exit(frame):
        now = game.clock()
        scene = model(frame)
        if scene.at_side:
            logger.info("Quest reached map edge")
            return moved
        # During retreat the current camera bearing is the candidate
        # exit direction. The quest arrow cannot authorize a crossing.
        route.steer(frame, now, 0, scene=scene)
        if route.crossing.started is not None:
            if route.crossing.approach:
                _rejoin_side(game, route)
                return True
            if game.clock() >= min(deadline, now+.6):
                break
            logger.info("Quest leaving battle area")
            with game.pressed("w"):
                while game.clock() < min(deadline, now+1.25):
                    game.wait(.05)
                    frame = game.frame()
                    if not _can_exit(frame):
                        return True
                    scene = model(frame)
                    if scene.at_side:
                        return True
                    if route.steer(frame, game.clock(), 0, scene=scene) is None:
                        break
            break
        if not route.observing:
            game.hold(direction, .28)
            moved = True
        game.wait(.10)
        frame = game.frame()
    if _can_exit(frame):
        raise RuntimeError("Quest battle exit unverified")
    return moved


def _return_to_side(game, frame):
    """Finish the retreat before quest OCR, book work or another pursuit."""
    model = getattr(game, "ground_model", None)
    if model:
        return _depth_exit(game, frame, model)
    deadline = game.clock() + 5
    turns = 0
    moved = crossed = False
    # Sweep successive bearings when the duel circle hides
    # the first view. Never press forward just because a turn finished.
    direction = "a" if (read.heading(frame) or 0) < 0 else "d"
    while game.clock() < deadline and _can_exit(frame):
        edge = read.travel_edge(frame)
        if (read.inside_curb(frame) is not None
                or (edge is not None and read.sidewalk_underfoot(frame, edge))
                or (crossed and read.paving_at_feet(frame))):
            logger.info("Quest reached paving after battle")
            return moved
        side = read.flank(frame) if edge is None and not turns else None
        curb = read.crossing(frame) if edge is None else None
        if side:
            game.hold("d" if side > 0 else "a", min(.32, abs(side)/3800))
            turns += 1
            moved = True
        elif curb:
            logger.info("Quest leaving battle area")
            crossed = _toward_curb(game, frame, curb, min(game.clock()+2.4, deadline))
            moved = True
        elif edge is not None:
            _leave_road(game, frame)
            moved = True
        else:
            if turns == 4:
                break
            logger.info("Quest looking for a clear battle exit")
            game.hold(direction, .32)
            turns += 1
            moved = True
        game.wait(.08)
        frame = game.frame()
    if _can_exit(frame):
        if ((crossed and read.paving_at_feet(frame))
                or any(e.underfoot or (not e.paved and abs(e.offset) <= 160)
                       for e in read.road_edges(frame))):
            return moved
        raise RuntimeError("Quest battle exit unverified")
    return moved


def _exit_edge(frame):
    if not _can_exit(frame) or _exit_hazard(frame) or read.inside_curb(frame) is not None:
        return None
    edge = read.travel_edge(frame)
    if edge is not None and not read.sidewalk_underfoot(frame, edge):
        return edge


def _leave_road(game, frame):
    """Take one bounded approach to visible paving before doing any book work."""
    edge = _exit_edge(frame)
    if edge is None:
        return False
    logger.info("Quest leaving battle area")
    end = game.clock() + 2
    # Turn first when the curb is far off-axis. Never start walking after
    # a turn without locating the same side of the street again.
    if abs(edge) > 420:
        game.hold("d" if edge > 0 else "a", min(.24, abs(edge)/5100))
        game.wait(.06)
        new = _exit_edge(game.frame())
        if new is None or abs(new) > 520 or (new * edge < 0 and abs(new) > 200):
            return True
        edge = new
    if game.clock() >= end:
        return True
    with game.pressed("w"):
        while game.clock() < end:
            if abs(edge) > 130:
                game.hold("d" if edge > 0 else "a", min(.08, abs(edge)/5100))
            game.wait(.055)
            new = _exit_edge(game.frame())
            if new is None or abs(new) > 520 or abs(new-edge) > 420:
                break
            edge = new
    return True


def _next_objective(game, previous, objective, reason):
    """Handle supported battles and confirm the next step without toggling Quest Helper."""
    logger.info("Quest waiting for helper")
    deadline = game.clock() + 60
    candidate = None
    fought = leaving = reason == "combat"
    enemy = getattr(getattr(game, "battle", None), "enemy", None) or encounter(objective)
    while game.clock() < deadline:
        game.wait(.25)
        frame = game.frame()
        choosing = combat.choosing(frame)
        recent = getattr(game, "recent_battle", None)
        if choosing and not enemy and recent:
            # A patrol can pull us again on the way to the NPC. Never
            # pursue it. The normal two reads still verify solo identity,
            # max HP, hand, pips and timer before any cast.
            if not recent.reusable():
                raise RuntimeError("Quest combat unverified")
            logger.info("Quest unexpected battle")
            game.battle = recent.surprise()
            enemy = game.battle.enemy
            game.recent_battle = None
        if enemy and choosing:
            _combat_turn(game, frame)
            fought = leaving = True
            reason = "combat"
            candidate = None
            deadline = game.clock() + 60
            continue
        if read.dialogue_open(frame):
            _conversation(game)
            if reason != "talked":
                reason = "interrupted"
            deadline = game.clock() + 60
            candidate = None
            continue
        if not _world(frame):
            candidate = None
            continue
        if leaving:
            leaving = False
            if _return_to_side(game, frame):
                continue
        current = read.caption(frame)
        if cv2.countNonZero(current) <= 150:
            candidate = None
            continue
        same = previous is not None and read.same_caption(previous, current)
        # The counter alone may change, leaving the caption almost identical.
        text = objective if same and not enemy else read.objective(current)
        if not text or (reason == "talked" and text == objective):
            # The completed objective may briefly reappear after Space.
            candidate = None
            continue
        if text != candidate:
            candidate = text
            continue
        battle = getattr(game, "battle", None)
        if fought and battle:
            # Only the just-finished duel can supply a reusable setup.
            game.wait(.08)
            check = game.frame()
            if (not _world(check) or combat.choosing(check) or read.dialogue_open(check)
                    or not read.same_caption(current, read.caption(check))):
                continue
            with ThreadPoolExecutor(max_workers=2) as pool:
                hp, confirmed = pool.map(combat.world_health, (frame, check))
            battle.exit_health = hp if hp and hp == confirmed else None
            battle.observe(battle.exit_health)
            game.recent_battle = battle
            fought = False
        if read.talk_target(frame, text):
            return current, text
        heading = read.heading(frame)
        incoming = encounter(text)
        if incoming and (heading is None or (text == objective and reason == "arrived")):
            if combat.StreetTracker(incoming).locate(frame) is not None:
                return current, text
        if heading is None:
            continue
        # A waypoint can redirect the arrow to a new distance without
        # changing the helper text. Ignore jitter at the same waypoint.
        if reason == "arrived" and text == objective and (read.distance(frame) or 0) <= 4:
            continue
        return current, text
    raise RuntimeError("Quest handoff stalled")


def _inspect_heading(game, route, heading):
    # A large camera rotation invalidates both the side in screen
    # coordinates and any observations of a previously clear crossing.
    route.crossing.reset()
    route.side = 0
    route.detour = False
    route.samples.clear()
    game.hold("d" if heading > 0 else "a", min(.55, .85*abs(heading)/150))
    game.wait(.14)


def _follow_objective(game, caption, objective, *, stand_off=0):
    logger.info("Quest following arrow")
    deadline = game.clock() + 120
    if stand_off:
        # Allow the same time to observe crossings on longer routes.
        # Keep a hard cap and all local stall limits.
        initial = read.distance(game.frame())
        if initial is not None:
            deadline += min(180, max(0, initial-80)*.8)
    recovered_at = None
    prompt_at = None
    while True:
        try:
            return _follow_route(game, caption, objective, stand_off, deadline)
        except RouteLost as error:
            # Never retry an input stop, a combat interrupt or an invalid HUD.
            # Give a new view one survey per stretch of real progress.
            if not stand_off or game.clock()+3 >= deadline:
                raise
            game.wait(.35)
            frame = game.frame()
            passing = read.prompt_open(frame) and (read.unrelated_prompt(frame, objective)
                                                   or read.chest_prompt(frame))
            if read.prompt_open(frame) and not passing:
                return _verify_arrival(game, read.talk_target(frame, objective), objective)
            remaining = read.distance(frame)
            if (not _can_exit(frame, allow_prompt=passing) or read.objective(read.caption(frame)) != objective
                    or remaining is None or remaining <= stand_off
                    or (recovered_at is not None and remaining > recovered_at-5)):
                raise
            # A passive scroll raises and lowers the helper on entry and
            # exit. Both transitions release W and require a new view.
            if passing:
                if prompt_at is not None and remaining > prompt_at-5:
                    raise
                prompt_at = remaining
            else:
                recovered_at = remaining
            caption = read.caption(frame)
            logger.info("Navigation replanning at %s after %s", remaining, error)


def _verify_arrival(game, speaker, objective):
    game.wait(.14)
    if speaker and read.talk_target(game.frame(), objective) == speaker:
        logger.info("Navigation verified talk prompt for %s", speaker)
        return "arrived"
    raise RuntimeError("Quest talk unverified")


def _survey_patrols(game, arrow, frame, heading, deadline, objective=None):
    """Inspect both flanks at rest. Trial.frame guards the world and quest."""
    # Start on the nearer flank. Keep the original view as the center
    # when on paving so a diagonal arrow doesn't turn us off the path.
    from src.navigation.terrain import segment
    from src.navigation.arrow import find_curb, sidewalk_tangent
    votes = segment(frame, observe=False)
    camera = arrow.estimator.estimate(frame, game.clock(), False)
    curb = find_curb(frame, votes, camera)
    tangent = curb.turn if curb else sidewalk_tangent(votes, camera)
    sidewalk = arrow._attached(votes)
    center = heading if sidewalk else 0.
    if tangent is not None and abs(heading-tangent) <= 115:
        center = heading-tangent
        sidewalk = True
    first = 48 if heading >= center else -48

    def capture(delay):
        if game.clock()+delay >= deadline:
            raise RuntimeError("Quest patrol scan timed out")
        game.wait(delay)
        view = game.frame()
        angle = read.heading(view)
        if angle is None or (read.prompt_open(view) and not read.chest_prompt(view)
                             and not (objective and read.unrelated_prompt(view, objective))):
            raise RuntimeError("Quest patrol scan lost the marker")
        return view, angle

    logger.info("Navigation checking both sides for patrols")
    for target in (center+first, center-first, center):
        for attempt in range(3):
            error = delta(heading-target)
            if abs(error) > 12:
                duration = min(1., abs(error)/arrow.yaw_rate)
                if game.clock()+duration+.28 >= deadline:
                    raise RuntimeError("Quest patrol scan timed out")
                game.hold("d" if error > 0 else "a", duration)
                frame, heading = capture(.18)
            # Camera yaw can continue after key-up. Wait for two consecutive
            # settled frames before correcting yaw or estimating mob motion.
            for sample in range(6):
                prior, before, stamp = frame, heading, game.clock()
                frame, heading = capture(.10)
                if abs(delta(heading-before)) <= 6:
                    break
            else:
                raise RuntimeError("Quest patrol scan could not verify a stable view")
            if abs(delta(heading-target)) <= 12 and abs(delta(before-target)) <= 15:
                break
        else:
            raise RuntimeError("Quest patrol scan could not verify heading")
        if target != center:
            settled_at = game.clock()
            arrow.survey_view(prior, before, stamp, confirmed=False)
            arrow.survey_view(frame, heading, settled_at, confirmed=True)
            logger.info("Navigation patrol look heading=%.1f tracks=%d retries=%d",
                        heading, len(arrow.patrols.tracks), sample)
    arrow.surveyed = True
    if sidewalk:
        arrow.sidewalk_until = game.clock()+10.
        arrow.on_bend = True
        arrow.patrol_seen = game.clock()


def _follow_route(game, caption, objective, stand_off, deadline):
    last_distance = None
    turns = stalled = near = 0
    enemy = getattr(getattr(game, "battle", None), "enemy", None) or encounter(objective)
    tracker = combat.StreetTracker(enemy) if enemy and getattr(game, "battle", None) else None
    target = None
    steps = 0
    pursuit_left = 12.0
    model = getattr(game, "ground_model", None)
    route = GroundRoute(model) if model else Route()
    mapped_path = (isinstance(model, DepthModel) and TERRAIN_MODEL.is_file()
                   and objective.startswith("talkto") and objective.endswith("inunicornway"))
    # Share continuous, visible lane tracking. Experimental crossing and
    # off-path maneuvers remain exclusive to the movement-only trial.
    hybrid = stand_off and mapped_path
    arrow = ArrowRoute() if stand_off and isinstance(model, DepthModel) else None
    pivot_distance = None
    walked_since_pivot = False
    curb_correction = False
    looked_at = None
    waiting_label = None
    orient_start = hybrid
    rejoined_at = inspected_at = None
    mapped_at = None
    tried_refuge = False
    shelter_at = path_at = corner_at = passing_at = None
    prompt_retries = 0
    closest = float('inf')
    suspect_distance = None
    announced = False
    scans = 0
    hunt_scans = 0
    waiting_since = None
    bypassing = False
    stepped_to_bank = False
    inspected_heading = pivoted = False
    tried_curb = False
    missing_since = None
    changed = False
    while game.clock() < deadline:
        frame = game.frame()
        if read.dialogue_open(frame):
            # A spontaneous tutorial can interrupt movement without
            # completing the tracked objective. Only X confirms a talk.
            _conversation(game)
            return "interrupted"
        if not _world(frame) or combat.choosing(frame):
            return "loading"
        current = read.caption(frame)
        if not read.same_caption(caption, current):
            # Recheck while stationary. A single bad frame during a turn
            # must never change the tracked destination or fail the run.
            text = read.objective(current)
            if text != objective:
                if changed:
                    return "changed"
                changed = True
                game.wait(.15)
                continue
            caption = current
        changed = False
        prompt = read.prompt_open(frame)
        passing = (prompt and arrow is not None
                   and (read.unrelated_prompt(frame, objective) or read.chest_prompt(frame)))
        if prompt and not passing and objective.startswith("talkto"):
            speaker = read.talk_target(frame, objective)
            if stand_off:
                if speaker:
                    return _verify_arrival(game, speaker, objective)
                if hybrid and not combat.any_rank(frame):
                    remaining = read.distance(frame) or read.raised_distance(frame)
                    logger.info("Navigation alternate prompt remaining=%s", remaining)
                    if (remaining is None and prompt_retries == 0 and passing_at is None
                            and pass_speaker(game, frame, objective, None, deadline)):
                        prompt_retries += 1
                        continue
                    if (remaining and (passing_at is None or remaining < passing_at)
                            and pass_speaker(game, frame, objective, remaining, deadline)):
                        passing_at = remaining
                        prompt_retries = 0
                        continue
                    if prompt_retries < (5 if remaining is None else 2):
                        prompt_retries += 1
                        game.wait(.18)
                        continue
                raise RuntimeError("Quest talk unverified")
            if speaker:
                _talk(game, frame, objective, speaker)
                return "talked"
        if tracker and not prompt:
            seen = game.clock()
            visible = tracker.locate(frame, target)
            if visible is not None:
                if steps >= 32 or pursuit_left <= 0:
                    raise RuntimeError("Quest stalled")
                if target is None:
                    logger.info(f"Quest approaching {tracker.enemy.name}")
                target = visible
                waiting_since = None
                bypassing = False
                steps += 1
                turns = stalled = near = 0
                last_distance = missing_since = None
                started = game.clock()
                _approach_mob(game, current, target, min(deadline, started + pursuit_left), seen, tracker)
                pursuit_left -= game.clock() - started
                continue
            if target is not None:
                # The nameplate can vanish as the duel circle forms.
                target = None
                game.wait(.16)
                continue
        blocked = tracker and not prompt and tracker.blocked
        if stand_off:
            # During a stationary wait, match the complete, bright distance
            # label before reusing its OCR. Always reread after movement,
            # a prompt, a fade or any change to the ink.
            label = read.distance_ink(frame) if arrow is not None and not prompt else None
            if (waiting_since is not None and waiting_label is not None
                    and label == waiting_label[0] and game.clock()-waiting_label[1] < .9):
                distance = waiting_label[2]
            else:
                distance = read.distance(frame)
                waiting_label = ((label, game.clock(), distance)
                                 if label and distance and distance > 18 else None)
            if (hybrid and not prompt and hasattr(game, "enter_gate")
                    and ((distance is not None and distance >= 70)
                         or (95 <= (game.distance or 0) <= 125 and (distance or 0) <= 6))
                    and game.enter_gate(frame, read.heading(frame, dim=True))):
                continue
            if distance is None:
                # The quest arrow can fade before the talk prompt appears.
                # Allow the same settle time as a lost heading, even on
                # fast machines. Only the verified prompt ends the run.
                if missing_since is None:
                    missing_since = game.clock()
                if game.clock()-missing_since >= 3:
                    raise RuntimeError("Quest arrow lost")
                game.wait(.18)
                continue
            game.progress(distance)
            logger.info("Navigation distance=%s closest=%s samples=%s", distance, closest, list(route.trace)[-2:])
            if distance <= stand_off:
                if (hybrid and not prompt and (passing_at is None or distance < passing_at)
                        and approach_marked_speaker(game, frame, objective, None, distance, deadline)):
                    passing_at = distance
                    near = 0
                    continue
                near += 1
                if near >= 3:
                    raise RuntimeError("Quest talk unverified")
                game.wait(.15)
                continue
            near = 0
        angle = read.heading(frame)
        if angle is None:
            if missing_since is None:
                missing_since = game.clock()
            # At the spawn point a translucent arrow can disappear into
            # the road. Look around in place, never walk on a guessed bearing.
            if (tracker and not prompt and not blocked and scans < 6
                    and game.clock() - missing_since >= .55):
                if not scans:
                    logger.info("Quest scanning for patrol")
                game.hold("d", .39)
                game.wait(.14)
                scans += 1
                missing_since = None
                continue
            if game.clock() - missing_since >= 3:
                raise RuntimeError("Quest arrow lost")
            game.wait(.2)
            continue
        missing_since = None
        if not announced:
            vision.report(frame, "Reading quest arrow", angle)
            announced = True
        if not stand_off:
            distance = read.distance(frame)
        # A dropped leading digit poisons both the approach window and
        # the detour budget. Re-read at rest before accepting a large jump.
        if (model and distance is not None and distance > 3 and last_distance is not None
                and abs(distance-last_distance) > 20
                and (suspect_distance is None or abs(distance-suspect_distance) > 2)):
            logger.info("Quest verifying distance change %s -> %s", last_distance, distance)
            suspect_distance = distance
            game.wait(.10)
            continue
        if arrow is not None and suspect_distance is not None:
            # The second matching reading becomes the new baseline even
            # when we have to wait or pivot before the next walking leg.
            last_distance = distance
        suspect_distance = None
        if game.clock() >= deadline:
            break
        if tracker and not prompt and distance is not None and distance <= 13:
            # The arrow marks a spawn area, not a creature. Search from
            # the edge instead of charging the marker in the road.
            if hunt_scans >= 12:
                raise RuntimeError("Quest patrol missing")
            if not hunt_scans:
                logger.info("Quest scanning for patrol")
                hunt_direction = "d" if angle >= 0 else "a"
            game.hold(hunt_direction, .30)
            game.wait(.10)
            hunt_scans += 1
            continue
        # Keep the arrow in control until the verified prompt or final
        # stand-off. Changing planners mid-approach can trigger a crossing
        # search even on the last few steps of a clear lawn.
        if arrow is not None and (not prompt or passing):
            # Re-arm only after a walking leg and measured progress.
            if pivot_distance is not None and walked_since_pivot and distance <= pivot_distance-4:
                pivot_distance = None
                curb_correction = False
            arrow.update_detour(game.clock())
            arrow.approaching = distance <= 15
            if distance <= 6:
                arrow.detour = 0.
            if distance < closest:
                if arrow.on_bend:
                    arrow.sidewalk_until = game.clock()+10.
                closest = distance
                stalled = 0
                waiting_since = None
            if arrow.approaching or game.clock() >= arrow.sidewalk_until:
                arrow.on_bend = False
            if (not arrow.surveyed and not arrow.approaching and abs(angle) <= 120
                    and combat.any_rank(frame)):
                _survey_patrols(game, arrow, frame, angle, deadline, objective)
                continue
            # A bend can briefly put the goal behind us. Look back along
            # the curb once the distance confirms we're walking away.
            reversing = (arrow.on_bend and not arrow.detour and distance >= closest+5
                         and abs(angle) > 100)
            if reversing or abs(angle) > (12 if distance <= 6 else arrow.heading_limit):
                arrow.start_candidate = None
                if turns >= 4:
                    raise RuntimeError("Quest stalled")
                aim = arrow.face_route(frame, angle, game.clock(), losing_ground=distance >= closest+2)
                waiting_label = None
                game.hold("d" if aim > 0 else "a", min(1., abs(aim)/arrow.yaw_rate))
                game.wait(.20)
                turns += 1
                continue
            now = game.clock()
            steer = arrow.steer(frame, now, angle, moving=False, confirm=True)
            fresh = game.clock()-now <= .4
            if not fresh:
                arrow.start_candidate = None
            # Repeated failed probes need a different view, not another
            # identical stride. Allow one look per stretch of progress.
            if (fresh and not passing and not arrow.pivot and distance > 18
                    and (looked_at is None or distance <= looked_at-4)
                    and (stalled >= 2 or (steer is None and waiting_since is not None
                                         and now-waiting_since >= 3.))):
                look = arrow.blocked_look(frame, angle)
                if look:
                    yaw, crossing = look
                    looked_at = distance
                    arrow.start_candidate = waiting_label = None
                    logger.info("Quest inspecting %s at %.1f", "grass crossing" if crossing else "paving", yaw)
                    game.hold("d" if yaw > 0 else "a", abs(yaw)/arrow.yaw_rate)
                    game.wait(.18)
                    if crossing:
                        # Retain the island bearing for the normal swept
                        # path and patrol checks from the new view.
                        arrow.inspect_crossing(yaw-angle, game.clock())
                    continue
            if steer is None or not fresh:
                if waiting_since is None:
                    waiting_since = now
                    logger.info("Quest arrow waiting for a clear stride")
                # A blocked request to face the curb won't clear as a
                # patrol walks by. Resurvey instead of staring at it.
                locked = (pivot_distance is not None and arrow.sidewalk_pivot
                          and (not walked_since_pivot or curb_correction))
                if now-waiting_since > (4 if locked else 26):
                    raise RouteLost("Quest route unverified")
                # Distance can stay flat around a corner. Allow one extra
                # measured curb correction after walking, never at rest.
                adjust = (walked_since_pivot and not curb_correction
                          and arrow.sidewalk_pivot and arrow.curb is not None)
                if fresh and distance > 6 and arrow.pivot and (pivot_distance is None or adjust):
                    curb_correction = pivot_distance is not None
                    pivot_distance = distance
                    walked_since_pivot = False
                    waiting_label = None
                    last_pivot = arrow.pivot
                    logger.info("Quest arrow turning in place %.1f for a fresh view", last_pivot)
                    game.hold("d" if last_pivot > 0 else "a", abs(last_pivot)/arrow.yaw_rate)
                    if arrow.sidewalk_pivot:
                        # Only grant extra turn budget after actually looking
                        # along the sidewalk. Steering checks fresh ground.
                        arrow.sidewalk_until = game.clock()+10.
                        arrow.on_bend = True
                    if arrow.pivot_urgent:
                        arrow.start_detour(last_pivot-angle, game.clock())
                    game.wait(.10)
                    continue
                game.wait(.06)
                continue
            # Count consecutive unproductive strides. A return leg can be
            # making steady progress well before it beats the route best.
            if last_distance is not None and distance <= last_distance-2:
                stalled = 0
            if stalled >= game.stall_limit:
                raise RuntimeError("Quest stalled")
            stalled += 1
            turns = 0
            arrow.bend = steer
            logger.info("Quest arrow walking distance=%d heading=%.1f steer=%.1f", distance, angle, steer)
            _walk(game, caption, distance, deadline, stand_off=stand_off, route=arrow,
                  leaving_prompt=passing, prompt_title=read.prompt_title_ink(frame) if passing else None)
            walked_since_pivot = True
            # A fresh walking leg ends this wait. The progress and
            # overall time limits still bound repeated short strides.
            waiting_since = None
            last_distance = distance
            game.wait(.10)
            continue
        # First try to continue on the current bank. A sharp turn or a
        # new survey without progress must not start a loop in place.
        if (mapped_path and not prompt and distance is not None and distance > 15
                and (shelter_at is None or distance < shelter_at-1)
                and follow_shelter(game, caption, frame, distance, model, deadline)):
            shelter_at = distance
            orient_start = False
            last_distance = waiting_since = None
            route = GroundRoute(model)
            continue
        if (hybrid and not prompt and distance > 15
                and (rejoined_at is None or distance < rejoined_at-3)
                and rejoin_path(game, caption, frame, model, deadline)):
            orient_start = False
            rejoined_at = distance
            route = GroundRoute(model)
            waiting_since = None
            continue
        if orient_start:
            orient_start = False
            # A resumed crossing may already be facing a safe landing.
            if not prompt and distance > 15 and finish_crossing(game, caption, frame, model, deadline):
                continue
            if (not prompt and distance > 15 and not on_bend(frame, angle, model)
                    and face_start(game, caption, angle, frame)):
                continue
        if (hybrid and not prompt and distance > 15
                and (inspected_at is None or distance < inspected_at-4)
                and inspect_flank(game, caption, frame, angle)):
            inspected_at = distance
            route = GroundRoute(model)
            continue
        if (hybrid and not prompt and distance is not None and 12 < distance
                and (corner_at is None or distance < corner_at-2)
                and around_corner(game, caption, frame, distance, model, deadline)):
            corner_at = distance
            route = GroundRoute(model)
            waiting_since = None
            continue
        if (mapped_path and not prompt and distance is not None and distance > 15
                and (path_at is None or distance < path_at)
                and follow_path(game, caption, frame, distance, deadline, lane_only=not hybrid)):
            last_distance = None
            path_at = distance
            route = GroundRoute(model)
            waiting_since = None
            continue
        if (hybrid and not prompt and distance is not None and distance > 15
                and finish_crossing(game, caption, frame, model, deadline)):
            route = GroundRoute(model)
            waiting_since = None
            continue
        if (hybrid and not tried_refuge and not prompt and distance is not None and distance > 15
                and follow_refuge(game, caption, frame, deadline)):
            tried_refuge = True
            route = GroundRoute(model)
            waiting_since = None
            continue
        # Near a speaker, face the marker first. A broad search for a
        # distant edge can turn the camera away from the destination.
        nearby = (model and not prompt and objective.startswith("talkto")
                  and distance is not None and 6 < distance <= 15)
        if nearby and abs(angle) > 14 and not combat.any_rank(frame):
            if turns >= 4:
                raise RuntimeError("Quest stalled")
            turns += 1
            _inspect_heading(game, route, angle)
            continue
        # Don't take even the first step across a patrol. A temporary
        # loss of the edge is a reason to look again, not to run down
        # the middle while waiting on OCR.
        unsafe = False
        if model:
            route.approaching = False
        if (model or not prompt) and (distance is None or distance > 6 or blocked):
            unsafe = route.steer(frame, game.clock(), angle,
                                 hunt_distance=distance if tracker else None) is None
            if (model and not prompt and objective.startswith("talkto") and
                    distance is not None and 6 < distance <= 42 and
                    unsafe and route.crossing.since is None and
                    route.approach(game, frame, objective, angle, nearby=nearby)):
                logger.info("Quest approaching visible speaker at distance=%s", distance)
                unsafe = False
            if (hybrid and (unsafe or tried_refuge) and not prompt and distance is not None and distance > 15
                    and (route.open_ground or tried_refuge)
                    and (tried_refuge or distance > 42 or combat.any_rank(frame))
                    and (mapped_at is None or abs(distance-mapped_at) > 3)):
                mapped_at = distance
                if navigate_passage(game, caption, distance, model, deadline):
                    tried_refuge = False
                    route = GroundRoute(model)
                    waiting_since = None
                    pivoted = inspected_heading = False
                    continue
            if blocked:
                unsafe |= (distance is None or distance <= 6 or
                           not route.bypass)
        if unsafe:
            bypassing = False
            if waiting_since is None:
                waiting_since = game.clock()
                logger.info("Quest route distance=%s samples=%s", distance, list(route.trace))
                logger.info("Quest checking ground" if model else "Quest waiting for patrol")
            elif game.clock()-waiting_since >= 10:
                if hybrid and route.block_reason in ("Quest route unverified", "Quest route unverified - no landing"):
                    raise RouteLost(route.block_reason)
                raise RuntimeError(route.block_reason if model else "Quest patrol blocked")
            if model:
                # Occlusion and busy crossings never fall through to
                # the colour-based recovery or an arrow-only advance.
                if route.shelf and not stepped_to_bank and not nearby and not tracker:
                    if _step_to_bank(game, route, caption, route.shelf):
                        stepped_to_bank = True
                        route.moved()
                        waiting_since = None
                        continue
                if not route.pivot and not nearby:
                    route.pivot = route.inspect_side(angle)
                if hybrid and abs(angle-route.pivot) > max(65, abs(angle)):
                    # Do not compound a failed look into a turn away from the quest.
                    route.pivot = 0
                if route.pivot and route.survey.allow(
                        angle, route.pivot, open_ground=route.open_ground):
                    pivoted = True
                    vision.report(frame, "Inspecting side", angle, route.pivot)
                    game.hold("d" if route.pivot > 0 else "a", abs(route.pivot)/190)
                    route.samples.clear()
                elif (not route.pivot and not inspected_heading and not pivoted and not route.observing
                      and abs(angle) > route.heading_limit):
                    inspected_heading = True
                    _inspect_heading(game, route, angle)
                    continue
                game.wait(.14)
                continue
            if (not tracker and not tried_curb and not route.strip and distance
                    and distance > 25 and read.crossing(frame) and _can_exit(frame)):
                tried_curb = True
                _return_to_side(game, frame)
                route = Route()
                waiting_since = None
                continue
            # A cluster at the screen edge may be clipped or overlap.
            # Look toward the marker once from a standstill. Only the
            # normal name and second-frame checks can start pursuit.
            if (tracker and not pivoted and distance is not None and 13 < distance <= 45
                    and 18 < abs(angle) < 90 and not route.strip
                    and any(abs(x) > 550 and x*angle > 0 for x, *_ in combat.patrols(frame))):
                pivoted = True
                logger.info("Quest scanning for patrol")
                game.hold("d" if angle > 0 else "a", min(.32, .85*abs(angle)/150))
                route.samples.clear()
            elif (not pivoted and not route.strip and not route.pivot
                  and abs(angle) > MOVING_TURN_LIMIT and distance is not None and distance > 13):
                # The arrow may point across a patrol after a duel. Turn
                # before judging the route from the new viewpoint.
                pivoted = True
                route = Route()
                logger.info("Quest turning to inspect exit")
                game.hold("d" if angle > 0 else "a", min(.55, .85*abs(angle)/150))
            elif route.pivot and not pivoted and distance is not None and distance > 13:
                pivoted = True
                logger.info("Quest turning toward clear edge")
                game.hold("d" if route.pivot > 0 else "a", abs(route.pivot)/150)
            game.wait(.14)
            continue
        inspected_heading = pivoted = False
        if blocked and not bypassing:
            logger.info("Quest passing patrol on sidewalk" if not model else "Quest following map edge")
        waiting_since = None
        bypassing = bool(blocked)
        if distance is not None and distance <= 3:
            near += 1
            if near == 2:
                logger.info("Quest destination reached")
                return "arrived"
            game.wait(.15)
            continue
        near = 0
        if model and route.crossing.started is not None and route.crossing.approach:
            _rejoin_side(game, route)
            route.moved()
            continue
        on_boundary = model and distance is not None and distance > 6 and route.strip
        if on_boundary and route.pivot:
            if not route.survey.allow(angle, route.pivot):
                raise RuntimeError("Quest route unverified - repeat")
            turns += 1
            if turns > 4:
                raise RuntimeError("Quest stalled")
            game.hold("d" if route.pivot > 0 else "a", abs(route.pivot)/190)
            route.samples.clear()
            game.wait(.15)
            continue
        turn_limit = route.heading_limit if on_boundary else MOVING_TURN_LIMIT
        if abs(angle) > (10 if distance is None or distance <= 6 else turn_limit):
            turns += 1
            if turns > 6:
                raise RuntimeError("Quest stalled")
            game.hold("d" if angle > 0 else "a", min(.55, .85*abs(angle)/150))
        else:
            turns = 0
            if distance is not None:
                closest = min(closest, distance)
            detouring = model and route.detour and route.strip
            if detouring and distance is not None and distance > closest+20:
                logger.info("Quest detour beyond budget distance=%s closest=%s samples=%s",
                            distance, closest, list(route.trace)[-3:])
                raise RuntimeError("Quest route unverified")
            if distance is None or (last_distance is not None and distance >= last_distance):
                stalled += 1
                budget = game.stall_limit if stand_off else 8
                if stalled >= (4 if distance is None else budget if detouring else 2):
                    logger.info("Quest route stalled distance=%s samples=%s", distance, list(route.trace))
                    raise RuntimeError("Quest stalled")
            else:
                stalled = 0
            if distance is not None:
                if not stand_off and last_distance is not None and distance < last_distance:
                    deadline = game.clock() + 120
                last_distance = distance
            crossing = model and route.crossing.started is not None
            # A partial view around a corner permits only one short
            # advance. Release forward before another inference.
            limit = deadline
            if model and route.probe:
                limit = min(limit, game.clock()+.23)
            if crossing:
                logger.info("Quest clear crossing")
                limit = min(limit, route.crossing.started+1.25)
            target = _walk(game, caption, distance, limit, leaving_prompt=prompt, tracker=tracker,
                           route=route, stand_off=stand_off)
            if model:
                route.moved()
                route.crossing.reset()
                if crossing and target is None:
                    check = game.frame()
                    if _can_exit(check) and not model(check).at_side:
                        logger.info("Quest crossing lost edge samples=%s", list(route.trace)[-3:])
                        raise RuntimeError("Quest route unverified")
            if target is not None:
                last_distance = None
                stalled = 0
                continue
        game.wait(.06)
    raise RuntimeError("Quest time limit")


def start_questing(game, *, steps=None):
    """Finish an open conversation or close a recognized book before changing realm."""
    if game.area[2:] not in ((3439, 1440), (3440, 1440)):
        raise RuntimeError("Quest resolution unsupported")
    frame = game.frame()
    if read.dialogue_open(frame):
        _conversation(game)
        _next_objective(game, None, None, "talked")
        frame = game.frame()
    if read.journal_open(frame) or pve_reader.book_open(frame) or pve_reader.deck_open(frame):
        game.tap("q" if read.journal_open(frame) else "c" if pve_reader.book_open(frame) else "p")
        frame = game.frame()
    if not _world(frame) or combat.choosing(frame) or read.dialogue_open(frame):
        raise RuntimeError("Quest world unavailable")
    game.ground_model = load_model()
    choose_realm(game, _world)
    follow_quest(game, steps=steps, learned_talk=True)


def follow_quest(game, *, steps=None, learned_talk=False):
    if game.area[2:] not in ((3439, 1440), (3440, 1440)):
        raise RuntimeError("Quest resolution unsupported")
    frame = _start(game)
    if read.dialogue_open(frame):
        _conversation(game)
        caption, objective = _next_objective(game, None, None, "talked")
    else:
        if not _world(frame):
            raise RuntimeError("Quest world unavailable")
        caption = read.caption(frame)
        objective = read.objective(caption)
        if not objective:
            raise RuntimeError("Quest objective unreadable")

    while True:
        game.battle = prepare(game, objective)
        if objective.startswith("defeat") and not game.battle:
            raise RuntimeError("Quest enemy unsupported")
        if learned_talk and objective.startswith("talkto"):
            from src.automation.quest_trials import follow_talk
            reason = follow_talk(game, caption, objective)
        else:
            reason = _follow_objective(game, caption, objective)
        caption, objective = _next_objective(game, caption, objective, reason)
        if steps is not None:
            steps -= 1
            if steps <= 0:
                logger.info("Quest step limit reached")
                return


class QuestingAutomation(AutomationBase):
    entry = None
    navigation_runs = None
    learned_navigation = False
    report_book = None

    def execute(self):
        game = None
        try:
            if self.entry:
                from src.automation.quest_entry import targeted_game
                profile, pid, enter, steps = self.entry
                game = targeted_game(profile, pid, enter, self.report_book)
            else:
                game, steps = QuestGame(), None
            game.report_book = self.report_book
            vision.bind(game)
            if self.navigation_runs is not None:
                from src.automation.quest_trials import run_trials
                run_trials(game, self.navigation_runs, learned=self.learned_navigation)
                return ActionResult.success_result("Verified quest talk prompt")
            start_questing(game, steps=steps)
            if steps and self.report_book and _world(game.frame()):
                from src.automation.quest_entry import refresh_book
                refresh_book(game)
            return ActionResult.success_result("Questing complete")
        except InputStop as exc:
            return ActionResult.failure_result(f"Quest stopped by input ({exc.control})")
        except OcrUnavailable:
            error = "Quest OCR unavailable"
        except RuntimeError as exc:
            error = str(exc)
        # Only quest failures after entry, never a stop, keyboard guard,
        # lost window or failed identity verification. Preserve the error.
        if game is not None and error.startswith("Quest ") and error != "Quest navigation test interrupted":
            try:
                game.idle_after_failure()
            except Exception as exc:
                logger.info("Quest idle skipped (%s)", type(exc).__name__)
        return ActionResult.failure_result(error)
