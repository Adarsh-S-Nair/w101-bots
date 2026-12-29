"""Hatch a named egg on the calibrated Backpack layout, then verify both talent views."""
from dataclasses import replace
from functools import lru_cache
from pathlib import Path
import re
import time

import cv2 as cv
import numpy as np

from src.navigation.vision import _ink, _near
from src.pet_eggs import EARLY_HATCH_LIMIT, load_eggs, name_key, replace_egg
from src.utils import kiosk_hatch, kiosk_screen as screen
from src.utils.backpack import backpack_open as _full_backpack
from src.utils.character_stats import hud_energy
from src.utils.pet_menu import Unreadable, find_panel
from src.utils.pet_reader import _text
from src.utils.pet_scan import _read_views
from src.utils.pet_training import _click, _find_pet


@lru_cache(maxsize=1)
def masks():
    with np.load(Path(__file__).resolve().parents[2] / "assets/templates/game/backpack_egg.npz",
                 allow_pickle=False) as data:
        return dict(data)


PETS = (1866, 300)
HATCH = (1756, 1202)
YES = (1733, 881)
NO = (1982, 881)
PREVIOUS = (1804, 1110)
NEXT = (2200, 1110)


def _icon(frame, name, point):
    if name == "green" and cv.inRange(frame[1167:1237, 1721:1791], (0, 65, 0), (70, 255, 95)).mean() < 30:
        return False
    gray = screen._gray(frame)
    return any(_near(gray, masks()[name], scale, point, 4)[0] >= .80 for scale in (1., 1.15, 1.25))


def backpack_open(frame):
    # A capture may omit a few bottom pixels without shifting the book.
    if frame.shape[1] == 3440 and 1280 <= frame.shape[0] < 1440:
        frame = cv.copyMakeBorder(frame, 0, 1440-frame.shape[0], 0, 0, cv.BORDER_CONSTANT)
    return _full_backpack(frame)


def _pets(frame):
    return (backpack_open(frame) and _icon(frame, "pig", PETS)
            and _near(screen._gray(frame), masks()["tab"], 1, (1866, 296), 4)[0] > .90
            and frame[253:263, 1827:1906, 1].mean() > 135)


def _row_mask(frame, y):
    row = frame[y-18:y+18, 1785:2225]
    if np.ptp(row, axis=2).mean() < 12:
        return cv.inRange(row, (55,)*3, (200,)*3)
    return screen._button_text(row)


def egg_row(frame, egg, *, allow_missing=False):
    if not _pets(frame):
        raise Unreadable("Select the Pets tab in the Backpack.")
    matches = []
    dim = 0
    target = name_key(egg.name)
    for i in range(8):
        y = 408 + round(i*83.7)
        field = _row_mask(frame, y)
        if field.mean() > 2:
            gray = np.ptp(frame[y-18:y+18, 1785:2225], axis=2).mean() < 12
            if gray:
                dim += 1
            name = name_key(_text(field))
            if gray and name != target:
                # Thin gray letters can pick up punctuation at native size.
                # Re-read the pixels, never strip characters to force a match.
                name = name_key(_text(cv.resize(field, None, fx=2, fy=2, interpolation=cv.INTER_CUBIC)))
            if name == target:
                matches.append(y)
    if dim > 1:
        raise Unreadable("Multiple dimmed rows. Verify the egg in the Backpack before paying.")
    if not matches and allow_missing:
        return None
    if len(matches) != 1:
        raise Unreadable(f"Couldn’t verify exactly one {egg.name} on this page. No early hatch fee paid.")
    return matches[0]


def _same_selection(frame, y, label):
    return (_pets(frame) and np.ptp(frame[y-18:y+18, 1785:2225], axis=2).mean() < 12
            and np.array_equal(_row_mask(frame, y), label))


def _park(game):
    # Read the list away from hover highlights and tooltips, including on retry.
    game.move((game.area[0]+1690, game.area[1]+410), seconds=.1)
    game.wait(.25)


