"""One paid kiosk confirmation, anchored to the verified comparison."""
from functools import lru_cache
from pathlib import Path

import cv2 as cv
import numpy as np

from src.navigation.vision import _ink, _near
from src.pet_strategy import HATCH_GOLD
from src.utils import kiosk_screen as screen
from src.utils.pet_menu import Unreadable
from src.utils.pet_reader import _text


@lru_cache(maxsize=1)
def masks():
    path = Path(__file__).resolve().parents[2] / "assets/templates/game/kiosk_hatch.npz"
    with np.load(path, allow_pickle=False) as data:
        return dict(data)


def _has(field, name, x, y, threshold=.78):
    return _near(field, masks()[name], 1, (x, y), 4)[0] >= threshold


def _panel(frame, page):
    image = screen._box(frame, page.origin, page.scale, (1180, 1108))
    if image is None:
        raise Unreadable("Keep the entire kiosk visible.")
    return image


def _offer(frame, page):
    live = screen.comparison(frame)
    if (not live or live.tooltip or live.origin != page.origin or live.scale != page.scale
            or live.state != page.state):
        raise Unreadable("The selected pair changed before Hatch.")
    text = screen._button_text(_panel(frame, page))
    if not (_has(text, "cost", 88, 1070, .68) and _has(text, "price", 268, 1070)
            and _has(text, "hatch", 478, 1071)):
        raise Unreadable("Couldn’t verify an enabled Hatch button for 45,000 gold.")
    return text[1048:1092, 190:376]


def _prompt(image, page):
    dark = _ink(image)
    buttons = screen._button_text(image)
    if not (_has(dark, "title", 586, 429) and _has(dark, "question", 586, 535)
            and _has(dark, "amount", 611, 582) and _has(dark, "gold", 717, 583)
            and _has(buttons, "yes", 601, 714) and _has(buttons, "no", 850, 714)):
        return False
    # The modal dims the comparison. Check the unobscured names, bodies and
    # lower talents as different listings can share a name.
    for panel, x in zip(page.comparison.panels, (0, 638)):
        behind = image[:, x:x+540]
        for region in (np.s_[2:44, 82:455], np.s_[80:137, 65:524], np.s_[760:1019, 23:463]):
            if cv.matchTemplate(screen._gray(behind[region]), screen._gray(panel[region]),
                                cv.TM_CCOEFF_NORMED)[0, 0] < .94:
                return False
    return True


def _move(game, page, x, y):
    target = tuple(a + round(o + v*page.scale) for a, o, v in zip(game.area, page.origin, (x, y)))
    game.move(target, seconds=.12)
    game.wait(.06)
    return target


def submit_hatch(game, page, report, trace):
    """Only the matching gold question may receive Yes. Neither click is retried."""
    report("Perfect match · Checking the kiosk price…")
    price = _offer(game.frame(), page)
    if _text(price) != str(HATCH_GOLD):
        raise Unreadable("The kiosk price must be 45,000 gold.")
    target = _move(game, page, 478, 1071)
    if not np.array_equal(_offer(game.frame(), page), price):
        raise Unreadable("The kiosk price changed before Hatch.")
    game._click_at_cursor(target)
    game._confirm_release("Hatch")
    report("Checking the Hatchmaking confirmation…")
    for _ in range(18):
        game.wait(.12)
        image = _panel(game.frame(), page)
        if _prompt(image, page):
            break
    else:
        raise Unreadable("Couldn’t verify the 45,000 gold Hatchmaking prompt. Yes was not clicked.")

    question = _ink(image)[559:610, 395:780]
    if _text(question) != f"pets for {HATCH_GOLD} gold?":
        raise Unreadable("Unexpected hatch price or currency. Yes was not clicked.")
    target = _move(game, page, 601, 714)
    image = _panel(game.frame(), page)
    if not _prompt(image, page) or not np.array_equal(question, _ink(image)[559:610, 395:780]):
        raise Unreadable("The Hatchmaking prompt changed. Yes was not clicked.")
    trace(hatch="confirming", gold=HATCH_GOLD)
    game._click_at_cursor(target)
    game._confirm_release("Yes")
    trace(hatch="submitted", gold=HATCH_GOLD)
    report("Hatch submitted · Checking that the prompt closed…")
    for _ in range(20):
        game.wait(.15)
        if not _has(_ink(_panel(game.frame(), page)), "title", 586, 429):
            return
    raise Unreadable("Yes was clicked once. Check the hatch in Wizard101 before trying again.")
