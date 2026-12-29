"""One guarded Backpack check before a real Couch Potato harvest."""
import logging

from src.automation.seed_preview import ReviewPending, SeedPreview
from src.automation.seed_sale import QUICK_SELL, UnverifiedSale, sell_once
from src.energy import Energy
from src.garden_auto import local_folder
from src.quick_sell_settings import load_keep
from src.utils import quick_sell as qs
from src.utils.backpack import backpack_open, read_backpack
from src.utils.game_capture import GameFrame
from src.utils.garden_cursor import guarded_cursor
from src.utils.garden_reentry import travel_state
from src.utils.garden_scan import garden_menu_open
from src.utils.garden_targeting import View

log = logging.getLogger("w101_bot")


def _toggle(wait, key="b"):
    import pyautogui
    import win32api
    import win32con
    if any(win32api.GetAsyncKeyState(k) & 0x8000 for k in (
            win32con.VK_CONTROL, win32con.VK_MENU, win32con.VK_SHIFT,
            win32con.VK_LWIN, win32con.VK_RWIN, ord("B"), ord("I"), win32con.VK_ESCAPE)):
        raise RuntimeError("Release the keyboard before using the Backpack.")
    wait(0)
    pyautogui.press(key, _pause=False)
    wait(.25)


def _confirmed_count(frame, wait):
    previous = None
    for _ in range(7):
        current = read_backpack(frame())
        if current is not None and current == previous:
            return current
        previous = current
        wait(.12)
    raise RuntimeError("Could not verify Backpack item count.")


def _check(frame, move, wait, origin, required, *, preview=False, sell=False):
    def farm():
        image = frame()
        return not backpack_open(image) and travel_state(image[960:, 2293:]) == "house"

    move((origin[0]+490, origin[1]+960), .22)
    if not farm():
        raise RuntimeError("Expected the farm with the Backpack closed.")
    _toggle(wait)
    bag = _confirmed_count(frame, wait)
    log.info("Garden backpack %d/%d required=%d", bag.used, bag.capacity, required)
    missing = bag.shortfall(required)
    if missing and (preview or sell):
        log.info("Inspecting Quick Sell seed pages")
        folder = local_folder()
        try:
            keep = load_keep(folder)
        except (OSError, ValueError) as exc:
            log.error("Quick Sell settings unreadable")
            raise RuntimeError("Check the keep list in Settings before selling seeds.") from exc
        ui = SeedPreview(frame, move, wait, origin, keep=keep)
        ui.open(bag)
        review = ui.stage(bag)
        if sell is True and review.selected:
            if load_keep(folder) != review.keep:
                raise RuntimeError("Quick Sell settings changed. Discard the selection and retry.")
            return sell_once(ui, bag, review, required, reopen=lambda: _toggle(wait))
        raise ReviewPending(review, missing)
    wait(0)
    if not backpack_open(frame()):
        raise RuntimeError("Backpack changed before closing.")
    _toggle(wait)
    for _ in range(8):
        if farm():
            wait(.15)
            if farm():
                return not bag.shortfall(required)
        wait(.12)
    raise RuntimeError("Could not confirm the Backpack closed.")


def _reader(view, wait):
    import win32gui
    wait(0)
    window = win32gui.GetForegroundWindow()

    def frame():
        wait(0)
        image = GameFrame(view.session, window, view.area).capture((0, 0, 3440, 1440))
        wait(0)
        if image is None:
            raise RuntimeError("Backpack view obstructed.")
        return image
    return frame


def resume_after_sale(session, sale):
    """Close only a verified, cleared panel. Never repeat a dismissal or a sale."""
    if sale.after.shortfall(sale.required):
        return False
    view = View(session)
    _, _, wait = guarded_cursor(view)
    frame = _reader(view, wait)
    closed = set()
    previous = None
    for _ in range(15):
        wait(.15)
        image = frame()
        state = qs.screen(image)
        if state == "book" and read_backpack(image) == sale.after:
            key = "b"
        elif state in QUICK_SELL and qs.sell_disabled(image) and qs.quick_bag(image) == sale.after:
            key = "esc"
        elif state is None and qs.back_at_plot(image):
            state, key = "plot", None
        else:
            previous = None
            continue
        if state == previous:
            if state == "plot":
                return True
            if key not in closed:
                _toggle(wait, key)
                closed.add(key)
        previous = state
    return False


def harvest_space(view, move, wait, required=1, *, sell=False, check_only=False):
    frame = _reader(view, wait)

    log.info("Checking backpack before harvest")
    try:
        if view.area[2:] != (3440, 1440) or garden_menu_open(view.session, view.area):
            raise RuntimeError("Expected the calibrated farm with Gardening closed.")
        return _check(frame, move, wait, view.area[:2], required,
                      preview=not (sell or check_only), sell=sell and not check_only)
    except (ReviewPending, UnverifiedSale):
        raise
    except Exception:
        log.error("Garden backpack check interrupted")
        raise


def elder_space(session, *, sell=False, check_only=False, remaining=None):
    view = View(session)
    _, move, wait = guarded_cursor(view)
    plants = Energy.load(local_folder().parent / "energy.json").plants
    if remaining is not None:
        if not 0 < remaining < plants:
            raise RuntimeError("Invalid remaining Elder count.")
        plants = remaining
    return harvest_space(view, move, wait, plants, sell=sell, check_only=check_only)
