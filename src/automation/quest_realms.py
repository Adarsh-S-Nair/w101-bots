"""Keep a verified Perfect realm, or select a random quiet alternative."""
from concurrent.futures import ThreadPoolExecutor
import random
import re

import cv2

from src.utils.logger import logger
from src.utils.quest_reader import _black, _read
from src.utils.pet_reader import _text


def _light(patch):
    return cv2.inRange(patch, (190, 190, 0), (255, 255, 255))


def realm_open(frame):
    return (frame.shape[:2] in ((1440, 3439), (1440, 3440))
            and _read(_black(frame[164:209, 1580:1820])) == "realms"
            and _read(_black(frame[374:427, 1250:1510])) == "yourrealm")


def current(frame):
    if realm_open(frame):
        name = _read(_black(frame[449:498, 1240:1540]))
        if name.isalpha() and len(name) >= 2:
            return name


def _loaded_name(game):
    # The panel and cooldown can precede the server's realm list by
    # several frames. Only retry blank reads, never a different name.
    for _ in range(10):
        name = current(game.frame())
        if name:
            return name
        game.wait(.25)


def _page(frame):
    number = _text(_black(frame[1106:1166, 1310:1460]))
    match = re.fullmatch(r"([1-9])/([1-9])", number)
    if match and match[1] <= match[2]:
        return int(match[1]), int(match[2])
    raise RuntimeError("Quest realms unverified")


def _row(frame, y):
    name = _read(_light(frame[y-23:y+24, 1149:1430]))
    population = _read(_light(frame[y-23:y+24, 1440:1630]))
    if population == "perfect" and name.isalpha() and len(name) >= 2:
        return name


def _options(frame, original):
    # Only white rows are available. A selected or current row is cyan.
    for i in range(7):
        y = round(652 + i*63.5)
        if cv2.countNonZero(cv2.inRange(frame[y-22:y+23, 1440:1630],
                                         (200, 200, 200), (255, 255, 255))) < 180:
            continue
        name = _row(frame, y)
        if name and name != original:
            yield name, y


def _arrow(frame, x):
    return cv2.countNonZero(cv2.inRange(frame[1117:1155, x-20:x+21],
                                        (0, 0, 110), (70, 80, 255))) > 400


def _click(game, point, guard):
    game.combat_click(point, guard)
    game.wait(.35)


def _visit(game, page, total, wanted, original):
    while page != wanted:
        direction = 1 if wanted > page else -1
        x = 1536 if direction == 1 else 1238
        _click(game, (x, 1136), lambda f: current(f) == original and
               _page(f) == (page, total) and _arrow(f, x))
        page += direction
        if _page(game.frame()) != (page, total):
            raise RuntimeError("Quest realm changed")
    return page


def _current_row(frame, original):
    # Both white and cyan labels are readable. Color alone cannot tell
    # a selected row from our current realm.
    rows = [round(652 + i*63.5) for i in range(7)]
    with ThreadPoolExecutor(max_workers=4) as pool:
        names = pool.map(_read, [_light(frame[y-23:y+24, 1149:1430]) for y in rows])
        matches = [y for y, name in zip(rows, names) if name == original]
    return matches[0] if len(matches) == 1 else None


def _find(game, original):
    page, total = _page(game.frame())
    # Search for the live current row first, including later pages.
    order = [page, *range(page+1, total+1), *range(page-1, 0, -1)]
    for wanted in order:
        page = _visit(game, page, total, wanted, original)
        frame = game.frame()
        y = _current_row(frame, original)
        if y is None:
            continue
        if _row(frame, y) == original:
            check = game.frame()
            if current(check) != original or _row(check, y) != original:
                raise RuntimeError("Quest realm changed")
            return original, y
        break
    pages = list(range(1, total+1))
    random.shuffle(pages)
    for wanted in pages:
        page = _visit(game, page, total, wanted, original)
        frame = game.frame()
        if current(frame) != original:
            raise RuntimeError("Quest realm changed")
        options = list(_options(frame, original))
        if options:
            return random.choice(options)
    raise RuntimeError("Quest quiet realm unavailable")


def _cooldown(frame):
    label = frame[1185:1229, 1195:1580]
    grey = cv2.inRange(label, (40, 40, 40), (140, 140, 140))
    digits = cv2.inRange(label, (0, 200, 200), (85, 255, 255))
    return cv2.countNonZero(grey) > grey.size * .5 and cv2.countNonZero(digits) > 60


def _ready(frame, original, name, y):
    label = frame[1185:1229, 1195:1580]
    # Selection adds a gold band behind the white text. Cyan marks our
    # current realm, never the proposed destination.
    selected = frame[y-19:y+20, 1155:1620]
    return (current(frame) == original and _row(frame, y) == name
            and cv2.countNonZero(cv2.inRange(selected, (45, 85, 100), (90, 140, 170))) > selected.size * .18
            and _read(cv2.inRange(label, (0, 210, 210), (255, 255, 255))) == "gotorealm")


def choose_realm(game, world):
    logger.info("Quest checking realms")
    game.realms()
    original = _loaded_name(game)
    if not original:
        raise RuntimeError("Quest realms unverified")
    name, y = _find(game, original)
    if name == original:
        game.realms()
        closed = game.frame()
        if realm_open(closed) or not world(closed):
            raise RuntimeError("Quest world unavailable")
        logger.info("Quest staying in Perfect realm")
        return
    logger.info("Quest realm candidate %s -> %s (Perfect)", original, name)
    # Clicks during cooldown are ignored. Wait for the yellow countdown
    # on the disabled grey button to clear before selecting a row.
    deadline = game.clock() + 65
    while _cooldown(game.frame()):
        if game.clock() >= deadline:
            raise RuntimeError("Quest realm selection unverified")
        game.wait(.8)
    _click(game, (1290, y), lambda f: current(f) == original and _row(f, y) == name)
    if not _ready(game.frame(), original, name, y):
        raise RuntimeError("Quest realm selection unverified")
    _click(game, (1385, 1205), lambda f: _ready(f, original, name, y))
    deadline = game.clock() + 35
    while game.clock() < deadline:
        game.wait(.4)
        frame = game.frame()
        if world(frame) and not realm_open(frame):
            game.wait(.6)
            game.realms()
            if _loaded_name(game) != name or _loaded_name(game) != name:
                raise RuntimeError("Quest realm switch unverified")
            game.realms()
            closed = game.frame()
            if realm_open(closed) or not world(closed):
                raise RuntimeError("Quest world unavailable")
            logger.info("Quest quiet realm verified")
            return
    raise RuntimeError("Quest realm switch unverified")
