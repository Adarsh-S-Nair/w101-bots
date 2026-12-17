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
from src.utils.garden_scan import hovered_plant
from src.utils.garden_signals import confirmed_spells, observe
from src.utils.garden_spell_menu import SpellMenu
from src.utils.garden_targeting import (View, care_plan, locate_bed, parked_cursor, ring_clear_check,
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
        raise RuntimeError("Could not read plant needs. No spell selected.")
    # Preserve configured order and never repeat a spell in a visit.
    selected = []
    for category, spell in plan:
        if spell in wanted:
            selected.append((category, spell))
            wanted.remove(spell)
    return selected


def check_needs(view, menu, plan, folder, indicator):
    log.info("Reading current garden needs")
    before, bed = locate_bed(view, menu.wait, None, send=progress, folder=folder, optional=not indicator)
    if bed is None:
        log.info("No care indicator or confirmed bed. Continuing with plant status scan.")
        return []
    # Capture before hovering. A tooltip would hide other plants and could
    # introduce a music icon of its own.
    samples = [observe(before, bed)]
    for _ in range(2):
        menu.wait(.2)
        frame = view.capture()
        if not same_view(before, frame):
            raise RuntimeError("Garden moved during needs check. No spell selected.")
        samples.append(observe(frame, bed))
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
    for attempt in range(1, 9):
        menu.wait(.2)
        frame = view.capture()
        final = measure_ring(before, frame, bed)
        drift = math.dist(previous.ellipse[0], final.ellipse[0]) if previous and final else None
        if covers_bed(final) and drift is not None and drift <= max(5, bed.width*.01):
            break
        log.info("Garden final aim check=%d drift=%s ring=%s", attempt, drift, final)
        previous = final if covers_bed(final) else None
    else:
        save_crop(folder, "before-selection.png", before)
        save_crop(folder, "unverified-ring.png", frame)
        raise RuntimeError("Garden aim changed before the click. No cast issued.")
    log.info("Garden aim verified center=%s offset=%d left=%d right=%d rear_visible=%s",
             bed.center, final.offset, final.left, final.right, final.rear_visible)
    menu.check_bed_pointer(bed)
    pyautogui.click(button="left", _pause=False)
    log.info("Casting spell with left click")
    return frame, final


def wait_for_recovery(view, menu, before, preview, *, timeout=65):
    """Wait for ring clearance and sustained fresh game frames, without sending input."""
    disappeared = ring_clear_check(before, preview)
    start = last = next_sample = time.monotonic()
    previous = None
    fresh = 0
    samples = 0
    next_report = start + 5
    steady_since = None
    log.info("Checking garden responsiveness")
    while time.monotonic() - start < timeout:
        # Capture time counts toward the sampling interval on large displays.
        menu.wait(max(.025, next_sample - time.monotonic()))
        next_sample = time.monotonic() + .15
        frame = view.capture()
        now = time.monotonic()
        if now - start >= timeout:
            break
        # Compare the new view with itself, since casting may turn the wizard.
        # Duplicate frames cannot prove recovery, and camera cuts reset the check.
        current = frame[::4, ::4]
        change = (np.mean(cv2.absdiff(previous, current).max(axis=2) > 10)
                  if previous is not None else 0)
        clear = disappeared(frame)
        samples += 1
        if clear and now - last <= .45 and .0008 <= change <= .36:
            if steady_since is None:
                steady_since = now
            fresh += 1
            elapsed = now - steady_since
            if elapsed >= 2 and fresh >= 8 and (fresh-1)/elapsed >= 3.5:
                log.info("Garden responsive after %.1fs (%d fresh samples)", now-start, fresh)
                return
        else:
            fresh = 0
            steady_since = None
        if now >= next_report:
            log.info("Garden recovery elapsed=%.1fs samples=%d clear=%s consecutive=%d "
                     "interval=%.3fs changed=%.4f", now-start, samples, clear, fresh, now-last, change)
            next_report = now + 5
        previous = current if clear else None
        last = now
    raise RuntimeError("Garden recovery not confirmed. No further clicks.")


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
        wait_for_recovery(view, menu, before, frame)
        menu.targeting = False
        log.info("Garden targeting circle cleared for %s", spell)
        cursor[1](cursor[0], .45)
        menu.wait(.4)
    return len(plan)
