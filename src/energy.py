"""Single-wizard energy estimates. Paid training also requires a live game reading."""
from dataclasses import asdict, dataclass, replace
from functools import lru_cache
import json
import math
import time

from src.garden_status import growth_estimate, mature_check_at, stage_check_at
from src.mega_snacks import ROTATION as SNACKS, projected_feeds


STAGES = ("Baby", "Teen", "Adult", "Ancient", "Epic", "Mega")
# Only used beyond the bar visible in the scan, for multi-age Guide steps.
STAGE_XP = (125, 250, 525, 1050, 2125)
ENERGY_PER_SEED = 2
CARE_COSTS = {"Water": 15, "Music": 15, "Pests": 10}


def care_needs(reading):
    """Price a known care alert once per area spell. Future needs use the care budget."""
    if not reading or not reading.needs or not reading.pests:
        return ()
    needs = set(reading.needs) - {"None currently"}
    if reading.pests == "Present":
        needs.add("Pests")
    if not needs.issubset(CARE_COSTS):
        return ()
    return tuple(name for name in CARE_COSTS if name in needs)


@lru_cache(maxsize=1)
def _mature_action(reading):
    try:
        hours = growth_estimate(reading).hours
    except (ImportError, OSError, KeyError, AttributeError, ValueError, TypeError):
        return None
    if hours is None:
        return None
    follow_up = mature_check_at(reading.observed_at, hours, reading.stage, reading.mature_since)
    return "care" if follow_up else "replant"


def garden_action(reading, missed=False):
    """Reserve care for the Mature follow-up and replanting for the Elder visit."""
    if not reading or missed or reading.condition in ("Wilting", "Dead"):
        return None
    if reading.stage == "Elder":
        return "replant"
    if reading.stage not in ("Seedling", "Young", "Mature"):
        return None
    if reading.stage == "Mature" and not reading.condition:
        if reading.needs == ("None currently",) and reading.pests == "None currently":
            return _mature_action(reading) if reading.progress is not None else None
        if not set(reading.needs).difference({"None currently"}) and reading.pests != "Present":
            return None
    return "care"


@lru_cache(maxsize=1)
def _young_hours(seedling):
    # The monitor refreshes frequently. Reuse the stage duration until a new scan.
    return growth_estimate(replace(seedling, stage="Young", progress=0)).stage_hours


def _care_deadline(reading, check, now):
    """Healthy seedlings still get a visit at Young. Budget care for Mature."""
    if (not reading or reading.stage != "Seedling" or reading.source != "game"
            or reading.condition or reading.progress is None or check is None or check <= now
            or reading.needs != ("None currently",) or reading.pests != "None currently"):
        return check
    try:
        hours = _young_hours(reading)
    except (ImportError, OSError, KeyError, AttributeError, ValueError, TypeError):
        return check
    return stage_check_at(check, hours) if hours else check


@dataclass(frozen=True)
class Gear:
    active: str = "regular"
    regular: int = 0
    energy: int = 0

    def __post_init__(self):
        if (self.active not in ("regular", "energy") or
                any(type(v) is not int or not 0 <= v <= 999 for v in (self.regular, self.energy))):
            raise ValueError("Invalid gear settings")

    @property
    def maximum(self):
        return self.energy if self.active == "energy" else self.regular

    @classmethod
    def load(cls, folder, previous_cap=0):
        try:
            return cls(**json.loads((folder / "energy-gear.json").read_text(encoding="utf-8")))
        except FileNotFoundError:
            return cls(regular=previous_cap)

    def save(self, folder):
        tmp = folder / "energy-gear.tmp"
        tmp.write_text(json.dumps(asdict(self)), encoding="utf-8")
        tmp.replace(folder / "energy-gear.json")


def training_rounds(stage, end, progress, total, first, samples=(), counts=None):
    """Yield the age, energy and XP for each round, carrying excess XP forward."""
    feeds = projected_feeds(first, samples, counts)
    for age in range(stage, end):
        required = total if age == stage else STAGE_XP[age]
        while progress < required:
            _, gain = next(feeds)
            yield age, 2 * (age + 1), gain
            progress += gain
        progress -= required


