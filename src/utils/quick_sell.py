"""Read the Backpack side of Quick Sell on the calibrated 3440x1440 layout."""
from difflib import SequenceMatcher
from functools import lru_cache
import re
from typing import NamedTuple

import cv2 as cv
import numpy as np

from src.quick_sell_settings import DEFAULT_KEEP as KEEP, LABELS
from src.utils.backpack import Backpack, _matches, backpack_open, read_backpack
from src.utils.garden_reentry import TEMPLATES
from src.utils.pet_reader import _text


@lru_cache(maxsize=1)
def references():
    with np.load(TEMPLATES / "seed_selection.npz", allow_pickle=False) as data:
        return dict(data)


def match(region, name, threshold=.91):
    sample = cv.cvtColor(region, cv.COLOR_BGR2GRAY)
    ref = references()[name]
    return (sample.shape == ref.shape and cv.absdiff(sample, ref).mean() < 16
            and cv.matchTemplate(sample, ref, cv.TM_CCOEFF_NORMED)[0, 0] >= threshold)


def screen(f):
    if f.shape != (1440, 3440, 3):
        return None
    if backpack_open(f) and _matches(f[1166:1230, 1126:1186], "quick"):
        return "book"
    tab = f[282:427, 1932:2057]
    # The Select All question is separate from the final Crowns sale warning.
    if (match(tab, "dim") and match(f[570:623, 1585:1850], "select")
            and match(f[680:768:2, 1346:2091:2], "question")
            and match(f[855:909, 1618:1846], "yes")):
        return "include"
    if not (match(f[178:225, 2034:2242], "title") and match(f[162:238, 1015:1380], "pack")):
        return None
    if match(tab, "seeds"):
        return "seeds"
    if match(f[320:411, 1951:2040], "housing"):
        return "housing"
    if match(f[319:411, 2303:2424], "bed"):
        return "gear"


def yellow(region):
    return cv.inRange(region, (0, 190, 200), (100, 255, 255))


def same_panel(before, fresh, expected):
    # Hover can change the control under the cursor. Compare independent
    # landmarks and keep the page indicator and item names fixed.
    if expected == "book":
        return backpack_open(fresh)
    if expected == "include":
        return (match(fresh[282:427, 1932:2057], "dim")
                and match(fresh[570:623, 1585:1850], "select")
                and match(fresh[680:768:2, 1346:2091:2], "question"))
    if not (match(fresh[178:225, 2034:2242], "title") and match(fresh[162:238, 1015:1380], "pack")):
        return False
    if expected == "seeds" and screen(fresh) != "seeds":
        return False
    return all(cv.absdiff(region(before), region(fresh)).mean() < 1
               for region in (lambda f: f[1062:1136, 1900:2120], lambda f: f[516:1045, 1850:2250]))


def quick_bag(f):
    value = _text(yellow(f[1187:1239, 1121:1367])).replace(" ", "")
    pair = re.fullmatch(r"(\d{1,3})/([1-9]\d{1,2})", value)
    if pair:
        return Backpack(int(pair[1]), int(pair[2]))


def sell_disabled(f):
    return match(f[1075:1131, 1260:1400], "disabled")


def sale_offer(f):
    """Read both values on the Backpack Sell button before opening confirmation."""
    if sell_disabled(f):
        return 0, 0
    # Hover changes the lettering to white and can light up the gold rim.
    # Read the dominant ink inside the button, away from the rim.
    button = f[1082:1125, 1115:1548]
    white = cv.inRange(button, (205,)*3, (255,)*3)
    ink = max((yellow(button), white), key=lambda m: cv.countNonZero(m[4:-4, 24:-24]))
    label = _text(ink).upper().replace(" ", "")
    sell = re.fullmatch(r"SELL([1-9]\d{0,2})FOR([1-9]\d{0,2}(?:,\d{3})+|[1-9]\d*)", label)
    if sell:
        return int(sell[1]), int(sell[2].replace(",", ""))


def selected_count(f):
    offer = sale_offer(f)
    return offer[0] if offer else None


_ROWS = (446, 506, 560, 619, 673, 735, 795, 855, 973)
_LABELS = ("CONFIRMATION", "EQUIPMENT", "CROWN EQUIPMENT", "FURNITURE", "CROWN FURNITURE",
           "JEWELS", "REAGENTS", "TREASURE CARDS", "PETS", "TOTAL", "SELL")


def _dark(region):
    return cv.inRange(region, (0,)*3, (70,)*3)


def _confirm_button(f):
    button = f[1077:1112, 1580:1860]
    if cv.inRange(button, (0, 0, 85), (140, 120, 255)).mean() < 140:
        return None
    return cv.inRange(button, (0, 205, 205), (255,)*3)


def confirmation_visible(f):
    return f.shape == (1440, 3440, 3) and _confirm_button(f) is not None and (
        _text(_dark(f[251:302, 1540:1890])).upper() == "CONFIRMATION")


def back_at_plot(f):
    # The farm HUD remains visible behind the confirmation. The Couch
    # Potatoes title is covered until both inventory panels have closed.
    from src.utils.garden_harvest import mature_prompt
    from src.utils.garden_reentry import travel_state
    return (not backpack_open(f) and mature_prompt(f[960:]) == "other"
            and travel_state(f[960:, 2293:]) == "house")


class SaleSummary(NamedTuple):
    offer: tuple[int, int]
    crown_items: int


