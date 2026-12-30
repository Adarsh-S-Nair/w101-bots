"""Learn from observed solo damage. A damage roll is evidence, not a spell ID."""
from collections import Counter
from contextlib import closing
import sqlite3

from src.enemy_catalog import display_name, lookup
from src.quest_pve import SCHOOLS, resistance


class EnemyModel:
    def __init__(self, folder, wizard, enemy, zone, stats):
        self.wizard = wizard
        self.enemy = enemy
        self.zone = zone
        self.stats = stats
        self.path = folder / "enemy-history.sqlite3"
        self.wiki = lookup(enemy.catalog_name or enemy.name)
        if self.wiki and zone not in self.wiki["locations"]:
            self.wiki = None
        self.listed = {display_name(s) for s in self.wiki["spells"]} if self.wiki else set()
        self.history = Counter()
        self.starts = Counter()
        self.pending = None
        self.rounds = 0
        self.unavailable = False
        if self.path.exists():
            try:
                with closing(sqlite3.connect(self.path, timeout=.25)) as db:
                    if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='starts'").fetchone():
                        for pips, count in db.execute(
                                "SELECT pips, fights FROM starts WHERE wizard=? AND name=? AND zone=? AND hp=?", self.key):
                            if 1 <= pips <= 7 and count > 0:
                                self.starts[pips] = count
                    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='outcomes'").fetchone():
                        return
                    for pips, opening, matches, count in db.execute(
                            "SELECT pips, opening, matches, hits FROM outcomes "
                            "WHERE wizard=? AND name=? AND zone=? AND hp=?", self.key):
                        self.history[pips, opening, matches] = count
            except sqlite3.Error:
                self.unavailable = True

    @property
    def key(self):
        return self.wizard, self.enemy.name, self.zone, self.enemy.health

    def openings(self):
        # One prior observation keeps a plausible low-pip opening in the mix.
        return self.starts + Counter({self.enemy.pips: 1})

    def arm(self, turn):
        """Called once when the verified selection phase ends."""
        if not self.rounds and 1 <= turn.enemy.pips <= 7:
            self.starts[turn.enemy.pips] += 1
            try:
                with closing(sqlite3.connect(self.path, timeout=.25)) as db, db:
                    db.execute("""CREATE TABLE IF NOT EXISTS starts (
                        wizard TEXT, name TEXT, zone TEXT, hp INTEGER, pips INTEGER, fights INTEGER,
                        PRIMARY KEY (wizard, name, zone, hp, pips))""")
                    db.execute("""INSERT INTO starts VALUES (?,?,?,?,?,1)
                               ON CONFLICT DO UPDATE SET fights=fights+1""", (*self.key, turn.enemy.pips))
            except sqlite3.Error:
                self.unavailable = True
        self.pending = turn.health, turn.enemy.pips, self.rounds == 0
        self.rounds += 1

    def observe(self, health):
        """Consume at most one delta per turn. A skipped enemy turn is not a pass."""
        pending, self.pending = self.pending, None
        if not pending or not health or health >= pending[0]:
            return
        before, pips, opening = pending
        loss = before - health
        candidates = []
        for spell in self.enemy.attacks:
            if spell.cost > pips:
                continue
            resist = resistance(self.stats, spell)
            scale = pips if spell.per_pip else 1
            if any(round(d * scale * (100-resist)/100) == loss for d in spell.damage):
                candidates.append(spell.name)
        # Natural attacks can overlap ordinary hits. Keep such evidence unresolved.
        if (not any(a.per_pip for a in self.enemy.attacks) and self.wiki
                and self.wiki.get("damage_per_pip") and self.wiki.get("natural_school") in SCHOOLS):
            resist = self.stats.resist[SCHOOLS.index(self.wiki["natural_school"])]
            if any(round(self.wiki["damage_per_pip"] * n * (100-resist)/100) == loss
                   for n in range(1, pips+1)):
                candidates = []
        matches = "|".join(sorted(candidates))
        self.history[pips, opening, matches] += 1
        try:
            with closing(sqlite3.connect(self.path, timeout=.25)) as db, db:
                db.execute("""CREATE TABLE IF NOT EXISTS outcomes (
                    wizard TEXT, name TEXT, zone TEXT, hp INTEGER, pips INTEGER, opening INTEGER,
                    matches TEXT, hits INTEGER,
                    PRIMARY KEY (wizard, name, zone, hp, pips, opening, matches))""")
                db.execute("""INSERT INTO outcomes VALUES (?,?,?,?,?,?,?,1)
                              ON CONFLICT DO UPDATE SET hits=hits+1""", (*self.key, pips, opening, matches))
        except sqlite3.Error:
            self.unavailable = True
        return loss

    def weights(self, pips, opening):
        """Smoothed relative choice among modeled direct hits. Other contexts
        contribute weakly. Ambiguous hits split one observation across matches.
        """
        legal = [a for a in self.enemy.attacks if a.cost <= pips]
        scores = {a.name: 2. if a.name in self.listed else 1. for a in legal}
        for (seen_pips, first, matches), count in self.history.items():
            if not matches:
                continue
            weight = count * (1 if pips == seen_pips else .25) * (1 if first == opening else .5)
            names = matches.split("|")
            # Failed casts aren't visible in HP. Compensate for hit probability
            # instead of treating every successful hit as an attempted cast.
            for spell in legal:
                if spell.name in names:
                    scores[spell.name] += weight * 100 / (len(names) * spell.accuracy)
        total = sum(scores.values())
        return {name: score/total for name, score in scores.items()}

    def summary(self):
        seen = sum(self.history.values())
        unmatched = sum(n for (_, _, names), n in self.history.items() if not names)
        shared = sum(n for (_, _, names), n in self.history.items() if "|" in names)
        return dict(hits=seen, unknown=unmatched, ambiguous=shared, unavailable=self.unavailable,
                    listed=sorted(self.listed), wikiHP=self.wiki.get("health") if self.wiki else None,
                    starts=dict(self.starts), openingPips=max(self.openings()),
                    opening=self.weights(max(self.openings()), True))
