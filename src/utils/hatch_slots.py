"""Check the wizard's hatching slot, independently of any egg incubation timer."""
from functools import lru_cache
from pathlib import Path
import re

import cv2 as cv
import numpy as np

from src.navigation.vision import _ink, _near
from src.utils.character_stats import BOOK
from src.utils.kiosk_screen import _box, _gray
from src.utils.pet_menu import Unreadable
from src.utils.pet_reader import _text
from src.utils.pet_training import _click, _close_pet_book, _in_world, _wait_for, find_panel


@lru_cache(maxsize=1)
def _masks():
    with np.load(Path(__file__).resolve().parents[2] / "assets/templates/game/hatch_slots.npz") as data:
        return dict(data)


def _book(frame):
    box = BOOK.locate(frame)
    if box:
        # Right page in character-book units relative to (1700, 200).
        page = _box(frame, box.point(1700, 200), box.scale, (600, 1060))
        if page is not None:
            return box, page


def _slots(page):
    return _near(_ink(page), _masks()["title"], 1, (305, 179), 6)[0] >= .73


def _status(page):
    """Return a countdown, zero for a positive ready match, or None if absent."""
    gray = _gray(page)
    rows = [y for y in range(285, 900, 102)
            if _near(gray, _masks()["pet"], 1, (517, y), 8)[0] >= .73]
    if not rows:
        return None
    if len(rows) != 1:
        raise Unreadable("Multiple hatching rows. Check Time Slots.")
    y, = rows
    text = cv.inRange(page[y-30:y+30, 150:480], (0, 190, 214), (85, 255, 255))
    if _near(text, _masks()["ready"], 1, (168, 28), 6)[0] >= .84:
        return 0
    timer = re.fullmatch(r"(\d{1,2}):([0-5]\d):([0-5]\d)", _text(text))
    if timer:
        h, m, s = map(int, timer.groups())
        seconds = h*3600 + m*60 + s
        if seconds:
            return seconds
    raise Unreadable("Couldn’t verify the pet timer or Slot Ready. No hatch attempted.")


def _next_page(page):
    arrow = page[978:1046, 478:546]
    return (cv.inRange(arrow, (0, 0, 133), (120, 152, 255)).mean() > 50
            and _near(_gray(page), _masks()["arrow"], 1, (512, 1012), 6)[0] >= .58)


def _point(box, x, y):
    return tuple(round(n) for n in box.point(x, y))


def _open_slots(game):
    frame = game.frame()
    if find_panel(frame) is not None:
        _close_pet_book(game)
        frame = game.frame()
    if not _book(frame):
        if not _in_world(frame):
            raise Unreadable("Couldn’t confirm the world before checking the hatch timer.")
        game._tap("c")
    box, page = _wait_for(game, _book, "Couldn’t open Character to check the hatch timer.")
    if not _slots(page):
        if _near(_gray(page), _masks()["watch"], 1, (464, 83), 7)[0] < .70:
            raise Unreadable("Couldn’t find the Time Slots tab.")
        _click(game, _point(box, 2164, 283), "Time Slots",
               verify=lambda f: (live := _book(f)) and live[0] == box and not _slots(live[1]))
    # Park outside the tab and the arrow so tooltips can't obscure the timer.
    def read(frame):
        live = _book(frame)
        if live and live[0] == box and _slots(live[1]):
            return live[1]

    def settle():
        game.move(tuple(a+b for a, b in zip(game.area, _point(box, 1700, 620))), seconds=.12)
        game.wait(.2)
        return _wait_for(game, read, "Couldn’t confirm Time Slots.")

    page = settle()
    if _status(page) is None and _next_page(page):
        _click(game, _point(box, 2212, 1212), "next Time Slots page",
               verify=lambda f: (live := read(f)) is not None and _status(live) is None)
        page = settle()
    return page, read


def hatch_cooldown(game, report):
    report("Checking the hatching cooldown in Character → Time Slots…")
    page, read = _open_slots(game)
    first = _status(page)
    game.wait(.2)
    second = _status(_wait_for(game, read, "Time Slots changed. Check the hatching cooldown."))
    if (first is None or second is None or bool(first) != bool(second)
            or not 0 <= first - second <= 3):
        raise Unreadable("Couldn’t confirm the hatching slot twice. No hatch attempted.")
    game._tap("c")
    _wait_for(game, lambda f: not _book(f) and _in_world(f) or None,
              "Couldn’t confirm Character closed after checking the hatch timer.")
    return second
