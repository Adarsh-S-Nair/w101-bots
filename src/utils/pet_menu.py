"""Read the Pets page relative to the detected Derby tab, at any screen position."""
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
import re

import cv2
import numpy as np

from src.pet_builds import ATTRIBUTES, RULES
from src.pet_collection import AGES, RARITIES, Pet
from src.utils.pet_reader import _text, derby_tabs


class Unreadable(ValueError):
    pass


@lru_cache(maxsize=1)
def training_icons():
    path = Path(__file__).resolve().parents[2] / "assets/templates/game/pet_training.npz"
    with np.load(path, allow_pickle=False) as data:
        return dict(data)


def _coverage(patch, low, high):
    return cv2.inRange(patch, low, high).mean() / 255


def _same_glyph(before, after):
    """Compare the interior of an already verified icon at the same center.

    The hover highlight can lift dark stripes out of the idle color range.
    Use normalized contrast, allowing a small centered zoom but no relocation.
    """
    if after.std(axis=(0, 1)).max() < 20:
        return False
    for inset in (0, 2, 4):
        size = before.shape[0] - inset
        reference = cv2.resize(before[inset:size, inset:size], after.shape[:2][::-1])
        if cv2.matchTemplate(after, reference, cv2.TM_CCOEFF_NORMED)[0, 0] >= .78:
            return True
    return False


@dataclass
class Menu:
    image: np.ndarray
    origin: tuple
    scale: float

    @property
    def derby_fill(self):
        return _coverage(self.image[359:397, 312:558], (95, 0, 0), (255, 173, 105))

    @property
    def tab(self):
        # Both labels stay yellow. Only the selected tab has a bright background.
        talents = _coverage(self.image[359:397, 35:290], (0, 0, 115), (150, 155, 255))
        derby = self.derby_fill
        if talents > .32 and derby < .18:
            return "talents"
        if derby > .32 and talents < .24:
            return "derby"
        return None

    @property
    def expanded(self):
        # Talent rows seven to nine replace bare parchment in Full Talent View.
        return all(np.median(self.image[y-12:y+12, 60:480, 1]) < 137 for y in (828, 894, 960))

    @property
    def socket_disabled(self):
        # The socket control remains visible in Full Talent View. Only trust a
        # detailed, grayscale icon, never a blank patch or an enabled jewel.
        icon = self.image[1015:1052, 955:995]
        hsv = cv2.cvtColor(icon, cv2.COLOR_BGR2HSV)
        return np.mean(hsv[:, :, 1] > 100) < .02 and hsv[:, :, 2].std() > 30

    def equipped(self, *, before_hover=None):
        """Require agreement between the body badge and the action in the footer."""
        icons = training_icons()
        def score(region, key):
            return cv2.matchTemplate(region, icons[key], cv2.TM_CCOEFF_NORMED).max()
        badge = score(self.image[152:212, 1136:1200], "badge")
        button = self.image[1003:1060, 873:935]
        if badge > .80 and score(button, "unequip") > .80:
            return True
        if badge < .45:
            if score(button, "equip") > .80:
                return False
            if before_hover is not None and not before_hover.equipped() and _same_glyph(
                    before_hover.image[1014:1052, 885:923], self.image[1014:1052, 885:923]):
                return False
        raise Unreadable("Couldn’t confirm the equipped pet. Leave the full Pets page visible.")

    def control(self, action, *, before_hover=None):
        """Validate the local glyph independently of the page anchor before any click."""
        if action == "talents":
            x, y = 160, 378
            # Hover can brighten the red tab. The blue tab must still be lit.
            valid = (self.derby_fill > .32 and
                     _coverage(self.image[362:394, 38:176], (0, 190, 214), (85, 255, 255)) > .16)
        elif self.tab != "talents":
            raise Unreadable("Couldn’t verify the Talents tab.")
        elif action == "equip":
            x, y = 904, 1033
            if self.equipped(before_hover=before_hover):
                raise Unreadable("This pet is already equipped. No click was sent.")
            valid = True
        elif action == "next":
            x, y = 1174, 102
            patch = self.image[y-19:y+19, x-19:x+19]
            valid = (_coverage(patch, (0, 0, 120), (100, 109, 255)) > .39 and
                     _coverage(patch, (0, 115, 140), (170, 255, 255)) > .07)
        elif action == "toggle":
            x, y = 754, 1033
            patch = self.image[y-19:y+19, x-19:x+19]
            # Check blue surround, dark red stripes and gold edges. The adjacent
            # trash button is red/gray and never a valid scan control.
            valid = (_coverage(patch, (50, 35, 0), (235, 168, 108)) > .15 and
                     _coverage(patch, (0, 0, 40), (42, 35, 125)) > .045 and
                     _coverage(patch, (0, 115, 140), (190, 255, 255)) > .08)
        else:
            raise Unreadable("Unknown pet control.")
        if not valid and before_hover is not None and action in ("toggle", "next"):
            # The idle check must have passed on this exact panel before moving.
            before = before_hover.image[y-19:y+19, x-19:x+19]
            valid = _same_glyph(before, patch)
        if not valid:
            label = {"toggle": "talent view", "next": "next pet", "talents": "Talents"}[action]
            when = " after hovering" if before_hover is not None else ""
            raise Unreadable(f"Couldn’t verify the {label} button{when}. No click was sent.")
        return tuple(round(o + offset * self.scale) for o, offset in zip(self.origin, (x, y)))


