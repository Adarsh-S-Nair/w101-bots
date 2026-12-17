"""Read the two mirrored panels on the kiosk's final comparison screen."""
from dataclasses import dataclass
from hashlib import blake2b
import re

import cv2

from src.pet_collection import RARITIES
from src.utils.pet_menu import Unreadable, _lines, _name, _talent
from src.utils.pet_reader import PetReading, _text


@dataclass(frozen=True)
class Comparison:
    owned: PetReading
    donor: PetReading


@dataclass
class KioskPage:
    panels: tuple
    origin: tuple = (0, 0)
    scale: float = 1.

    def signature(self, side=None):
        # Exclude the animated portraits, spell cards and navigation arrows.
        digest = blake2b(digest_size=16)
        for i, panel in enumerate(self.panels):
            if side is not None and i != side:
                continue
            stats = panel[140:320, 145:211] if i else panel[140:320, 467:]
            for field in (panel[:46, 73:463], panel[80:137, 65:524], stats, panel[330:, 23:463]):
                digest.update(cv2.cvtColor(field, cv2.COLOR_BGR2GRAY))
        return digest.digest()

    def read(self):
        return Comparison(_read(self.panels[0], False), _read(self.panels[1], True))

    def donor(self):
        return _read(self.panels[1], True)

    def owned(self):
        return _read(self.panels[0], False)

    def owned_key(self):
        panel = self.panels[0]
        name, body = _lines([cv2.inRange(panel[:46, 73:463], (0,)*3, (68,)*3),
                             cv2.inRange(panel[80:137, 65:524], (0, 190, 214), (85, 255, 255))])
        return _name(name).casefold(), _name(body).casefold()


def find_comparison(tabs, width, height, capture):
    """Require two aligned Derby tabs, then validate both panels from one capture."""
    if len(tabs) != 2:
        return None
    first, second = sorted(tabs)
    x, y, w = first
    if not (2.30 < (second[0] - x) / w < 2.44 and
            abs(second[1] - y) < .03*w and abs(second[2] - w) < .03*w):
        return None
    # The measured tab width is slightly smaller than its full gold rim.
    scale = (second[0] - x) / 638
    half = round(270 * scale)
    left, right = x - half, second[0] + half
    top, bottom = y - round(324 * scale), y + round(699 * scale)
    if min(left, top) < 0 or right > width or bottom > height:
        return None
    pair = capture((left, top, right-left, bottom-top))
    if pair is None:
        return None
    panels = []
    for i, side in enumerate((pair[:, :2*half], pair[:, -2*half:])):
        panel = cv2.resize(side, (540, 1023), interpolation=cv2.INTER_CUBIC)
        label = panel[250:294, 400:] if i else panel[250:294, :140]
        if (cv2.inRange(label, (210,)*3, (255,)*3).mean() < 18 or
                cv2.inRange(panel[80:137, 75:465], (0, 0, 32), (62, 65, 145)).mean() < 60 or
                cv2.inRange(panel[330:370, 10:158], (0, 190, 214), (85, 255, 255)).mean() < 28):
            return None
        panels.append(panel)
    return KioskPage(tuple(panels), (left, top), scale)


def _read(panel, donor):
    dark = cv2.inRange(panel, (0,)*3, (68,)*3)
    gold = cv2.inRange(panel, (0, 190, 214), (85, 255, 255))
    label = panel[250:294, 400:] if donor else panel[250:294, :140]
    rows = [gold[y:y+40, 23:463] for y in range(386, 1000, 66)]
    name, body, heading, *active, role = _lines([
        dark[:46, 73:463], gold[80:137, 65:524], gold[330:370, 10:263],
        *(row for row in rows if row.mean() > 2), cv2.inRange(label, (210,)*3, (255,)*3)
    ])
    # The comparison layout is also used outside the kiosk. Require the
    # actual ownership labels, allowing only familiar OCR glyph confusions.
    if not re.fullmatch(r"K[I1][O0]SK\s*PE[TI1]" if donor else r"MY\s*PET", role, re.I):
        raise Unreadable("Couldn’t verify the kiosk labels.")
    count = re.fullmatch(r"TALENTS\W*([2-5S])[,\s]*/\s*[5S]", heading.upper())
    talents = tuple(map(_talent, active))
    if (not count or int(count[1].replace("S", "5")) != len(talents) or set(talents).intersection(RARITIES)
            or len(set(talents)) != len(talents)):
        raise Unreadable("Couldn’t verify the kiosk talents.")
    numbers = _text(dark[140:320, 145:211] if donor else dark[140:320, 467:]).split()
    if len(numbers) != 5 or not all(re.fullmatch(r"[1-9]\d{0,2}", n) and int(n) <= 500 for n in numbers):
        raise Unreadable("Couldn’t verify the kiosk stats.")
    return PetReading(_name(name), _name(body), tuple(map(int, numbers)), talents)
