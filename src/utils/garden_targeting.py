"""Shared visual targeting for mock and live gardening. Never casts a spell."""
import logging
import time
from time import perf_counter

import cv2
import numpy as np

from src.garden_aim import (find_bed, measure_ring, partial_preview, preview_side,
                            ring_pixels, same_view, stranded_arc)
from src.utils.garden_reentry import reenter_farm
from src.utils.garden_cursor import PointerInterrupted, guarded_cursor
from src.utils.garden_scan import game_area, garden_menu_open
from src.utils.garden_spell_menu import SPELLS, TABS

log = logging.getLogger("w101_bot")


class GardenObservationError(RuntimeError):
    """A bed or needs check failed before a spell was selected."""


def care_plan(steps):
    plan = [(step["category"].lower(), step["spell"].lower()) for step in steps]
    if not plan or any(category not in TABS or spell not in SPELLS for category, spell in plan):
        raise RuntimeError("Unsupported care plan. No spells selected.")
    return plan


class View:
    def __init__(self, session, stopped=None):
        self.stopped = stopped
        self.session = session
        self.area = game_area(session)
        if not self.area:
            raise RuntimeError("Wizard101 must be in front.")
        x, y, w, h = self.area
        self.bounds = x+w//6, y+h//12, x+w-w//6, y+3*h//4

    def check(self):
        if self.stopped is not None and self.stopped.is_set():
            raise RuntimeError("Stopped by the launcher.")
        if game_area(self.session) != self.area:
            raise RuntimeError("Wizard101 lost focus or the window changed.")

    def capture(self):
        from PIL import ImageGrab
        self.check()
        image = ImageGrab.grab(bbox=self.bounds, all_screens=True)
        self.check()
        return cv2.cvtColor(np.asarray(image), cv2.COLOR_RGB2BGR)


def set_gardening(view, opened, *, wait=None):
    import pyautogui
    view.check()
    current = garden_menu_open(view.session, view.area, require_active=not opened)
    view.check()
    if current == opened:
        return
    if wait:
        wait(0)
    pyautogui.press("g")
    for delay in (.2, .2, .35, .35, .35):
        (wait or time.sleep)(delay)
        view.check()
        current = garden_menu_open(view.session, view.area)
        view.check()
        if current == opened:
            if not opened:
                log.info("Gardening menu closed with G")
            return
    raise RuntimeError("Couldn’t confirm the Gardening menu " + ("opened." if opened else "closed."))


def parked_cursor(view):
    cursor = guarded_cursor(view)
    # Park outside the bed so the tooltip doesn't cover it between spells.
    x, y, w, h = view.area
    park = x+w//7, y+2*h//3
    log.info("Moving pointer clear of garden bed")
    try:
        cursor[1](park, None)
    except PointerInterrupted as error:
        # Only resume a dropped stroke at its exact last known point, before
        # selecting anything. Any additional movement or button aborts.
        if error.previous_point is None:
            raise
        cursor = guarded_cursor(view)
        if cursor[0] != error.previous_point:
            raise
        cursor[2](.25)
        log.info("Pointer stayed on the previous stroke point. Retrying initial park once.")
        cursor[1](park, None)
    log.info("Garden pointer parked, waiting for tooltips to clear")
    cursor[2](.45)
    return park, cursor[1], cursor[2]


class ViewChanged(RuntimeError):
    def __init__(self, frame):
        super().__init__("The garden view changed. Check that the whole bed is visible.")
        self.frame = frame


def sample(view, before, bed, wait, *, fast=False, previous=None, early_miss=False):
    first = None
    misses = 0
    # Capture back-to-back. The time budget is a ceiling for lag, never a
    # prerequisite for acting on two consistent observations.
    started = perf_counter()
    budget = 4 if fast and previous is None else 5
    checks = 0
    tolerance = max(5, bed.width*.01)
    while True:
        wait(0)  # Guard focus, cursor ownership and stop requests without sleeping.
        after = view.capture()
        last = measure_ring(before, after, bed)
        if last is None and not same_view(before, after):
            raise ViewChanged(after)
        checks += 1
        elapsed = perf_counter()-started
        misses = misses + 1 if last is None else 0
        if elapsed >= budget or (early_miss and misses == 3):
            log.info("Garden preview unverified checks=%d elapsed=%.3fs", checks, elapsed)
            return after, last, False
        if previous and last and abs(last.offset-previous.offset) < min(tolerance, abs(previous.offset)/2):
            # A lagging game may still show the old, stationary ring after a nudge.
            first = None
            continue
        if first and last and np.linalg.norm(
                np.subtract(first.ellipse[0], last.ellipse[0])) <= tolerance:
            log.info("Garden preview stable checks=%d elapsed=%.3fs offset=%d", checks, elapsed, last.offset)
            return after, last, True
        first = last


class StuckPreview(RuntimeError):
    """The same displaced circle survived the pointer sweep. No cast occurred."""


