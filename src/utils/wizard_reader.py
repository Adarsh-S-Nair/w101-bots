"""Read the two wizard identity banners from a focused game, without sending input."""
from base64 import b64encode
import os
import re
import time
from zlib import crc32

import cv2

from src.utils.character_stats import panel_balances
from src.utils.garden_reentry import spellbook_scale
from src.utils.pet_reader import _text
from src.wizard_profiles import EXPECTED_ENV, SCHOOLS, Wizard


def selected_wizard_matches(session):
    """A bot started from a saved profile must not enter a different wizard."""
    expected = os.getenv(EXPECTED_ENV)
    if not expected:
        return True
    from src.utils.game_capture import observe_window
    _, frame = observe_window()
    if not frame or frame.session != session:
        return False
    screen, signature, wizard, _ = sample_wizard(frame)
    if screen != "selection" or not wizard or wizard.key != expected:
        return False
    # Recheck the header after OCR, since a selection can change during the read.
    _, check = observe_window()
    if not check or check.session != session:
        return False
    return sample_wizard(check, signature)[:2] == ("selection", signature)


def _photo(image):
    ok, data = cv2.imencode(".jpg", image, [cv2.IMWRITE_JPEG_QUALITY, 90])
    return "data:image/jpeg;base64," + b64encode(data).decode("ascii") if ok else ""


def _parse(fields, book):
    name, rank, *school = [_text(f).upper().strip() for f in fields]
    if book:
        match = re.fullmatch(r"[A-Z ]+ \(LEVEL (\d{1,3})\)", rank)
        title = school[0]
    else:
        match = re.fullmatch(r"LEVEL (\d{1,3}) \(([A-Z]+(?: [A-Z]+)+)\)", rank)
        # The selection font can split the school, e.g. PARAGON P YROMANCER.
        # Require a complete school suffix starting at a word boundary.
        words = match[2].split() if match else []
        title = next((s for i in range(1, len(words)) if (s := "".join(words[i:])) in SCHOOLS), "")
    if match and title.replace(" ", "") in SCHOOLS:
        try:
            return Wizard(name.title(), SCHOOLS[title.replace(" ", "")], int(match[1]))
        except ValueError:
            pass


def with_portrait(wizard, header):
    return Wizard(wizard.name, wizard.school, wizard.level,
                  _photo(header[89:263, 11:185]), _photo(header[180:264, 154:238]))


def _yellow(region):
    return cv2.inRange(region, (0, 150, 150), (100, 255, 255))


def _blue(region):
    return cv2.inRange(region, (135, 55, 0), (255, 210, 100))


def _book_fields(header):
    return (cv2.inRange(header[7:52, 330:1100], (0,)*3, (80,)*3),
            _yellow(header[111:156, 210:642]), _yellow(header[201:245, 246:640]))


def book_matches(frame, expected=None):
    """Verify identity on the actual Save & Exit frame before committing balances."""
    expected = expected or os.getenv(EXPECTED_ENV)
    if not expected:
        return True
    height, width = frame.shape[:2]
    if height != 1440 or width not in (3439, 3440):
        return False
    x = width // 2 - 720
    wizard = _parse(_book_fields(frame[165:440, x:x+1120]), True)
    return bool(wizard and wizard.key == expected)


def sample_wizard(frame, previous=None):
    """Return screen, signature, identity and optional wallet. OCR only on change."""
    if frame.height != 1440 or frame.width not in (3439, 3440):
        return "unsupported", None, None, None

    def crop(x, y, w, h):
        return frame.capture((x + frame.width // 2 - 1720, y, w, h))

    ribbons = crop(1250, 270, 380, 142)
    if ribbons is None:
        return "unknown", None, None, None
    book = cv2.inRange(ribbons, (0, 0, 60), (50, 45, 180)).mean() > 95
    if book:
        header = crop(1000, 165, 1120, 275)
        if header is None:
            return "unknown", None, None, None
        fields = _book_fields(header)
        if any(cv2.countNonZero(field) < 300 for field in fields):
            return "unknown", None, None, None
        screen = "book"
    else:
        play = crop(1535, 1350, 365, 60)
        if (play is None or cv2.inRange(play, (0, 0, 70), (130, 65, 240)).mean() < 155
                or _yellow(play).mean() < 6):
            if previous and previous[0] == "selection":
                corner = crop(3160, 1190, 280, 250)
                if corner is None or not spellbook_scale(corner):
                    return "loading", previous, None, None
            return "world", None, None, None
        header = crop(1160, 8, 1120, 127)
        if header is None:
            return "unknown", None, None, None
        fields = (_blue(header[:74]), _blue(header[81:, 40:1080]))
        screen = "selection"

    signature = (screen, *(crc32(field) for field in fields))
    if signature == previous or any(cv2.countNonZero(f) < 300 for f in fields):
        return screen, signature, None, None
    panel = crop(1120, 440, 540, 790) if book else None
    wizard = _parse(fields, book)
    reading = None
    if wizard and book:
        wizard = with_portrait(wizard, header)
        if panel is not None:
            reading = panel_balances(panel, int(time.time()))
    if not frame.current():
        return "unknown", None, None, None
    return screen, signature, wizard, reading
