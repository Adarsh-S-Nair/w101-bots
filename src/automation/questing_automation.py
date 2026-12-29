"""Follow the current Quest Helper objective using short, guarded steering inputs."""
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
    turns = stalled = missing = near = 0
    while game.clock() < deadline:
        frame = game.frame()
        if not _world(frame):
            raise RuntimeError("Quest world unavailable")
        current = read.caption(frame)
        # The caption is stationary. Only run OCR again if the lettering changes.
        if cv2.countNonZero(cv2.absdiff(caption, current)) > .1 * cv2.countNonZero(caption):
            text = read.objective(current)
            if not text:
                raise RuntimeError("Quest objective unreadable")
            if text != objective:
                raise RuntimeError("Quest objective changed")
            caption = current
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
        if abs(angle) > 10:
            turns += 1
            if turns > 6:
                raise RuntimeError("Quest stalled")
            game.hold("d" if angle > 0 else "a", min(.55, .85*abs(angle)/150))
        else:
            turns = 0
            if distance is None or (last_distance is not None and distance >= last_distance):
                stalled += 1
                if stalled >= 4:
                    raise RuntimeError("Quest stalled")
            else:
                stalled = 0
            if distance is not None:
                last_distance = distance
            # Short steps near the target or if the digits are unclear.
            game.hold("w", .15 if distance is None else min(.65, .035*distance))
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
