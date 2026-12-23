"""Resume a single seeded Couch Potatoes bed. Never retry a cast or a confirmation."""
from dataclasses import dataclass
import logging
import re
from typing import Callable

import cv2 as cv
import numpy as np

from src.automation.garden_inspection import house_items, open_plot, seed_count
from src.automation.garden_planting import _click
from src.energy import ENERGY_PER_SEED
from src.garden_aim import find_bed, same_view
from src.utils.energy_reader import _number
from src.utils.garden_reader import ScanStats, read_plant
from src.utils.garden_spell_menu import PLANT_ALL, SEEDS_TAB, UTILITY_TAB, SpellMenu, locate
from src.utils.pet_reader import _text

log = logging.getLogger("w101_bot")


def _plot(frame):
    return frame[120:1080, 573:-573]


def _green(region):
    return cv.inRange(cv.cvtColor(region, cv.COLOR_BGR2HSV), (28, 120, 52), (85, 255, 255))


def sprout(frame):
    """Find one green bulb near the measured bed center, ignoring its moving leaves."""
    bed = find_bed(_plot(frame))
    if (not bed or bed.estimated or not 1000 <= bed.width <= 1360
            or not 300 <= bed.height <= 460):
        return None
    x, y = 573 + bed.center[0], 120 + bed.center[1]
    dx, dy = bed.width // 4, bed.height // 3
    mask = _green(frame[y-dy:y+dy, x-dx:x+dx])
    blobs = [s for s in cv.connectedComponentsWithStats(mask)[2][1:] if s[4] >= 700]
    if len(blobs) == 1:
        left, top, width, height, area = map(int, blobs[0])
        if 32 <= width <= 62 and 28 <= height <= 56 and area <= 2500:
            return x-dx+left+width//2, y-dy+top+height//2


def _new_sprouts(frame, first, origin):
    """Return screen positions of nearby bulbs, excluding the older Plant All target."""
    px, py = first
    x, y = px-origin[0], py-origin[1]
    mask = _green(frame[y-120:y+120, x-350:x+350])
    # Leaves can connect adjacent rows. Keep the thick center of each bulb.
    cores = np.uint8(cv.distanceTransform(mask, cv.DIST_L2, 5) >= 11)
    for blob in cv.connectedComponentsWithStats(cores)[2][1:]:
        left, top, width, height, area = map(int, blob)
        dx, dy = left + width//2 - 350, top + height//2 - 120
        if 30 <= area <= 1100 and max(abs(dx), abs(dy)) > 65:
            yield px+dx, py+dy


@dataclass
class PlantedBed:
    """Keep the verified game's capture and guarded pointer for a hover-only scan."""
    capture: Callable
    menu: SpellMenu
    first: tuple
    attempts: int = 0

    def read_seedling(self, stats):
        self.attempts = 0
        # Give the new plants time to appear after the house counter settles.
        for delay in (.6, .8, 1.2, 2):
            self.menu.wait(delay)
            points = list(_new_sprouts(self.capture(), self.first, self.menu.view.area[:2]))
            if points:
                break
        partial = None
        for point in sorted(points, key=lambda p: abs(p[1]-self.first[1]))[:6]:
            self.attempts += 1
            self.menu.move((point[0]-3, point[1]+2), .22)
            self.menu.move(point, .08)
            for delay in (.75, .85):
                self.menu.wait(delay)
                reading = read_plant(self.capture(), stats=stats)
                if not reading or reading.stage != "Seedling" or reading.condition:
                    continue
                if reading.progress is not None:
                    return reading
                partial = reading
        return partial


def _preflight(capture, menu, baseline, remaining):
    previous = None
    selected = False
    cost = remaining * ENERGY_PER_SEED
    for _ in range(12):
        menu.wait(.25)
        frame = capture()
        items = house_items(frame)
        energy = _number(frame[21:63, 1964:2044])
        seeds = seed_count(frame)
        state = items, energy, seeds
        if items and state == previous:
            used, capacity = map(int, items.split("/"))
            if (used == baseline + 1 and used + remaining <= capacity
                    and energy is not None and energy >= cost):
                if seeds == remaining:
                    log.info("Plant All ready items=%s seeds=%d energy=%d", items, seeds, energy)
                    return items
                if seeds is None and not selected:
                    menu.select(SEEDS_TAB)
                    selected = True
        previous = state
    log.warning("Plant All check stopped items=%s seeds=%s energy=%s expected=%d remaining=%d cost=%d",
                items, seeds, energy, baseline+1, remaining, cost)


