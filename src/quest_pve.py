"""Bounded solo PvE planning. Only model direct hits with known costs and rolls."""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, replace
from itertools import combinations
from math import comb
from random import Random

from src.quest_combat import ATTACKS, Attack, Enemy, choose_attack


SCHOOLS = ("Fire", "Ice", "Storm", "Myth", "Life", "Death", "Balance", "Shadow")
SCHOOL = {"Frost Beetle": "Ice", "Fire Cat": "Fire", "Thunder Snake": "Storm",
          "Blood Bat": "Myth", "Imp": "Life", "Dark Sprite": "Death", "Scarab": "Balance",
          "Meteor Strike": "Fire", "Sunbird": "Fire", "Heartbeat": "Life"}
# The starter wand's Scarab tooltip differs from the trained version.
WAND = {**ATTACKS, "Scarab": replace(ATTACKS["Scarab"], damage=(55, 65, 75, 85, 95))}
HAND = 7


@dataclass(frozen=True)
class Stats:
    health: int
    mana: int
    damage: tuple[int, ...] = (0,) * 8
    resist: tuple[int, ...] = (0,) * 8
    accuracy: tuple[int, ...] = (0,) * 8

    def spell(self, base):
        i = SCHOOLS.index(SCHOOL[base.name])
        return replace(base, accuracy=min(100, base.accuracy + self.accuracy[i]),
                       damage=tuple(round(d * (100 + self.damage[i]) / 100) for d in base.damage))


@dataclass(frozen=True)
class Deck:
    trained: tuple[str, ...]
    items: tuple[str | None, ...]  # None preserves the slot of a crossed-out card.

    variants: tuple[Attack, ...] = ()

    @property
    def names(self):
        return self.trained + tuple(filter(None, self.items))

    def disable(self, slots):
        return replace(self, items=tuple(None if i in slots else name
                                         for i, name in enumerate(self.items)))

    def spells(self, stats):
        bases = WAND.copy()
        for item in self.variants:
            if item.name not in self.items:
                continue
            if item.name in self.trained:
                # The live title alone cannot distinguish two versions of a hit.
                # Use the less favorable stats while both versions are present.
                trained = ATTACKS[item.name]
                item = replace(item, accuracy=min(item.accuracy, trained.accuracy),
                               damage=tuple(min(d, max(trained.damage)) for d in item.damage)
                               if min(item.damage) < min(trained.damage) else trained.damage)
            bases[item.name] = item
        return {name: stats.spell(bases[name]) for name in self.names if name != "Heartbeat"}


def draw_chance(size, copies):
    k = min(size, HAND)
    return 1 - comb(size - copies, k) / comb(size, k)


def opening(deck, stats, enemy):
    """Exact chance of a first-cast KO, averaging the best hit in each hand.

    Rank copies individually. For copy i to be best, every other draw must
    come from the n-i-1 cards ranked below it. No permutation search.
    """
    spells = deck.spells(stats)
    odds = []
    for name in deck.names:
        move = choose_attack([spells.get(name)], min(stats.mana, 1), stats.health, [enemy])
        odds.append(move.knockout if move else 0)
    n = len(odds)
    k = min(HAND, n)
    if not k:
        return 0
    return sum(p * comb(n-i-1, k-1) for i, p in enumerate(sorted(odds, reverse=True))) / comb(n, k)


@dataclass(frozen=True)
class Forecast:
    first: float
    second: float
    rounds: float
    trials: int
    stress: float = 1.0

    @property
    def safe(self):
        return min(self.first, self.second, self.stress) >= .99


def resistance(stats, attack):
    return stats.resist[SCHOOLS.index(attack.school or SCHOOL[attack.name])]


