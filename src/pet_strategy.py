"""Plan one breeding step from the current collection. No game actions."""
from dataclasses import dataclass
from itertools import combinations
from typing import Optional

from src.pet_builds import BOOSTS, MAX_CAPS, RULES, bonuses
from src.pet_collection import AGES, Assessment, Pet, assess
from src.pet_eggs import Egg, HATCH_GOLD, name_key, parent_for
from src.pet_family import Kiosk
from src.pet_pool import check_pool


STAGES = ("Baby", "Teen", "Adult", "Ancient", "Epic", "Mega")


@dataclass(frozen=True)
class HatchFit:
    goal: str
    verdict: str
    reason: str
    priority: tuple


def _kiosk_parent(reading):
    age = next(a for a, count in AGES.items() if count == len(reading.talents))
    return Pet(reading.name, reading.body, age, None, None, (0,)*5,
               reading.displayed_stats, reading.talents, "Unknown")


def _hatch_fit(pair, goal):
    # The kiosk shows boosted stats and natural talents only. Use the same
    # cap normalization and flexible jewel slot as the collection guide.
    pets = [_kiosk_parent(pair.owned), _kiosk_parent(pair.donor)]
    own, donor = [assess(p, goal, include_jewel=True, allow_hidden=True) for p in pets]
    covered = len(set(own.matches).union(donor.matches))
    added = [name for name in donor.matches if name in own.missing]
    body = own.same_body or donor.same_body
    priority = (body, min(covered, 5), len(donor.matches), -len(donor.outside),
                len(added), covered, len(own.matches))

    def fit(level, verdict, reason):
        return HatchFit(goal.name, verdict, reason, (level, *priority))

    if not body:
        return fit(0, "Skip", f"Neither parent is a {goal.body}.")
    if not added:
        return fit(1, "Skip", "No new goal talents visible on the donor.")
    if donor.outside:
        return fit(2, "Keep looking", f"{donor.outside[0]} is outside the goal.")
    if covered < 5:
        return fit(2, "Keep looking", f"Only {covered} of 5 needed talents visible together.")
    if own.uncertain or donor.uncertain:
        return fit(3, "Check stats", "Talent match, but base stats are uncertain.")
    caps = tuple(map(max, zip(*(p.base_caps(allow_hidden=True) for p in pets))))
    for name, best, target in zip(goal.slots, bonuses(caps, goal.slots), bonuses(goal.caps, goal.slots)):
        if best and target and best.value < target.value:
            return fit(2, "Keep looking", f"Even the better visible stats fall short for {name}.")
    if own.outside:
        return fit(4, "Possible hatch", f"Good donor, but your pet has {own.outside[0]}.")
    return fit(5, "Good hatch", "Adds " + ", ".join(added))


def best_hatch(pair, goals):
    """Best visible fit across saved builds. Never predict a baby's roll."""
    return max((_hatch_fit(pair, goal) for goal in goals), key=lambda h: h.priority, default=None)


def search_body(goal, parent, donors):
    """Only offer the calibrated exclusive route for relevant saved projects."""
    if AGES[parent.age] < 2 or parent.body.casefold() != goal.body.casefold():
        return None
    body = "Sparkling Elf"
    if goal.body == body:
        return None
    previous = any(d.body == body and set(d.talents).intersection(goal.slots) for d in donors)
    if previous or any(RULES[t].school == "Fire" for t in goal.talents if t in RULES):
        return body


def rank_partner(pair, goal, donors):
    """Rank visible matches for this goal. Never count a hidden talent as learned."""
    fit = _hatch_fit(pair, goal)
    donor = pair.donor
    caps = _kiosk_parent(donor).base_caps(allow_hidden=True)
    meets = bool(caps and all(c >= t for c, t in zip(caps, goal.caps)))
    previous = any(d.name == donor.name and d.body == donor.body and d.caps == donor.displayed_stats
                   and set(d.talents) == set(donor.talents) for d in donors)
    matches = len(set(goal.slots).intersection(donor.talents))
    # Coverage and new talents take precedence over raw stats and past hatches.
    priority = (*fit.priority, meets, sum(caps or ()), previous)
    perfect = (fit.verdict == "Good hatch" and matches == 5 and caps == MAX_CAPS
               and all(not t or t in pair.owned.talents or t in donor.talents for t in goal.slots))
    return priority, perfect, dict(name=donor.name, matches=matches, verdict=fit.verdict,
                                   reason=fit.reason, talents=donor.talents, caps=caps)


def _quality(entry):
    """Prefer fewer known pool conflicts, then verified slots and higher caps."""
    fit = entry.fit
    return (-(fit.gap if fit else 0), bool(fit), sum(entry.pet.base_caps()))


