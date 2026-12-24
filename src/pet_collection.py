"""Observed pets and transparent, local recommendations. No game I/O."""
from dataclasses import asdict, dataclass, replace
from hashlib import sha256
from itertools import groupby
import json
from pathlib import Path
from typing import Optional

from src.pet_builds import ATTRIBUTES, BOOSTS, MAX_CAPS, RULES, bonuses
from src.pet_pool import ORDER, check_pool

AGES = {"Baby": 0, "Teen": 1, "Adult": 2, "Ancient": 3, "Epic": 4, "Mega": 5, "Ultra": 5}
RARITIES = ("Common", "Uncommon", "Rare", "Ultra-Rare", "Epic")


@dataclass(frozen=True)
class Pet:
    name: str
    body: str
    age: str
    xp: Optional[int]
    xp_max: Optional[int]
    trained: tuple
    caps: tuple
    talents: tuple
    socket: str
    pool: tuple = ()
    xp_maxed: bool = False
    # Last verified slots when a regular page shows a new talent but hides its position.
    prior_pool: tuple = ()

    def __post_init__(self):
        if not all(isinstance(v, tuple) for v in (self.trained, self.caps, self.talents, self.pool, self.prior_pool)):
            raise ValueError("Invalid pet fields")
        strings = (self.name, self.body, self.age, self.socket, *self.talents, *self.pool, *self.prior_pool)
        if not all(isinstance(s, str) and s.strip() and len(s) <= 80 for s in strings):
            raise ValueError("Invalid pet text")
        if (AGES.get(self.age) != len(self.talents) or
                len(set(t.casefold() for t in self.talents)) != len(self.talents)):
            raise ValueError("Age and talent count disagree")
        if self.pool and (len(self.pool) != 10 or
                          sorted(t for t in self.pool if t not in RARITIES) != sorted(self.talents)):
            raise ValueError("Full view does not match the pet")
        if self.prior_pool and (self.pool or len(self.prior_pool) != 10 or
                                not (set(self.prior_pool) - set(RARITIES)) < set(self.talents)):
            raise ValueError("Invalid previous talent pool")
        if type(self.xp_maxed) is not bool or (self.xp_maxed and (self.age != "Ultra" or self.xp is not None)):
            raise ValueError("Invalid maximum XP marker")
        if (self.xp, self.xp_max) != (None, None) and not (
                type(self.xp) is int and type(self.xp_max) is int and 0 <= self.xp <= self.xp_max <= 99999):
            raise ValueError("Invalid pet XP")
        if (len(self.trained) != 5 or len(self.caps) != 5 or
                any(type(i) is not int for i in (*self.trained, *self.caps)) or
                any(not 0 <= n <= cap or not 1 <= cap <= 500 for n, cap in zip(self.trained, self.caps))):
            raise ValueError("Invalid pet numbers")

    @property
    def key(self):
        return self.name.casefold(), self.body.casefold()

    @property
    def has_xp(self):
        return self.xp_maxed or self.xp is not None

    def matches_full_view(self, other):
        """Full Talent View hides the jewel. Require every other field, including XP."""
        return (bool(self.pool) and self.has_xp and self.key == other.key and
                replace(self, name=other.name, body=other.body, socket=other.socket) == other)

    @property
    def experience_label(self):
        if self.xp_maxed:
            return "Max XP"
        return "XP unavailable" if self.xp is None else f"{self.xp:,} / {self.xp_max:,} XP"

    @classmethod
    def decode(cls, data):
        if not isinstance(data, dict):
            raise ValueError("Invalid pet record")
        try:
            return cls(**{k: tuple(v) if isinstance(v, list) else v for k, v in data.items()})
        except TypeError as exc:
            raise ValueError("Invalid pet record") from exc

    def base_caps(self, *, allow_hidden=False):
        # A trained Mighty can show Strength above 255. Never add a known boost twice.
        if self.socket == "Unknown" and not allow_hidden:
            return None
        caps = list(self.caps)
        for talent in (*self.talents, self.socket):
            if talent in BOOSTS:
                i = ATTRIBUTES.index(BOOSTS[talent])
                if caps[i] <= MAX_CAPS[i]:
                    return None
                caps[i] -= RULES[talent].rate
        return tuple(caps) if all(0 < n <= m for n, m in zip(caps, MAX_CAPS)) else None


def portrait_path(collection, pet):
    key = json.dumps(pet.key).encode("utf-8")
    return collection.parent / "pet-portraits" / (sha256(key).hexdigest() + ".png")


def save_portrait(collection, pet, data):
    path = portrait_path(collection, pet)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_bytes(data)
    tmp.replace(path)


def load_collection(path):
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return []
    if not isinstance(data, list):
        raise ValueError("Invalid collection")
    return [Pet.decode(row) for row in data]


