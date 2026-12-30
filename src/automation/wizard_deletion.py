"""One manually reviewed deletion at character selection. Never part of a run."""
from dataclasses import dataclass
import json
import time

import cv2
import numpy as np

from src.utils.focused_game import FocusedGame
from src.utils.game_session import detect_game
from src.utils.garden_reentry import spellbook_scale
from src.utils.pve_reader import book_open
from src.utils.quest_reader import dialogue_open
from src.utils.wizard_reader import _blue, _book_fields, _parse, _text
from src.wizard_profiles import Wizard, account_folder


@dataclass(frozen=True)
class DeletionRequest:
    target: Wizard
    expires: float

    def expired(self):
        return time.monotonic() >= self.expires


def disposable(profiles):
    """Local opt-in for one exact, low-level, non-owner profile. No default."""
    try:
        data = json.loads((account_folder() / "disposable-wizard.json").read_text(encoding="utf-8"))
        if set(data) != {"name", "school", "level"}:
            return None
        target = Wizard(**data)
    except (OSError, ValueError, TypeError):
        return None
    saved = profiles.entries.get(target.key)
    if (target.level <= 2 and saved and profiles.owner in profiles.entries
            and target.key != profiles.owner and profiles.active == target.key
            and saved.name.upper() == target.name.upper() and saved.level == target.level
            and saved.school == target.school):
        return target


def _bright(region):
    # Yellow labels turn white under the wand.
    return cv2.inRange(region, (0, 220, 220), (255, 255, 255))


def _ink(region):
    return cv2.inRange(region, (0,)*3, (75,)*3)


def _header(frame, dialog):
    header = frame[8:135, 1160:2280]
    if dialog:
        # The modal dims the entire selection banner.
        header = cv2.inRange(header, (100, 45, 0), (255, 210, 95))
    else:
        header = _blue(header)
    return header[:74], header[81:, 40:1080]


def _identity(seen, target):
    return (seen is not None and seen.name.upper() == target.name.upper()
            and seen.school == target.school and seen.level == target.level <= 2)


def _matches(frame, target, stage):
    if frame.shape != (1440, 3440, 3) or stage not in ("selection", "empty", "ready"):
        return False
    dialog = stage != "selection"
    play = _bright(frame[1359:1405, 1600:1840])
    if (dialog and play.any()) or (not dialog and play.mean() < 20):
        return False
    seen = _parse(_header(frame, dialog), False)
    if not _identity(seen, target):
        return False
    if not dialog:
        return (_text(play) == "PLAY" and
                _text(_bright(frame[1359:1405, 1959:2181])) == "DELETE")

    question = _ink(frame[538:605, 1280:2160])
    if (_text(_ink(frame[419:477, 1500:1940])) != "DELETE CHARACTER"
            or _text(question).upper() != f"ARE YOU SURE YOU WANT TO DELETE {target.name.upper()}?"
            or " ".join(_text(_ink(frame[640:750, 1280:2158])).split()) !=
            "To confirm type the word ABRACADABRA and press Delete."
            or _text(_bright(frame[894:931, 1738:1954])) != "CANCEL"):
        return False
    field = frame[778:832, 1556:1882]
    if cv2.inRange(field, (0, 0, 32), (50, 40, 175)).mean() < 180:
        return False
    delete = _bright(frame[894:931, 1488:1704])
    if stage == "empty":
        # Only a blinking insertion caret may be present in the empty field.
        return not delete.any() and cv2.boundingRect(_bright(field))[2] <= 10
    return _text(_bright(field)) == "ABRACADABRA" and _text(delete) == "DELETE"


def _same_prompt(before, after):
    if before.shape != after.shape:
        return False
    if any(not np.array_equal(a, b) for a, b in zip(_header(before, True), _header(after, True))):
        return False
    for y, bottom, x, right in ((419, 477, 1500, 1940), (538, 605, 1280, 2160),
                                (640, 750, 1280, 2158)):
        if not np.array_equal(_ink(before[y:bottom, x:right]), _ink(after[y:bottom, x:right])):
            return False
    return np.array_equal(_bright(before[894:931, 1738:1954]), _bright(after[894:931, 1738:1954]))


