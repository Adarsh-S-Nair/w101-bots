"""Optional, read-only stock check after collecting Elder drops."""
import logging

from src.automation.garden_backpack import _reader, _toggle
from src.garden_auto import local_folder
from src.mega_snacks import SNACK_XP
from src.snack_balance import save_inventory
from src.utils import snack_book as book
from src.utils.garden_cursor import guarded_cursor
from src.utils.garden_reentry import travel_state
from src.utils.garden_scan import garden_menu_open
from src.utils.garden_targeting import View
from src.utils.local_ocr import OcrUnavailable
from src.utils.pet_menu import Unreadable, find_panel

log = logging.getLogger("w101_bot")
# Only the cracker, page arrows and book X are ever clicked.
CONTROLS = {"cracker": (1924, 1221), "previous": (1161, 1191), "next": (1585, 1191), "close": (2399, 1197)}


def _farm(frame):
    return (not book.can_close(frame) and not book.snacks_open(frame) and not book.pets_open(frame)
            and travel_state(frame[960:, 2293:]) == "house")


class SnackBook:
    def __init__(self, frame, move, wait, origin):
        self.frame, self.move, self.wait = frame, move, wait
        self.left, self.top = origin

    def clear_pointer(self):
        self.move((self.left + 2490, self.top + 1060), .14)

    def see(self, check):
        for _ in range(12):
            image = self.frame()
            if check(image):
                return image
            self.wait(.1)
        raise Unreadable("Snack check could not verify the current screen.")

    def press(self, control, check):
        import pyautogui
        x, y = CONTROLS[control]
        self.move((self.left + x, self.top + y), .15)
        if not check(self.frame()):
            raise Unreadable("The book changed before the click.")
        self.wait(0)
        pyautogui.click(_pause=False)
        self.wait(.1)
        self.clear_pointer()

    def turn(self, direction, current):
        mark = book.page_mark(current)
        self.press(direction, lambda f: book.snacks_open(f) and book.page_mark(f) == mark)
        changed = self.see(lambda f: book.snacks_open(f) and book.page_mark(f) != mark)
        self.wait(.1)
        return self.see(lambda f: book.snacks_open(f) and book.page_mark(f) == book.page_mark(changed))

    def scan(self):
        image = self.see(book.snacks_open)
        # The book may reopen on a later page. No target page or slot is fixed.
        seen = set()
        while book.can_turn(image, "previous"):
            mark = book.page_mark(image)
            if mark in seen or len(seen) >= 99:
                raise Unreadable("Could not return to the first snack page.")
            seen.add(mark)
            image = self.turn("previous", image)

        seen.clear()
        counts = {}
        while len(seen) < 100:
            mark = book.page_mark(image)
            if mark in seen:
                break
            seen.add(mark)
            cards = book.read_cards(image)
            if cards:
                self.wait(.1)
                fresh = self.frame()
                if (book.page_mark(fresh) != mark or book.read_cards(fresh) != cards
                        or counts.keys() & cards.keys()):
                    raise Unreadable("Mega snack counts changed during the scan.")
                counts.update(cards)
                if counts.keys() == SNACK_XP.keys():
                    # Preserve the training tray's tie order, not alphabetical book order.
                    return {name: counts[name] for name in SNACK_XP}
            if not book.can_turn(image, "next"):
                break
            image = self.turn("next", image)
        raise Unreadable("Could not find all three mega snacks.")

    def check(self):
        self.clear_pointer()
        if not _farm(self.frame()):
            return None
        _toggle(self.wait, "i")
        counts = None
        try:
            self.see(book.pets_open)
            self.press("cracker", lambda f: find_panel(f) is not None)
            counts = self.scan()
        except (Unreadable, OcrUnavailable) as exc:
            log.warning("Mega snack check skipped: %s", exc)
        # Never continue into replanting with an unexpected menu still open.
        # Input interruptions propagate without any cleanup clicks.
        image = self.frame()
        if not _farm(image):
            if not book.can_close(image) or not (book.snacks_open(image) or book.pets_open(image)):
                raise RuntimeError("Could not confirm the pet book before closing.")
            self.press("close", lambda f: book.snacks_open(f) or book.pets_open(f))
            self.see(_farm)
        return counts


def refresh_snacks(session):
    view = View(session)
    if view.area[2:] != (3440, 1440) or garden_menu_open(view.session, view.area):
        return
    _, move, wait = guarded_cursor(view)
    log.info("Checking mega snack inventory")
    ui = SnackBook(_reader(view, wait), move, wait, view.area[:2])
    counts = ui.check()
    if counts and save_inventory(local_folder().parent, counts, "harvest"):
        log.info("Verified mega snacks total=%d", sum(counts.values()))
    else:
        log.warning("Mega snack inventory unchanged")
