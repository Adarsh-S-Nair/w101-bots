"""Advisory Guide timing. Never grants permission to spend energy."""
from dataclasses import replace
from functools import lru_cache
import json
import re

from src.energy import STAGES, training_rounds
from src.garden_status import growth_estimate, mature_check_at, stage_check_at


@lru_cache(maxsize=4)
def _batch(path, modified, name, age, total, xp):
    """Recover the last successful batch for installations predating XP history."""
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    if not rows or rows[-1].get("event") != "finish" or rows[-1].get("level") != "success":
        return ()
    start = next((r for r in rows if r.get("event") == "batch_requested"), {})
    if start.get("cost") != 2 * (STAGES.index(age) + 1):
        return ()
    pattern = re.compile(re.escape(name) + rf" equipped · ([0-9,]+) / {total:,} XP")
    match = next((m for r in rows if r.get("event") == "step"
                  and (m := pattern.fullmatch(r.get("message", "")))), None)
    if not match:
        return ()
    previous = int(match[1].replace(",", ""))
    gains = []
    for row in rows:
        if row.get("event") == "feed_verified":
            gain = row["xp"] - previous
            if type(gain) is not int or not 40 <= gain <= 52 or row["run"] != len(gains) + 1:
                return ()
            gains.append(gain)
            previous = row["xp"]
    return tuple(gains) if previous == xp and len(gains) == start.get("runs") else ()


@lru_cache(maxsize=4)
def _history(path, modified):
    data = json.loads(path.read_text(encoding="utf-8"))
    return data if isinstance(data, dict) else {}


def _samples(path):
    try:
        return _history(path, path.stat().st_mtime_ns)
    except (OSError, ValueError):
        return {}


def _key(pet):
    return f"{pet.name}/{pet.body}".casefold()


def save_gains(folder, pet, gains):
    """Keep a short window of normal rewards, excluding temporary double XP."""
    samples = [n for n in gains if type(n) is int and 40 <= n <= 52][-20:]
    if not samples:
        return
    path = folder / "pet-training-xp.json"
    try:
        data = {**_samples(path), _key(pet): samples}
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data), encoding="utf-8")
        tmp.replace(path)
        _history.cache_clear()
    except OSError:
        pass  # Advisory data must never block saving the pet or ending a run.


def recent_gains(folder, pet, *, import_legacy=False):
    try:
        gains = _samples(folder / "pet-training-xp.json").get(_key(pet))
        if isinstance(gains, list) and gains and all(type(n) is int and 40 <= n <= 52 for n in gains):
            return tuple(gains[-20:])
        path = folder / "pet-train-latest.jsonl"
        gains = _batch(path, path.stat().st_mtime_ns, pet.name, pet.age, pet.xp_max, pet.xp)
        if import_legacy and gains:  # Even Preview replaces the old report.
            save_gains(folder, pet, gains)
        return gains
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        return ()


@lru_cache(maxsize=4)
def _durations(reading):
    return tuple(growth_estimate(replace(reading, stage=stage, progress=0, condition=None)).stage_hours
                 for stage in ("Seedling", "Young", "Mature"))


def _visits(e, reading):
    """Start with the scheduler's actual paid deadline, then project the same likes and care."""
    seedling, young, mature = _durations(reading)
    if not all((seedling, young, mature)):
        return
    when = e["due"]
    replant = e["gardenAction"] == "replant"
    yield int(when), e["reserve"], replant
    # The first paid visit for a Mature plant is already the one follow-up
    # or the replant. Earlier stages first pay at the transition to Mature.
    if not replant and reading.stage == "Mature":
        when = stage_check_at(reading.observed_at, mature * (1 - reading.progress / 100))
        replant = True
        yield int(when), e["plants"] * e["perSeed"], True
    # Bound the simulation even when a garden consumes all available regeneration.
    for _ in range(32):
        if replant:
            when = stage_check_at(stage_check_at(when, seedling), young)
            yield int(when), e["careBudget"], False
        follow_up = mature_check_at(when, mature, "Mature")
        if follow_up:
            yield int(follow_up), e["careBudget"], False
        when = stage_check_at(when, mature)
        yield int(when), e["plants"] * e["perSeed"], True
        replant = True


def _timeline(e, now, rounds, visits):
    """Train as energy becomes available, leaving enough for each upcoming visit."""
    rate, cap, balance = e["rate"], e["cap"], e["current"]
    tick = now if balance == cap else e["anchor"] + (balance - e["value"]) * rate
    # A replant shortly after a care visit can require saving extra at that visit.
    required = [cost for _, cost, _ in visits]
    for i in range(len(visits) - 2, -1, -1):
        ticks = (visits[i+1][0] - visits[i][0]) // rate
        required[i] += max(0, required[i+1] - ticks)

    first = None
    spent = garden = replants = count = 0
    for index, (deadline, cost, replant) in enumerate(visits):
        available = balance + (deadline - tick) // rate
        if required[index] > cap or available < required[index]:
            return
        while count < len(rounds):
            age, price, _ = rounds[count]
            if price > cap or available - price < required[index]:
                break
            ticks = max(0, price - balance)
            tick += ticks * rate
            now = max(now, tick)
            balance += ticks - price
            available -= price
            first = first or now
            spent += price
            count += 1
            if count == len(rounds) or rounds[count][0] != age:
                yield dict(stage=STAGES[age+1], at=now, first=first, runs=count, energy=spent,
                           garden=garden, visits=index, replants=replants)
            if count == len(rounds):
                return
        now = deadline
        tick = deadline if available >= cap else tick + (available - balance) * rate
        balance = min(cap, available) - cost
        garden += cost
        replants += int(replant)


def milestones(e, reading, pet, now, samples=(), counts=None):
    """Return cumulative times to the next age and any later Guide target."""
    plan = e.get("pet")
    if (not plan or not e["enabled"] or "spendable" not in e
            or not reading or reading.progress is None or reading.condition or e["due"] <= now
            or plan["xp"] >= plan["total"]):
        return {}
    try:
        visits = list(_visits(e, reading))
    except (ImportError, OSError, KeyError, AttributeError, TypeError, ValueError, OverflowError):
        return {}
    rounds = list(training_rounds(STAGES.index(pet.age), STAGES.index(plan["target"]),
                                  plan["xp"], plan["total"], e["snack"], samples, counts))
    result = {}
    for milestone in _timeline(e, now, rounds, visits):
        milestone.update(sampleSize=len(samples), average=round(sum(samples)/len(samples), 1) if samples else None)
        result[milestone["stage"]] = milestone
    return result
