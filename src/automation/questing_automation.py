"""Follow the current Quest Helper objective with continuous guarded steering."""
from concurrent.futures import ThreadPoolExecutor

import cv2

from src.core.action_result import ActionResult
from src.core.automation_base import AutomationBase
from src.navigation import NavigationGame
from src.utils import quest_reader as read
from src.utils.garden_reentry import spellbook_scale
from src.utils.local_ocr import OcrUnavailable
from src.utils.logger import logger


class QuestGame(NavigationGame):
    allowed_keys = ("q", "a", "d", "w")

    def tap(self, key):
        self.hold(key, .065)
        self.wait(.55)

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
    return (frame.shape[:2] == (1440, 3440) and
            spellbook_scale(frame[1190:, 3160:]) is not None and not read.journal_open(frame))


def _start(game):
    frame = game.frame()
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


def _walk(game, caption, distance, deadline):
    """Keep forward held through gentle bends. Check the HUD while OCR runs."""
    start = game.clock()
    # Close in on foot at roughly ten units per second. Leave a little
    # braking room for the next capture, especially after a slow OCR read.
    def approach_limit(sampled, remaining):
        if remaining is None:
            return sampled + .15
        return sampled + max(0, remaining-3) * (.08 if remaining <= 6 else .1)

    end = min(deadline, start + 12, approach_limit(start, distance))
    last_steer = start - 1
    best = distance
    progress = start
    pending = None
    # Key-up must precede waiting for a slow OCR process on every exit path.
    with ThreadPoolExecutor(max_workers=1) as pool, game.pressed("w"):
        while game.clock() < end:
            game.wait(min(.04, max(0, end-game.clock())))
            if game.clock() >= end:
                break
            frame = game.frame()
            if not _world(frame):
                raise RuntimeError("Quest world unavailable")
            if not read.same_caption(caption, read.caption(frame)):
                break
            angle = read.heading(frame)
            if angle is None or abs(angle) > 35:
                break

            now = game.clock()
            if pending is not None and pending.done():
                remaining = pending.result()
                pending = None
                if remaining is not None:
                    end = min(end, approach_limit(sampled, remaining))
                    if best is None or remaining < best:
                        best, progress = remaining, now
                    elif remaining > best + 3:
                        break
            if now >= end or now-progress >= 1.25:
                break
            if pending is None and end-now > .24:
                sampled = now
                pending = pool.submit(read.distance, frame)
            if abs(angle) > 8 and now-last_steer >= .25 and end-now > .15:
                game.hold("d" if angle > 0 else "a", min(.15, .75*abs(angle)/150))
                last_steer = game.clock()


def follow_quest(game):
    if game.area[2:] != (3440, 1440):
        raise RuntimeError("Quest resolution unsupported")
    frame = _start(game)
    if not _world(frame):
        raise RuntimeError("Quest world unavailable")
    caption = read.caption(frame)
    objective = read.objective(caption)
    if not objective:
        raise RuntimeError("Quest objective unreadable")

    logger.info("Quest following arrow")
    deadline = game.clock() + 120
    last_distance = None
    turns = stalled = missing = near = changed = 0
    while game.clock() < deadline:
        frame = game.frame()
        if not _world(frame):
            raise RuntimeError("Quest world unavailable")
        current = read.caption(frame)
        if not read.same_caption(caption, current):
            # Recheck while stationary. A single bad frame during a turn
            # must never change the tracked destination or fail the run.
            text = read.objective(current)
            if text != objective:
                changed += 1
                if changed >= 2:
                    raise RuntimeError("Quest objective changed" if text else "Quest objective unreadable")
                game.wait(.15)
                continue
            caption = current
        changed = 0
        angle = read.heading(frame)
        if angle is None:
            missing += 1
            if missing >= 4:
                raise RuntimeError("Quest arrow lost")
            game.wait(.2)
            continue
        missing = 0
        distance = read.distance(frame)
        if game.clock() >= deadline:
            break
        if distance is not None and distance <= 3:
            near += 1
            if near == 2:
                logger.info("Quest destination reached")
                return
            game.wait(.15)
            continue
        near = 0
        if abs(angle) > (10 if distance is None or distance <= 6 else 30):
            turns += 1
            if turns > 6:
                raise RuntimeError("Quest stalled")
            game.hold("d" if angle > 0 else "a", min(.55, .85*abs(angle)/150))
        else:
            turns = 0
            if distance is None or (last_distance is not None and distance >= last_distance):
                stalled += 1
                if stalled >= (4 if distance is None else 2):
                    raise RuntimeError("Quest stalled")
            else:
                stalled = 0
            if distance is not None:
                last_distance = distance
            _walk(game, caption, distance, deadline)
        game.wait(.12)
    raise RuntimeError("Quest time limit")


class QuestingAutomation(AutomationBase):
    def execute(self):
        try:
            follow_quest(QuestGame())
        except OcrUnavailable:
            return ActionResult.failure_result("Quest OCR unavailable")
        except RuntimeError as exc:
            return ActionResult.failure_result(str(exc))
        return ActionResult.success_result("Quest destination reached")
