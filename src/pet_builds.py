"""Local pet goals and projected bonuses at full training. No game access."""
from dataclasses import asdict, dataclass
import json
import os
from pathlib import Path


ATTRIBUTES = ("Strength", "Intellect", "Agility", "Will", "Power")
MAX_CAPS = (255, 250, 260, 260, 250)
SCHOOLS = ("Fire", "Ice", "Storm", "Life", "Myth", "Death", "Balance")
BODIES = (
    "Enchanted Armament", "Sun Serpent", "Coal Colossus", "Fiery Skelewarrior",
    "Ornery Kookaburra", "Raging Bull", "Scratchy Frillasaur", "Dapper Corgi",
    "Sparkling Elf", "Fire Class Pet", "Fennec Fox", "Detolli's Dragon",
)

# Coefficients in ten-thousandths. See https://nerothon.github.io/tools/pets/statistics-calculator/
# Each scaled talent uses 2 * (attribute A + attribute B) + power.
@dataclass(frozen=True)
class Rule:
    effect: str
    rate: int
    pair: str = ""
    percent: bool = True
    school: str = ""

    def units(self, stats):
        if not self.pair:
            return self.rate * 10000
        a, b = self.pair
        return self.rate * (2 * (stats[a] + stats[b]) + stats["P"])


BOOSTS = {"Mighty": "Strength", "Brilliant": "Intellect", "Relentless": "Agility",
          "Thinkin' Cap": "Will", "Powerful": "Power"}
RULES = {
    "Pain-Giver": Rule("Damage", 50, "SW"),
    "Pain-Bringer": Rule("Damage", 25, "SW"),
    "Spell-Proof": Rule("Resist", 80, "SA"),
    "Spell-Defying": Rule("Resist", 40, "SA"),
    "Armor Breaker": Rule("Pierce", 25, "SA"),
    "Armor Piercer": Rule("Pierce", 15, "SA"),
    "Sharp-Shot": Rule("Accuracy", 50, "IA"),
    "Sharp-Eye": Rule("Accuracy", 25, "IA"),
    "Critical Striker": Rule("Critical", 240, "AW", False),
    "Critical Hitter": Rule("Critical", 180, "AW", False),
    "Defender": Rule("Block", 240, "IW", False),
    "Blocker": Rule("Block", 180, "IW", False),
    "Medic": Rule("Healing out", 65, "SW"),
    "Healer": Rule("Healing out", 30, "SW"),
    "Lively": Rule("Healing in", 65, "IA"),
    "Healthy": Rule("Healing in", 30, "IA"),
    "Pip O'Plenty": Rule("Power pips", 40, "SI"),
    "Stun Recalcitrant": Rule("Stun resist", 80, "SI"),
    "Stun Resistant": Rule("Stun resist", 40, "SI"),
    "Pip Conserver": Rule("Pip conserve", 240, "AW", False),
    "Pip Saver": Rule("Pip conserve", 180, "AW", False),
    "Fishing Luck": Rule("Fishing luck", 25, "IW"),
    "Epic Fishing Luck": Rule("Fishing luck", 25, "IW"),
    "Archmastery Boost": Rule("Archmastery", 400, "SI", False),
    "Energy": Rule("Energy", 5, percent=False),
    "Big Energy": Rule("Energy", 10, percent=False),
    "Huge Energy": Rule("Energy", 15, percent=False),
    "Ultra Energy": Rule("Energy", 20, percent=False),
}
for talent, attribute in BOOSTS.items():
    RULES[talent] = Rule(attribute, 65, percent=False)
for school in SCHOOLS:
    for suffix, effect, rate, pair in (
        ("Dealer", "Damage", 75, "SW"), ("Giver", "Damage", 50, "SW"),
        ("Boon", "Damage", 25, "SW"), ("Ward", "Resist", 120, "SA"),
        ("Proof", "Resist", 80, "SA"), ("Away", "Resist", 40, "SA"),
        ("Sniper", "Accuracy", 75, "IA"), ("Shot", "Accuracy", 50, "IA"),
        ("Eye", "Accuracy", 25, "IA"),
    ):
        RULES[f"{school}-{suffix}"] = Rule(effect, rate, pair, school=school)
    RULES[f"{school} Assailant"] = Rule("Critical", 250, "AW", False, school)
    RULES[f"{school} Striker"] = Rule("Critical", 200, "AW", False, school)