def training(pet, first=40, xp=None, target=None, *, budget=None):
    if not pet or pet.age not in STAGES[:-1] or not pet.xp_max or pet.xp is None:
        return None
    stage = STAGES.index(pet.age)
    end = STAGES.index(target) if target else stage + 1
    if end <= stage:
        return None
    current = pet.xp if xp is None else xp
    count = cost = runs_now = spend_now = gain_now = 0
    costs = []
    for _, price, gain in training_rounds(stage, end, current, pet.xp_max, first):
        cost += price
        count += 1
        if budget is not None and cost <= budget:
            runs_now, spend_now = count, cost
            gain_now += gain
            costs.append(cost)
    plan = dict(name=pet.name, age=pet.age, nextStage=STAGES[stage + 1], target=STAGES[end],
                xp=current, total=pet.xp_max, count=count, cost=cost, scanned=pet.xp,
                perFeed=2 * (stage + 1), maxFeed=2 * end)
    if budget is not None:
        plan.update(runsNow=runs_now, spendNow=spend_now, gainNow=gain_now, runCosts=costs)
    return plan


@dataclass(frozen=True)
class TrainingBudget:
    """Fixed ceilings for a user-requested batch. Live checks can only reduce them."""
    runs: int
    cost: int
    reserve: int
    due: int
    rate: int
    available: int
    limit: int = 0  # Approved energy. Older requests stop at the first reveal.

    def __post_init__(self):
        if (not all(type(n) is int for n in asdict(self).values())
                or not 1 <= self.runs <= 500 or self.cost not in (2, 4, 6, 8, 10)
                or self.rate not in (450, 600) or not 0 <= self.reserve <= 999
                or not 0 < self.due <= 4102444800 or not self.runs*self.cost <= self.available <= 999
                or (self.limit and not self.runs*self.cost <= self.limit <= self.available)):
            raise ValueError("Invalid training budget.")

    @classmethod
    def from_plan(cls, projection, pet, requested):
        plan = projection.get("pet") or {}
        if (type(requested) is not int or not 1 <= requested <= plan.get("runsNow", 0)
                or not projection.get("enabled") or projection.get("warning")
                or plan.get("name") != pet.name or pet.age not in STAGES[:-1]):
            raise ValueError("Training allowance changed. Check the Guide and energy settings.")
        return cls(requested, 2*(STAGES.index(pet.age)+1), projection["reserve"],
                   int(projection["due"]), projection["rate"], plan.get("available", projection["current"]),
                   plan["runCosts"][requested-1])

    def after_level(self, completed, balance, now):
        """Reprice the remaining rounds without adding runs or spending new regen."""
        spent = completed * self.cost
        cost = self.cost + 2
        available = min(balance, self.available - spent)
        limit = min(available, self.limit - spent)
        runs = min(self.runs - completed, limit // cost, self._spendable(available, now) // cost)
        if cost > 10 or completed <= 0 or runs <= 0:
            return None
        return replace(self, cost=cost, available=available, runs=runs, limit=limit)

    def _spendable(self, balance, now):
        # No partial tick credit and no reliance on the pre-equip maximum.
        ticks = max(0, self.due - math.ceil(now)) // self.rate
        return min(balance, balance + ticks - self.reserve)

    def remaining(self, completed, energy, cap, now):
        if not 0 <= completed < self.runs or not 0 <= energy <= cap or cap < self.reserve:
            return 0
        balance = min(energy, self.available - completed*self.cost)
        return max(0, min(self.runs - completed, self._spendable(balance, now) // self.cost))


@dataclass(frozen=True)
class Energy:
    enabled: bool = True
    rate: int = 450
    cap: int = 0  # Zero means unknown. A reading alone doesn't establish maximum energy.
    reserve: int = 40
    snack: int = 40
    value: int = 0
    seen: int = 0
    anchor: int = 0
    plants: int = 69
    synced: bool = False  # Refill timing verified from the book's More In clock.

    def __post_init__(self):
        numbers = (self.rate, self.cap, self.reserve, self.snack, self.value, self.seen, self.anchor)
        if (type(self.enabled) is not bool or type(self.synced) is not bool or not all(type(n) is int for n in numbers)
                or self.rate not in (450, 600) or self.snack not in SNACKS
                or not 0 <= self.value <= 999 or not 0 <= self.reserve <= 999
                or type(self.plants) is not int or not 1 <= self.plants <= 999
                or not 0 <= self.cap <= 999 or (self.cap and self.value > self.cap)
                or not 0 <= self.anchor <= self.seen <= 4102444800
                or bool(self.anchor) != bool(self.seen)):
            raise ValueError("Invalid energy data")

    @classmethod
    def load(cls, path):
        try:
            return cls(**json.loads(path.read_text(encoding="utf-8")))
        except FileNotFoundError:
            return cls()
        except (ValueError, TypeError, OSError):
            return cls(enabled=False)

    def save(self, path):
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(asdict(self)), encoding="utf-8")
        tmp.replace(path)

    def observe(self, value, now):
        # A HUD sample can arrive minutes after a refill. Keep a verified
        # clock if the number of points gained matches the elapsed intervals.
        gained = value - self.value
        matches = (self.seen > 0 and now >= self.seen and 0 <= gained == (now - self.anchor) // self.rate
                   and (gained == 0 or self.synced))
        anchor = self.anchor + gained * self.rate if matches else now
        return replace(self, value=value, seen=now, anchor=anchor, synced=self.synced and matches,
                       cap=self.cap if value <= self.cap else 0)

    def forecast(self, due=None, pet=None, xp=None, now=None, *, target=None, action=None, reading=None):
        now = int(time.time()) if now is None else now
        result = asdict(self)
        if action == "care":
            deadline = _care_deadline(reading, due, now)
            if deadline != due:
                result["youngCheck"] = due
                due = deadline
        needs = care_needs(reading) if action == "care" else ()
        reserve = sum(CARE_COSTS[n] for n in needs) if needs else self.reserve
        if action == "replant":
            reserve = self.plants * ENERGY_PER_SEED
        result.update(due=due, current=None, fullAt=None, nextAt=None, gardenAction=action, careNeeds=needs,
                      reserve=reserve, careBudget=self.reserve, perSeed=ENERGY_PER_SEED)
        if not self.seen or now < self.seen:
            result["pet"] = training(pet, self.snack, xp, target)
            return result

        def at(when):
            raw = self.value + (when - self.anchor) // self.rate
            return min(self.cap, raw) if self.cap else raw

        current = at(now)
        result.update(current=current, live=now - self.seen <= 20 and self.enabled and current == self.value)
        if self.cap and current < self.cap:
            result["fullAt"] = self.anchor + (self.cap - self.value) * self.rate
            result["nextAt"] = self.anchor + (current - self.value + 1) * self.rate
        budget = None
        # Spending now can make room for ticks that would otherwise be lost
        # at the cap. A full orb starts a new interval after the first spend.
        tick = now if current == self.cap else self.anchor + (current - self.value) * self.rate
        if due is not None:
            visit = max(now, math.floor(due))
            result.update(garden=at(visit), short=max(0, reserve - at(visit)))
            if self.cap and action in ("care", "replant"):
                ticks = (visit - tick) // self.rate
                budget = 0 if result["short"] else min(current, current + ticks - reserve)
                result["spendable"] = budget
        plan = result["pet"] = training(pet, self.snack, xp, target, budget=budget)
        if plan:
            if budget is not None:
                plan["atVisit"] = min(self.cap, current - plan["spendNow"] + ticks)
            cost = plan["cost"]
            split = bool(self.cap and cost > self.cap)
            ready = self.anchor + max(0, cost - self.value) * self.rate
            remaining = max(0, cost - current)
            plan.update(split=split, ready=None if split else ready, remaining=remaining)
            if split:
                # The orb can never hold the whole cost. Forecast completion
                # assuming training frees room before each refill would stall.
                # A full orb has no partial tick saved toward the next point.
                if self.cap < plan["maxFeed"]:
                    return result
                finish = tick + remaining * self.rate
                plan["finish"] = finish
                if due is not None and reserve:
                    if result["short"]:
                        plan["gardenShort"] = True
                    elif visit < finish + reserve * self.rate:
                        plan["afterGarden"] = finish + reserve * self.rate
                return result
            if due is not None:
                # Model the first possible training session, then regen until
                # the visit. From full, no partial tick is banked.
                start = max(now, ready)
                origin = start if at(start) == self.cap else self.anchor + (at(start) - self.value) * self.rate
                after = at(start) - cost + (visit - origin) // self.rate
                before_visit = start <= visit and after >= reserve and not result["short"]
                plan["safe"] = current >= cost and before_visit
                if not result["short"] and reserve and self.cap:
                    garden = result["garden"]
                    # If training first would leave the visit short, show when
                    # a full session is feasible after the planned garden spend.
                    if not before_visit:
                        tick = visit if garden == self.cap else self.anchor + (garden - self.value) * self.rate
                        plan["afterGarden"] = tick + (cost + reserve - garden) * self.rate
        return result
