"""Eggs are inventory records, never guesses at a baby pet's body or stats."""
from collections import Counter
from dataclasses import asdict, dataclass, replace
from datetime import date
import json
from pathlib import Path

from src.pet_collection import AGES
from src.pet_family import Kiosk


HATCH_GOLD = 45_000
EARLY_HATCH_LIMIT = 24_000


def name_key(name):
    return " ".join(name.replace("’", "'").split()).casefold()


@dataclass(frozen=True)
class Egg:
    name: str
    kind: str
    parent: str
    donor: str
    observed: int
    ready: int
    existing: int = 0
    goal: str = ""
    body: str = ""
    donor_caps: tuple = ()
    donor_pool: tuple = ()
    submitted: int = 0

    @property
    def key(self):
        return name_key(self.name), self.body.casefold()

    @property
    def kiosk(self):
        # The only automatic partner route is the exclusive Sparkling Elf.
        return Kiosk(self.donor, "Sparkling Elf", self.donor_caps, self.donor_pool)

    def __post_init__(self):
        if (not all(isinstance(s, str) and s.strip() and len(s) <= 80
                    for s in (self.name, self.kind, self.parent, self.donor))
                or not self.kind.endswith(" Egg")
                or not isinstance(self.goal, str) or not isinstance(self.body, str)
                or type(self.submitted) is not int or not 0 <= self.submitted <= EARLY_HATCH_LIMIT
                or type(self.existing) is not int or self.existing < 0
                or type(self.observed) is not int or type(self.ready) is not int
                or not 0 < self.observed <= self.ready <= self.observed + 7*86400):
            raise ValueError("Check the saved egg details.")
        if self.donor_caps or self.donor_pool:
            Kiosk(self.donor, "Sparkling Elf", self.donor_caps, self.donor_pool)


def load_eggs(path: Path):
    if not path.exists():
        return []
    rows = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(rows, list):
        raise ValueError("Invalid egg inventory.")
    try:
        return [Egg(**{k: tuple(v) if k in ("donor_caps", "donor_pool") else v
                       for k, v in row.items()}) for row in rows]
    except (TypeError, AttributeError) as exc:
        raise ValueError("Invalid egg inventory.") from exc


def save_egg(path: Path, egg: Egg, pets=()):
    eggs = load_eggs(path)
    key = name_key(egg.name)
    # An older pet with the same name must not hide a newly created egg.
    count = sum(name_key(p.name) == key for p in pets)
    for previous in eggs:
        if name_key(previous.name) == key:
            if previous.observed == egg.observed:
                return previous
            count = max(count, previous.existing + 1)
    egg = replace(egg, existing=count)
    _write(path, [*eggs, egg])
    return egg


def _write(path, eggs):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps([asdict(e) for e in eggs], indent=2), encoding="utf-8")
    tmp.replace(path)


def pending_eggs(path, pets):
    """Keep expired timers visible until a collection scan sees the named pet."""
    known = Counter(name_key(p.name) for p in pets)
    return [asdict(e) for e in load_eggs(path) if known[name_key(e.name)] <= e.existing]


def replace_egg(path, previous, updated):
    eggs = load_eggs(path)
    if eggs.count(previous) != 1:
        raise ValueError("Egg inventory changed. Refresh the Guide.")
    eggs[eggs.index(previous)] = updated
    _write(path, eggs)


def parent_for(egg, pets):
    matches = [p for p in pets if name_key(p.name) == name_key(egg.parent)
               and p.body.casefold() == egg.body.casefold() and AGES[p.age] >= 2]
    if len(matches) == 1:
        return matches[0]


def link_hatches(family, eggs, pets):
    """A scanned child and its creation notice together establish lineage."""
    for egg in eggs:
        if not egg.goal or egg.existing or not egg.body:
            continue
        parent = parent_for(egg, pets)
        children = [p for p in pets if (name_key(p.name), p.body.casefold()) == egg.key]
        if not parent or len(children) != 1 or children[0] == parent:
            continue
        child = children[0]
        if any(h.child.key == child.key for h in family.hatches):
            continue
        donor = next((key for key, value in family.kiosk.items() if value == egg.kiosk), egg.kiosk)
        family = family.record(egg.goal, parent, donor, child, date.fromtimestamp(egg.observed).isoformat(),
                               HATCH_GOLD)
    return family
