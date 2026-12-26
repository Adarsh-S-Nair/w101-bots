"""Inspect the Red Barn Farm bed, optionally placing one verified Couch Potato."""
import logging
import re

import cv2 as cv

from src.energy import ENERGY_PER_SEED, Energy
from src.garden_aim import bare_soil
from src.garden_auto import local_folder
from src.utils.energy_reader import _number
from src.utils.game_capture import GameFrame
from src.utils.garden_reentry import travel_state
from src.utils.garden_spell_menu import SEEDS_TAB, SpellMenu, locate
from src.utils.garden_targeting import View, parked_cursor, set_gardening
from src.utils.pet_reader import _text

log = logging.getLogger("w101_bot")


def _yellow(image):
    return cv.inRange(image, (0, 190, 200), (90, 255, 255))


def seed_stack(frame):
    """Return the matched Couch Potatoes slot and its own count together."""
    if frame.shape != (1440, 3440, 3):
        return None
    bar = cv.cvtColor(frame[1216:1344, :1236], cv.COLOR_BGR2GRAY)
    # Hover enlarges the artwork but leaves the count in place.
    name = "couch_potatoes_gardening_menu"
    point = locate(bar, name, 1) or locate(bar, name, 1.2)
    if not point:
        return None
    slot = round((point[0]-104)/119)
    x = 104 + 119*slot
    if not 0 <= slot < 10 or abs(point[0]-x) > 5 or abs(point[1]-51) > 5:
        return None
    mask = _yellow(frame[1296:1328, x-24:x+47])
    digits = sorted((int(left), int(width), int(height)) for left, _, width, height, area
                    in cv.connectedComponentsWithStats(mask)[2][1:] if area > 8)
    if (not 1 <= len(digits) <= 3 or any(not 20 <= h <= 26 for _, _, h in digits)
            or abs(sum(digits[-1][:2])-65) > 4):
        return None
    text = _text(mask).replace(" ", "")
    if len(text) == len(digits) and re.fullmatch(r"[1-9][0-9]{0,2}", text):
        return (x, 1280), int(text)


def seed_count(frame):
    stack = seed_stack(frame)
    return stack[1] if stack else None


def house_items(frame):
    if frame.shape != (1440, 3440, 3):
        return None
    tabs = cv.cvtColor(frame[1080:1200, 665:805], cv.COLOR_BGR2GRAY)
    if not locate(tabs, "utility_gardening_menu", 1):
        return None
    # This is the house item total, independent of the backpack and seed stack.
    items = _text(_yellow(frame[1366:1412, 425:608])).replace(" ", "")
    pair = re.fullmatch(r"(0|[1-9]\d{0,2})/([1-9]\d{0,2})", items)
    if pair:
        return items


def _read(frame, baseline):
    items = house_items(frame)
    if not items:
        return None
    diagnostics = {}
    soil = bare_soil(frame[120:1080, 573:-573], diagnostics=diagnostics)
    energy = _number(frame[21:63, 1964:2044])
    log.info("Garden inspection bare_soil=%s items=%s baseline=%d bed=%s", soil, items, baseline, diagnostics)
    return soil and int(items.split("/")[0]) == baseline, items, energy


def _inspect(capture, menu, baseline):
    # The HUD can be ready before the camera and pet finish moving. Only
    # matching positive readings end the wait early. Read visible seeds
    # independently so an uncertain bed doesn't hide a confirmed stack.
    previous = previous_count = None
    selected = False
    remaining = 8
    while remaining:
        remaining -= 1
        menu.wait(.18)
        frame = capture()
        reading = _read(frame, baseline)
        count = seed_count(frame) if reading else None
        empty = bool(reading and reading[0] and previous and reading[:2] == previous[:2])
        seeds = count if count == previous_count else None
        energy = reading[2] if reading and previous and reading[2] == previous[2] else None
        if empty and seeds is not None and energy is not None:
            return empty, seeds, energy
        if empty and not selected and count is None and previous_count is None:
            menu.select(SEEDS_TAB)
            selected = True
            remaining = 10
        previous, previous_count = reading, count
    return empty, seeds, energy


def open_plot(session, baseline, *, planting=False):
    import win32gui
    view = View(session)
    if view.area[2:] != (3440, 1440) or type(baseline) is not int or not 0 <= baseline <= 999:
        raise RuntimeError("Expected the calibrated farm layout and empty house item count.")
    target = Energy.load(local_folder().parent / "energy.json").plants
    window = win32gui.GetForegroundWindow()
    menu = SpellMenu(view, parked_cursor(view), planting=planting)

    def capture(*, dialog=False):
        menu.wait(0)
        image = GameFrame(session, window, view.area).capture((0, 0, 3440, 1440))
        menu.wait(0)
        if image is None or (not dialog and travel_state(image[960:, 2293:]) != "house"):
            raise RuntimeError("Could not confirm the farm during inspection.")
        return image

    capture()
    set_gardening(view, True)
    return capture, menu, target


def remaining_elders(session, baseline):
    """Reconcile the live plot with recovered seeds before walking a cleared front."""
    capture, menu, target = open_plot(session, baseline)
    previous = None
    selected = False
    for _ in range(12):
        menu.wait(.2)
        frame = capture()
        items = house_items(frame)
        seeds = seed_count(frame)
        if items and (items, seeds) == previous:
            used, capacity = map(int, items.split("/"))
            remaining = used - baseline
            if remaining == target or (0 <= remaining < target and seeds == target - remaining
                                       and baseline + target <= capacity):
                set_gardening(menu.view, False, wait=menu.wait)
                menu.wait(.35)
                # A full bed has no evidence of a partial harvest. Use normal detection.
                return None if remaining == target else remaining
            if seeds is None and not selected:
                menu.select(SEEDS_TAB)
                selected = True
        previous = items, seeds
    raise RuntimeError("Cannot verify remaining Elder plants and seeds.")


def inspect_plot(session, baseline, *, plant_one=False, full_cycle=False):
    capture, menu, target = open_plot(session, baseline)
    empty, seeds, energy = _inspect(capture, menu, baseline)
    cost = target * ENERGY_PER_SEED
    if plant_one is not True:
        log.info("Garden inspection empty=%s seeds=%s target=%d energy=%s cost=%d",
                 empty, seeds, target, energy, cost)
        return False

    log.info("First seed check empty=%s seeds=%s target=%d energy=%s cost=%d",
             empty, seeds, target, energy, cost)
    if not empty or seeds is None or seeds < target or energy is None or energy < cost:
        return False
    # Plant All consumes the whole stack. Avoid leaving a single plant when
    # the quantity or house capacity already rules out finishing the bed.
    if full_cycle:
        items = house_items(capture())
        if target < 2 or seeds != target or not items or baseline + target > int(items.split("/")[1]):
            log.warning("First seed full plot check failed")
            return False
    from src.automation.garden_planting import plant_center
    return plant_center(capture, menu, baseline, seeds, energy)
