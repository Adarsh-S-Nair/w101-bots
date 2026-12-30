import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from src import enemy_catalog, quest_pve as pve
from src.enemy_model import EnemyModel
from src.automation import quest_preparation as prep
from tools import enemy_wiki
from tests.offline.encounter_fixtures import LOST_SOUL, catalog


def article(text):
    rev = dict(revid=42, timestamp="2018-01-01", slots={"main": {"content": text}})
    return dict(revisions=[rev], pageid=1, title="Example")


class CatalogTests(unittest.TestCase):
    def test_structured_facts_only(self):
        kind, row = enemy_wiki.parse(article("""{{CreatureInfobox
| heal = 1,000
| School = [[Death]]
| rank = ?
| location1 = Unicorn Way
| spell1 = [[Imp|link]]
| spell2 = Imp
| spell3 = {{unverified}}
| minion1 = Lost Soul
}}
Unrelated prose"""))
        self.assertEqual(kind, "creatures")
        self.assertEqual(row["health"], 1000)
        self.assertEqual(row["revision"], 42)
        self.assertEqual(row["school"], "Death")
        self.assertIsNone(row["rank"])
        self.assertEqual(row["spells"], ["Imp"])
        self.assertEqual(row["minions"], ["Lost Soul"])
        self.assertNotIn("prose", json.dumps(row))
        _, row = enemy_wiki.parse(article("""{{SpellInfobox
|type1=Damage
|accuracy=85%
|descrip1=Deals 60-100
}}"""))
        self.assertEqual(row["accuracy"], 85)
        self.assertEqual(row["range"], [60, 100])

    def test_pagination_and_deduplication(self):
        with patch.object(enemy_wiki, "query", side_effect=[
                {"query": {"categorymembers": [{"pageid": 1}]}, "continue": {"cmcontinue": "more"}},
                {"query": {"categorymembers": [{"pageid": 2}]}},
                {"query": {"embeddedin": [{"pageid": 1}]}},
                {"query": {"embeddedin": []}},
                {"query": {"pages": [{"pageid": 1}, {"pageid": 2}]}}]) as query:
            self.assertEqual(len(list(enemy_wiki.pages())), 2)
            self.assertEqual(query.call_args_list[1].kwargs["cmcontinue"], "more")
            self.assertEqual(query.call_args.kwargs["pageids"], "1|2")

    def test_refresh_preserves_good_copy(self):
        with TemporaryDirectory() as td, patch.object(enemy_catalog, "account_folder", return_value=Path(td)):
            path = enemy_catalog.catalog_path()
            self.assertEqual(enemy_catalog.names(), [])
            path.write_text(json.dumps(dict(creatures={"Example": dict(name="Example",
                            spells=["Imp"], revision=1)}, spells={})))
            with self.assertRaises(ValueError):
                enemy_catalog.install({"creatures": {}, "spells": {}})
            self.assertEqual(enemy_catalog.names(), ["Example"])
            self.assertEqual(enemy_catalog.lookup("example")["details"], [{"name": "Imp"}])
            path.write_text("{")
            self.assertIsNone(enemy_catalog.lookup("example"))


