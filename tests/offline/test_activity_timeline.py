"""Local timeline fixtures only. No bot, game or account access."""
from datetime import datetime
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from src.activity_timeline import archive_pet, load_timeline, preview_path, record_task
from src.trivia_stats import Attempt


class TimelineTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.garden = self.folder / "gardening"
        self.garden.mkdir()
        self.pet = self.folder / "pet-train-latest.jsonl"
        attempts = patch("src.activity_timeline.load_attempts", return_value=([], ""))
        self.attempts = attempts.start()
        self.addCleanup(attempts.stop)

    def log(self, code, at="2026-05-03T00:00:10", run="visit", **fields):
        with (self.garden / (at[:10] + ".jsonl")).open("a", encoding="utf8") as f:
            f.write(json.dumps(dict(code=code, time=at, run=run, **fields)) + "\n")

    def test_scheduled_care_across_midnight_and_verified_last_scan(self):
        self.log("run.start", "2026-05-02T23:59:30", automatic=True)
        self.log("garden.water")
        self.log("garden.cast")
        self.log("run.start", run="unfinished")
        self.log("garden.mature_attempts", title="Regular harvest · 69 X presses")
        self.log("scan.result", stage="Mature", progress=45, needs=["None currently"], pests="None currently")
        self.log("run.end", status="Completed", elapsed_s=40.2)
        row, = load_timeline(self.folder)
        self.assertEqual((row["status"], row["seconds"]), ("Done", 40))
        self.assertEqual(row["summary"], "Mature harvest · 69 attempts")
        self.assertIn("Scheduled visit", row["details"])
        self.assertIn("Estimated energy · 15", row["details"])
        self.assertIn("Mature 45% · No needs or pests detected", row["details"])

    def test_only_matching_failure_can_offer_image_and_uncast_spell_costs_nothing(self):
        self.log("run.start")
        self.log("garden.pests")
        self.log("garden.aim_unverified", level="error", title="Aim unconfirmed")
        self.log("run.end", status="Failed (exit 1)")
        image = self.garden / "probes/last-care/unverified-ring.png"
        image.parent.mkdir(parents=True)
        image.write_bytes(b"image")
        stamp = datetime(2026, 5, 3, 0, 0, 9).timestamp()
        os.utime(image, (stamp, stamp))
        row, = load_timeline(self.folder)
        self.assertEqual(row["status"], "Failed")
        self.assertIn("Gusty Winds", row["summary"])
        self.assertNotIn("energy", str(row["details"]))
        self.assertTrue(row["preview"])
        self.assertEqual(preview_path(self.folder, row), image)
        os.utime(image, (stamp + 60, stamp + 60))
        self.assertIsNone(preview_path(self.folder, row))
        self.assertFalse(load_timeline(self.folder)[0]["preview"])

    def test_reviews_stops_and_partial_visits(self):
        for i, result in enumerate(("Review seeds", "Completed", "Stopped", "Launch failed")):
            self.log("run.start")
            self.log("run.end", f"2026-05-03T00:01:0{i}", status=result)
        rows = load_timeline(self.folder)
        self.assertEqual([r["status"] for r in rows], ["Failed", "Stopped", "Check", "Check"])
        self.assertEqual(rows[-1]["summary"], "Review seeds")
        self.assertIn("No fresh plant scan", rows[-2]["details"])

    def test_pet_report_is_retained_once_without_steps_or_images(self):
        events = [dict(event="start"), dict(event="step", message="private", image="raw"),
                  dict(event="feed_verified", snack="Fancy Yogurt", xp=500),
                  dict(event="finish", level="success", title="Trained Lucky", detail="1 run · +50 XP"),
                  dict(event="save_exit.end", closed=False)]
        self.pet.write_text("".join(json.dumps(dict(time=f"2026-05-01T10:00:0{i}", **r)) + "\n"
                                    for i, r in enumerate(events)), encoding="utf8")
        archive_pet(self.pet)
        row, = load_timeline(self.folder)
        self.assertEqual(row["summary"], "1 run · +50 XP")
        self.assertEqual(row["status"], "Check")
        self.assertIn("1 × Fancy Yogurt", row["details"])
        self.assertIn("Save & Exit did not finish", row["details"])
        self.assertNotIn("private", str(row))
        self.assertNotIn("raw", str(row))
        self.pet.write_text('{"event":"start"}\n', encoding="utf8")
        self.assertEqual(load_timeline(self.folder), [row])

    def test_bad_records_do_not_hide_trivia_or_other_results(self):
        self.pet.write_text('{"event":"start"}\n{"event":"finish"}\n', encoding="utf8")
        (self.folder / "activity.jsonl").write_text('bad\n{}\n[]\n', encoding="utf8")
        self.log("run.end", status="Completed")
        self.attempts.return_value = ([Attempt(datetime(2026, 5, 3), 20, 1, 0, "Failed", "Interrupted")], "")
        row, = load_timeline(self.folder)
        self.assertEqual((row["status"], row["summary"]), ("Failed", "1 quiz completed"))
        self.assertEqual(row["details"], ["Interrupted"])
        self.assertEqual(load_timeline(None), [])

    def test_questing_history_includes_legacy_quests_and_preserves_old_battles(self):
        record_task(self.folder, "Farming", "PvE", "Done", "Old battle")
        record_task(self.folder, "Farming", "Questing", "Failed", "Old quest")
        record_task(self.folder, "Questing", "Questing", "Done", "First quest")
        runs = {r["summary"]: r["bot"] for r in load_timeline(self.folder)}
        self.assertEqual(runs, {"Old battle": "Farming", "Old quest": "Questing", "First quest": "Questing"})

    def test_history_and_archive_are_bounded(self):
        with patch("src.activity_timeline.LIMIT", 2), patch("src.activity_timeline.time.time", side_effect=[1, 2, 3]):
            for n in range(3):
                record_task(self.folder, "Farming", "PvE", "Done", str(n))
            self.assertEqual([r["summary"] for r in load_timeline(self.folder)], ["2", "1"])
        self.assertEqual(len((self.folder / "activity.jsonl").read_text().splitlines()), 2)
