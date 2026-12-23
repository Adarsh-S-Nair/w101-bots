"""Stage Backpack seed checkboxes for review. No sale or harvest input."""
from dataclasses import dataclass

from src.utils import quick_sell as qs


class ReviewPending(RuntimeError):
    """Leave Quick Sell open and stop all further gardening input."""

    def __init__(self, review, required):
        super().__init__("Seed selection ready for review.")
        self.selected = review.selected
        self.kept = sum(map(len, review.pages)) - review.selected
        self.short = max(0, required - review.selected)


@dataclass(frozen=True)
class Review:
    pages: tuple
    selected: int
    keep: frozenset = frozenset(qs.KEEP)


# The coin bag is only on the normal Backpack. No Sell target is defined.
CONTROLS = {
    "book": (1157, 1196), "gear": (2380, 366), "housing": (1996, 365),
    "all": (1755, 475), "include": (1732, 880),
    "next": (2204, 1106),
}


def target(action):
    if type(action) is int and 0 <= action < 10:
        return 1755, 537 + 54*action
    return CONTROLS[action]


def click():
    import pyautogui
    pyautogui.click(_pause=False)


class SeedPreview:
    def __init__(self, frame, move, wait, origin, *, keep=qs.KEEP):
        self.frame, self.move, self.wait = frame, move, wait
        self.x, self.y = origin
        self.keep = frozenset(keep)

    def see(self, expected):
        for _ in range(10):
            f = self.frame()
            if qs.screen(f) == expected:
                return f
            self.wait(.1)
        raise RuntimeError(f"Could not verify Quick Sell screen ({expected}).")

    def press(self, action, expected, verify):
        # Verify the original state with the cursor clear, then recheck
        # the page after approaching the control. Never retry a click.
        before = self.see(expected)
        if not verify(before):
            raise RuntimeError(f"Quick Sell control changed ({action}).")
        x, y = target(action)
        self.move((self.x+x, self.y+y), .14)
        # Crossing the name column can briefly show a tooltip.
        for _ in range(5):
            self.wait(.06)
            if qs.same_panel(before, self.frame(), expected):
                break
        else:
            raise RuntimeError("Quick Sell changed while moving.")
        self.wait(0)
        click()
        self.wait(.09)
        self.move((self.x+2490, self.y+800), .12)
        self.wait(.14)

    def open(self, bag):
        self.press("book", "book", lambda f: qs.read_backpack(f) == bag)
        f = self.see("gear")
        if qs.quick_bag(f) != bag or qs.selected_count(f) != 0:
            raise RuntimeError("Expected the same Backpack with no selections.")
        self.press("gear", "gear", lambda f: qs.selected_count(f) == 0)
        self.press("housing", "housing", lambda f: qs.selected_count(f) == 0)
        f = self.see("seeds")
        if qs.quick_bag(f) != bag or qs.selected_count(f) != 0:
            raise RuntimeError("Clear existing selections before reviewing seeds.")

    def page(self, number, total=None):
        f = self.see("seeds")
        page = qs.page_number(f)
        checks = qs.boxes(f)
        if (not page or page[0] != number or (total and page[1] != total)
                or not checks or (number < page[1] and len(checks) != 10)):
            raise RuntimeError(f"Unverified seed page {number} (read {page}, checks {checks}).")
        return f, page[1], checks

    def _select_all(self, total, bag):
        self.press("all", "seeds", lambda f: (
            qs.match(f[449:505, 1700:1807], "all") and qs.selected_count(f) == 0
            and qs.quick_bag(f) == bag and qs.page_number(f) == (1, total)))
        # Only click Yes for the verified Crowns prompt. If All applied
        # directly, the same row and total checks still have to pass.
        for _ in range(10):
            f = self.frame()
            state = qs.screen(f)
            if state == "include":
                self.press("include", "include", lambda f: True)
                return
            if state == "seeds" and any(qs.boxes(f) or ()):
                return
            self.wait(.1)
        raise RuntimeError("Could not verify Select All.")

    def stage(self, bag):
        first, total, checks = self.page(1)
        if any(checks) or qs.selected_count(first) != 0 or qs.quick_bag(first) != bag:
            raise RuntimeError("Expected the same Backpack with all seeds unselected.")
        if total == 1:
            names = qs.seed_names(first, len(checks))
            if not any(qs.wanted(names, self.keep)):
                return Review((names,), 0, self.keep)

        self._select_all(total, bag)
        f, _, checks = self.page(1, total)
        count = qs.selected_count(f)
        if not count or count > bag.used or not 10*(total-1) < count <= 10*total:
            raise RuntimeError("Select All count differs from the seed inventory.")
        pages = []
        selected = 0
        for number in range(1, total + 1):
            if number > 1:
                f, _, checks = self.page(number, total)
            rows = min(10, count - 10*(number-1))
            if checks != (True,)*rows:
                raise RuntimeError(f"Expected every seed selected on page {number}.")
            names = qs.seed_names(f, rows)
            pages.append(names)
            for i, include in enumerate(qs.wanted(names, self.keep)):
                if include:
                    continue
                self.press(i, "seeds", lambda f: (
                    qs.boxes(f) == checks and qs.page_number(f) == (number, total)
                    and qs.seed_names(f, rows) == names))
                checks = checks[:i] + (False,) + checks[i+1:]
                f, _, actual = self.page(number, total)
                if actual != checks or qs.seed_names(f, rows) != names:
                    raise RuntimeError(f"Seed names or checkmarks changed on page {number}.")
            selected += sum(checks)
            if number < total:
                self.press("next", "seeds", lambda f: (
                    qs.page_number(f) == (number, total) and qs.boxes(f) == checks))

        if qs.selected_count(f) != selected or qs.quick_bag(f) != bag:
            raise RuntimeError("Final Quick Sell totals could not be verified.")
        return Review(tuple(pages), selected, self.keep)