def _page_number(frame):
    # The counter and both paging arrows are absent on a single-page list.
    text = _text(_ink(frame[1070:1148, 1880:2120])).replace(" ", "")
    match = re.fullmatch(r"([1-9]\d?)/([1-9]\d?)", text)
    if match:
        page, total = map(int, match.groups())
        if (page <= total and (page > 1) == screen._red_arrow(frame, *PREVIOUS, "left")
                and (page < total) == screen._red_arrow(frame, *NEXT, "right")):
            return page, total


def _turn_page(game, frame, page, total, step):
    point, direction = (NEXT, "right") if step > 0 else (PREVIOUS, "left")
    counter = np.s_[1070:1148, 1880:2120]

    def unchanged(live):
        return (_pets(live) and np.array_equal(_ink(frame[counter]), _ink(live[counter]))
                and screen._red_arrow(live, *point, direction))

    _click(game, point, "Backpack page", verify=unchanged)
    _park(game)
    return _wait(game, lambda f: _pets(f) and _page_number(f) == (page + step, total),
                 "Couldn’t verify the Backpack page turn. No early hatch fee paid.")


def _find_egg(game, frame, egg, report):
    y = egg_row(frame, egg, allow_missing=True)
    if y is not None:
        return frame, y
    pages = _page_number(frame)
    if pages:
        start, total = pages
        page = start
        # Start on any page. Visit the nearer end first, then the other
        # end, crossing previously checked pages without rescanning them.
        ends = (1, total) if start - 1 <= total - start else (total, 1)
        seen = {start}
        for end in ends:
            step = 1 if end > page else -1
            while page != end:
                frame = _turn_page(game, frame, page, total, step)
                page += step
                if page in seen:
                    continue
                seen.add(page)
                report(f"Looking for {egg.name} · Backpack page {page}/{total}")
                y = egg_row(frame, egg, allow_missing=True)
                if y is not None:
                    return frame, y
    raise Unreadable(f"Couldn’t verify {egg.name} in Backpack → Pets. No early hatch fee paid.")


def _select_egg(game, frame, egg, report):
    frame, y = _find_egg(game, frame, egg, report)
    label = _row_mask(frame, y)
    if _same_selection(frame, y, label) and _icon(frame, "green", HATCH):
        return frame, y, label

    # Selection is reversible. The name can change color or disappear under
    # the pointer, so guard the page during the click and verify the result.
    report(f"Selecting {egg.name} in the Backpack…")
    _click(game, (2000, y), egg.name, verify=_pets)
    _park(game)
    game.wait(.15)
    selected = game.frame()
    if egg_row(selected, egg) != y:
        raise Unreadable("The selected egg changed. No payment sent.")
    return selected, y, _row_mask(selected, y)


def _prompt(frame):
    if frame.shape[1] != 3440 or frame.shape[0] < 1280:
        return False
    ink = _ink(frame)
    buttons = screen._button_text(frame)
    return (_near(ink, masks()["title"], 1, (1716, 596), 4)[0] >= .90
            and _near(ink, masks()["question"], 1, (1718, 702), 4)[0] >= .90
            and _near(buttons, kiosk_hatch.masks()["yes"], 1, YES, 4)[0] >= .81
            and _near(buttons, kiosk_hatch.masks()["no"], 1, NO, 4)[0] >= .81
            and _icon(frame, "green", HATCH))


def _price(frame):
    field = _ink(frame)[724:786, 1335:2100]
    text = _text(field)
    # Verify a glyph for every digit and the five characters of "gold?".
    glyphs = [c for c in cv.connectedComponentsWithStats(field)[2][1:] if c[4] > 25]
    match = re.fullmatch(r"([1-9][0-9]{0,4}) gold\?", text)
    if not match or int(match[1]) > EARLY_HATCH_LIMIT or len(glyphs) != len(match[1]) + 5:
        raise Unreadable(f"Expected a hatch fee up to {EARLY_HATCH_LIMIT:,} gold. No payment sent.")
    return int(match[1])


