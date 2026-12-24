"""Record a verified egg before dismissing its creation notice."""
from dataclasses import replace
from functools import lru_cache
from pathlib import Path
import re
import time

import cv2 as cv
import numpy as np

from src.navigation.vision import _ink, _near
from src.pet_collection import RARITIES, load_collection
from src.pet_eggs import Egg, save_egg
from src.utils import kiosk_screen as screen
from src.utils.kiosk_hatch import _move, _panel
from src.utils.pet_menu import Unreadable, _lines, _talent
from src.utils.pet_reader import _text
from src.utils.backpack_egg import backpack_open
from src.utils.character_stats import hud_energy


@lru_cache(maxsize=1)
def masks():
    with np.load(Path(__file__).resolve().parents[2] / "assets/templates/game/pet_egg.npz",
                 allow_pickle=False) as data:
        return dict(data)


def _close_at(frame, point, scale):
    gray = screen._gray(frame)
    return any(_near(gray, masks()["close"], scale*z, point, 5)[0] >= .78 for z in (1., 1.2, .85))


def _result(frame, page):
    image = _panel(frame, page)
    ink = _ink(image)
    if (_near(ink, masks()["created"], 1., (585, 223), 5)[0] < .80
            or _near(ink, masks()["timer"], 1., (584, 823), 5)[0] < .80
            or not _close_at(image, (1051, 967), 1.)):
        return None
    for panel, dx in zip(page.comparison.panels, (0, 638)):
        name = screen._gray(panel[2:44, 82:455])
        live = screen._gray(image[2:44, dx+82:dx+455])
        if cv.matchTemplate(live, name, cv.TM_CCOEFF_NORMED)[0, 0] < .94:
            return None
    return ink


def parse_egg(message, timer, parent, donor, observed):
    text = " ".join(message.replace("’", "'").split())
    match = re.fullmatch(r"Your ([A-Za-z][A-Za-z' -]{0,55} Egg) was just created! "
                         r"Its name is ([A-Za-z][A-Za-z' -]{0,58}[A-Za-z'])\.", text)
    if not match:
        raise Unreadable("Couldn’t verify the new egg’s name or type. Leave the notice open.")
    countdown = re.fullmatch(r"(?:(\d{1,3}) hours? )?(?:(\d{1,2}) minutes? )?(\d{1,2}) seconds?\.?",
                             " ".join(timer.split()))
    if not countdown:
        raise Unreadable("Couldn’t read the egg timer. Leave the notice open.")
    hours, minutes, seconds = (int(n or 0) for n in countdown.groups())
    if hours >= 168 or minutes >= 60 or seconds >= 60:
        raise Unreadable("Unexpected egg timer.")
    return Egg(match[2], match[1], parent, donor, observed, observed + hours*3600 + minutes*60 + seconds)


def donor_pool(panel, donor):
    """Keep same-name kiosk pets distinct. Never copy a different donor’s hidden slots."""
    gold = cv.inRange(panel, (0, 205, 205), (85, 255, 255))
    dark = cv.inRange(panel, (0,)*3, (68,)*3)
    rows = range(386, 1000, 66)
    hidden = [y for y in rows if gold[y:y+40, 23:463].mean() <= 2]
    try:
        labels = [_talent(s) for s in _lines([dark[y:y+40, 23:463] for y in hidden])]
    except Unreadable:
        return ()
    if (len(labels) != len(hidden) or len(hidden) + len(donor.talents) != 10
            or not all(s in RARITIES for s in labels)):
        return ()
    slots = dict(zip(hidden, labels))
    active = iter(donor.talents)
    return tuple(slots[y] if y in slots else next(active) for y in rows)


def record_result(game, page, parent, donor, path, report, trace, *, goal=None, partner=None):
    report("Reading the new egg…")
    for _ in range(24):
        game.wait(.2)
        ink = _result(game.frame(), page)
        if ink is not None:
            break
    else:
        raise Unreadable("Hatch submitted. Check for the egg before starting another search.")
    observed = int(time.time())
    label = ink[251:361, 185:982]
    egg = parse_egg(_text(label), _text(ink[852:910, 170:1000]), parent, donor, observed)
    if goal and partner:
        egg = replace(egg, goal=goal.name, body=goal.body, donor_caps=partner.displayed_stats,
                      donor_pool=donor_pool(page.comparison.panels[1], partner))
    live = _result(game.frame(), page)
    if live is None or not np.array_equal(label, live[251:361, 185:982]):
        raise Unreadable("The egg notice changed before saving.")
    try:
        egg = save_egg(path, egg, load_collection(path.with_name("pet-collection.json")))
    except (OSError, ValueError) as exc:
        raise Unreadable("Couldn’t save the egg. The notice was left open.") from exc
    trace(egg=egg.name, kind=egg.kind, ready=egg.ready)
    report(f"{egg.name} · Saved {egg.kind}")
    target = _move(game, page, 1051, 967)
    live = _result(game.frame(), page)
    if live is None or not np.array_equal(label, live[251:361, 185:982]):
        raise Unreadable("The saved egg notice changed before closing.")
    game._click_at_cursor(target)
    game._confirm_release("Egg notice")
    return egg


def open_backpack(game, page, report):
    report("Opening the Backpack for the new egg…")
    closed = set()
    opened = False
    clear = 0
    for _ in range(24):
        game.wait(.16)
        frame = game.frame()
        if backpack_open(frame):
            return
        if opened:
            continue
        if _result(frame, page) is not None:
            continue
        live = screen.comparison(frame)
        if live and live.state != page.state:
            raise Unreadable("The kiosk pair changed. The egg is saved.")
        if live:
            detect, button, label = screen.comparison, (1287, 1067), "Kiosk"
        else:
            live = screen.catalog(frame)
            detect, button, label = screen.catalog, (1367, 1001), "Browse Pets"
        if live:
            clear = 0
            if label in closed:
                continue
            point = tuple(round(o + v*live.scale) for o, v in zip(live.origin, button))
            if not _close_at(frame, point, live.scale):
                raise Unreadable(f"Couldn’t locate the {label} close button.")
            target = _move(game, live, *button)
            frame = game.frame()
            check = detect(frame)
            if (not check or check.state != live.state or check.origin != live.origin
                    or check.scale != live.scale or not _close_at(frame, point, live.scale)):
                raise Unreadable(f"Couldn’t verify the {label} close button.")
            game._click_at_cursor(target)
            game._confirm_release(label)
            closed.add(label)
            continue
        if hud_energy(frame) is None or screen.home(frame):
            clear = 0
            continue
        clear += 1
        if clear >= 2:
            game._tap("b")
            opened = True
    raise Unreadable("The egg is saved. Couldn’t confirm the Backpack opened.")