def simulate(deck, stats, enemy, trials=1500, seed=101, *, model=None, save_pips=False):
    """Sample without replacement, replan every turn, count timeouts as losses."""
    if not enemy.attacks or trials < 1 or enemy.health <= 0:
        raise ValueError("Missing encounter data")
    rng = Random(seed)
    spells = deck.spells(stats)
    cards = [spells.get(name) for name in deck.names]
    incoming = {}
    choices = {}
    def strength(a, pips):
        scale = pips if a.per_pip else 1
        return max(a.damage) * scale * a.accuracy * (100 - resistance(stats, a))

    # Stress both fast hits and saving for an expensive spell. Don't let a
    # cheap cast every turn hide the existence of multi-pip attacks.
    goal = max(enemy.attacks, key=lambda a: strength(a, max(1, a.cost))).cost
    for pips in range(8):
        legal = [a for a in enemy.attacks if a.cost <= pips]
        if legal:
            if model:
                for opening_turn in (True, False):
                    weights = model.weights(pips, opening_turn)
                    choices[pips, opening_turn] = (legal, [weights[a.name] for a in legal])
            if not save_pips or pips >= goal:
                incoming[pips] = max(legal, key=lambda a: strength(a, pips))
    openings = model.openings() if model else {}
    wins = [0, 0]
    rounds = 0
    for order in (0, 1):
        for _ in range(trials):
            pile = cards.copy()
            rng.shuffle(pile)
            hand = []
            hp, mana, pips = stats.health, stats.mana, 1
            foe, their_pips = enemy.health, min(7, enemy.pips)
            if len(openings) > 1:
                their_pips = rng.choices(list(openings), weights=list(openings.values()))[0]
            for turn_index in range(24):
                if hp <= 0 or foe <= 0:
                    break
                rounds += 1
                while pile and len(hand) < HAND:
                    hand.append(pile.pop())
                move = choose_attack(hand, min(mana, pips), hp, [replace(enemy, health=foe, pips=their_pips)])
                if move is None and not any(a and a.cost <= min(mana, 7) for a in hand):
                    break
                for side in (order, 1-order):
                    if side == 0 and move:
                        card = hand.pop(move.card)
                        mana -= card.cost
                        if rng.randrange(100) < card.accuracy:
                            pips -= card.cost
                            foe -= rng.choice(card.damage)
                        else:
                            # A fizzle spends mana, keeps pips and returns the card.
                            pile.insert(rng.randrange(len(pile)+1), card)
                    elif side == 1 and their_pips in incoming:
                        if model:
                            options, weights = choices[their_pips, turn_index == 0]
                            # A pending higher-cost attack can consume a turn
                            # saving pips. HP deltas alone cannot identify passes.
                            if their_pips < goal and rng.randrange(len(options)+1) == 0:
                                continue
                            hit = rng.choices(options, weights=weights)[0]
                        else:
                            hit = incoming[their_pips]
                        if rng.randrange(100) < hit.accuracy:
                            scale = their_pips if hit.per_pip else 1
                            their_pips -= scale if hit.per_pip else hit.cost
                            hp -= round(rng.choice(hit.damage) * scale * (100-resistance(stats, hit)) / 100)
                    if hp <= 0 or foe <= 0:
                        break
                pips, their_pips = min(7, pips+1), min(7, their_pips+1)
            wins[order] += foe <= 0 and hp > 0
    return Forecast(wins[0]/trials, wins[1]/trials, rounds/(2*trials), trials)


@dataclass(frozen=True)
class Plan:
    deck: Deck
    forecast: Forecast
    before: float
    after: float
    disabled: tuple[int, ...] = ()


def plan(deck, stats, enemy, *, allow_changes=True, model=None):
    """Only prune redundant item hits. Keep the heal, trained cards and a full hand."""
    def forecast(candidate):
        # Keep the stronger-opponent stress check even after many easy wins.
        stress = simulate(candidate, stats, enemy)
        worst = min(stress.first, stress.second)
        if any(hit.cost > 1 for hit in enemy.attacks):
            saved = simulate(candidate, stats, enemy, save_pips=True)
            worst = min(worst, saved.first, saved.second)
        weighted = simulate(candidate, stats, enemy, model=model) if model else stress
        return replace(weighted, stress=worst)

    base = forecast(deck)
    start = opening(deck, stats, enemy)
    if not allow_changes or enemy.unresolved:
        return Plan(deck, base, start, start)
    best, slots = start, ()
    candidates = [i for i, name in enumerate(deck.items) if name in WAND]
    spells = deck.spells(stats)
    candidates.sort(key=lambda i: spells[deck.items[i]].accuracy)
    for count in range(1, min(len(candidates), len(deck.names)-HAND)+1):
        for subset in combinations(candidates, count):
            score = opening(deck.disable(subset), stats, enemy)
            if score > best + 1e-8:
                best, slots = score, subset
    if slots and best >= start + .01:
        tuned = deck.disable(slots)
        check = forecast(tuned)
        if (check.safe and check.first >= base.first and check.second >= base.second
                and check.stress >= base.stress):
            return Plan(tuned, check, start, best, slots)
    return Plan(deck, base, start, start)


def report(plan, stats, enemy):
    deck, estimate = plan.deck, plan.forecast
    observed = {a.name for a in deck.variants if a.name in deck.items}
    spells = deck.spells(stats)
    cards = []
    for name, copies in Counter(deck.names).items():
        spell = spells.get(name)
        accuracy = spell.accuracy if spell else min(100, 90 + stats.accuracy[SCHOOLS.index("Life")])
        cards.append(dict(name=name, measured=name in observed and name not in deck.trained, count=copies, school=SCHOOL[name], cost=spell.cost if spell else 1,
                          bonus=stats.damage[SCHOOLS.index(SCHOOL[name])] if spell else None,
                          effect=f"{min(spell.damage)}–{max(spell.damage)}" if spell else "Heal 245",
                          fizzle=100-accuracy, draw=draw_chance(len(deck.names), copies)))
    hits = [dict(name=a.name, cost=a.cost, damage=f"{min(a.damage)}–{max(a.damage)}",
                  accuracy=a.accuracy, resist=resistance(stats, a), school=a.school or SCHOOL[a.name],
                  perPip=a.per_pip)
             for a in enemy.attacks]
    return dict(hp=stats.health, mana=stats.mana, first=estimate.first, second=estimate.second,
                opponent=enemy.name, enemyHP=enemy.health, enemy=hits, zone=enemy.zone,
                school=enemy.school, unresolved=list(enemy.unresolved),
                safe=estimate.safe and not enemy.unresolved, stress=estimate.stress, trials=estimate.trials, rounds=estimate.rounds,
                before=plan.before, after=plan.after, size=len(deck.names), cards=cards)