def portrait_png(menu):
    # Inside the gold frame on the normalized Pets page, above the level badge.
    ok, encoded = cv2.imencode(".png", menu.image[24:262, 46:284])
    return encoded.tobytes() if ok else b""


def panel_bounds(x, y, width):
    # Normalized panel units, using the tab's measured width for scale.
    scale = width / 270
    # The irregular blue rim can lose a couple of pixels when resampled.
    nearest = round(scale * 8) / 8
    if abs(nearest * 270 - width) <= 2:
        scale = nearest
    left, top = x - round(300 * scale), y - round(350 * scale)
    right, bottom = left + round(1200 * scale), top + round(1060 * scale)
    return left, top, right, bottom, scale


def find_panel(frame):
    """Find the Pets page in either tab, before deciding whether to send input."""
    candidates = []
    for x, y, width in derby_tabs(frame, book=True):
        left, top, right, bottom, scale = panel_bounds(x, y, width)
        if min(left, top) < 0 or right > frame.shape[1] or bottom > frame.shape[0]:
            continue
        image = cv2.resize(frame[top:bottom, left:right], (1200, 1060), interpolation=cv2.INTER_CUBIC)
        # Verify both tab labels, pet body banner and XP track.
        if (_coverage(image[362:394, 38:176], (0, 190, 214), (85, 255, 255)) > .16
                and _coverage(image[362:394, 312:413], (0, 190, 214), (85, 255, 255)) > .16
                and _coverage(image[166:201, 750:1140], (0, 0, 32), (62, 65, 145)) > .25
                and _coverage(image[343:385, 718:1148], (0, 145, 145), (93, 255, 255)) > .045):
            candidates.append(Menu(image, (left, top), scale))
    if len(candidates) > 1:
        raise Unreadable("Found more than one Pets page. Leave one game visible.")
    return candidates[0] if candidates else None


def locate(frame):
    menu = find_panel(frame)
    if menu is None or menu.tab != "talents":
        raise Unreadable("Open one complete Pets page with Talents selected.")
    return menu


def _lines(fields, *, retry=False):
    # One OCR process per group. Preserve order and reject any missing rows.
    if not fields:
        return []
    sheet = np.zeros((len(fields) * 75, 490), np.uint8)
    for i, field in enumerate(fields):
        sheet[i*75:i*75 + field.shape[0], :field.shape[1]] = field
    lines = [s.strip() for s in _text(sheet).splitlines() if s.strip()]
    if len(lines) == len(fields):
        return lines
    if not retry:
        raise Unreadable("Couldn’t separate all pet fields.")
    # A merged or dropped OCR line would shift everything that follows it.
    # Retry the original crops independently, keeping every field in its slot.
    lines = []
    for index, field in enumerate(fields, 1):
        parts = [s.strip() for s in _text(field).splitlines() if s.strip()]
        if len(parts) != 1:
            raise Unreadable(f"Couldn’t read row {index} of {len(fields)}. Keep the pet fields visible.")
        lines.append(parts[0])
    return lines


def _pair(text):
    # At fractional scales the gold frame can leave a trailing vertical line.
    text = re.sub(r"^[^0-9a-zA-Z]+", "", text).upper().replace(" ", "").rstrip("|_-")
    if match := re.fullmatch(r"MAX\((\d+)\)", text):
        return (int(match[1]),) * 2
    if match := re.fullmatch(r"(\d+)/(\d+)", text):
        return int(match[1]), int(match[2])
    raise Unreadable("Couldn’t read a stat or XP bar.")


def _number_mask(field):
    """Remove thin fragments of the frame and stat bars along the crop edges."""
    h, w = field.shape
    _, labels, stats, _ = cv2.connectedComponentsWithStats(field)
    cleaned = field.copy()
    for index, (x, y, width, height, _) in enumerate(stats[1:], 1):
        horizontal = height <= h // 5 and (y <= 1 or y + height >= h - 1)
        vertical = width <= h // 8 and (x <= 1 or x + width >= w - 1)
        if horizontal or vertical:
            cleaned[labels == index] = 0
    return cleaned


def _read_number(label, text, field, *, filled=False):
    # Tesseract can segment the same digits differently in a multi-line sheet.
    # Retry the isolated field instead of guessing at missing or garbled digits.
    for attempt in range(3 if label == "talent count" else 2):
        if attempt == 1:
            text = _text(field)
        elif attempt == 2:
            # At Teen the narrow 1 beside the slash can disappear from both
            # OCR passes. Re-read the pixels at double size, never infer from age.
            text = _text(cv2.resize(field, None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC))
        try:
            value, cap = _pair(text)
        except Unreadable:
            continue
        if label == "talent count":
            valid = cap == 5 + filled and 0 <= value <= cap
            if attempt == 1 and not valid:
                break
        elif label == "XP":
            valid = 0 <= value <= cap <= 99999
        else:
            valid = 0 <= value <= cap and 1 <= cap <= 500
        if valid:
            return value, cap
    raise Unreadable(f"Couldn’t read the {label} on the Pets page.")


