"""Place one Couch Potato from a verified stack. No Plant All or click retries."""
import logging

from src.automation.garden_inspection import _read, house_items, seed_stack, seed_count
from src.garden_aim import find_bed, same_view
from src.garden_auto import local_folder
from src.run_diagnostics import capture_failure

log = logging.getLogger("w101_bot")


def _click(menu, point):
    import pyautogui
    menu.check_pointer(point)
    pyautogui.click(button="left", _pause=False)


def _confirm(capture, menu, items, seeds):
    # The house count and inventory can update in separate frames. Never
    # repeat placement, even if both numbers still show their old values.
    used, capacity = items.split("/")
    expected = f"{int(used)+1}/{capacity}"
    previous = False
    for _ in range(12):
        menu.wait(.3)
        frame = capture()
        current = house_items(frame)
        remaining = seed_count(frame)
        log.info("First seed sample items=%s seeds=%s", current, remaining)
        matches = current == expected and remaining == seeds-1
        if matches and previous:
            log.info("First seed verified items=%s seeds=%d", current, remaining)
            return True
        previous = matches
    log.warning("First seed placement unconfirmed items=%s seeds=%s expected=%s remaining=%d",
                current, remaining, expected, seeds-1)
    return False


def _stable_aim(capture, menu, region, plot, bed):
    """Wait out transient occlusion without moving, reselecting or clicking."""
    previous = False
    for attempt in range(8):
        menu.wait(.35 if not attempt else .18)
        aimed = capture()[region]
        current = find_bed(aimed)
        same = same_view(plot, aimed)
        delta = None
        if current and not current.estimated:
            delta = (current.center[0]-bed.center[0], current.center[1]-bed.center[1],
                     current.width-bed.width, current.height-bed.height)
        valid = same and delta is not None and all(abs(d) <= limit for d, limit in zip(delta, (6, 6, 12, 10)))
        if valid and previous:
            return True
        if not valid:
            log.info("First seed alignment sample=%d same_view=%s estimated=%s delta_xywh=%s",
                     attempt+1, same, current.estimated if current else None, delta)
        previous = valid

    # A review pause exits successfully, so the launcher's crash capture
    # wouldn't see this. Save the targeted view before G closes the menu.
    capture_failure(local_folder().parent, "gardening", "garden.first_seed_aim", session=menu.view.session)
    log.warning("First seed aim changed")
    return False


def plant_center(capture, menu, baseline, seeds, energy):
    """Use the live bed center relative to the game window, including on secondary displays."""
    before = capture()
    status = _read(before, baseline)
    stack = seed_stack(before)
    if (not status or not status[0] or status[2] != energy or not stack or stack[1] != seeds
            or int(status[1].split("/")[1]) <= baseline):
        log.warning("First seed controls changed")
        return False

    left, top, right, bottom = menu.view.bounds
    x, y = menu.view.area[:2]
    region = (slice(top-y, bottom-y), slice(left-x, right-x))
    plot = before[region]
    bed = find_bed(plot)
    if not bed or bed.estimated:
        log.warning("First seed controls changed")
        return False
    slot = x + stack[0][0], y + stack[0][1]
    center = left + bed.center[0], top + bed.center[1]
    menu.move(slot, .22)
    menu.wait(.18)
    # The hover enlarges the artwork. Match the same slot and count again.
    hovered = capture()
    if seed_stack(hovered) != stack or not same_view(plot, hovered[region]):
        log.warning("First seed controls changed")
        return False
    log.info("Selecting one Couch Potato slot=%s center=%s", slot, center)
    _click(menu, slot)
    menu.wait(.65)
    menu.move(center, targeting=True)
    if not _stable_aim(capture, menu, region, plot, bed):
        return False
    _click(menu, center)
    log.info("First seed placement clicked")
    menu.wait(.6)
    menu.move(menu.park, .25)
    return _confirm(capture, menu, status[1], seeds)
