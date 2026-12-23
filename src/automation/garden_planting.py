"""Place one Couch Potato from a verified stack. No Plant All or click retries."""
import logging

from src.automation.garden_inspection import _read, house_items, seed_stack, seed_count
from src.garden_aim import find_bed, same_view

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
    plot = before[top-y:bottom-y, left-x:right-x]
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
    if seed_stack(hovered) != stack or not same_view(plot, hovered[top-y:bottom-y, left-x:right-x]):
        log.warning("First seed controls changed")
        return False
    log.info("Selecting one Couch Potato slot=%s center=%s", slot, center)
    _click(menu, slot)
    menu.wait(.65)
    menu.move(center, targeting=True)
    menu.wait(.35)

    # Allow a seed preview over the center, but reject a shifted bed or a
    # different scene. Once a seed is selected, issue no other toolbar input.
    aimed = capture()[top-y:bottom-y, left-x:right-x]
    current = find_bed(aimed)
    if (not current or current.estimated or not same_view(plot, aimed)
            or max(abs(a-b) for a, b in zip(bed.center, current.center)) > 6
            or abs(bed.width-current.width) > 12 or abs(bed.height-current.height) > 10):
        log.warning("First seed aim changed")
        return False
    _click(menu, center)
    log.info("First seed placement clicked")
    menu.wait(.6)
    menu.move(menu.park, .25)
    return _confirm(capture, menu, status[1], seeds)