def _wait(game, check, message):
    for _ in range(25):
        game.wait(.18)
        frame = game.frame()
        if check(frame):
            return frame
    raise Unreadable(message)


def _confirm(game, egg, path, before, report):
    prompt = _wait(game, _prompt, "Couldn’t verify Hatch Egg Now. No payment sent.")
    # The dialog obscures the name. Verify the exposed ends of all rows
    # against the selection we just read, allowing for the modal's dimming.
    edge = np.s_[380:1020, 2145:2230]
    if cv.absdiff(cv.convertScaleAbs(before[edge], alpha=.65), prompt[edge]).mean() > 4:
        raise Unreadable("Backpack changed before payment.")
    amount = _price(prompt)
    report(f"Hatching {egg.name} for {amount:,} gold…")
    target = tuple(a+b for a, b in zip(game.area, YES))
    game.move(target, seconds=.12)
    current = game.frame()
    if (not _prompt(current) or not np.array_equal(prompt[edge], current[edge])
            or not np.array_equal(prompt[724:786, 1335:2100], current[724:786, 1335:2100])
            or time.time() >= egg.ready):
        raise Unreadable("The egg or price changed. No payment sent.")
    # Commit the hold first. Even a crash after mouse-down cannot retry Yes.
    replace_egg(path, egg, replace(egg, submitted=amount))
    game._click_at_cursor(target)
    game._confirm_release("Hatch Egg Now")
    return _wait(game, _pets, f"Payment attempted once. Check {egg.name} in Pets.")


def _open_bag(game):
    frame = game.frame()
    if _prompt(frame):
        # An inherited modal hides the target name. Cancel and reselect it.
        _click(game, NO, "No", verify=_prompt)
    elif not backpack_open(frame):
        if hud_energy(frame) is None:
            raise Unreadable("Enter the world or open Backpack → Pets.")
        game._tap("b")
    _park(game)
    frame = _wait(game, backpack_open, "Open Backpack → Pets and try again.")
    if not _pets(frame):
        if not _icon(frame, "pig", PETS):
            raise Unreadable("Show the Backpack tab with the flying pig.")
        _click(game, PETS, "Backpack pets", verify=backpack_open)
        _park(game)
        frame = _wait(game, _pets, "Couldn’t confirm Backpack → Pets.")
    return frame


def hatch_and_read(game, egg, path, report):
    saved = load_eggs(path)
    if (egg.existing or not egg.body or not egg.goal or egg not in saved
            or sum(name_key(e.name) == name_key(egg.name) for e in saved) != 1):
        raise Unreadable("The saved egg changed or has a duplicate name. Scan your pets.")
    frame = game.frame()
    verify_only = egg.submitted or time.time() >= egg.ready
    if find_panel(frame) is None and (not verify_only or backpack_open(frame)):
        report(f"Looking for {egg.name} in the Backpack…")
        frame = _open_bag(game)
        if not verify_only:
            frame, y, label = _select_egg(game, frame, egg, report)
            if _icon(frame, "green", HATCH):
                if not _same_selection(frame, y, label):
                    raise Unreadable("Couldn’t confirm the selected egg. No payment sent.")
                # The button can grow on hover. Check the selected row instead.
                _click(game, HATCH, "Hatch Egg Now", verify=lambda f: _same_selection(f, y, label))
                _confirm(game, egg, path, frame, report)
        if not _pets(game.frame()):
            raise Unreadable("The Backpack changed. Check the pet before continuing.")
        game._tap("b")
        _wait(game, lambda f: not backpack_open(f) and hud_energy(f) is not None,
              "Close the Backpack and check the new pet.")
    report(f"Verifying {egg.name} in Pets…")
    menu, pet = _find_pet(game, egg, report)
    child, menu, _ = _read_views(game, report, menu, pet, None, require_both=True)
    if child.key != egg.key or child.age != "Baby" or not child.has_xp:
        raise Unreadable("Couldn’t verify the new baby. Scan the collection before training.")
    return child, menu
