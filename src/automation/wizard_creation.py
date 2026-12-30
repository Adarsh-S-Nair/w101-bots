"""Create one English-name wizard from the desktop. Never select an existing wizard."""
from collections import Counter
from dataclasses import dataclass, field
import json
import re
import time

import cv2
import numpy as np

from src.launcher import ROOT
from src.utils.focused_game import FocusedGame
from src.utils.pet_reader import _text
from src.utils.wizard_reader import _yellow

SCHOOLS = ("Storm", "Myth", "Life", "Fire", "Ice", "Balance", "Death")
NAMES = json.loads((ROOT / "assets" / "wizard-names.json").read_text(encoding="utf-8"))
OPTIONS = {key: tuple(name.upper() for name in values) for key, values in NAMES.items()}
# Each surname wheel includes an empty slot between the last and first names.
WHEELS = {key: (("",) if key in ("prefix", "suffix") else ()) + values
          for key, values in OPTIONS.items()}
COLUMNS = (1328, 1733, 2103)
ROWS = (338, 413, 487, 562, 636)


@dataclass(frozen=True)
class CreationRequest:
    school: str
    style: str
    preset: int
    parts: tuple
    submit: bool
    expires: float = field(default_factory=lambda: time.monotonic() + 300, init=False)

    @classmethod
    def parse(cls, data):
        if not isinstance(data, dict) or set(data) != {"school", "style", "preset", "parts", "submit"}:
            return None
        parts = data["parts"]
        if (data["school"] not in SCHOOLS or data["style"] not in ("A", "B")
                or type(data["preset"]) is not int or not 0 <= data["preset"] <= 99
                or type(data["submit"]) is not bool or not isinstance(parts, list)
                or len(parts) not in (0, 3)
                or any(not isinstance(p, str) or not re.fullmatch("[a-zA-Z]{2,14}", p) for p in parts)
                or any(p.upper() not in OPTIONS[key]
                       for p, key in zip(parts, (data["style"], "prefix", "suffix")))):
            return None
        return cls(data["school"], data["style"], data["preset"],
                   tuple(p.upper() for p in parts), data["submit"])


def _bright(region):
    return cv2.inRange(region, (0, 220, 220), (255, 255, 255))


def _ink(region):
    return cv2.inRange(region, (0,)*3, (70,)*3)


def _label(frame, x, y, radius=100):
    return _bright(frame[y-21:y+22, x-radius:x+radius])


def _button(frame, x, y, radius=100):
    return _label(frame, x, y, radius).mean() > 15


def _selection(frame):
    return (_button(frame, 1720, 1382) and _button(frame, 2330, 1382)
            and _text(_label(frame, 1720, 1382)) == "PLAY"
            and _text(_label(frame, 2330, 1382)) == "NEW")


def _dialogue(frame):
    # The naming page also shows Ambrose. It has Random and Done instead of Next.
    return (_button(frame, 1635, 1397) and _button(frame, 2050, 1397)
            and not _button(frame, 2240, 1397)
            and _text(_label(frame, 2050, 1397)) == "NEXT"
            and _text(_ink(frame[1120:1174, 1350:1860])) in ("HEADMASTER AMBROSE", "GAMMA"))


def _quiz(frame):
    return (_button(frame, 1561, 1207, 65) and _button(frame, 1256, 1207, 183)
            and _text(_label(frame, 1256, 1207, 183)) == "SKIP THE TEST")


def _schools(frame):
    return (_button(frame, 1561, 1207, 65)
            and _text(_ink(frame[383:441, 1868:2060])).upper() == "STORM"
            and _text(_ink(frame[987:1040, 1868:2060])).upper() == "DEATH")


def _chosen(frame, school):
    return (_button(frame, 1963, 1207, 132) and _button(frame, 2220, 1207, 60)
            and _text(_label(frame, 2220, 1207, 60)) == "OK"
            and _text(_ink(frame[463:515, 1765:2350])).upper().startswith(school.upper() + " WIZARDS"))


def _appearance(frame):
    return all(_button(frame, x, 1338) for x in (130, 365, 1603, 1833, 3074, 3308))