def aim_ring(view, before, bed, cursor, *, fast, restore=False, send, folder=None,
             detect_stuck=False):
    origin, move, wait = cursor
    current = view.capture()
    if not same_view(before, current):
        raise ViewChanged(current)
    dest = tuple(a+b for a, b in zip(view.bounds[:2], bed.center))
    send(step="Checking the circle", detail="Hands off the mouse. Do not click. Hold F8 to stop.")
    if fast:
        move(dest, None, targeting=True)
    else:
        move(dest, 5)
    after, last, stable = sample(view, before, bed, wait, fast=fast, early_miss=fast)
    if (fast or detect_stuck) and (last is None or (stable and abs(last.offset) >= bed.width*.12)):
        first_frame, first_ring = after, last
        clipped = stranded_arc(before, after, bed) if last is None else None
        # Record the first miss even if the game loses focus during the retry.
        save_crop(folder, "before-selection.png", before)
        save_crop(folder, "first-miss.png", after)
        log.info("Garden aim retry: preview=%s target=%s ring=%s",
                 clipped or preview_side(before, after, bed) or "unclear", dest, last)
        send(step="Adjusting aim", detail="Waiting for the circle to follow the pointer. Do not click.")
        move((dest[0] - round(bed.width*.07), dest[1]), .24, targeting=True)
        move(dest, .42, targeting=True)
        after, last, stable = sample(view, before, bed, wait, fast=True)
        if detect_stuck:
            stuck = None
            if clipped and last is None and stranded_arc(before, after, bed) == clipped:
                mask = ring_pixels(before, first_frame)
                if np.mean(ring_pixels(before, after)[mask]) > .4:
                    stuck = clipped
            elif (first_ring and last and stable and abs(last.offset) >= bed.width*.12
                  and abs(last.offset-first_ring.offset) < bed.width*.01):
                stuck = "left" if last.offset < 0 else "right"
            if stuck:
                save_crop(folder, "stuck-preview.png", after)
                raise StuckPreview(stuck)
    # A small offset is harmless when both margins already have room.
    # Avoid nudging a stable covering ring just to center it cosmetically.
    if (stable and bed.width*.012 < abs(last.offset) < bed.width*.12
            and (last.outside or min(last.left, last.right) < bed.width*.006)):
        send(step="Adjusting aim", detail="Checking a small horizontal correction. Do not click.")
        move((dest[0] - last.offset, dest[1]), .28 if fast else 1.2, targeting=True)
        after, last, stable = sample(view, before, bed, wait, fast=fast, previous=last)
    # During a cycle, keep the pointer still until cancellation is verified.
    if restore:
        move(origin, .45 if fast else 1)
    return after, last, stable


def ring_clear_check(before, after, *, exclude_couches=False):
    """Track only pixels that lit up when the targeting ring appeared."""
    original = before[:, :, 0].astype(np.int16)
    mask = ring_pixels(before, after, exclude_couches=exclude_couches)
    baseline = original[mask]

    def disappeared(frame):
        return bool(baseline.size and np.mean(frame[:, :, 0][mask] - baseline > 60) < .12)

    return disappeared


def cleared(view, menu, before, after, ring, bed, *, folder=None):
    """Mock cancellation must leave the same view with no visible ring."""
    if ring is None and not partial_preview(before, after, bed):
        log.warning("No reliable preview to compare after cancellation")
        return False
    disappeared = ring_clear_check(before, after, exclude_couches=bed.estimated)
    previous = None
    for attempt in range(1, 11):
        menu.wait(.25)
        frame = view.capture()
        if not same_view(before, frame):
            log.warning("Garden view changed during cancellation")
            return False
        # A circle that slid away from the original pixels is still armed.
        # Reject any remaining substantial streak anywhere in the plot crop.
        glow = ring_pixels(before, frame, exclude_couches=bed.estimated)
        _, _, stats, _ = cv2.connectedComponentsWithStats(glow.astype(np.uint8))
        remaining = any(area >= .002*bed.width*bed.height and width >= .06*bed.width
                        for _, _, width, _, area in stats[1:])
        gone = disappeared(frame)
        if remaining or not gone:
            log.info("Garden cancel check=%d original_clear=%s remaining_arc=%s",
                     attempt, gone, remaining)
            previous = None
            continue
        if previous is not None and same_view(previous, frame):
            log.info("Garden preview cancellation confirmed after %d checks (partial=%s)",
                     attempt, ring is None)
            return True
        previous = frame
    save_crop(folder, "after-cancel.png", frame)
    return False


def save_crop(folder, name, frame):
    """Keep failed checks replayable without retaining a whole desktop screenshot."""
    if folder is None:
        return
    try:
        folder.mkdir(parents=True, exist_ok=True)
        (folder / name).write_bytes(cv2.imencode(".png", frame)[1].tobytes())
        log.info("Saved plot check to %s/%s", folder.name, name)
    except (OSError, cv2.error):
        log.warning("Could not save plot check to %s", name)


