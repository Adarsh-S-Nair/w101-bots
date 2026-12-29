from datetime import datetime
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import time
import unittest

from src.activity_timeline import archive_pet
from src.garden_status import PlantReading, growth_estimate
from src.snack_balance import (DAY, HISTORY, archive_training, last_verified_counts, save_inventory,
                               snack_balance, snack_inventory)


class SnackBalanceTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.path = self.folder / "pet-train-latest.jsonl"
        self.garden = self.folder / "gardening"
        self.garden.mkdir()
        self.now = int(time.time())
        self.plant = PlantReading(self.now, "Mature", progress=85, likes=("This house", "Pixie"))

    def write(self, path, at, **row):
        with path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(dict(time=datetime.fromtimestamp(at).isoformat(), **row)) + "\n")

    def feed(self, ago, stock=20, finish=True):
        start = self.now - ago
        self.path.write_text("")
        self.write(self.path, start, event="start")
        self.write(self.path, start+1, event="step",
                   message=f"Mega snacks Fancy Yogurt {stock} / Captain Canteloupe 20 / Golden Wheat Bread 20")
        self.write(self.path, start+2, event="skip_clicked")
        self.write(self.path, start+3, event="feed_verified", snack="Fancy Yogurt", xp=50)
        if finish:
            self.write(self.path, start+4, event="finish", level="error", title="Stopped", detail="After feed")

    def harvest(self, ago, run, count, code="garden.elder_stop"):
        at = self.now - ago
        path = self.garden / (datetime.fromtimestamp(at).date().isoformat() + ".jsonl")
        self.write(path, at, code=code, run=run, title=f"Stop · {count} X presses")

    def test_ordered_counts_survive_preview_until_elder_harvest_and_refresh(self):
        self.harvest(200, "first", 40)
        self.write(self.path, self.now-100, event="start")
        self.write(self.path, self.now-99, event="step",
                   message="Mega snacks Captain Canteloupe 21 / Fancy Yogurt 20 / Golden Wheat Bread 20")
        self.assertIsNone(last_verified_counts(self.folder))
        self.write(self.path, self.now-98, event="feed_verified", snack="Captain Canteloupe")
        expected = [("Captain Canteloupe", 20), ("Fancy Yogurt", 20), ("Golden Wheat Bread", 20)]
        self.assertEqual(list(last_verified_counts(self.folder).items()), expected)
        archive_training(self.folder)
        self.path.write_text("")
        self.write(self.path, self.now-80, event="start")
        self.assertEqual(list(last_verified_counts(self.folder).items()), expected)
        self.harvest(60, "retry", 5)
        self.assertIsNone(last_verified_counts(self.folder))
        self.feed(30, stock=45)
        self.assertEqual(last_verified_counts(self.folder)["Fancy Yogurt"], 44)

    def test_unconfirmed_new_tray_does_not_reuse_previous_counts(self):
        self.feed(120)
        archive_training(self.folder)
        self.write(self.path, self.now-10, event="step",
                   message="Mega snacks Fancy Yogurt 19 / Captain Canteloupe 20 / Golden Wheat Bread 20")
        self.assertIsNone(last_verified_counts(self.folder))

    def test_verified_book_replaces_stale_training_inventory_across_views(self):
        self.feed(120)
        self.harvest(60, "elder", 69)
        old = snack_inventory(self.folder)
        self.assertEqual((old["total"], old["source"], old["stale"]), (59, "training", True))
        self.assertIsNone(last_verified_counts(self.folder))
        counts = {"Fancy Yogurt": 87, "Captain Canteloupe": 88, "Golden Wheat Bread": 88}
        self.assertTrue(save_inventory(self.folder, counts, "harvest"))
        self.assertFalse(save_inventory(self.folder, {"Fancy Yogurt": 80}, "harvest"))
        self.assertFalse(save_inventory(self.folder, {**counts, "Fancy Yogurt": -1}, "harvest"))
        stock = snack_inventory(self.folder)
        self.assertEqual((stock["total"], stock["source"], stock["stale"]), (263, "harvest", False))
        self.assertEqual(last_verified_counts(self.folder), counts)
        balance = snack_balance(self.folder, 69, self.plant)
        self.assertEqual((balance["stock"], balance["used"]), (263, 1))
        self.assertTrue(save_inventory(self.folder, {**counts, "Captain Canteloupe": 87}, "training"))
        self.assertEqual(snack_inventory(self.folder)["total"], 262)

    def test_one_harvest_uses_full_cycle_and_verified_feeds_including_failed_runs(self):
        self.harvest(3*DAY, "first", 69)
        self.harvest(3*DAY, "first", 69, "garden.elder_pass")
        self.harvest(DAY, "regular", 69, "garden.mature_attempts")
        self.feed(2*DAY)
        archive_pet(self.path)  # Old activity format, still present in latest too.
        b = snack_balance(self.folder, 69, self.plant)
        self.assertEqual((b["used"], b["harvests"], b["stock"]), (1, 1, 59))
        self.assertAlmostEqual(b["spent"], 0.5, places=3)
        self.assertAlmostEqual(b["produced"], 69*24/growth_estimate(self.plant).cycle_hours)

    def test_automatic_elder_total_only_fills_in_missing_stops(self):
        self.harvest(6*DAY, "first", 40, "garden.harvested")
        self.harvest(2*DAY, "second", 60)
        self.harvest(2*DAY, "second", 60, "garden.harvested")
        b = snack_balance(self.folder, 69, self.plant)
        self.assertEqual(b["harvests"], 2)
        self.assertAlmostEqual(b["produced"], 60/4)

    def test_timing_partial_pass_retries_and_overdue_cycle(self):
        self.harvest(10*DAY, "first", 60)
        self.harvest(6*DAY, "second", 30)
        self.harvest(6*DAY, "second", 30, "garden.elder_pass")
        self.harvest(6*DAY-60, "retry", 10)
        self.harvest(DAY, "empty", 0)
        b = snack_balance(self.folder, 69, None)
        self.assertEqual((b["harvests"], b["cycle"]), (2, 4))
        self.assertAlmostEqual(b["produced"], 40/6, places=3)
        self.assertIsNone(b["spent"])

    def test_legacy_and_interrupted_batches_survive_activity_rollover(self):
        self.feed(4*DAY)
        archive_pet(self.path)
        self.feed(2*DAY, finish=False)
        archive_training(self.folder)
        archive_training(self.folder)
        (self.folder / "activity.jsonl").unlink()
        self.feed(100, stock=40)
        b = snack_balance(self.folder, 69, self.plant)
        self.assertEqual((b["used"], b["stock"], b["change"]), (3, 79, 20))
        self.assertAlmostEqual(b["spent"], 3/4, places=3)

    def test_old_feeds_drop_out_without_forgetting_idle_days(self):
        self.feed(16*DAY)
        archive_training(self.folder)
        self.feed(100)
        b = snack_balance(self.folder, 69, None)
        self.assertEqual(b["spent"], 1/14)
        self.assertEqual(b["used"], 1)
        self.assertIsNone(b["produced"])

    def test_short_history_unhealthy_plot_and_malformed_files(self):
        (self.folder / HISTORY).write_text('bad\n{}\n{"used":-100}\n')
        self.feed(60)
        b = snack_balance(self.folder, 69, PlantReading(self.now, "Mature", "Wilting"))
        self.assertEqual(b["used"], 1)
        self.assertIsNone(b["spent"])
        self.assertIsNone(b["produced"])
