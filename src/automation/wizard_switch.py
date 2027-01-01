"""Enter the manually chosen launcher profile before a game task runs."""
import os
import time

import cv2
import numpy as np

from src.utils import combat_reader, pve_reader, quest_reader
from src.utils.crown_shop import dismiss_crown_shop, shop_header
from src.utils.focused_game import FocusedGame
from src.utils.game_session import detect_game
from src.utils.garden_cursor import guarded_cursor
from src.utils.garden_reentry import spellbook_scale
from src.utils.wizard_reader import _blue, _book_fields, _parse, _text
from src.wizard_profiles import EXPECTED_ENV, PROFILE_ENV, Profiles


# Normal scale classroom. Probe only seated figures above the desks, never
# the standing wizard or the character management buttons.
SEATS = ((2510, 554), (930, 554), (2280, 496), (1150, 496), (2800, 548), (640, 548))
PLAY = (1720, 1380)
NEXT = (3360, 1292)


class SwitchGame(FocusedGame):
    stopped_message = "Wizard switch stopped."

    def click(self, point, guard):
        import pyautogui
        import win32gui

        if point not in (*SEATS, PLAY, NEXT):
            raise RuntimeError("Unexpected character selection control.")
        target = (self.area[0]+point[0], self.area[1]+point[1])
        self.move(target, seconds=.16)
        self.wait(.1)
        if not guard(self.frame()):
            raise RuntimeError("Character selection changed before the click.")
        self.wait(0)
        if win32gui.GetCursorPos() != target or win32gui.WindowFromPoint(target) != self.window:
            raise RuntimeError("Character selection is obscured.")
        pyautogui.click(_pause=False)
        time.sleep(.015)  # Let Windows dispatch our own button-up.
        self.wait(.65)

    def book(self, *, opening=False):
        from src.launcher_exit import _press
        _press(self, "C")
        for _ in range(10):
            self.wait(.12)
            frame = self.frame()
            if pve_reader.book_open(frame) == opening and (opening or _world(frame)):
                return frame
        raise RuntimeError("Character book did not finish opening or closing.")

    def quit_to_selection(self):
        import pyautogui
        from src.launcher_exit import _click_control
        self.wait(0)
        pyautogui.press("esc", _pause=False)
        _click_control(self, "quit", 8)


def _target(key):
    profiles = Profiles()
    if (not key or key != profiles.active or key not in profiles.entries
            or os.environ.get(EXPECTED_ENV) != key
            or os.environ.get(PROFILE_ENV, "") != ("" if key == profiles.owner else key)):
        raise RuntimeError("Launcher profile changed. Start the task again.")
    return profiles.entries[key]


def _match(wizard, target):
    return (wizard is not None and wizard.key == target.key
            and wizard.name.upper() == target.name.upper() and wizard.level >= target.level)


def _world(frame):
    return (spellbook_scale(frame[1190:, 3160:]) == 1 and not combat_reader.choosing(frame)
            and not quest_reader.dialogue_open(frame))


def _banner(frame):
    blue = _blue(frame[8:135, 1160:2280])
    return blue[:74], blue[81:, 40:1080]


def _bright(region):
    # Yellow labels and arrows turn white on hover.
    return cv2.inRange(region, (0, 220, 220), (255, 255, 255))


def _labels(frame):
    return _bright(frame[1358:1405, 1010:1210]), _bright(frame[1358:1405, 1600:1840])


def _selection(frame):
    # Play can turn white on hover. The independent Exit label and blue
    # identity banner distinguish the classroom from modal prompts.
    return (all(cv2.countNonZero(field) >= 300 for field in _banner(frame))
            and all(label.mean() > 15 for label in _labels(frame)))


def _next_page(frame):
    return _bright(frame[1270:1315, 3320:3410]).mean() > 100


def _same(before, after):
    return all(np.array_equal(a, b) for a, b in zip(before, after))


def _ready(game, predicate, seconds):
    for _ in range(seconds*4):
        frame = game.frame()
        if predicate(frame):
            return frame
        game.wait(.25)
    raise RuntimeError("Wizard101 did not reach the expected screen.")