class LearningTests(unittest.TestCase):
    def setUp(self):
        td = TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.root = Path(td.name)
        wiki = patch("src.enemy_model.lookup", return_value=dict(locations=["Unicorn Way"],
                     spells=["Imp"], health=65, natural_school="Ice", damage_per_pip=90))
        self.addCleanup(wiki.stop)
        wiki.start()
        self.turn = SimpleNamespace(health=500, enemy=LOST_SOUL)

    def model(self, key="ice-adam", zone="Unicorn Way", stats=pve.Stats(500, 15)):
        return EnemyModel(self.root, key, LOST_SOUL, zone, stats)

    def test_learns_once_per_verified_round_and_wizard(self):
        m = self.model()
        before = m.weights(1, True)
        self.assertGreater(before["Imp"], before["Thunder Snake"])
        m.arm(self.turn)
        self.assertEqual(m.observe(375), 125)
        m.observe(375)
        self.assertEqual(m.summary()["hits"], 1)
        after = self.model().weights(1, True)
        self.assertGreater(after["Thunder Snake"], before["Thunder Snake"])
        self.assertGreater(after["Thunder Snake"], m.weights(2, False)["Thunder Snake"])
        self.assertAlmostEqual(sum(after.values()), 1)
        self.assertEqual(m.weights(0, True), {})
        self.assertEqual(self.model("fire-adam").weights(1, True), before)
        self.assertEqual(self.model(zone="Elsewhere").summary()["hits"], 0)
        self.assertFalse(self.model(zone="Elsewhere").listed)

    def test_ambiguous_and_unmatched_hits(self):
        m = self.model()
        for health in (None, 500, 550, 410, 499):
            m.arm(self.turn)
            m.observe(health)
        self.assertEqual(m.summary()["hits"], 2)
        self.assertEqual(m.summary()["unknown"], 2)
        before = m.weights(1, True)
        m.arm(self.turn)
        m.observe(435)
        self.assertEqual(self.model().summary()["ambiguous"], 1)
        # Each possible match gains evidence relative to an excluded spell.
        after = m.weights(1, True)
        for spell in ("Imp", "Frost Beetle", "Dark Sprite", "Scarab"):
            self.assertGreater(after[spell] / after["Fire Cat"], before[spell] / before["Fire Cat"])

    def test_resist_and_report_update_after_finisher(self):
        m = self.model(stats=pve.Stats(500, 15, resist=(0, 0, 20, 0, 0, 0, 0, 0)))
        battle = prep.Battle({}, 15, 7, "ice-adam", model=m)
        with patch.object(prep, "data_folder", return_value=self.root):
            prep._save(self.root / "quest_battle.json", dict(wizard=battle.wizard, cards=[], safe=True))
            m.arm(self.turn)
            battle.observe(384)
            data = prep.last_report(battle.wizard)
            self.assertEqual(data["learning"]["hits"], 1)
            self.assertEqual(data["learning"]["unknown"], 0)
            self.assertTrue(data["safe"])
            self.assertIsNone(prep.last_report("fire-adam"))

    def test_handoff_learns_only_from_two_matching_hud_readings(self):
        from src.automation import questing_automation as quest
        from tests.offline.test_questing import FakeGame

        catalog(self)
        game = FakeGame()
        m = self.model()
        game.battle = prep.Battle({}, 15, 7, "ice-adam", model=m)
        previous = "defeatlostsoulinunicornway0of2"
        current = "defeatlostsoulinunicornway1of2"
        for readings, expected in (([375, 500], 0), ([375, 375], 1)):
            m.arm(self.turn)
            with patch.object(quest.read, "objective", return_value=current), \
                    patch.object(quest.combat, "world_health", side_effect=readings), \
                    patch.object(prep, "data_folder", return_value=self.root):
                self.assertEqual(quest._next_objective(game, None, previous, "combat")[1], current)
            self.assertEqual(m.summary()["hits"], expected)
            self.assertIsNone(m.pending)

    def test_corrupt_history_is_optional(self):
        self.model().path.write_text("bad database")
        m = self.model()
        self.assertTrue(m.unavailable)
        m.arm(self.turn)
        m.observe(375)
        self.assertEqual(m.summary()["hits"], 1)

    def test_simulation_keeps_separate_stress_check(self):
        deck = pve.Deck(("Frost Beetle",)*3, ("Imp",))
        stats = pve.Stats(100, 15)
        model = self.model(stats=stats)
        forecast = pve.plan(deck, stats, LOST_SOUL, allow_changes=False, model=model).forecast
        self.assertNotEqual(forecast.second, forecast.stress)
        self.assertEqual(forecast.stress, pve.simulate(deck, stats, LOST_SOUL).second)
        self.assertFalse(pve.Forecast(1, 1, 1, 1500, stress=.98).safe)
        self.assertEqual(model.summary()["hits"], 0)
