"""A bounded first quest test. No generic conversation, travel or combat loop."""
import cv2
import numpy as np

from src.core.action_result import ActionResult
from src.core.automation_base import AutomationBase
from src.navigation import NavigationGame
from src.utils import quest_reader as read
from src.utils.garden_reentry import spellbook_scale
from src.utils.local_ocr import OcrUnavailable
from src.utils.logger import logger


class QuestGame(NavigationGame):
    allowed_keys = ("q", "x", "w", " ")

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


def _tracking(game, *, require_main=False):
    frame = game.frame()
    if not _world(frame):
        raise RuntimeError("Quest world unavailable")
    logger.info("Quest journal check")
    game.tap("q")
    page = game.frame()
    card = read.journal(page)
    if not card or (require_main and card.kind != "main"):
        if read.journal_open(page):
            game.tap("q")
        raise RuntimeError("Quest card unverified")
    if not read.tracker(frame) and not read.tracker(page):
        # Toggling with a visible arrow would turn it off. Check again after
        # closing the book, since the HUD can take time to load on arrival.
        game.tap("q")
        frame = game.frame()
        if not _world(frame):
            raise RuntimeError("Quest world unavailable")
        if not read.tracker(frame):
            logger.info("Quest helper enable")
            game.enable()
        if not _world(game.frame()):
            raise RuntimeError("Quest world unavailable")
        game.tap("q")
        current = read.journal(game.frame())
        if not current or (current.kind, current.x, current.y) != (card.kind, card.x, card.y):
            raise RuntimeError("Quest card unverified")
        card = current
    if not card.tracked:
        game.select(card)
    if read.journal(game.frame()) != read.Card(card.kind, card.x, card.y, True):
        raise RuntimeError("Quest tracking unverified")
    game.tap("q")
    frame = game.frame()
    if not _world(frame) or not read.tracker(frame):
        raise RuntimeError("Quest tracking unverified")
    return card.kind


def _approach(game):
    logger.info("Quest approaching Ambrose")
    for step in range(11):
        frame = game.frame()
        if not _world(frame) or not read.ambrose_target(frame):
            raise RuntimeError("Quest destination unverified")
        if read.prompt(frame):
            fresh = game.frame()
            if not _world(fresh) or not read.prompt(fresh) or not read.ambrose_target(fresh):
                break
            game.tap("x")
            return
        fresh = game.frame()
        if (step == 10 or not _world(fresh) or not read.facing_forward(fresh)
                or not read.chamber(fresh) or not read.ambrose_target(fresh)):
            break
        game.hold("w", .19)
        game.wait(.24)
    raise RuntimeError("Quest prompt unverified")


def _conversation(game):
    logger.info("Quest speaking to Ambrose")
    story = False
    previous = None
    for _ in range(20):
        frame = game.frame()
        page = read.dialogue(frame)
        if not page:
            if previous is not None and _world(frame) and read.tracker(frame) and not read.ambrose_target(frame):
                return
            game.wait(.6)
            continue
        action, intro = page
        story |= intro
        if action == "accept" and not story:
            raise RuntimeError("Quest offer unverified")
        # Do not repeat a Space press on a delayed or unchanged page.
        signature = read.dialogue_ink(frame)
        if previous is not None and np.count_nonzero(cv2.absdiff(previous, signature)) < 600:
            game.wait(.5)
            continue
        fresh = game.frame()
        if (np.count_nonzero(cv2.absdiff(signature, read.dialogue_ink(fresh))) > 2000
                or read.dialogue(fresh) != page):
            game.wait(.3)
            continue
        previous = signature
        game.tap(" ")
        if action == "accept":
            return
    raise RuntimeError("Quest dialogue unverified")


def first_quest(game):
    if game.area[2:] != (3440, 1440):
        raise RuntimeError("Quest resolution unsupported")
    if _tracking(game) == "finder":
        _approach(game)
        _conversation(game)
        logger.info("Quest confirming story")
        for _ in range(40):
            game.wait(.5)
            frame = game.frame()
            if _world(frame) and read.tracker(frame) and not read.ambrose_target(frame):
                break
        else:
            raise RuntimeError("Quest tracking unverified")
        _tracking(game, require_main=True)
    logger.info("Quest main verified")


class QuestingAutomation(AutomationBase):
    def execute(self):
        try:
            first_quest(QuestGame())
        except OcrUnavailable:
            return ActionResult.failure_result("Quest OCR unavailable")
        except RuntimeError as exc:
            return ActionResult.failure_result(str(exc))
        return ActionResult.success_result("Main quest tracking verified")
