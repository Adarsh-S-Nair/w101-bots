"""Live care. This is the only path from a visual spell preview to a cast."""
import logging
import math
import time

import cv2
import numpy as np

from src.garden_aim import measure_ring, preview_side, same_view
from src.garden_auto import local_folder
from src.utils.game_session import detect_game
from src.utils.garden_cursor import PointerInterrupted
from src.utils.garden_recovery import wait_for_responsive_frames
from src.utils.garden_scan import hovered_plant
from src.utils.garden_signals import confirmed_spells, observe
from src.utils.garden_spell_menu import SpellMenu
from src.utils.garden_targeting import (GardenObservationError, View, care_plan, locate_bed, parked_cursor, ring_clear_check,
                                        save_crop, set_gardening, target_spell)

log = logging.getLogger("w101_bot")


def progress(*, step, detail):
    log.info("Garden targeting %s · %s", step, detail)


def needed_spells(plan, readings, visual=()):
    """Only positive evidence from this visit can authorize a care spell."""
    wanted = {"flute_ensemble", "gusty_winds"}.intersection(visual)
    complete = False
    for reading in readings:
        if not reading or reading.source != "game" or reading.stage == "Elder" or reading.condition == "Dead":
            continue
        if "Water" in reading.needs:
            wanted.add("downpour")
        if "Music" in reading.needs:
            wanted.add("flute_ensemble")
        if reading.pests == "Present":
            wanted.add("gusty_winds")
        if reading.needs and reading.pests:
            complete = True
    if not wanted and not complete:
        raise GardenObservationError("Could not read plant needs. No spell selected.")
    # Preserve configured order and never repeat a spell in a visit.
    selected = []
    for category, spell in plan:
        if spell in wanted:
            selected.append((category, spell))
            wanted.remove(spell)
    return selected


def sample_needs(view, menu, folder, indicator):
    """Collect three matching views before hovering. Never mix different beds."""
    for delay in (0, .35, .7, 1.2):
        if delay:
            log.info("Garden view changed. Rechecking plant needs")
            menu.wait(delay)
        # Once a bed was visible, losing it must not count as a clear garden.
        before, bed = locate_bed(view, menu.wait, None, send=progress, folder=folder,
                                 optional=not indicator and not delay)
        if bed is None:
            return None, []
        samples = [observe(before, bed)]
        for _ in range(2):
            menu.wait(.2)
            frame = view.capture()
            if not same_view(before, frame):
                break
            samples.append(observe(frame, bed))
        else:
            return bed, samples
    save_crop(folder, "needs-before.png", before)
    save_crop(folder, "needs-changed.png", frame)
    raise GardenObservationError("Garden moved during needs check. No spell selected.")


def check_needs(view, menu, plan, folder, indicator):
    log.info("Reading current garden needs")
    bed, samples = sample_needs(view, menu, folder, indicator)
    if bed is None:
        log.info("No care indicator or confirmed bed. Continuing with plant status scan.")
        return []
    visual = confirmed_spells(samples)
    log.info("Garden signal counts notes=%s flies=%s",
             [s.notes for s in samples], [len(s.flies) for s in samples])
    if visual:
        log.info("Visible garden signals: %s", ",".join(sorted(visual)))
    readings = []
    x, y = (a+b for a, b in zip(view.bounds[:2], bed.center))
    for offset in (0, -.24, .24):
        point = (x + round(offset * bed.width), y)
        menu.move(point, .35)
        menu.wait(.75)
        menu.check_pointer(point)
        reading = hovered_plant(view.session)
        menu.check_pointer(point)
        if reading:
            readings.append(reading)
            log.info("Garden sample needs=%s pests=%s", reading.needs, reading.pests)
    menu.move(menu.park, .4)
    menu.wait(.45)
    selected = needed_spells(plan, readings, visual)
    log.info("Garden care plan: %s", ",".join(spell for _, spell in selected) or "none")
    return selected


def covers_bed(ring):
    # The rear arc is normally hidden by the raised soil. Require both side
    # margins and all measurable outline points to pass, including the rear
    # whenever it is visible.
    return ring is not None and not ring.outside and min(ring.left, ring.right) >= 0


