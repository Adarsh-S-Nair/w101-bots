"""Read the character book relative to four fixed labels. Keep only numbers."""
from dataclasses import asdict, dataclass
import json
from pathlib import Path
import re
from typing import Optional

import cv2
import numpy as np

from src.navigation.vision import MapReference
from src.utils.backpack import Backpack
from src.utils.energy_reader import playing
from src.utils.garden_reentry import spellbook_scale
from src.utils.pet_reader import _text


BOOK = MapReference("Character", Path(__file__).resolve().parents[2] / "assets/templates/game/character.npz",
                    (("health", 1287, 476.5), ("gold", 1566, 792),
                     ("crowns", 1284.5, 945), ("energy", 1348, 1109)), (1120, 440, 1660, 1230))


@dataclass(frozen=True)
class Balances:
    energy: int
    cap: int
    gold: int
    gold_max: int
    crowns: int
    seen: int
    backpack: Optional[Backpack] = None

    def __post_init__(self):
        if (not all(type(n) is int for n in (self.energy, self.cap, self.gold, self.gold_max,
                                              self.crowns, self.seen))
                or not 0 <= self.energy <= self.cap <= 999 or self.cap == 0
                or not 0 <= self.gold <= self.gold_max < 10**9 or self.gold_max == 0
                or not 0 <= self.crowns < 10**9 or not 0 < self.seen <= 4102444800):
            raise ValueError("Invalid character balances.")
        if self.backpack is not None and not isinstance(self.backpack, Backpack):
            raise ValueError("Invalid backpack count.")

    def snapshot(self):
        data = asdict(self)
        if self.backpack:
            data["backpack"]["status"] = self.backpack.status
        return data

    def save(self, folder):
        tmp = folder / "character.tmp"
        tmp.write_text(json.dumps(asdict(self)), encoding="utf-8")
        tmp.replace(folder / "character.json")

    @classmethod
    def load(cls, folder):
        try:
            data = json.loads((folder / "character.json").read_text(encoding="utf-8"))
            if isinstance(data, dict) and data.get("backpack") is not None:
                data["backpack"] = Backpack(**data["backpack"])
            return cls(**data)
        except (OSError, ValueError, TypeError):
            return None


@dataclass(frozen=True)
class BackpackReading:
    """A manual visit may precede the first Save & Exit."""
    backpack: Backpack
    seen: int

    def save(self, folder):
        tmp = folder / "backpack.tmp"
        tmp.write_text(json.dumps(asdict(self)), encoding="utf-8")
        tmp.replace(folder / "backpack.json")

    @classmethod
    def load(cls, folder):
        try:
            data = json.loads((folder / "backpack.json").read_text(encoding="utf-8"))
            seen = data["seen"]
            if type(seen) is int and 0 < seen <= 4102444800:
                return cls(Backpack(**data["backpack"]), seen)
        except (OSError, ValueError, TypeError, KeyError):
            return None


def hud_energy(frame):
    h, w = frame.shape[:2]
    if spellbook_scale(frame[2*h//3:, 2*w//3:]):
        return playing(frame[2*h//3:, :round(h*.46)])


def _amount(raw):
    if not re.fullmatch(r"0|[1-9][0-9]{0,2}(?:,[0-9]{3}){0,2}", raw):
        raise ValueError("Unreadable amount.")
    return int(raw.replace(",", ""))


def read_balances(frame, seen):
    box = BOOK.locate(frame)
    if not box:
        return None
    x, y = box.point(1120, 440)
    panel = cv2.warpAffine(frame, np.float32([[box.scale, 0, x], [0, box.scale, y]]),
                           (540, 790), flags=cv2.WARP_INVERSE_MAP | cv2.INTER_LINEAR)
    reading = panel_balances(panel, seen)
    if reading and reading[0].energy == hud_energy(frame):
        return reading


def panel_balances(panel, seen):
    """Read an aligned Character panel, including the centered full-energy layout."""
    mask = cv2.inRange(panel, (0,)*3, (90,)*3)
    # Gold can wrap at the slash. Exclude the coin icon touching the top edge.
    gold = mask[393:456, 303:518]
    _, labels = cv2.connectedComponents(gold)
    gold[np.isin(labels, labels[0])] = 0
    try:
        # With no Refill button the value moves to the middle of the field.
        end = 201 if cv2.inRange(panel[730:770, 230:300], (0, 0, 100), (120, 55, 255)).mean() > 30 else 353
        energy, cap = map(_amount, _text(mask[724:777, 30:end]).replace(" ", "").split("/"))
        amount, limit = map(_amount, "".join(_text(gold).split()).split("/"))
        crowns = _amount(_text(mask[563:603, 25:245]).replace(" ", ""))
        balances = Balances(energy, cap, amount, limit, crowns, seen)
    except ValueError:
        return None
    if energy == cap:
        return balances, None
    clock = mask[724:777, 399:516]
    seconds = None
    # Small colons can disappear or get spaces on either side. Try a larger
    # rendering before giving up, without guessing missing digits.
    for scale in (1, 2):
        image = clock if scale == 1 else cv2.resize(clock, None, fx=scale, fy=scale)
        timer = re.fullmatch(r"([0-9]{1,2})\s*:\s*([0-5][0-9])", _text(image))
        if timer:
            seconds = 60 * int(timer[1]) + int(timer[2])
            break
    return balances, seconds
