"""Compile a catalog row into the same encounter used for planning and play."""
from functools import lru_cache
import json
from pathlib import Path
import re

from src import enemy_catalog as catalog
from src.quest_combat import ATTACKS, Attack, Enemy
from src.quest_pve import SCHOOL, SCHOOLS


@lru_cache(maxsize=1)
def _corrections():
    rows = json.loads(Path(__file__).with_name("encounter_corrections.json").read_text(encoding="utf8"))
    return {(r["page"], r["revision"], r["zone"]): r["health"] for r in rows}


def _hit(record):
    name = catalog.display_name(record["name"])
    if not name or "|" in name or record.get("types", ["Damage"]) != ["Damage"]:
        return None
    # Fill gaps from known base spells only, never a wizard's gear/item variant.
    base = ATTACKS.get(name)
    school = (record.get("school") or SCHOOL.get(name, "")).title()
    cost = record.get("pips")
    if cost is None and base:
        cost = base.cost
    accuracy = record.get("accuracy")
    if accuracy is None and base:
        accuracy = base.accuracy
    if (school not in SCHOOLS or not re.fullmatch("[0-7]", str(cost))
            or type(accuracy) is not int or not 1 <= accuracy <= 100):
        return None
    bounds = record.get("range")
    if bounds is None and base and school == SCHOOL[name] and int(cost) == base.cost:
        rolls = base.damage
    elif (isinstance(bounds, list) and len(bounds) == 2 and all(type(n) is int for n in bounds)
          and 0 < bounds[0] <= bounds[1] <= 100000 and bounds[1]-bounds[0] <= 2000):
        low, high = bounds
        rolls = tuple(range(low, high+1, 10 if (high-low) % 10 == 0 else 1))
    else:
        return None
    return Attack(name, int(cost), accuracy, rolls, school=school)


def compile_enemy(row, zone):
    """Keep partial profiles for diagnostics, never for unsupervised engagement."""
    if zone not in row["locations"]:
        raise RuntimeError("Quest enemy unsupported")
    if (row.get("kind") or "").casefold() == "boss" or row.get("minions") or row.get("cheats"):
        raise RuntimeError("Quest special encounter")
    key = row.get("page"), row["revision"], zone
    health = _corrections().get(key, row.get("health"))
    name = catalog.display_name(row["name"])
    if (type(health) is not int or not 0 < health <= 999999
            or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9 '.,()-]{0,89}", name)):
        raise RuntimeError("Quest enemy incomplete")
    hits = {}
    missing = []
    for record in row["details"]:
        hit = _hit(record)
        if hit is None:
            missing.append(record["name"])
        elif hit.name in hits and hits[hit.name] != hit:
            raise RuntimeError("Quest enemy ambiguous")
        else:
            hits[hit.name] = hit
    natural = row.get("damage_per_pip")
    if natural:
        school = (row.get("natural_school") or "").title()
        if school in SCHOOLS and type(natural) is int and 0 < natural <= 100000:
            hits["Natural attack"] = Attack("Natural attack", 1, 100, (natural,), school=school, per_pip=True)
        else:
            missing.append("Natural attack")
    if not hits:
        raise RuntimeError("Quest enemy incomplete")
    if not row["details"]:
        missing.append("Spell list")
    return Enemy(name, health, 1, tuple(hits.values()), zone, row["name"],
                 row.get("school") or "", tuple(missing))


def encounter(objective, *, required=False):
    if not objective or not objective.lower().startswith("defeat"):
        return None
    try:
        return compile_enemy(*catalog.resolve(objective))
    except (ValueError, KeyError, TypeError, AttributeError):
        if required:
            raise RuntimeError("Quest catalog unavailable") from None
    except RuntimeError:
        if required:
            raise


def coverage(row):
    """Explain data coverage in the guide without predicting a win."""
    if not row.get("locations"):
        return "No verified location."
    try:
        enemy = compile_enemy(row, row["locations"][0])
    except RuntimeError as exc:
        if str(exc) == "Quest special encounter":
            return "Requires boss, minion or special mechanics."
        return "Missing reliable enemy stats or attacks."
    except (KeyError, ValueError, TypeError, AttributeError):
        return "Incomplete guide entry."
    if enemy.unresolved:
        return "Partial simulation only. Missing effects for " + ", ".join(enemy.unresolved) + "."
    return "Solo direct-hit simulation available. Live stats and risk checks still apply."