def sale_confirmation(f):
    """Only the Furniture rows may contain the seeds staged in this session."""
    if f.shape != (1440, 3440, 3):
        return None
    sell = _confirm_button(f)
    if sell is None:
        return None
    labels = [_dark(f[251:302, 1540:1890])]
    labels.extend(_dark(f[y-18:y+18, 1360:1660]) for y in _ROWS)
    labels.append(sell)
    sheet = np.vstack([np.pad(m, ((8, 8), (0, 350-m.shape[1]))) for m in labels])
    if tuple(s.strip() for s in _text(sheet).upper().splitlines() if s.strip()) != _LABELS:
        return None

    # Align the count and gold fields as one column for a single OCR pass.
    # Reject missing fields instead of letting later rows shift up.
    fields = []
    for y in _ROWS:
        for left, right in ((1682, 1810), (1824, 2115)):
            cell = _dark(f[y-18:y+18, left:right])
            x, _, w, h = cv.boundingRect(cell)
            if not (7 <= w <= 160 and 18 <= h <= 26):
                return None
            fields.append(np.pad(cell[:, x:x+w], ((8, 8), (0, 160-w))))
    numbers = _text(cv.resize(np.vstack(fields), None, fx=2, fy=2)).split()
    if len(numbers) != len(fields) or not all(re.fullmatch(r"0|[1-9]\d*", n) for n in numbers):
        return None
    rows = list(zip(map(int, numbers[::2]), map(int, numbers[1::2])))
    if any(row != (0, 0) for row in rows[:2] + rows[4:-1]):
        raise ValueError("Quick Sell includes another category.")
    if tuple(a+b for a, b in zip(rows[2], rows[3])) != rows[-1]:
        raise ValueError("Quick Sell category totals disagree.")
    return SaleSummary(rows[-1], rows[3][0])


def crown_sale_count(f):
    """Read the final sale warning, never the similar Select All prompt."""
    if f.shape != (1440, 3440, 3) or not match(f[855:909, 1618:1846], "yes"):
        return None
    message = cv.resize(_dark(f[565:784, 1330:2104]), None, fx=2, fy=2)
    text = " ".join(_text(message).upper().split())
    warning = re.fullmatch(
        r"CONFIRMATION YOU ARE SELLING ([1-9]\d{0,2}) CROWNS ITEMS?\. "
        r"ARE YOU SURE YOU WANT TO SELL THESE CROWNS ITEMS\?", text)
    return int(warning[1]) if warning else None


def same_crown_warning(before, fresh):
    """The Yes lettering turns white on hover. The question must stay fixed."""
    if fresh.shape != before.shape:
        return False
    yes = fresh[862:899, 1630:1833]
    return (np.array_equal(_dark(before[565:784, 1330:2104]), _dark(fresh[565:784, 1330:2104]))
            and cv.inRange(yes, (0, 0, 85), (140, 120, 255)).mean() > 140
            and _text(cv.inRange(yes, (0, 205, 205), (255,)*3)).upper() == "YES")


def same_confirmation(before, fresh):
    """Require the same table and title after moving. Only Sell may highlight."""
    if fresh.shape != before.shape:
        return False
    button = _confirm_button(fresh)
    return (button is not None and _text(button).upper() == "SELL"
            and np.array_equal(_dark(before[251:302, 1540:1890]), _dark(fresh[251:302, 1540:1890]))
            and np.array_equal(_dark(before[370:1002, 1350:2130]), _dark(fresh[370:1002, 1350:2130])))


def page_number(f):
    mask = cv.inRange(f[1062:1136, 1900:2120], (0,)*3, (75,)*3)
    pair = re.fullmatch(r"([1-9]\d?)/([1-9]\d?)", _text(mask).replace(" ", ""))
    if pair:
        current, total = int(pair[1]), int(pair[2])
        if (current <= total and (current > 1) == match(f[1070:1143, 1796:1872], "prev")
                and (current < total) == match(f[1070:1143, 2166:2242], "next")):
            return current, total


def boxes(f):
    states = []
    for i in range(10):
        y = 537+54*i
        slot = f[y-22:y+24, 1728:1784]
        letters = cv.countNonZero(yellow(f[y-17:y+17, 1830:2270]))
        if not letters and match(slot, "blank", .80):
            continue
        if i != len(states) or letters < 200:
            return None
        if match(slot, "checked", .85):
            states.append(True)
        elif match(slot, "empty", .82):
            states.append(False)
        else:
            return None
    return tuple(states)


@lru_cache(maxsize=1)
def labels():
    with np.load(LABELS, allow_pickle=False) as data:
        return dict(data)


def identify(mask):
    # Require the complete rendered label. Plain and Orange Dandelion
    # are different seeds from Pink Dandelion, as are Snow and Magma Peas.
    width = cv.boundingRect(mask)[2]
    matches = [name for name, ref in labels().items()
               if abs(ref.shape[1]-width) <= 2
               and cv.matchTemplate(mask, ref, cv.TM_CCORR_NORMED).max() >= .91]
    if len(matches) == 1:
        return matches[0]
    # Only annotate protected seeds without a verified label. A fuzzy match
    # must never return a sellable name, even if a default was unchecked.
    text = re.sub("[^A-Z]", "", _text(mask).upper())
    for seed in KEEP:
        if seed in labels():
            continue
        key = seed.upper().replace(" ", "")
        if key in text or SequenceMatcher(None, text, key).ratio() >= .74:
            return seed
    return None


def seed_names(f, count):
    return tuple(identify(yellow(f[y-17:y+17, 1829:2272]))
                 for y in (537+54*i for i in range(count)))


def wanted(names, keep=KEEP):
    return tuple(name in labels() and name not in keep for name in names)