def _stat_boosts(pet):
    boosts = [0] * len(ATTRIBUTES)
    for talent in (*pet.talents, pet.socket):
        if talent in BOOSTS:
            boosts[ATTRIBUTES.index(BOOSTS[talent])] += RULES[talent].rate
    return boosts


def _conflict(old, pet):
    """A matching name and body may be a trained pet or a different individual."""
    if tuple(AGES).index(pet.age) < tuple(AGES).index(old.age):
        return "age went backwards"
    if old.age == pet.age and old.has_xp and pet.has_xp:
        if old.xp_max != pet.xp_max or old.xp_maxed != pet.xp_maxed or (
                not old.xp_maxed and pet.xp < old.xp):
            return "XP changed unexpectedly"
    if not set(old.talents).issubset(pet.talents):
        return "a learned talent changed"
    previous = old.pool or old.prior_pool
    for slot, (before, after) in enumerate(zip(previous, pet.pool), 1):
        if before == after:
            continue
        # Training can reveal a hidden slot, never reorder or replace one.
        if (before not in RARITIES or after in RARITIES or after in previous or
                (after in ORDER and ORDER[after][2] != before)):
            return f"talent slot {slot} changed"
    if old.caps != pet.caps:
        before, after = _stat_boosts(old), _stat_boosts(pet)
        if any(a - b != c - d for a, b, c, d in zip(old.caps, before, pet.caps, after)):
            return "stat caps changed unexpectedly"
    if any(now < min(was, cap) for was, now, cap in zip(old.trained, pet.trained, pet.caps)):
        return "trained stats decreased"
    if (old.trained != pet.trained and old.age == pet.age and old.caps == pet.caps and
            not old.xp_maxed and (not old.has_xp or not pet.has_xp or old.xp == pet.xp)):
        return "trained stats changed without verified XP progress"
    return None


def learned_talent(old, pet):
    """Match a complete two-view reading to exactly one new age and talent."""
    if (old.key != pet.key or AGES[old.age] >= AGES["Mega"]
            or pet.age != tuple(AGES)[AGES[old.age] + 1] or not pet.pool
            or pet.xp is None or pet.xp >= pet.xp_max or _conflict(old, pet)
            or (old.socket not in ("Unknown", "Locked") and pet.socket not in ("Unknown", old.socket))):
        raise ValueError("The scanned pet doesn’t match the expected level-up.")
    talent, = set(pet.talents) - set(old.talents)
    return f"{pet.age} · {talent}"


def check_talent_reading(old, pet):
    """The last feed may have ended short of the next age."""
    if old.age != pet.age:
        return learned_talent(old, pet)
    if (old.key != pet.key or not pet.pool or not pet.has_xp or _conflict(old, pet)
            or (old.socket not in ("Unknown", "Locked") and pet.socket not in ("Unknown", old.socket))):
        raise ValueError("Couldn’t confirm the saved pet against both talent views.")
    return f"{pet.age} · {pet.experience_label}"


def _merge_reading(old, pet):
    if old.age == pet.age and not pet.has_xp and old.has_xp:
        pet = replace(pet, xp=old.xp, xp_max=old.xp_max, xp_maxed=old.xp_maxed)
    if old.pool and not pet.pool and set(old.talents) == set(pet.talents):
        pet = replace(pet, pool=old.pool)
    elif not pet.pool and (old.pool or old.prior_pool):
        pet = replace(pet, prior_pool=old.pool or old.prior_pool)
    return pet


def merge_collection(path: Path, scanned, *, conflicts=None):
    """Keep unobserved pets. Callers can collect conflicts to save unrelated reads."""
    existing = load_collection(path)
    current = {p.key: p for p in existing}
    if len(current) != len(existing):
        raise ValueError("Duplicate names and bodies in the collection.")
    seen = set()
    for pet in scanned:
        if pet.key in seen:
            raise ValueError("Duplicate names and bodies in the scan.")
        seen.add(pet.key)
        old = current.get(pet.key)
        if old:
            if old == pet:
                continue
            # Full view hides the jewel. Keep its last reading through XP gains,
            # but never carry a locked collar past the age when it can unlock.
            if pet.pool and pet.socket == "Unknown" and (old.socket != "Locked" or old.age == pet.age):
                pet = replace(pet, socket=old.socket)
            reason = _conflict(old, pet)
            if reason:
                if conflicts is None:
                    raise ValueError(f"{pet.name} · {reason}.")
                conflicts[pet.key] = reason
                continue
            pet = _merge_reading(old, pet)
        current[pet.key] = pet
    if list(current.values()) == existing:
        return existing
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps([asdict(p) for p in current.values()], indent=2), encoding="utf-8")
    tmp.replace(path)
    return list(current.values())