def _pick(game, target):
    game.report("Finding launcher wizard")
    # Start with the current selection. A click on an empty chair may
    # leave it unchanged. Never infer identity from a seat or page index.
    seen = set()
    for page in range(4):
        for seat in (None, *SEATS):
            if seat:
                game.click(seat, _selection)
            frame = _ready(game, _selection, 4)
            fields = _banner(frame)
            signature = tuple(field.tobytes() for field in fields)
            if signature in seen:
                continue
            seen.add(signature)
            if not _match(_parse(fields, False), target):
                continue
            if tuple(_text(label).strip().upper() for label in _labels(frame)) != ("EXIT", "PLAY"):
                raise RuntimeError("Could not verify character selection and Play.")
            _target(target.key)
            game.report("Entering selected wizard")
            game.click(PLAY, lambda f: _selection(f) and _same(fields, _banner(f)))
            return
        if page == 3 or not _next_page(game.frame()):
            break
        game.click(NEXT, lambda f: _selection(f) and _next_page(f))
    raise RuntimeError("Could not find the selected wizard. Check the classroom.")


def _identify(game):
    frame = game.frame()
    if not pve_reader.book_open(frame):
        if not _world(frame):
            raise RuntimeError("Return to the world outside combat and dialogue.")
        frame = game.book(opening=True)
    fields = _book_fields(frame[165:440, 1000:2120])
    wizard = _parse(fields, True)
    check = game.frame()
    if (not wizard or not pve_reader.book_open(check)
            or not _same(fields, _book_fields(check[165:440, 1000:2120]))):
        raise RuntimeError("Could not verify the current wizard.")
    return wizard, check


def _await_entry(game):
    """Return whether to select a wizard and whether to watch for a delayed shop."""
    # A loading screen can replace Play while the session and cursor guards
    # initialize. Missing classroom labels alone do not imply a loaded world.
    deadline = time.monotonic() + 60
    waiting = False
    while time.monotonic() < deadline:
        frame = game.frame()
        if _selection(frame):
            return True, True
        if _world(frame) or pve_reader.book_open(frame):
            return False, waiting
        if combat_reader.choosing(frame) or quest_reader.dialogue_open(frame):
            raise RuntimeError("Return to the world outside combat and dialogue.")
        if shop_header(frame[:frame.shape[0]//5])[0]:
            return False, True  # The guarded shop handler checks the close button.
        if not waiting:
            game.report("Waiting for character selection or world")
            waiting = True
        game.wait(.25)
    raise RuntimeError("Timed out waiting for character selection or the world to load.")


def _switch(game, target, check_cancel, report_book, *, already_playing=False):
    if game.area[2:] != (3440, 1440):
        raise RuntimeError("Wizard switching requires 3440 x 1440 at normal interface scale.")
    for attempt in range(2):
        entering, watch_shop = _await_entry(game)
        if entering:
            _pick(game, target)
            _ready(game, _world, 60)
        polls = 1 if already_playing and not watch_shop and not attempt else 6
        if dismiss_crown_shop(check_cancel, session=game.session, polls=polls) is not None:
            # The shop has its own guarded mouse and moved the pointer.
            game.check()
            _, game.move, game.wait = guarded_cursor(game)
        game.report("Verifying launcher wizard")
        wizard, frame = _identify(game)
        matched = _match(wizard, target)
        if matched and report_book:
            report_book(frame, wizard)
        game.book()
        if detect_game() != game.session:
            raise RuntimeError("Wizard101 changed during verification.")
        _target(target.key)
        if matched:
            game.report("Launcher wizard verified")
            return
        if entering or attempt or wizard.key == target.key:
            raise RuntimeError("Wizard identity mismatch. Task stopped.")
        game.report("Returning to character selection")
        game.quit_to_selection()
        _ready(game, _selection, 45)
        game.wait(.35)  # Let the classroom banner finish fading in.
    raise RuntimeError("Wizard identity mismatch. Task stopped.")


def enter_profile(session, key, check_cancel, report, report_book=None, *, already_playing=False):
    def stopped():
        check_cancel()
        return False

    target = _target(key)
    game = SwitchGame(stopped, report=report, expected_session=session)
    _switch(game, target, check_cancel, report_book, already_playing=already_playing)
