"""Conservative checks against the community's Project O display order."""
from dataclasses import dataclass
from functools import lru_cache


# Inclusive order ranges and rarity, from the Project O table at
# https://finalbastion.com/w101-pet-talent-calculator/ . These are order
# constraints, not fixed slot indices or inheritance probabilities.
ORDER = {
    "Ice-Boon": (80, 86, "Common"),
    "Pain-Bringer": (86, 87, "Rare"),
    "Myth-Giver": (87, 89, "Uncommon"),
    "Fire-Giver": (88, 90, "Uncommon"),
    "Life-Giver": (89, 91, "Uncommon"),
    "Ice-Giver": (97, 99, "Uncommon"),
    "Pain-Giver": (99, 100, "Ultra-Rare"),
    "Balance-Boon": (101, 111, "Common"),
    "Balance-Dealer": (102, 112, "Ultra-Rare"),
    "Balance-Giver": (105, 113, "Uncommon"),
    "Ice-Dealer": (106, 114, "Ultra-Rare"),
    "Spell-Proof": (116, 116, "Epic"),
    "Spell-Defying": (158, 160, "Rare"),
    "Thinkin' Cap": (167, 172, "Ultra-Rare"),
    "Incredibly Infallible": (189, 190, "Epic"),
    "Death-Boon": (200, 210, "Common"),
    "Death-Dealer": (202, 211, "Ultra-Rare"),
    "Death-Giver": (208, 212, "Uncommon"),
    "Life-Boon": (263, 265, "Common"),
    "Fire-Dealer": (265, 266, "Ultra-Rare"),
    "Myth-Dealer": (266, 269, "Ultra-Rare"),
    "Fire-Boon": (266, 273, "Common"),
    "Myth-Boon": (267, 270, "Common"),
    "Relentless": (273, 275, "Ultra-Rare"),
    "Brilliant": (274, 276, "Ultra-Rare"),
    "Powerful": (275, 277, "Ultra-Rare"),
    "Mighty": (276, 278, "Ultra-Rare"),
    "Storm-Boon": (293, 298, "Common"),
    "Storm-Dealer": (296, 299, "Ultra-Rare"),
    "Storm-Giver": (298, 300, "Uncommon"),
    "Armor Breaker": (355, 362, "Epic"),
    "Armor Piercer": (357, 364, "Ultra-Rare"),
}


@dataclass(frozen=True)
class PoolFit:
    slots: tuple  # (missing goal talent, compatible one-based slots)
    gap: int      # minimum number of goals that cannot fit simultaneously


@lru_cache(maxsize=512)
def check_pool(pool, missing):
    """Leave unsupported goals and inconsistent scans out of tie-breaking."""
    if not pool or not missing or any(name not in ORDER for name in missing):
        return None

    def fits(placements):
        # Use the earliest possible order for each known name. Unassigned
        # rarities don't reveal identities and never count as confirmed hits.
        previous = -1
        for i, value in enumerate(pool, 1):
            rule = ORDER.get(placements.get(i, value))
            if rule:
                low, high, _ = rule
                previous = max(previous + 1, low)
                if previous > high:
                    return False
        return True

    if not fits({}):
        return None
    options = tuple((name, tuple(i for i, rarity in enumerate(pool, 1)
                                 if rarity == ORDER[name][2] and fits({i: name})))
                    for name in missing)

    def maximum(index, placed):
        if index == len(options):
            return len(placed)
        name, slots = options[index]
        best = maximum(index + 1, placed)
        for slot in slots:
            if slot in placed:
                continue
            trial = {**placed, slot: name}
            if fits(trial):
                best = max(best, maximum(index + 1, trial))
                if best == len(options):
                    break
        return best

    return PoolFit(options, len(options) - maximum(0, {}))