for label, pair, rate in (("Health", "AW", 1200), ("Mana", "IW", 1000)):
    for suffix in ("Bounty", "Gift", "Boost"):
        RULES[f"{label} {suffix}"] = Rule(label, rate, pair, False)
        rate -= 200
RULES["Add Health"] = Rule("Health", 600, "AW", False)
RULES["Extra Mana"] = Rule("Mana", 400, "IW", False)


@dataclass(frozen=True)
class Build:
    name: str
    body: str
    caps: tuple
    talents: tuple
    jewel: str  # The granted talent, never a second copy of a manifested talent.

    @property
    def slots(self):
        return self.talents + (self.jewel,)

    def validate(self):
        if not all(isinstance(s, str) and s.strip() and len(s) <= 60
                   for s in (self.name, self.body)):
            raise ValueError("Enter a goal name and pet body.")
        if len(self.caps) != 5 or any(type(v) is not int or not 1 <= v <= cap
                                      for v, cap in zip(self.caps, MAX_CAPS)):
            raise ValueError("Check the five base caps.")
        if (len(self.talents) != 5 or not all(isinstance(t, str) and len(t) <= 60
                                             for t in self.slots)
                or not all(t.strip() for t in self.talents)):
            raise ValueError("Enter five talents. The jewel is optional.")
        if len({s.strip().casefold() for s in self.slots}) != 6:
            raise ValueError("Choose each talent only once, including the jewel.")


EXAMPLE = Build("Fire PvE", "Enchanted Armament", (254, 249, 259, 259, 248),
                ("Fire-Dealer", "Fire-Giver", "Pain-Giver", "Spell-Proof", "Mighty"),
                "Armor Breaker")


@dataclass(frozen=True)
class Bonus:
    rule: Rule
    raw: int
    limit: int

    @property
    def value(self):
        return (self.raw + 5000) // 10000

    @property
    def maximum(self):
        return (self.limit + 5000) // 10000


def bonuses(caps, slots):
    """Compare displayed bonuses to perfect base stats with the same boosts."""
    def effective(values):
        stats = dict(zip("SIAWP", values))
        for name in set(slots).intersection(BOOSTS):
            stats[BOOSTS[name][0]] += RULES[name].rate
        return stats

    actual, perfect = effective(caps), effective(MAX_CAPS)
    return tuple(Bonus(rule, rule.units(actual), rule.units(perfect)) if rule else None
                 for rule in (RULES.get(name) for name in slots))


def body_energy(body):
    return 8 if body == "Dapper Corgi" else 0


def pet_energy(pet):
    """Only manifested talents and the actual jewel contribute to this cap."""
    slots = (*pet.talents, pet.socket)
    return body_energy(pet.body) + sum(RULES[t].rate for t in slots
                                       if t in RULES and RULES[t].effect == "Energy")


def summary(results, body):
    """Group displayed bonuses without adding different schools together."""
    parts = []
    for effect in ("Damage", "Resist", "Pierce", "Energy"):
        matches = [b for b in results if b and b.rule.effect == effect]
        schools = {b.rule.school for b in matches if b.rule.school}
        base = body_energy(body) if effect == "Energy" else 0
        if (not matches and not base) or len(schools) > 1:
            continue
        school = next(iter(schools), "")
        suffix = "" if effect == "Energy" else "%"
        label = f"{school} {effect.lower()}".strip()
        parts.append(f"+{base + sum(b.value for b in matches)}{suffix} {label}")
    return "   ·   ".join(parts) or "Projected talent bonuses"


def builds_path():
    return Path(os.getenv("LOCALAPPDATA", Path.home())) / "W101 Bot Launcher" / "pet-builds.json"


def load_builds(path):
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return []
    if not isinstance(data, list):
        raise ValueError("Invalid build list")
    builds = []
    for row in data:
        if not isinstance(row, dict) or not all(isinstance(row.get(k), list)
                                                for k in ("caps", "talents")):
            raise ValueError("Invalid build entry")
        build = Build(row.get("name"), row.get("body"), tuple(row["caps"]),
                      tuple(row["talents"]), row.get("jewel"))
        build.validate()
        builds.append(build)
    if len({b.name.casefold() for b in builds}) != len(builds):
        raise ValueError("Duplicate build names")
    return builds


def save_builds(path, builds):
    for build in builds:
        build.validate()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps([asdict(b) for b in builds], ensure_ascii=False, indent=2),
                   encoding="utf-8")
    tmp.replace(path)
