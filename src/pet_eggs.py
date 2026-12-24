"""Eggs are inventory records, never guesses at a baby pet's body or stats."""
from collections import Counter
from dataclasses import asdict, dataclass, replace
import json
from pathlib import Path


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

    def __post_init__(self):
        if (not all(isinstance(s, str) and s.strip() and len(s) <= 80
                    for s in (self.name, self.kind, self.parent, self.donor))
                or not self.kind.endswith(" Egg")
                or type(self.existing) is not int or self.existing < 0
                or type(self.observed) is not int or type(self.ready) is not int
                or not 0 < self.observed <= self.ready <= self.observed + 7*86400):
            raise ValueError("Check the saved egg details.")


def load_eggs(path: Path):
    if not path.exists():
        return []
    rows = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(rows, list):
        raise ValueError("Invalid egg inventory.")
    try:
        return [Egg(**row) for row in rows]
    except TypeError as exc:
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
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps([asdict(e) for e in [*eggs, egg]], indent=2), encoding="utf-8")
    tmp.replace(path)
    return egg


def pending_eggs(path, pets):
    """Keep expired timers visible until a collection scan sees the named pet."""
    known = Counter(name_key(p.name) for p in pets)
    return [asdict(e) for e in load_eggs(path) if known[name_key(e.name)] <= e.existing]