def _target(capture, menu, items, remaining):
    menu.select(UTILITY_TAB)
    for _ in range(10):
        menu.wait(.25)
        if menu.find(PLANT_ALL):
            break
    else:
        log.warning("Plant All stopped spell")
        return None

    before = capture()
    bulb = sprout(before)
    if not bulb:
        log.warning("Plant All stopped sprout")
        return None
    x, y = menu.view.area[:2]
    point = x + bulb[0], y + bulb[1]
    menu.move((point[0]-3, point[1]+2), .3)
    menu.move(point, .08)
    for delay in (.75, .45, .6):
        menu.wait(delay)
        reading = read_plant(capture(), stats=ScanStats())
        if reading:
            break
    if (not reading or reading.stage not in (None, "Seedling", "Young")
            or reading.condition in ("Dead", "Wilting", "Ready to harvest")):
        log.warning("Plant All stopped tooltip")
        return None

    menu.move(menu.park, .25)
    menu.wait(.5)
    fresh = capture()
    current = sprout(fresh)
    energy = _number(fresh[21:63, 1964:2044])
    if (not current or max(abs(a-b) for a, b in zip(bulb, current)) > 5
            or not same_view(_plot(before), _plot(fresh)) or house_items(fresh) != items
            or energy is None or energy < remaining * ENERGY_PER_SEED):
        log.warning("Plant All stopped changed")
        return None
    log.info("Plant All verified Couch Potatoes at %s", point)
    menu.select(PLANT_ALL)
    menu.move(point, targeting=True)
    menu.wait(.4)
    if not same_view(_plot(fresh), _plot(capture())):
        log.warning("Plant All stopped aim")
        return None
    _click(menu, point)
    log.info("Plant All target clicked")
    return point


def _question(frame):
    # Keep the title and question clear of the frame and the button hover effect.
    return cv.inRange(frame[590:780, 1330:2104], (0,)*3, (70,)*3)


def matches_question(text, remaining):
    """A Yes button alone also matches the sale warning."""
    text = " ".join(text.lower().split())
    return re.fullmatch(
        rf"plant all *[-–—] *couch potatoes are you sure you want to plant {remaining} seeds *\??",
        text) is not None


def _confirm(capture, menu, remaining):
    for _ in range(16):
        menu.wait(.3)
        frame = capture(dialog=True)
        button = locate(cv.cvtColor(frame[650:1050, 1300:2130], cv.COLOR_BGR2GRAY),
                        "confirm_plant_all", 1)
        if not button:
            continue
        bx, by = button[0]+1300, button[1]+650
        question = _question(frame)
        # The shorter Plant All dialog places Yes 24 px above the Crowns warning.
        if abs(bx-1732) > 10 or abs(by-856) > 10:
            log.info("Plant All unexpected Yes position x=%d y=%d", bx, by)
            log.warning("Plant All stopped question")
            return False
        if not matches_question(_text(cv.resize(question, None, fx=2, fy=2)), remaining):
            log.info("Plant All title or seed quantity mismatch expected=%d", remaining)
            log.warning("Plant All stopped question")
            return False
        x, y = menu.view.area[:2]
        point = x+bx, y+by
        menu.move(point, .25)
        menu.wait(.2)
        fresh = capture(dialog=True)
        yes = fresh[by-18:by+19, bx-95:bx+96]
        if (not np.array_equal(question, _question(fresh))
                or cv.inRange(yes, (0, 0, 85), (140, 120, 255)).mean() <= 140
                or _text(cv.inRange(yes, (0, 205, 205), (255,)*3)).upper() != "YES"):
            log.info("Plant All question or Yes button changed on hover")
            log.warning("Plant All stopped question")
            return False
        _click(menu, point)
        log.info("Plant All confirmed")
        menu.wait(.5)
        menu.move(menu.park, .25)
        return True
    log.warning("Plant All stopped missing")
    return False


def _verify(capture, menu, items, remaining):
    used, capacity = items.split("/")
    expected = f"{int(used)+remaining}/{capacity}"
    previous = None
    # The whole stack can disappear. An unreadable seed slot is never proof of zero.
    for _ in range(40):
        menu.wait(.55)
        current = house_items(capture(dialog=True))
        if current != previous:
            log.info("Plant All sample items=%s", current)
        if current == previous == expected:
            log.info("Plant All verified items=%s planted=%d", current, remaining)
            return True
        previous = current
    log.warning("Plant All unconfirmed items=%s expected=%s", current, expected)
    return False


def plant_remaining(session, baseline):
    capture, menu, target = open_plot(session, baseline, planting=True)
    remaining = target - 1
    if remaining < 1:
        raise RuntimeError("Plant All needs a target of at least two plants.")
    items = _preflight(capture, menu, baseline, remaining)
    point = _target(capture, menu, items, remaining) if items else None
    if not point or not _confirm(capture, menu, remaining):
        return False
    if not _verify(capture, menu, items, remaining):
        return False
    return PlantedBed(capture, menu, point)
