"""One manually reviewed deletion at character selection. Never part of a run."""
import json
import time

import cv2
import numpy as np

from src.utils.focused_game import FocusedGame
from src.utils.game_session import detect_game
from src.utils.wizard_reader import _blue, _parse, _text
from src.wizard_profiles import Wizard, account_folder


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


def _matches(frame, target, stage):
    if frame.shape != (1440, 3440, 3) or stage not in ("selection", "empty", "ready"):
        return False
    dialog = stage != "selection"
    play = _bright(frame[1359:1405, 1600:1840])
    if (dialog and play.any()) or (not dialog and play.mean() < 20):
        return False
    seen = _parse(_header(frame, dialog), False)
    if (not seen or seen.name.upper() != target.name.upper() or seen.school != target.school
            or seen.level != target.level or seen.level > 2):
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


def _unchanged(before, after, stage):
    """Recheck pixels *after* slow OCR and immediately before any input."""
    if before.shape != after.shape:
        return False
    dialog = stage != "selection"
    for a, b in zip(_header(before, dialog), _header(after, dialog)):
        if not np.array_equal(a, b):
            return False
    if not dialog:
        return np.array_equal(_bright(before[1359:1405, 1600:2181]),
                              _bright(after[1359:1405, 1600:2181]))
    for y, bottom, x, right in ((419, 477, 1500, 1940), (538, 605, 1280, 2160),
                                (640, 750, 1280, 2158)):
        if not np.array_equal(_ink(before[y:bottom, x:right]), _ink(after[y:bottom, x:right])):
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


def _verify(game, target, stage):
    frame = game.frame()
    if not _matches(frame, target, stage):
        raise RuntimeError(f"Could not verify {target.name}, level {target.level} {target.school} "
                           f"on the {stage} screen. Check the wizard and cancel any open prompt.")
    if not _unchanged(frame, game.frame(), stage):
        raise RuntimeError("Character selection changed during verification. Cancel the prompt.")
    return frame


class DeletionGame(FocusedGame):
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


def review_deletion(target, session, approve, canceled, eligible):
    """Open once, ask locally, and re-read the same window. Never retry submission."""
    def connect():
        if (canceled() or not eligible() or session.kind != "client"
                or detect_game() != session or not session.activate()):
            raise RuntimeError("Wizard or game session changed.")
        return DeletionGame(canceled, expected_session=session)

    game = connect()
    _verify(game, target, "selection")
    game.aim(2070, 1380)
    _verify(game, target, "selection")
    game.click()
    game.wait(.5)
    frame = _verify(game, target, "empty")
    started = time.monotonic()
    if not approve(frame):
        return "Canceled. The in-game prompt was left blank. Choose Cancel in Wizard101."
    previous = game
    game = connect()
    if game.window != previous.window or game.area != previous.area:
        raise RuntimeError("The game window changed. Cancel the prompt.")
    game.aim(1720, 805)
    _verify(game, target, "empty")
    if time.monotonic() - started > 60:
        raise RuntimeError("Review expired. Cancel the prompt.")
    game.click()
    game.wait(.15)
    game.type_word()
    game.wait(.25)
    _verify(game, target, "ready")
    game.aim(1595, 910)
    if not eligible() or detect_game() != session:
        raise RuntimeError("Wizard changed. Cancel the prompt.")
    _verify(game, target, "ready")
    if time.monotonic() - started > 60 or canceled():
        raise RuntimeError("Review expired or stopped. Cancel the prompt.")
    try:
        game.click()
    except Exception as error:
        raise RuntimeError("Submission uncertain. Check the game. No automatic retry.") from error
    return "Sent one deletion request. Check character selection for the result. Local data was kept."
