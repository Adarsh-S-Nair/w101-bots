"""Local breeding projects. Only explicit hatch records establish parentage."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import date
import json
from pathlib import Path
from uuid import uuid4

from src.pet_collection import AGES, RARITIES, Pet


def _label(value):
    if not isinstance(value, str) or not value.strip() or len(value) > 80:
        raise ValueError("Check the pet and goal names.")
    return value.strip()


@dataclass(frozen=True)
class Kiosk:
    name: str
    body: str
    caps: tuple = ()
    pool: tuple = ()

    def __post_init__(self):
        _label(self.name)
        _label(self.body)
        if self.caps and (len(self.caps) != 5 or any(type(v) is not int or not 1 <= v <= 500 for v in self.caps)):
            raise ValueError("Check the kiosk stat caps.")
        if self.pool and (len(self.pool) != 10 or len(self.talents) > 5):
            raise ValueError("Check the kiosk talent pool.")
        for slot in self.pool:
            _label(slot)

    @property
    def talents(self):
        return tuple(t for t in self.pool if t not in RARITIES)


@dataclass(frozen=True)
class Hatch:
    goal: str
    first: Pet
    second: Pet | str  # owned snapshot or kiosk ID
    child: Pet
    day: str
    gold: int | None = None
    screenshot: bool = False

    @property
    def owned(self):
        return (self.first, self.second) if isinstance(self.second, Pet) else (self.first,)

    @classmethod
    def decode(cls, data):
        second = data["second"]
        return cls(data["goal"], Pet.decode(data["first"]),
                   second if isinstance(second, str) else Pet.decode(second),
                   Pet.decode(data["child"]), data["day"], data["gold"], data["screenshot"])


@dataclass(frozen=True)
class Family:
    kiosk: dict = field(default_factory=dict)
    hatches: tuple = ()

    def __post_init__(self):
        for key in self.kiosk:
            if len(key) != 32 or any(c not in "0123456789abcdef" for c in key):
                raise ValueError("Invalid kiosk ID.")
        ancestry = {}
        for h in self.hatches:
            _label(h.goal)
            date.fromisoformat(h.day)
            if h.gold is not None and (type(h.gold) is not int or not 0 <= h.gold <= 999999999):
                raise ValueError("Check the gold amount.")
            if isinstance(h.second, str) and h.second not in self.kiosk:
                raise ValueError("Choose a saved kiosk parent.")
            if any(AGES[p.age] < 2 for p in h.owned):
                raise ValueError("Choose parents at Adult or higher.")
            if isinstance(h.second, Pet) and h.first.key == h.second.key:
                raise ValueError("Choose two different parents.")
            if h.child.key in ancestry:
                raise ValueError("This pet already has a hatch record.")
            ancestry[h.child.key] = [p.key for p in h.owned]
        # A shared ancestor is valid, including a parent appearing in two generations.
        checked = set()

        def visit(key, path):
            if key in path:
                raise ValueError("A pet cannot be its own ancestor.")
            if key not in checked:
                for parent in ancestry.get(key, ()):
                    visit(parent, path | {key})
                checked.add(key)

        for key in ancestry:
            visit(key, set())

    def project(self, goal):
        return tuple(h for h in self.hatches if h.goal.casefold() == goal.name.casefold()) if goal else ()

    def members(self, goal):
        return {p.key for h in self.project(goal) for p in (*h.owned, h.child)}

    def generations(self, goal):
        """Longest recorded line in this project, independent of hatch entry order."""
        parents = {h.child.key: h.owned for h in self.project(goal)}
        depths = {}

        def depth(key):
            if key not in depths:
                depths[key] = max((1 + depth(p.key) for p in parents.get(key, ())), default=0)
            return depths[key]

        for key in parents:
            depth(key)
        return depths

    def donors(self, goal):
        """Kiosk partners previously used to keep this goal body in this project."""
        body = goal.body.casefold()
        keys = dict.fromkeys(h.second for h in self.project(goal)
                             if isinstance(h.second, str) and h.first.body.casefold() == body
                             and h.child.body.casefold() == body)
        return tuple(self.kiosk[key] for key in keys)

    def record(self, goal, first, second, child, day, gold=None, *, screenshot=False):
        kiosk = dict(self.kiosk)
        if isinstance(second, Kiosk):
            key = uuid4().hex
            kiosk[key] = second
            second = key
        hatch = Hatch(goal if isinstance(goal, str) else goal.name, first, second, child, day, gold, screenshot)
        return Family(kiosk, (*self.hatches, hatch))

    @classmethod
    def load(cls, path):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if data["version"] != 1:
                raise ValueError("Unknown family file version.")
            kiosk = {key: Kiosk(v["name"], v["body"], tuple(v["caps"]), tuple(v["pool"]))
                     for key, v in data["kiosk"].items()}
            return cls(kiosk, tuple(Hatch.decode(h) for h in data["hatches"]))
        except FileNotFoundError:
            return cls()
        except (KeyError, AttributeError, TypeError, RecursionError, ValueError) as exc:
            raise ValueError("Couldn’t read pet-family.json. The file is protected.") from exc

    def save(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(dict(version=1, **asdict(self)), indent=2), encoding="utf-8")
        tmp.replace(path)


def kiosk_portrait(path, key):
    return path.parent / "pet-portraits" / f"kiosk-{key}.png"
