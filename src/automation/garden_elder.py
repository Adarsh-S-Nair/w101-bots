"""Walk the configured Elder route. Only the live caller may collect at a stop."""
import logging

import cv2
import numpy as np

from src.automation.garden_mature import _key, _observe, _route, _side_view, _sweep
from src.utils.garden_cursor import guarded_cursor
from src.utils.garden_harvest import elder_prompt
from src.utils.garden_targeting import View

log = logging.getLogger("w101_bot")


def _start(session, perimeter):
    """Verify the calibrated view and blue Elder prompt after the backpack check."""
    steps = _route(perimeter)
    view = View(session)
    if view.area[2:] != (3440, 1440):
        raise RuntimeError("Elder route requires the calibrated farm view.")
    _, _, wait = guarded_cursor(view)

    def observe():
        return _observe(view, wait, elder_prompt)

    # Check the starting point after the Backpack closes, before moving.
    for _ in range(8):
        if observe() == "elder":
            wait(.12)
            if observe() == "elder":
                break
        wait(.15)
    else:
        raise RuntimeError("Elder prompt missing after Backpack check. Harvest paused.")

    return steps, view, observe, wait


def harvest_route(session, perimeter):
    steps, view, observe, wait = _start(session, perimeter)
    log.info("Collecting Elder Couch Potatoes at the front")
    attempts, _ = _sweep(steps, observe, wait, stage="elder", inspect_perimeter=True,
                         side_view=lambda: _side_view(view))
    return attempts


def preview_route(session, perimeter):
    log.info("Previewing Elder route without harvesting")
    steps, view, observe, wait = _start(session, perimeter)
    total = sum(step[3] for step in steps)
    hits = 0
    stop = 0
    for key, duration, settle, collect in steps:
        observe()  # Verify the farm HUD even while between plants.
        before = _side_view(view) if collect else None
        _key(wait, key, duration)
        wait(settle)
        if not collect:
            continue
        stop += 1
        change = np.mean(cv2.absdiff(before, _side_view(view)).max(axis=2) > 22)
        log.info("Elder movement stop=%d change=%.3f", stop, change)
        if change < .20:
            raise RuntimeError(f"Elder movement blocked at stop {stop}.")
        first = observe()
        wait(.15)
        visible = observe() == "elder" and first == "elder"
        log.info("Elder walk stop=%d total=%d prompt=%s", stop, total, visible)
        hits += int(visible)
        wait(1.25)
    return hits, total