def _unchanged(before, after, stage):
    """Recheck pixels *after* slow OCR and immediately before any input."""
    if stage == "selection":
        return (before.shape == after.shape
                and all(np.array_equal(a, b) for a, b in zip(_header(before, False), _header(after, False)))
                and np.array_equal(_bright(before[1359:1405, 1600:2181]),
                                   _bright(after[1359:1405, 1600:2181])))
    if not _same_prompt(before, after):
        return False
    # The only allowed text change is a blinking caret at the insertion point.
    def field(frame):
        return _bright(frame[778:832, 1556:1882])

    delta = cv2.absdiff(field(before), field(after))
    x, _, width, height = cv2.boundingRect(delta)
    if width and not (width <= 10 and height >= 35 and
                      (stage == "empty" or 275 <= x <= 285)):
        return False
    return np.array_equal(_bright(before[894:931, 1488:1954]),
                          _bright(after[894:931, 1488:1954]))


def _settled_button(game, verified, *, hover):
    """Wait only for rendering. Never repeat input or accept a different prompt."""
    previous = None
    for _ in range(16):
        game.wait(.08)
        frame = game.frame()
        if not _same_prompt(verified, frame):
            raise RuntimeError("Wizard or deletion prompt changed. Cancel the prompt.")
        # The label is dim when disabled, yellow when enabled and white under the wand.
        label = frame[894:931, 1488:1704]
        color = (220, 220, 220) if hover else (0, 220, 220)
        mask = cv2.inRange(label, color, (255 if hover else 50, 255, 255))
        if cv2.countNonZero(mask) >= 900 and np.array_equal(previous, mask):
            return frame
        previous = mask
    state = "highlight" if hover else "enable"
    raise RuntimeError(f"Delete did not {state} consistently. Cancel the prompt.")


def _verify(game, target, stage, *, frame=None):
    if frame is None:
        frame = game.frame()
    if not _matches(frame, target, stage):
        raise RuntimeError(f"Could not verify {target.name}, level {target.level} {target.school} "
                           f"on the {stage} screen. Check the wizard and cancel any open prompt.")
    if not _unchanged(frame, game.frame(), stage):
        raise RuntimeError("Character selection changed during verification. Cancel the prompt.")
    return frame


def _world(frame):
    return (frame.shape == (1440, 3440, 3) and spellbook_scale(frame[1190:, 3160:]) == 1
            and not dialogue_open(frame))


def _selection_visible(frame):
    return (frame.shape == (1440, 3440, 3)
            and _bright(frame[1359:1405, 1600:1840]).mean() >= 20
            and all(cv2.countNonZero(field) >= 300 for field in _header(frame, False)))


def _reach_selection(game, target, selection_only, eligible, report):
    frame = game.frame()
    if frame.shape != (1440, 3440, 3):
        raise RuntimeError("Character review requires a 3440 x 1440 game window.")
    if _selection_visible(frame):
        return
    if selection_only or not _world(frame):
        raise RuntimeError("Could not verify the world or character selection. Finish any fight or dialogue first.")

    report(f"Checking {target.name} in the Character book")
    if not book_open(frame):
        game.character_book()
        frame = game.frame()
    if not book_open(frame):
        raise RuntimeError("Could not open the Character book. No logout attempted.")
    fields = _book_fields(frame[165:440, 1000:2120])
    if not _identity(_parse(fields, True), target):
        raise RuntimeError("Name, school or level mismatch in the Character book. No logout attempted.")
    check = game.frame()
    if not book_open(check) or any(not np.array_equal(a, b) for a, b in
                                   zip(fields, _book_fields(check[165:440, 1000:2120]))):
        raise RuntimeError("Character book changed. No logout attempted.")
    game.character_book()
    frame = game.frame()
    if (not _world(frame) or book_open(frame) or detect_game() != game.session or not eligible()):
        raise RuntimeError("Could not confirm the same game and profile. No logout attempted.")

    report("Returning to character selection")
    game.quit_to_selection()
    for _ in range(180):
        game.wait(.25)
        if _selection_visible(game.frame()):
            game.wait(.35)
            return
    raise RuntimeError("Character selection did not appear after Quit.")