def cast_once(view, menu, before, bed, ring, stable, *, folder=None):
    """Recheck the ring and pointer immediately before a single live click."""
    import pyautogui
    if not stable or not covers_bed(ring):
        raise RuntimeError("Garden aim unverified. No cast issued.")
    # Animated effects can spoil a single fit. Reacquire two consecutive
    # covering frames without moving the mouse or repeating a click.
    previous = ring
    # If every sample covers the bed but the fitted center keeps shifting,
    # sample more often for up to three more seconds. Keep the same drift limit.
    extra_until = None
    covered_throughout = True
    verified = False
    for attempt in range(1, 21):
        menu.wait(.05 if extra_until is not None else .2)
        frame = view.capture()
        final = measure_ring(before, frame, bed)
        covered = covers_bed(final)
        if extra_until is not None and (not covered or time.monotonic() >= extra_until):
            break
        drift = math.dist(previous.ellipse[0], final.ellipse[0]) if previous and final else None
        if covered and drift is not None and drift <= max(5, bed.width*.01):
            verified = True
            break
        log.info("Garden final aim check=%d drift=%s ring=%s", attempt, drift, final)
        previous = final if covered else None
        covered_throughout = covered_throughout and covered
        if attempt == 8:
            if not covered_throughout:
                break
            extra_until = time.monotonic() + 3
            log.info("Garden circle covers the bed. Waiting for steady aim")
    if not verified:
        save_crop(folder, "before-selection.png", before)
        save_crop(folder, "unverified-ring.png", frame)
        raise RuntimeError("Garden aim changed before the click. No cast issued.")
    log.info("Garden aim verified center=%s offset=%d left=%d right=%d rear_visible=%s",
             bed.center, final.offset, final.left, final.right, final.rear_visible)
    menu.check_bed_pointer(bed)
    pyautogui.click(button="left", _pause=False)
    log.info("Casting spell with left click")
    return frame, final


def rain_visible(frame):
    """Look for clusters of thin white vertical streaks across the plants."""
    h, w = frame.shape[:2]
    plot = frame[h//5:2*h//3, w//5:4*w//5]
    b, g, r = cv2.split(plot)
    bright = cv2.min(cv2.min(b, g), r)
    # Remove broad highlights, then discard short glints from flies and icons.
    narrow = cv2.morphologyEx(bright, cv2.MORPH_TOPHAT, np.ones((1, max(5, h//90)), np.uint8))
    lines = cv2.morphologyEx((narrow >= 36).astype(np.uint8), cv2.MORPH_OPEN,
                             np.ones((max(12, h//27), 1), np.uint8))
    return cv2.countNonZero(lines) >= .001 * lines.size


def wait_for_recovery(view, menu, before, preview, *, spell, timeout=65):
    """Exclude the live cast animation before testing for sustained fresh frames."""
    start = time.monotonic()
    disappeared = ring_clear_check(before, preview)
    # Downpour was still visible 5.6s after the click. The toolbar and
    # moving frames can both appear while the game ignores the next spell.
    # The guarded wait checks F8, focus and pointer ownership throughout.
    log.info("Waiting for garden spell animation")
    menu.wait(min(8, timeout))

    def clear(frame):
        return not (spell == "downpour" and rain_visible(frame)) and disappeared(frame)

    log.info("Checking garden responsiveness")
    wait_for_responsive_frames(view.capture, menu.wait, clear, start=start, timeout=timeout, clock=time.monotonic)


def tend(steps, *, indicator=True):
    """Validate the entire plan before input. Never replay an uncertain cast."""
    plan = care_plan(steps)
    view = View(detect_game())
    set_gardening(view, True)
    try:
        cursor = parked_cursor(view)
    except PointerInterrupted as error:
        raise RuntimeError("Pointer interrupted before the needs scan. No spell selected.") from error
    menu = SpellMenu(view, cursor)
    diagnostics = local_folder() / "probes" / "last-care"
    plan = check_needs(view, menu, plan, diagnostics, indicator)
    for index, (category, spell) in enumerate(plan):
        if index:
            # Recovery already verified that the targeting ring disappeared.
            # Reopen only if the game closed the toolbar after the cast.
            menu.wait(0)
            set_gardening(view, True)
            menu.wait(0)
        label = f"{index+1}/{len(plan)}"
        before, bed, preview, ring, stable, duration = target_spell(
            view, menu, cursor, category, spell, label, fast=True, send=progress, folder=diagnostics)
        log.info("Garden preview spell=%s stable=%s duration=%.2fs ring=%s", spell, stable, duration, ring)
        if not stable or not covers_bed(ring):
            save_crop(diagnostics, "before-selection.png", before)
            save_crop(diagnostics, "unverified-ring.png", preview)
            side = preview_side(before, preview, bed)
            if side and ring is None:
                raise RuntimeError(f"Garden aim unverified. Circle on the {side}. No cast issued.")
        frame, _ = cast_once(view, menu, before, bed, ring, stable, folder=diagnostics)
        wait_for_recovery(view, menu, before, frame, spell=spell)
        menu.targeting = False
        log.info("Garden targeting circle cleared for %s", spell)
        cursor[1](cursor[0], .45)
        menu.wait(.4)
    return len(plan)