@dataclass(frozen=True)
class Assessment:
    pet: Pet
    same_body: bool
    matches: tuple
    missing: tuple
    outside: tuple
    short: tuple
    uncertain: bool
    place: int = 0

    @property
    def eligible(self):
        return AGES[self.pet.age] >= 2

    @property
    def base(self):
        return self.same_body and self.eligible and not (self.outside or self.short or self.uncertain)

    @property
    def fit(self):
        return check_pool(self.pet.pool, self.missing)

    @property
    def finished(self):
        return len(self.matches) == 5

    def can_reach(self, target):
        # Six acceptable talents can leave one for the socket.
        return not self.fit or len(self.matches) + len(self.missing) - self.fit.gap >= target

    @property
    def priority(self):
        # Rank observed matches only. Missing names can still exist in hidden slots.
        return (self.same_body, self.eligible, self.base, not self.short and not self.uncertain,
                -len(self.outside), len(self.matches))

    def advice(self, goal, backup):
        if not self.same_body:
            return "Different body", f"Start with a {goal.body} to keep the body in your goal."
        if self.outside:
            return "Stop training", ("No room for the exact five talents. Keep as a possible parent."
                                     if self.eligible else "Save snacks for another hatch.")
        if self.short:
            return "Improve the caps", "At full training these would fall short: " + ", ".join(self.short) + "."
        if self.uncertain:
            return "Check the numbers", "Confirm the jewel, base caps and any custom talents before spending."
        if not self.eligible:
            return "Train to Adult", "Check each new talent. Stop if it falls outside the goal."
        if self.finished:
            jewel = self.missing[0] if self.missing else goal.jewel
            if not jewel or self.pet.socket.casefold() == jewel.casefold():
                return "Talents matched", "Keep this pet. Finish any remaining stat training."
            return "Five talents matched", f"Check the socket and jewel requirements for {jewel}."
        if not backup:
            return "Keep as a parent", "Hatch a second matching Adult before training this one further."
        return "Train one stage", "Keep your backup untouched. Check the next talent before continuing."


def assess(pet, goal, *, include_jewel=False, allow_hidden=False):
    visible = {t.casefold() for t in pet.talents}
    # Prefer the planned five in a hatch search. A naturally learned jewel
    # talent frees the socket for one of the other goals.
    flexible = goal.jewel and (include_jewel or goal.jewel.casefold() in visible)
    targets = goal.slots if flexible else goal.talents
    wanted = {t.casefold() for t in targets}
    caps = pet.base_caps(allow_hidden=allow_hidden)
    expected = bonuses(goal.caps, goal.slots)
    actual = bonuses(caps, goal.slots) if caps else [None] * len(goal.slots)
    short = tuple(f"{t} ({a.value} vs {b.value})" for t, a, b in zip(goal.slots, actual, expected)
                  if a and b and a.value < b.value)
    uncertain = caps is None or any(t and not b for t, b in zip(goal.slots, expected))
    return Assessment(pet, pet.body.casefold() == goal.body.casefold(),
                      tuple(t for t in targets if t.casefold() in visible),
                      tuple(t for t in targets if t.casefold() not in visible),
                      tuple(t for t in pet.talents if t.casefold() not in wanted), short, uncertain)


def rank_collection(pets, goal):
    """Show progress toward the build independently of parent eligibility."""
    def progress(entry):
        # A socket can complete a build, but never earns a natural talent dot.
        socket_match = bool(goal.jewel) and any(
            t.casefold() == entry.pet.socket.casefold() for t in entry.missing)
        return (entry.same_body, len(entry.matches), -len(entry.outside), socket_match)

    entries = [assess(p, goal, include_jewel=True) for p in pets]
    entries.sort(key=lambda r: r.pet.key)
    entries.sort(key=progress, reverse=True)
    result = []
    place = 0
    for _, peers in groupby(entries, key=progress):
        peers = list(peers)
        # Only compare pools with open talent slots and comparable full scans.
        compare = len(peers) > 1 and len(peers[0].pet.talents) < 5 and all(r.fit for r in peers)

        def tie_break(entry):
            return bool(entry.short), entry.fit.gap if compare else 0

        peers.sort(key=tie_break)
        for _, tied in groupby(peers, key=tie_break):
            place += 1
            result.extend(replace(r, place=place) for r in tied)
    return result


def rank(pets, goal):
    """Compare pool constraints only when every peer has a usable full scan."""
    entries = [assess(p, goal) for p in pets]
    entries.sort(key=lambda r: (not r.pet.pool, r.pet.name.casefold()))
    entries.sort(key=lambda r: r.priority, reverse=True)
    result = []
    place = 0
    for _, peers in groupby(entries, key=lambda r: r.priority):
        peers = list(peers)
        if not (peers[0].same_body and peers[0].eligible):
            result.extend(peers)
            continue
        compare = len(peers) > 1 and all(r.fit for r in peers)
        if compare:
            peers.sort(key=lambda r: r.fit.gap)
        previous = None
        for entry in peers:
            gap = entry.fit.gap if compare else 0
            if gap != previous:
                place += 1
                previous = gap
            result.append(replace(entry, place=place))
    return result
