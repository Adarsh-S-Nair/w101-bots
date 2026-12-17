"""No real schedules, bot processes, desktop input, or credentials."""
from dataclasses import replace
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from src.garden_auto import GardenAuto, next_visit
from src.garden_status import PlantReading
from src.launcher_activity import parse_event
from src.utils.game_session import guard_scheduled_input


class AutomaticVisits(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.sample = PlantReading(1000, "Young", progress=6, needs=("None currently",),
                                   pests="None currently")

    @patch("time.time", return_value=1100)
    def test_stale_failed_and_uncertain_results_cannot_rearm(self, clock):
        fresh = replace(self.sample, observed_at=1100)
        for status, result in [
            ("Completed", None), ("Completed", self.sample),
            ("Failed (exit 1)", fresh), ("Stopped", fresh),
            ("Completed", replace(fresh, source="image")),
            ("Completed", replace(fresh, progress=None)),
            ("Completed", replace(fresh, pests=None)),
            ("Completed", replace(fresh, needs=("Water",))),
            ("Completed", replace(fresh, pests="Present")),
            ("Completed", replace(fresh, condition="Wilting")),
            ("Completed", replace(fresh, stage="Elder")),
        ]:
            plan = GardenAuto(self.folder)
            plan.set_plan(True, self.sample)
            self.assertEqual(plan.due, next_visit(self.sample))
            self.assertTrue(plan.begin(True))
            self.assertIsNone(GardenAuto(self.folder).due)
            plan.end(status, result)
            self.assertIsNone(GardenAuto(self.folder).due)

    def test_no_immediate_launch_on_enable_and_bad_settings_fail_closed(self):
        plan = GardenAuto(self.folder)
        self.assertFalse(plan.enabled)
        plan.set_plan(True, self.sample)
        self.assertIsNone(plan.due)
        (self.folder / "schedule.json").write_text("broken")
        self.assertFalse(GardenAuto(self.folder).enabled)

    @patch("time.time", return_value=1100)
    def test_expired_time_survives_restart_without_arming_a_late_run(self, clock):
        plan = GardenAuto(self.folder)
        plan.set_plan(True, self.sample)
        missed = plan.due
        clock.return_value = missed + 3600
        plan.set_plan(True, reason="expired")
        restored = GardenAuto(self.folder)
        self.assertEqual(restored.reason, "expired")
        self.assertEqual(restored.missed_at, missed)
        self.assertIsNone(restored.due)
        restored.begin(False)
        self.assertIsNone(restored.missed_at)
        restored.end("Completed", replace(self.sample, observed_at=clock.return_value))
        self.assertGreater(GardenAuto(self.folder).due, clock.return_value)

    def test_journal_retains_steps_metrics_and_failures_without_raw_input(self):
        plan = GardenAuto(self.folder)
        plan.begin(False)
        for line in ("Starting login automation", "Login button clicked successfully",
                     "user=SECRET password=SECRET", "[W101:ERROR:login:39] SECRET",
                     "[W101:WARNING:gardening_automation:531] SECRET",
                     "Plant scan metrics: menu=True attempts=1 frames=2 panels=1 titles=1"):
            plan.step(parse_event(line), line)
        plan.end("Failed (exit 1)", None)
        text = next(self.folder.glob("*.jsonl")).read_text(encoding="utf-8")
        self.assertNotIn("SECRET", text)
        events = [json.loads(row) for row in text.splitlines()]
        self.assertEqual(len({event["run"] for event in events}), 1)
        self.assertEqual([e["code"] for e in events],
                         ["run.start", "game.login", "game.submitted", "bot.error",
                          "worker.warning", "scan.metrics", "run.end"])
        self.assertEqual(events[-2]["frames"], 2)
        self.assertIn("elapsed_s", events[-1])

    def test_focus_guard_blocks_foreign_click_and_stays_stopped(self):
        gui, win, process = Mock(), Mock(), Mock()
        session = Mock(kind="client", pid=7)
        click, press = gui.click, gui.press
        win.WindowFromPoint.return_value = 8
        process.GetWindowThreadProcessId.return_value = (1, 42)
        with patch.dict(sys.modules, {"pyautogui": gui, "win32gui": win, "win32process": process,
                                      "src.utils.logger": Mock(), "src.utils.game_login": Mock()}), \
                patch("src.utils.game_session.detect_game", return_value=session):
            guard_scheduled_input("game.exe")
            gui.press("g")
            press.assert_called_once_with("g")
            with self.assertRaises(RuntimeError):
                gui.click(50, 50)
            click.assert_not_called()
            with self.assertRaises(RuntimeError):
                gui.press("g")
            gui.keyUp("w")
            gui.keyUp.assert_called_once_with("w")