def _name(value):
    value = re.sub(r"\s*[-~]\s*", "-", value.replace("’", "'"))
    if not re.fullmatch(r"[a-zA-Z][a-zA-Z0-9 '\-!.,&]{1,59}", value):
        raise Unreadable("Check the text on the Pets page.")
    return value.title()


_NAME = np.s_[71:118, 724:1128]
_BODY = np.s_[157:207, 742:1156]


def read_key(menu):
    """Read only the two header lines for paging. Never authorize Equip from this."""
    if menu.tab != "talents":
        raise Unreadable("Select Talents before reading this pet.")
    try:
        name, body = _lines([cv2.inRange(menu.image[_NAME], (0, 0, 0), (68,) * 3),
                             cv2.inRange(menu.image[_BODY], (0, 190, 214), (85, 255, 255))])
        return _name(name).casefold(), _name(body).casefold()
    except Unreadable:
        # The complete sheet gives OCR more context for difficult lettering.
        return read_menu(menu).key


def _talent(text):
    name = _name(text)
    return next((t for t in (*RULES, *RARITIES) if t.casefold() == name.casefold()), name)


def _socket(panel, dark):
    # A socketed talent is orange on dark green. Reading that background as
    # black text used to merge the whole row with the other OCR fields.
    row = panel[740:777, 60:488]
    filled = _coverage(row, (0, 25, 0), (75, 170, 61)) > .4
    mask = cv2.inRange(row, (0, 74, 185), (100, 255, 255)) if filled else dark[738:782, 47:495]
    label = _text(mask).strip().upper() if mask.mean() > 1 else ""
    if filled:
        try:
            return _talent(label), True
        except Unreadable:
            return "Unknown", True
    if label == "SOCKET":
        return "Empty", False
    if "JEWEL COLLAR" in label:
        return "Locked", False
    return "Unknown", False


def _read(menu, threshold):
    panel = menu.image
    dark = cv2.inRange(panel, (0, 0, 0), (threshold,) * 3)
    gold = cv2.inRange(panel, (0, 190, 214), (85, 255, 255))
    fields = [dark[_NAME], gold[_BODY], dark[222:261, 807:1053],
              dark[303:342, 958:1199], gold[360:397, 217:294]]
    fields.extend(dark[424+i*93:466+i*93, 958:1182] for i in range(5))
    fields[3:] = [_number_mask(field) for field in fields[3:]]
    expanded = menu.expanded
    try:
        name, body, age, xp, count, *values = _lines(fields)
    except Unreadable:
        # A missing XP line must not shift the stat labels or discard a pet.
        name, body, age, count, *values = _lines(fields[:3] + fields[4:], retry=True)
        xp = ""
    age = age.rstrip(".,").title()
    if age not in AGES:
        raise Unreadable("Couldn’t verify the pet age.")
    if expanded:
        jewel = "Locked" if AGES[age] <= AGES["Adult"] and menu.socket_disabled else "Unknown"
        filled = False
    else:
        jewel, filled = _socket(panel, dark)
    if _read_number("talent count", count, fields[4], filled=filled) != (AGES[age] + filled, 5 + filled):
        raise Unreadable("Pet age and talent count disagree.")
    maxed = age == "Ultra" and xp.strip().upper() == "MAX"
    experience = (None, None)
    if not maxed:
        try:
            experience = _read_number("XP", xp, fields[3])
        except Unreadable:
            pass
    stats = [_read_number(label, values[i], fields[5+i]) for i, label in enumerate(ATTRIBUTES)]
    rows, revealed = [], []
    for i in range(10 if expanded else 5):
        y = 432 + i * 66
        yellow = gold[y-19:y+19, 55:490]
        active = yellow.mean() > 2
        if active or expanded:
            rows.append(yellow if active else dark[y-19:y+19, 55:490])
            revealed.append(active)
    names = tuple(map(_talent, _lines(rows, retry=True)))
    if any((s in RARITIES) == active for s, active in zip(names, revealed)):
        raise Unreadable("Couldn’t verify the talent rarities.")
    return Pet(_name(name), _name(body), age, *experience,
               tuple(a for a, _ in stats), tuple(b for _, b in stats),
               tuple(s for s in names if s not in RARITIES), jewel, names if expanded else (), maxed)


def read_menu(menu):
    if menu.tab != "talents":
        raise Unreadable("Select Talents before reading this pet.")
    partial = None
    for threshold in (68, 87):
        try:
            pet = _read(menu, threshold)
            if pet.has_xp:
                return pet
            partial = pet
        except ValueError as exc:
            reason = str(exc)
    if partial is not None:
        return partial
    raise Unreadable(reason)