def _preset(frame):
    match = re.fullmatch(r"PRESET\s*(\d{1,2})", _text(_yellow(frame[1227:1277, 1615:1822])).upper())
    if not match:
        raise RuntimeError("Could not read the appearance preset.")
    return int(match[1])


def _picker(frame):
    return (_button(frame, 1557, 1397) and _button(frame, 1898, 1397)
            and _button(frame, 2240, 1397)
            and all(cv2.inRange(frame[728:782, x-60:x+60], (0, 0, 150), (115, 115, 255)).mean() > 65
                    for x in COLUMNS))


def _english(frame):
    return (_picker(frame) and _text(_label(frame, 2240, 1397)) == "DONE"
            and _text(_yellow(frame[1033:1068, 1780:2040])) == "ENGLISH")


def _row(frame, column, index=2):
    x, y = COLUMNS[column], ROWS[index]
    return _yellow(frame[y-22:y+22, x-136:x+158])


def _visible(frame, column):
    # Strip the gold frame between rows and recognize five choices in one OCR pass.
    page = np.vstack([_row(frame, column, i) for i in range(5)])
    lines = [line.strip().upper() for line in _text(page).splitlines() if line.strip()]
    return lines if len(lines) == 5 else [_text(_row(frame, column, i)).upper() for i in range(5)]


def _banner(frame):
    return _ink(frame[10:76, 1160:2280])


def _identity(frame):
    if not _english(frame):
        raise RuntimeError("Expected the English name picker with Done available.")
    parts = tuple(_text(_row(frame, col)).upper() for col in range(3))
    if (any(not re.fullmatch("[A-Z]{2,14}", p) for p in parts)
            or _text(_banner(frame)).upper() != f"{parts[0]} {parts[1]}{parts[2]}"):
        raise RuntimeError("Name columns and banner could not be verified together. Check the name in game.")
    return parts


class CreationGame(FocusedGame):
    stopped_message = "Wizard creation stopped."

    def click(self, x, y, guard):
        import pyautogui
        import win32gui
        point = self.area[0] + x, self.area[1] + y
        if win32gui.GetCursorPos() != point:
            self.move(point, seconds=.13)
            self.wait(.08)
        if not guard(self.frame()):
            raise RuntimeError("Creation screen changed. Stopped before clicking.")
        self.wait(0)
        if win32gui.WindowFromPoint(point) != self.window or win32gui.GetCursorPos() != point:
            raise RuntimeError("Button obscured or pointer moved.")
        pyautogui.click(_pause=False)
        # Let Windows dispatch our own button-up before polling physical input.
        time.sleep(.015)
        self.wait(.045 if guard is _picker else .105)

    def space(self):
        import pyautogui
        self.wait(0)
        pyautogui.press("space", _pause=False)
        self.wait(.13)


def _advance(game, destination, label, *, intro=False):
    for _ in range(40):
        frame = game.frame()
        if destination(frame):
            return
        if _dialogue(frame):
            if intro:
                game.space()
            else:
                # After choosing a school, Space may leave the same prompt open.
                game.click(2050, 1397, _dialogue)
                game.wait(.2)
        else:
            game.wait(.15)
    raise RuntimeError(f"Could not reach {label}.")


def _customize(game, request):
    game.click(1603 if request.style == "A" else 1833, 1338, _appearance)
    game.wait(.3)
    seen = set()
    while request.preset:
        frame = game.frame()
        if not _appearance(frame):
            raise RuntimeError("Lost the appearance screen.")
        value = _preset(frame)
        if value == request.preset:
            break
        if value in seen:
            raise RuntimeError(f"Could not reach preset {request.preset}.")
        seen.add(value)
        game.click(1867 if value < request.preset else 1570, 1253, _appearance)
    game.click(3308, 1338, lambda f: _appearance(f) and _text(_label(f, 130, 1338)) == "BACK"
               and (not request.preset or _preset(f) == request.preset))


def _shortest_move(current, target, size):
    """Positive moves down, negative moves up. Break exact ties downward."""
    down = (target - current) % size
    up = size - down
    return down if down <= up else -up


