"""Choose a direct hit from this turn's hand for a basic street fight."""
from dataclasses import dataclass


@dataclass(frozen=True)
class Attack:
    name: str
    cost: int
    accuracy: int
    damage: tuple[int, ...]  # Possible damage rolls for this card variant.
    area: bool = False
    school: str = ""
    per_pip: bool = False

    def __post_init__(self):
        if not self.name or self.cost < 0 or not 0 < self.accuracy <= 100:
            raise ValueError("Invalid attack")
        if not self.damage or min(self.damage) <= 0:
            raise ValueError("Missing damage rolls")


# Base estimates for unmodified starter hits (https://thespiralwiki.com/spells/).
# Gear, item-card variants and enchants can change the actual roll.
ATTACKS = {
    spell.name: spell for spell in (
        Attack("Frost Beetle", 1, 80, (65, 75, 85, 95, 105)),
        Attack("Imp", 1, 90, (65, 75, 85, 95, 105)),
        Attack("Dark Sprite", 1, 85, (65, 75, 85, 95, 105)),
        Attack("Scarab", 1, 85, (65, 75, 85, 95, 105)),
        Attack("Blood Bat", 1, 80, (70, 80, 90, 100, 110)),
        Attack("Fire Cat", 1, 75, (80, 90, 100, 110, 120)),
        Attack("Thunder Snake", 1, 70, (105, 115, 125, 135, 145)),
        Attack("Sunbird", 3, 75, (295, 305, 315, 325, 335, 345, 355)),
        Attack("Meteor Strike", 4, 75, (305, 315, 325, 335, 345), area=True),
    )
}


@dataclass(frozen=True)
class Enemy:
    name: str
    health: int
    pips: int
    attacks: tuple[Attack, ...] = ()
    zone: str = ""
    catalog_name: str = ""
    school: str = ""
    unresolved: tuple[str, ...] = ()

    @property
    def threat(self):
        """Highest known affordable hit. Missing spell data is not zero risk."""
        if not self.attacks:
            return None
        return max((max(a.damage) * (self.pips if a.per_pip else 1)
                    for a in self.attacks if a.cost <= self.pips), default=0)


@dataclass(frozen=True)
class Move:
    card: int
    target: int
    knockout: float
    expected_damage: float


def choose_attack(hand, pips, health, enemies):
    """Keep original slot indices, including unknown and disabled cards (None).

    Basic unmodified direct damage only. A miss does zero damage. Cap the
    value of each hit at remaining HP so overkill cannot outweigh accuracy.
    """
    if health <= 0 or pips < 0:
        return None
    best = score = None
    for target, enemy in enumerate(enemies):
        if enemy.health <= 0:
            continue
        threat = enemy.threat
        for slot, spell in enumerate(hand):
            if spell is None or spell.cost > pips:
                continue
            weight = spell.accuracy / (100 * len(spell.damage))
            knockout = weight * sum(hit >= enemy.health for hit in spell.damage)
            damage = weight * sum(min(hit, enemy.health) for hit in spell.damage)
            # Prefer eliminating a lethal enemy, then a reliable finish.
            # If no hit can finish, maximize useful damage this turn.
            lethal = threat is not None and threat >= health
            rank = (knockout if lethal else 0, knockout, knockout * (threat or 0),
                    damage, -spell.cost)
            if score is None or rank > score:
                score = rank
                best = Move(slot, target, knockout, damage)
    return best