def locate_bed(view, wait, spell, *, send, folder=None, optional=False):
    """Only observe the settled Gardening view. No inventory or navigation input."""
    for attempt, delay in enumerate((0, .45, .8, 1.25, 1.5), start=1):
        wait(delay)
        before = view.capture()
        counts = {}
        bed = find_bed(before, diagnostics=counts)
        log.info("Garden bed check spell=%s attempt=%d center=%s diagnostics=%s",
                 spell, attempt, bed.center if bed else None, counts)
        if bed is not None:
            return before, bed
        if optional and attempt >= 2:
            return before, None
        if attempt == 1:
            send(step="Checking the plot", detail="Waiting for a clear view. Staying in place.")
    save_crop(folder, "missed-bed.png", before)
    if spell is None:
        raise GardenObservationError("Couldn’t confirm one bed before checking plant needs. Stopped in place.")
    label = spell.replace("_", " ").title()
    raise GardenObservationError(f"Couldn’t confirm one bed after five checks. Stopped in place before selecting {label}.")


def settled_bed(view, wait, label, before, bed, folder, *, send):
    """Page changes can outlast the camera animation after reopening Gardening."""
    for attempt, delay in enumerate((0, .3, .4, .6, .8), 1):
        wait(delay)
        frame = view.capture()
        counts = {}
        current = find_bed(frame, diagnostics=counts)
        stable = (bed is not None and current is not None and bed.estimated == current.estimated
                  and max(abs(a-b) for a, b in zip(bed.center, current.center)) <= max(4, bed.width*.01)
                  and abs(bed.width-current.width) <= bed.width*.03
                  and abs(bed.height-current.height) <= bed.height*.06
                  and same_view(before, frame))
        log.info("Garden pre-selection spell=%s check=%d previous=%s current=%s stable=%s diagnostics=%s",
                 label, attempt, bed.center if bed else None, current.center if current else None, stable, counts)
        if stable:
            return frame, current
        if attempt == 1:
            send(step=label, detail="Waiting for the garden view to settle before selecting the spell.")
        before, bed = frame, current
    save_crop(folder, "missed-bed.png", frame)
    if not current:
        raise RuntimeError(f"Lost sight of the full bed. Stopped before selecting {label}.")
    raise RuntimeError(f"Couldn’t confirm a steady view of the bed. Stopped before selecting {label}.")


def target_spell(view, menu, cursor, category, spell, progress, *, fast, send, folder=None):
    """Retry only a visually confirmed stuck preview, always before any cast."""
    label = spell.replace("_", " ").title()
    for attempt in range(3):
        try:
            return _target_once(view, menu, cursor, category, spell, progress,
                                fast=fast, send=send, folder=folder)
        except StuckPreview as error:
            log.warning("Garden circle stuck spell=%s side=%s attempt=%d", spell, error, attempt+1)
            menu.wait(0)
            if not garden_menu_open(view.session, view.area):
                raise RuntimeError("Couldn’t verify Gardening before canceling the stuck circle.") from error
            set_gardening(view, False)
            menu.wait(0)
            menu.targeting = False
            if attempt == 2 or (attempt == 1 and menu.reentered):
                raise RuntimeError(f"Garden aim unverified. {label} circle still stuck. No cast issued.") from error
            cursor[1](cursor[0], .45)
            if attempt == 0:
                log.info("Garden reopening toolbar after stuck preview")
                send(step=progress, detail=f"Circle stuck on the {error}. Reopening Gardening and retrying {label}.")
            else:
                menu.reentered = True
                reenter_farm(view, menu.wait, send)
            menu.wait(0)
            set_gardening(view, True)
            menu.wait(.4)


def _target_once(view, menu, cursor, category, spell, progress, *, fast, send, folder):
    label = spell.replace("_", " ").title()
    send(step=progress, detail=f"Finding the bed for {label}. Keep your hands off the mouse.")
    before, bed = locate_bed(view, menu.wait, spell, folder=folder, send=send)
    send(step=progress, detail=f"Found the bed. Checking the {label} icon.")
    menu.open_page(category, spell)
    send(step=progress, detail=f"Found the {label} icon. Rechecking the bed before selection.")
    before, bed = settled_bed(view, menu.wait, label, before, bed, folder, send=send)
    log.info("Selecting spell '%s'", spell.upper())
    menu.select(spell)
    send(step=progress, detail=f"Selected {label}.")
    start = time.monotonic()
    try:
        after, ring, stable = aim_ring(view, before, bed, cursor, fast=fast, send=send,
                                      folder=folder, detect_stuck=True)
    except ViewChanged as error:
        save_crop(folder, "before-selection.png", before)
        save_crop(folder, "changed-view.png", error.frame)
        raise RuntimeError(f"View changed during {label}. Press G if targeting is still active.") from error
    duration = time.monotonic()-start
    return before, bed, after, ring, stable, duration