@dataclass(frozen=True)
class Pair:
    first: Assessment
    second: Assessment
    missing: tuple

    @property
    def members(self):
        return self.first, self.second

    @property
    def stage(self):
        return min(len(r.matches) for r in self.members)

    @property
    def priority(self):
        # Protect the most advanced pair, then the most complementary one.
        quality = tuple(map(sum, zip(*map(_quality, self.members))))
        return (self.stage, sum(len(r.matches) for r in self.members),
                -len(self.missing), quality)

    def compatible(self):
        # Can the two pools collectively hold all the missing talents? Assign
        # each to one parent, testing simultaneous placements, not just rarities.
        # A missing scan is inconclusive. Missing names remain unconfirmed.
        if not self.missing or not (self.first.fit and self.second.fit):
            return True
        for size in range(len(self.missing) + 1):
            for left in combinations(self.missing, size):
                right = tuple(t for t in self.missing if t not in left)
                if all(not names or not check_pool(r.pet.pool, names).gap
                       for r, names in zip(self.members, (left, right))):
                    return True
        return False


@dataclass(frozen=True)
class Plan:
    route: str
    parent: Assessment
    pair: Optional[Pair] = None
    search: tuple = ()
    target: str = ""
    backups: tuple = ()
    donor: Optional[Kiosk] = None
    egg: Optional[Egg] = None


def egg_plan(eggs, pets, goal):
    """Finish the current kiosk hatch before proposing another paid match."""
    project = [egg for egg in eggs if egg.goal.casefold() == goal.name.casefold()
               and egg.body.casefold() == goal.body.casefold()]
    for egg in sorted(project, key=lambda e: e.observed, reverse=True):
        parent = parent_for(egg, pets)
        if not parent:
            continue
        backup = assess(parent, goal, include_jewel=True)
        children = [p for p in pets if name_key(p.name) == name_key(egg.name)]
        if egg.existing or len(children) > 1:
            return Plan("verify", backup, egg=egg)
        if not children:
            return Plan("egg", backup, target="Epic", egg=egg)
        child = children[0]
        entry = assess(child, goal, include_jewel=True,
                       allow_hidden=child.age == "Ancient" and bool(child.pool))
        if child.age in ("Epic", "Mega", "Ultra") or entry.outside or entry.short or not entry.same_body:
            continue
        if entry.uncertain or not child.has_xp:
            return Plan("verify", entry, egg=egg)
        if _trainable(entry, AGES["Epic"]):
            return Plan("train", entry, target="Epic", backups=(backup,), egg=egg)



def _pairs(parents, goal):
    for a, b in combinations(parents, 2):
        if a.pet.key != b.pet.key:
            missing = tuple(t for t in goal.talents if t in a.missing and t in b.missing)
            yield Pair(a, b, missing)


def _kiosk(parent, pair, usable, goal):
    absent = {t for t in goal.talents if all(t in r.missing for r in usable)}
    blocked = {t for t, slots in parent.fit.slots if not slots} if parent.fit else set()
    # Break ties with a stat boost that can benefit several goal talents.
    missing = sorted(parent.missing, key=lambda t: (t not in blocked, t not in absent, t not in BOOSTS))
    search = tuple(missing[:2])
    if len(search) < 2:
        search += parent.matches[:1]
    return Plan("kiosk", parent, pair, search, target="Adult")


def _trainable(entry, target):
    # A pet with room for only three goal talents can still be an Ancient base.
    return (entry.same_body and not (entry.uncertain or entry.short or entry.outside)
            and len(entry.matches) < target
            and entry.can_reach(target))


def _training(ranked, backups, target):
    protected = {r.pet.key for r in backups}
    candidates = (r for r in ranked if r.pet.key not in protected and _trainable(r, target))
    trainee = max(candidates, key=lambda r: (len(r.matches), _quality(r),
                                            r.pet.xp if r.pet.xp is not None else -1), default=None)
    if trainee:
        return Plan("train", trainee, target=STAGES[target], backups=backups)


