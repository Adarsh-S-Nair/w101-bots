"""Confirm one kiosk hatch, including the optional Exclusive Pet Alert."""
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
    return _same_pair(image, page, 760)


def _same_pair(image, page, talent_top):
    # The taller Exclusive Pet Alert covers more of the lower talents. Compare
    # only visible rows along with the names and bodies behind each prompt.
    for panel, x in zip(page.comparison.panels, (0, 638)):
        behind = image[:, x:x+540]
        for region in (np.s_[2:44, 82:455], np.s_[80:137, 65:524], np.s_[talent_top:1019, 23:463]):
            if cv.matchTemplate(screen._gray(behind[region]), screen._gray(panel[region]),
                                cv.TM_CCOEFF_NORMED)[0, 0] < .94:
                return False
    return True


def _move(game, page, x, y):
    target = tuple(a + round(o + v*page.scale) for a, o, v in zip(game.area, page.origin, (x, y)))
    game.move(target, seconds=.12)
    game.wait(.06)
    return target


def _follow_up(image, page, price):
    dark = _ink(image)
    if _has(dark, "title", 586, 429):
        return "gold"
    title = _has(dark, "exclusive_title", 584, 380, .85)
    warning = _has(dark, "exclusive_warning", 586, 558, .85)
    buttons = screen._button_text(image)
    yes = _has(buttons, "yes", 601, 762)
    no = _has(buttons, "no", 850, 762)
    if title and warning and yes and no:
        # Compare the dimmed digits against the actual price read before Hatch.
        dimmed = cv.inRange(image[1048:1092, 190:376], (0, 118, 135), (96, 195, 195))
        if cv.matchTemplate(dimmed, price, cv.TM_CCOEFF_NORMED)[0, 0] >= .97 and _same_pair(image, page, 805):
            return "exclusive"
    if title or warning or yes or no or _has(buttons, "yes", 601, 714) or _has(buttons, "no", 850, 714):
        return "unclear"
    return None


def _finish_hatch(game, page, price, report, trace):
    # The first dialog can disappear briefly before the exclusive warning.
    # Give each dialog its own timeout and never click either one twice.
    for confirmed in (False, True):
        clear = 0
        for _ in range(20):
            game.wait(.15)
            prompt = _follow_up(_panel(game.frame(), page), page, price)
            if prompt == "exclusive" and not confirmed:
                report("Exclusive Pet Alert · Confirming the same pair…")
                target = _move(game, page, 601, 762)
                if _follow_up(_panel(game.frame(), page), page, price) != "exclusive":
                    raise Unreadable("The Exclusive Pet Alert changed. Check the hatch in Wizard101.")
                trace(hatch="exclusive_confirming", gold=HATCH_GOLD)
                game._click_at_cursor(target)
                game._confirm_release("Exclusive Pet Alert")
                trace(hatch="exclusive_confirmed", gold=HATCH_GOLD)
                break
            clear = clear + 1 if prompt is None else 0
            if clear >= (3 if confirmed else 10):
                return
        else:
            raise Unreadable("Yes was clicked once per verified prompt. Check the hatch in Wizard101.")


def submit_hatch(game, page, report, trace):
    """Verify the price before handling any follow-up warning."""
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
    report("Checking for an Exclusive Pet Alert…")
    _finish_hatch(game, page, price, report, trace)
    trace(hatch="submitted", gold=HATCH_GOLD)
