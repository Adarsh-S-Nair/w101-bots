"""Exercise catalog-driven planning and learning without a running game."""
from dataclasses import replace
import json
from types import SimpleNamespace
import unittest

from src import enemy_catalog, quest_pve as pve
from src.encounters import compile_enemy, coverage, encounter
from src.enemy_model import EnemyModel
from src.launcher_activity import parse_event
from tests.offline.encounter_fixtures import catalog, creature


WISP = "defeatcopperwispsintinmine0of3"


class Encounters(unittest.TestCase):
    def setUp(self):
        self.path = catalog(self)
        self.stats = pve.Stats(500, 15)
        self.deck = pve.Deck(("Frost Beetle",)*5, ())

    def test_same_name_different_zone_and_suffixes(self):
        e = encounter(WISP)
        self.assertEqual((e.name, e.zone, e.health), ("Copper Wisp", "Tin Mine", 87))
        self.assertEqual(encounter("Defeat Copper Wisp and collect ore in Tin Mine (1 of 3)"), e)
        self.assertEqual(encounter("defeatcopperwispintintower").health, 325)
        for text in (WISP+"x", "defeatwispintinmine", "defeatcopperwispintin", WISP.replace("0of", "3of")):
            self.assertIsNone(encounter(text))
        self.assertEqual([(a.name, a.cost, a.school) for a in e.attacks],
                         [("Spark", 1, "Storm"), ("Flash", 2, "Life")])
        self.assertEqual(e.attacks[0].damage, (65, 75, 85, 95, 105))
        self.assertEqual(e.attacks[1].damage, (220,))
        self.assertIn(e.name, parse_event("Quest approaching Copper Wisp").title)
        self.assertIn(e.name, parse_event("Quest playing attack Imp hp=325 pips=2 enemy=Copper Wisp").title)

    def test_refresh_new_mob_without_code_or_restart_then_ambiguity(self):
        data = json.loads(self.path.read_text())
        self.assertIsNone(encounter("defeatsmallwispintinmine"))
        data["creatures"]["Small Wisp"] = creature("Small Wisp", 131, ["Flash"], "Tin Mine")
        self.path.write_text(json.dumps(data))
        self.assertEqual(encounter("defeatsmallwispintinmine", required=True).health, 131)
        data["creatures"]["Copper Wisp"]["locations"].append("Tin Mine")
        self.path.write_text(json.dumps(data))
        with self.assertRaisesRegex(RuntimeError, "ambiguous"):
            encounter(WISP, required=True)
        self.path.write_text("{")
        with self.assertRaisesRegex(RuntimeError, "catalog unavailable"):
            encounter(WISP, required=True)

    def test_unsupported_special_or_missing_health_is_never_approved(self):
        row = enemy_catalog.lookup("Copper Wisp")
        for extra in (dict(health=None), dict(kind="Boss"), dict(minions=["Ghost"]), dict(cheats=True)):
            with self.assertRaises(RuntimeError):
                compile_enemy(dict(row, **extra), "Tin Tower")
        partial = enemy_catalog.lookup("Hollow Fairy")
        self.assertIn("Unmodeled Effect", coverage(partial))
        self.assertTrue(encounter("defeathollowfairiesintinmine").unresolved)
        for invalid in (dict(accuracy=0), dict(pips="X"), dict(range=[100, 20]), dict(school="Unknown")):
            damaged = dict(row, details=row["details"] + [dict(row["details"][0], **invalid)])
            self.assertTrue(compile_enemy(damaged, "Tin Tower").unresolved)

    def test_corrections_are_limited_to_the_matching_revision_and_zone(self):
        row = enemy_catalog.lookup("Lost Soul")
        self.assertEqual(compile_enemy(row, "Unicorn Way").health, 55)
        self.assertEqual(compile_enemy(dict(row, revision=2), "Unicorn Way").health, 65)
        self.assertEqual(compile_enemy(dict(row, locations=["Other"]), "Other").health, 65)

    def test_model_reloads_opening_pips_and_learns_from_verified_damage_only(self):
        e = encounter(WISP)
        def load():
            return EnemyModel(self.path.parent, "ice", e, e.zone, self.stats)
        model = load()
        before = model.weights(2, True)
        pve.simulate(self.deck, self.stats, e, trials=40, model=model)
        self.assertFalse(model.path.exists())
        turn = SimpleNamespace(health=500, enemy=replace(e, pips=2))
        model.arm(turn)
        self.assertEqual(load().openings(), {1: 1, 2: 1})
        self.assertFalse(load().unavailable)
        self.assertEqual(model.observe(280), 220)
        self.assertIsNone(model.observe(280))
        model.arm(turn)
        model.observe(500)
        learned = load()
        self.assertEqual(learned.summary()["hits"], 1)
        self.assertGreater(learned.weights(2, True)["Flash"], before["Flash"])
        self.assertEqual(learned.starts, {2: 1})
        self.assertEqual(EnemyModel(self.path.parent, "fire", e, e.zone, self.stats).starts, {})
        self.assertEqual(EnemyModel(self.path.parent, "ice", e, "Other", self.stats).starts, {})
        # The only lethal option in this one-round fight requires two pips.
        weak = replace(self.stats, health=150, accuracy=(30,)*8)
        target = replace(e, health=40, pips=2)
        forecast = pve.simulate(self.deck, weak, target, trials=500, model=learned)
        self.assertEqual(forecast.first, 1)
        self.assertLess(forecast.second, 1)
        self.assertGreater(forecast.second, .4)
        self.assertFalse(pve.plan(self.deck, weak, target, model=learned).forecast.safe)
        self.assertEqual(load().summary(), learned.summary())

    def test_saving_pips_and_natural_hits_change_risk(self):
        source = encounter(WISP)
        # Remove fizzles so the immediate-hit policy never banks a second pip.
        e = replace(source, health=120, attacks=tuple(replace(a, accuracy=100) for a in source.attacks))
        stats = replace(self.stats, health=215, accuracy=(30,)*8)
        self.assertEqual(pve.simulate(self.deck, stats, e, trials=50).second, 1.)
        self.assertEqual(pve.simulate(self.deck, stats, e, trials=50, save_pips=True).second, 0.)
        base = encounter("defeatlostsoulinunicornway0of2")
        natural = replace(base, attacks=tuple(a for a in base.attacks if a.per_pip), pips=3)
        self.assertEqual(natural.threat, 270)
        self.assertEqual(pve.simulate(self.deck, stats, natural, trials=50).second, 0.)
        protected = replace(stats, resist=(0, 50) + (0,)*6)
        self.assertEqual(pve.simulate(self.deck, protected, natural, trials=50).second, 1.)
