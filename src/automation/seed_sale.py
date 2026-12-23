"""One manual Elder seed sale, separate from the preview-only controls."""
from dataclasses import dataclass
import logging

from src.automation import seed_preview
from src.utils import quick_sell as qs
from src.utils.backpack import Backpack, read_backpack
from src.utils.garden_recovery import RecoveryTimeout, wait_for_responsive_frames

log = logging.getLogger("w101_bot")


@dataclass(frozen=True)
class SaleResult:
    before: Backpack
    after: Backpack
    required: int


class UnverifiedSale(RuntimeError):
    """Sell may have been sent. Never click again to resolve uncertainty."""


def _verify_selection(frame, bag, review, *, hovering=False):
    pages = review.pages
    if not pages or review.selected <= 0 or review.selected > bag.used:
        raise RuntimeError("Invalid seed selection before Sell.")
    last = pages[-1]
    if qs.screen(frame) != "seeds" or qs.page_number(frame) != (len(pages), len(pages)):
        raise RuntimeError("Seed page changed before Sell.")
    if qs.quick_bag(frame) != bag:
        raise RuntimeError("Backpack count changed or unreadable before Sell.")
    if qs.boxes(frame) != qs.wanted(last, review.keep) or qs.seed_names(frame, len(last)) != last:
        raise RuntimeError("Seed names or checkmarks changed before Sell.")
    offer = qs.sale_offer(frame)
    if offer is None and hovering:
        return None  # The label may still be changing color.
    count = offer[0] if offer else None
    if count != review.selected:
        raise RuntimeError(f"Sell count mismatch (expected {review.selected}, read {count}).")
    return offer


def _confirm_crowns(ui, expected):
    # Only the verified sale table can authorize this final, one-time click.
    for _ in range(20):
        ui.wait(.15)
        frame = ui.frame()
        count = qs.crown_sale_count(frame)
        if count is None:
            continue
        if count != expected:
            raise UnverifiedSale("Crowns warning count differs from the sale summary.")
        ui.move((ui.x + 1660, ui.y + 880), .18)
        ui.wait(.1)
        if not qs.same_crown_warning(frame, ui.frame()):
            raise UnverifiedSale("Crowns warning changed at the cursor.")
        log.info("Confirming seed sale Crowns items=%d", count)
        ui.wait(0)
        seed_preview.click()
        return
    raise UnverifiedSale("Could not verify the final Crowns sale warning.")


def _confirm(ui, frame, offer):
    summary = qs.sale_confirmation(frame)
    if summary is None or summary.offer != offer:
        raise UnverifiedSale("Quick Sell confirmation does not match the staged count and gold.")
    ui.move((ui.x + 1610, ui.y + 1094), .18)
    ui.wait(.1)
    if not qs.same_confirmation(frame, ui.frame()):
        raise UnverifiedSale("Quick Sell confirmation changed at the cursor.")
    log.info("Confirming seed sale selected=%d gold=%d", *offer)
    ui.wait(0)
    seed_preview.click()
    if summary.crown_items:
        _confirm_crowns(ui, summary.crown_items)


QUICK_SELL = ("seeds", "housing", "gear")


def _finish_sale(ui, offer):
    """Finish any prompts once. Do not read inventory during this transition."""
    for _ in range(30):
        ui.wait(.18)
        frame = ui.frame()
        state = qs.screen(frame)
        if state is None and qs.confirmation_visible(frame):
            _confirm(ui, frame, offer)
            return
        # A direct sale can return to the book or clear the selection.
        if state == "book" or (state in QUICK_SELL and qs.sell_disabled(frame)):
            return
    raise UnverifiedSale("Quick Sell did not reach confirmation or clear its selection.")


def _sale_clear(frame):
    # An animated background behind a lingering dialog isn't proof of recovery.
    state = qs.screen(frame)
    if state in QUICK_SELL:
        return qs.sell_disabled(frame)
    return state == "book" or (state is None and qs.back_at_plot(frame))


def _read_after(ui, bag, selected, reopen):
    # Quick Sell displays the live Backpack count. The game can also
    # return to the normal book. Never infer the result from arithmetic.
    previous = None
    last_logged = None
    farm_frames = 0
    for _ in range(60):
        ui.wait(.18)
        f = ui.frame()
        state = qs.screen(f)
        current = None
        if state is None and reopen and qs.back_at_plot(f):
            farm_frames += 1
            if farm_frames == 2:
                log.info("Reopening backpack after Quick Sell")
                reopen()
                reopen = None
        else:
            farm_frames = 0
        if state == "book":
            current = read_backpack(f)
        elif state in QUICK_SELL and qs.sell_disabled(f):
            current = qs.quick_bag(f)
        if current is not None and current != last_logged:
            log.info("Backpack sample after Sell %d/%d", current.used, current.capacity)
            last_logged = current
        # The game can render fresh frames while the server is still updating
        # the inventory. Only accept two consecutive reads of the expected drop.
        if (current is not None and current == previous and current.capacity == bag.capacity
                and bag.used - current.used == selected):
            return current
        previous = current
    if last_logged is None:
        log.warning("No readable backpack count after Quick Sell")
    raise UnverifiedSale("Could not confirm backpack after Sell.")


def sell_once(ui, bag, review, required, *, reopen=None):
    """Only call with the freshly staged selection from this same session."""
    names = [name for page in review.pages for name in page]
    eligible = [name for name in names if name is not None and name not in review.keep]
    if (len(names) > bag.used or len(eligible) != review.selected
            or any(name not in qs.labels() for name in eligible)):
        raise RuntimeError("Unverified seed inventory before Sell.")
    before = ui.see("seeds")
    offer = _verify_selection(before, bag, review)
    # Keep the pointer in the left padding so the count stays readable.
    ui.move((ui.x + 1124, ui.y + 1115), .18)
    for _ in range(3):
        ui.wait(.08)
        fresh = ui.frame()
        if not qs.same_panel(before, fresh, "seeds"):
            raise RuntimeError("Quick Sell panel changed at the cursor.")
        hovered = _verify_selection(fresh, bag, review, hovering=True)
        if hovered is not None:
            if hovered != offer:
                raise RuntimeError("Quick Sell gold changed at the cursor.")
            break
    else:
        raise RuntimeError("Sell label unreadable while hovering.")
    log.info("Selling seeds selected=%d kept=%d", review.selected, len(names)-review.selected)
    ui.wait(0)
    try:
        seed_preview.click()
        _finish_sale(ui, offer)
        log.info("Waiting for Quick Sell recovery")
        wait_for_responsive_frames(ui.frame, ui.wait, _sale_clear)
        after = _read_after(ui, bag, review.selected, reopen)
    except Exception as error:
        if isinstance(error, RecoveryTimeout):
            log.warning("Quick Sell recovery timed out before backpack verification")
        elif isinstance(error, (UnverifiedSale, ValueError)):
            log.warning("Seed sale verification stopped: %s", error)
        log.error("Seed sale outcome unverified")
        raise UnverifiedSale("Check Quick Sell and Backpack before retrying.") from error
    return SaleResult(bag, after, required)