def _distance(choices, options, wanted):
    # Each recognized row predicts the center independently. A bad OCR read
    # must not trigger a sweep in an arbitrary direction.
    votes = Counter((options.index(value) + 2 - i) % len(options)
                    for i, value in enumerate(choices) if value and value in options)
    if not votes:
        return None
    current, count = votes.most_common(1)[0]
    if count < 2 or count * 2 <= sum(votes.values()):
        return None
    return _shortest_move(current, options.index(wanted), len(options))


def _choose_part(game, column, wanted, style):
    options = WHEELS[(style, "prefix", "suffix")[column]]
    seen = set()
    for _ in range(24):
        frame = game.frame()
        if not _picker(frame):
            raise RuntimeError("Lost the name picker.")
        choices = _visible(frame, column)
        steps = _distance(choices, options, wanted)
        if steps is None:
            # Re-read individual rows if the multiline OCR merged words.
            choices = [_text(_row(frame, column, i)).upper() for i in range(5)]
            steps = _distance(choices, options, wanted)
        if steps is None:
            raise RuntimeError(f"Could not locate the highlighted name in column {column + 1}.")
        if not steps:
            return
        if steps in seen:
            raise RuntimeError(f"Name column {column + 1} stopped advancing toward {wanted}.")
        seen.add(steps)
        direction = "down" if steps > 0 else "up"
        game.report(f"{wanted.title()} - {abs(steps)} {direction}")
        # Recalculate from the visible rows to recover missed clicks or a
        # skipped blank, without committing the entire route on one reading.
        for _ in range(min(abs(steps), 15)):
            game.click(COLUMNS[column], 754 if steps > 0 else 213, _picker)
        game.wait(.12)
    raise RuntimeError(f"Could not find {wanted} in name column {column + 1}.")


def _finish(game, request):
    frame = game.frame()
    parts = _identity(frame)
    if request.parts and parts != request.parts:
        raise RuntimeError("Selected name differs from the requested name.")
    name = f"{parts[0].title()} {parts[1].title()}{parts[2].title()}"
    if not request.submit:
        return f"{name} ready for review. Click Done in game to create."

    def unchanged(current):
        return (_picker(current) and np.array_equal(_banner(frame), _banner(current))
                and all(np.array_equal(_row(frame, i), _row(current, i)) for i in range(3)))

    game.click(2240, 1397, unchanged)
    return f"Pressed Done once for {name}. Check Wizard101 for the result."


def create_wizard(request, session, canceled, report):
    def stopped():
        return canceled() or time.monotonic() >= request.expires

    if stopped() or session.kind != "client" or not session.activate():
        raise RuntimeError("Open Wizard101 at character selection and try again.")
    game = CreationGame(stopped, report=report, expected_session=session)
    frame = game.frame()
    if frame.shape != (1440, 3440, 3):
        raise RuntimeError("Wizard creation needs a 3440 x 1440 game window.")
    if not request.submit and request.parts and _english(frame):
        return "Name only. " + _name_wizard(game, request, report)
    if _selection(frame):
        game.click(2330, 1382, _selection)
    elif not (_dialogue(frame) or _quiz(frame) or _schools(frame)):
        raise RuntimeError("Start at character selection with a free slot or the introductory dialogue.")
    report("Advancing the introduction")
    _advance(game, lambda f: _quiz(f) or _schools(f), "the Book of Secrets", intro=True)
    if _quiz(game.frame()):
        game.click(1256, 1207, _quiz)
        _advance(game, _schools, "school selection")
    report(f"Choosing {request.school}")
    game.click(1814, 405 + SCHOOLS.index(request.school)*100, _schools)
    chosen = lambda f: _chosen(f, request.school)
    _advance(game, chosen, "the chosen school description")
    game.click(2220, 1207, chosen)
    _advance(game, _appearance, "appearance selection")
    report(f"Choosing Style {request.style}")
    _customize(game, request)
    _advance(game, _picker, "the name picker")
    return _name_wizard(game, request, report)


def _name_wizard(game, request, report):
    if not _english(game.frame()):
        raise RuntimeError("Expected the English name picker.")
    for col, wanted in enumerate(request.parts):
        report(f"Finding {wanted} in column {col + 1}")
        _choose_part(game, col, wanted, request.style)
    report("Verifying the name")
    return _finish(game, request)