class DeletionGame(FocusedGame):
    def character_book(self):
        from src.launcher_exit import _press
        _press(self, "C")
        self.wait(.6)

    def quit_to_selection(self):
        # Reuse the verified Quit + Idle control pair. Never use Exit or change gear.
        import pyautogui
        from src.launcher_exit import _click_control
        self.wait(0)
        pyautogui.press("esc", _pause=False)
        _click_control(self, "quit", 8)

    def aim(self, x, y):
        self.point = self.area[0] + x, self.area[1] + y
        self.move(self.point)
        self.wait(.25)

    def click(self):
        import pyautogui
        import win32gui
        self.wait(0)
        if win32gui.WindowFromPoint(self.point) != self.window or win32gui.GetCursorPos() != self.point:
            raise RuntimeError("Button obscured or pointer moved.")
        pyautogui.click(_pause=False)

    def type_word(self):
        import pyautogui
        import win32api
        import win32con
        for letter in "abracadabra":
            self.wait(.08)
            if any(win32api.GetAsyncKeyState(k) & 0x8000 for k in (
                    win32con.VK_CONTROL, win32con.VK_MENU, win32con.VK_SHIFT,
                    win32con.VK_LWIN, win32con.VK_RWIN, win32con.VK_RETURN)):
                raise RuntimeError("Keyboard input detected. Cancel the prompt.")
            if win32api.GetKeyState(win32con.VK_CAPITAL) & 1:
                pyautogui.press(letter, _pause=False)
            else:
                pyautogui.hotkey("shift", letter, _pause=False)


def _returned_wizard(frame):
    if _selection_visible(frame) and _text(_bright(frame[1359:1405, 1600:1840])) == "PLAY":
        return _parse(_header(frame, False), False)


def review_deletion(request, session, canceled, eligible, *, selection_only=False,
                    report=lambda message: None):
    """Use one preconfirmed request on one focused client. Never retry submission."""
    target = request.target

    def stopped():
        return canceled() or request.expired()

    def check_request():
        if stopped():
            raise RuntimeError("Deletion expired or stopped. Cancel any open prompt.")
        if session.kind != "client" or not eligible() or detect_game() != session:
            raise RuntimeError("Wizard or game session changed. Cancel any open prompt.")

    check_request()
    if not session.activate():
        raise RuntimeError("Could not activate Wizard101.")
    game = DeletionGame(stopped, expected_session=session)
    _reach_selection(game, target, selection_only, eligible, report)
    report(f"Verifying {target.name} at character selection")
    _verify(game, target, "selection")
    game.aim(2070, 1380)
    _verify(game, target, "selection")
    check_request()
    game.click()
    game.wait(.5)
    report("Checking the name on the deletion prompt")
    _verify(game, target, "empty")
    check_request()
    game.aim(1720, 805)
    blank = _verify(game, target, "empty")
    check_request()
    game.click()
    game.wait(.15)
    check_request()
    report("Entering the confirmation word")
    game.type_word()
    report("Checking the confirmation word and enabled Delete button")
    frame = _settled_button(game, blank, hover=False)
    _verify(game, target, "ready", frame=frame)
    check_request()
    report("Verifying the highlighted Delete button")
    game.aim(1595, 910)
    frame = _settled_button(game, blank, hover=True)
    check_request()
    _verify(game, target, "ready", frame=frame)
    check_request()
    report("Submitting once and checking for character selection")
    try:
        game.click()
        previous = None
        for _ in range(16):
            game.wait(.2)
            after = game.frame()
            selected = _returned_wizard(after)
            if selected and selected.key != target.key and selected == previous:
                return "Returned to character selection with a different wizard."
            previous = selected
    except Exception as error:
        raise RuntimeError("Submission uncertain. Check the game. No automatic retry.") from error
    if _same_prompt(blank, after):
        raise RuntimeError("Delete was clicked once but the prompt stayed open. Cancel it. No retry.")
    raise RuntimeError("Submission uncertain. Check the game. No automatic retry.")