def _project_training(ranked, bases, goal, donors, generations):
    """One verified parent at the highest clean stage plus a proven kiosk partner."""
    wanted = {t.casefold() for t in goal.slots if t}
    partners = [d for d in donors if len(wanted.intersection(t.casefold() for t in d.talents)) == 5]
    if not partners:
        return None
    stage = max((len(r.matches) for r in bases), default=0)
    # Don't overlook a possible new best parent (or a finished Mega) merely
    # because its socket was hidden. Verify before relying on it as insurance.
    unverified = [r for r in ranked if r.same_body and r.eligible and r.uncertain
                  and not r.outside and len(r.matches) > stage]
    if unverified:
        return Plan("verify", max(unverified, key=lambda r: len(r.matches)))
    if not bases:
        return None

    # Reserve the strongest verified parent before considering any promotion.
    # Compare the same six goals even if one pet already learned the planned jewel.
    def parent_priority(entry):
        flexible = assess(entry.pet, goal, include_jewel=True)
        return _quality(flexible), generations.get(entry.pet.key, 0)

    parents = [r for r in bases if len(r.matches) == stage]
    priorities = {r.pet.key: parent_priority(r) for r in parents}
    strongest = max(priorities.values())
    backups = [r for r in parents if priorities[r.pet.key] == strongest]
    choices = []
    for entry in ranked:
        pet = entry.pet
        if not entry.same_body or entry.outside or entry.short or entry.finished:
            continue
        # Full Talent View hides the socket. A possible cap check is enough
        # for a trainee with a verified fallback, never for the fallback itself.
        hidden = pet.socket == "Unknown" and bool(pet.pool) and pet.age in ("Ancient", "Epic")
        trainee = assess(pet, goal, include_jewel=True, allow_hidden=hidden)
        target = max(2, len(trainee.matches) + 1)
        if not _trainable(trainee, target):
            continue
        fit = trainee.fit
        for backup in backups:
            if backup.pet.key == pet.key:
                continue
            for donor in partners:
                # Matching display slots are clues, never confirmed inheritance.
                aligned = sum(any(donor.pool[i-1] == name for i in slots)
                              for name, slots in fit.slots) if fit else 0
                coverage = len(set(backup.missing).intersection(donor.talents))
                score = (len(trainee.matches), bool(fit), -fit.gap if fit else 0,
                         aligned, coverage, pet.xp or 0)
                choices.append((score, Plan("train", trainee, target=STAGES[target],
                                            backups=(backup,), donor=donor)))
    if choices:
        return max(choices, key=lambda item: item[0])[1]
    backup = backups[0]
    donor = max(partners, key=lambda d: len(set(backup.missing).intersection(d.talents)))
    return Plan("kiosk", backup, target=STAGES[stage], donor=donor, search=backup.missing[:2])


def _next_step(ranked, goal, donors, generations):
    usable = [r for r in ranked if r.place and not (r.uncertain or r.short) and r.matches]
    bases = [r for r in usable if r.base]
    ready = next((r for r in bases if r.finished), None)
    if ready:
        return Plan("complete", ready)

    if donors:
        project = _project_training(ranked, bases, goal, donors, generations)
        if project:
            return project

    # Pick the fallback pair BEFORE considering anyone for more training.
    # An unwanted talent on a new scan automatically removes that pet here.
    pair = max((p for p in _pairs(bases, goal) if p.compatible()),
               key=lambda p: p.priority, default=None)
    if pair:
        target = pair.stage + 1
        training = _training(ranked, pair.members, target)
        if training:
            return training
        if len(pair.missing) <= 1 or (pair.first.fit and pair.second.fit):
            return Plan("pair", pair.first, pair, target=STAGES[target])
    else:
        training = _training(ranked, tuple(bases[:2]), 2)
        if training:
            return training

    # A starter with an off-goal talent can supply missing talents, but never
    # counts as a backup. Prefer it over a poorly documented pair only when
    # it completes confirmed coverage.
    starter = max(_pairs(usable, goal), key=lambda p: (
        -len(p.missing), sum(r.base for r in p.members),
        -sum(len(r.outside) for r in p.members), p.priority), default=None)
    if starter and not starter.missing:
        return Plan("pair", starter.first, starter, target="Adult")
    if pair:
        return Plan("pair", pair.first, pair, target=STAGES[pair.stage + 1])
    if usable:
        return _kiosk(usable[0], starter, usable, goal)
    verify = next((r for r in ranked if r.same_body and r.uncertain), None)
    return Plan("verify", verify) if verify else Plan("fresh", ranked[0])


def recommend(ranked, goal, selected=None, *, donors=(), generations=None):
    """Selecting a pet may explain its role, never unprotect a parent."""
    plan = _next_step(ranked, goal, donors, generations or {})
    focus = next((r for r in ranked if r.pet == selected), None)
    if not focus or focus.pet == plan.parent.pet:
        return plan
    if plan.route == "pair" and focus == plan.pair.second:
        return Plan("pair", focus, Pair(focus, plan.parent, plan.pair.missing), target=plan.target)
    if not focus.same_body or focus.short:
        return Plan("fresh", focus)
    if focus.uncertain:
        return Plan("verify", focus)
    if plan.route == "kiosk" and focus.eligible and focus.matches and not plan.donor:
        usable = [r for r in ranked if r.place and not (r.uncertain or r.short) and r.matches]
        return _kiosk(focus, None, usable, goal)
    if focus.outside:
        return Plan("stop", focus)
    if focus.finished:
        return Plan("complete", focus)
    return Plan("keep", focus, backups=plan.backups)
