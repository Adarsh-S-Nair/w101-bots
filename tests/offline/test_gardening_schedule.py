"""Exercise the gardening schedule with isolated storage and no desktop input."""
from datetime import datetime, timedelta
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch


class GardenScheduleTests(unittest.TestCase):
    def setUp(self):
        modules = patch.dict(sys.modules, {"src.utils.logger": Mock()})
        modules.start()
        self.addCleanup(modules.stop)
        from src.utils.automation_scheduler import AutomationScheduler
        from src.utils.bot_execution_tracker import GardeningBotTracker
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tracker = GardeningBotTracker(tmp.name)
        with patch("src.utils.automation_scheduler.GardeningBotTracker", return_value=self.tracker):
            self.scheduler = AutomationScheduler()

    def test_compact_record_survives_reload_and_agrees_with_both_status_reports(self):
        run = self.tracker.start_execution()
        observed = datetime.now() - timedelta(minutes=2)
        plant = dict(plant_name="Couch Potatoes", current_stage="young", next_stage="mature",
                     time_to_next_hours=11.25, progress=6, observed_at=observed.timestamp())
        result = self.tracker.complete_execution(run["execution_id"], plant_data=plant)
        expected = datetime.fromtimestamp(observed.timestamp() + 11.75 * 3600)
        self.assertEqual(result["next_run_time"], expected)
        self.assertEqual(self.tracker.get_next_run_time(), expected)
        path = Path(self.tracker.tracking_file)
        original = path.read_bytes()
        self.assertEqual(list(json.loads(original)), ["last_execution"])
        self.tracker.reload_tracking_data()
        self.assertFalse(self.tracker.is_time_to_run())
        status = self.scheduler.get_automation_status()
        schedule = self.scheduler.get_plant_schedule()
        self.assertFalse(status["should_run_bot"])
        self.assertFalse(schedule["should_run_now"])
        self.assertEqual(status["next_run_time"], expected.isoformat())
        self.assertEqual(schedule["next_run_time"], expected.isoformat())
        self.assertEqual(schedule["plant_status_history"][0]["current_stage"], "young")
        self.assertEqual(status["execution_stats"]["successful_executions"], 1)
        self.assertEqual(path.read_bytes(), original)

    def test_single_mature_follow_up_then_elder(self):
        observed = datetime.now()
        run = self.tracker.start_execution()
        plant = dict(current_stage="mature", next_stage="elder", progress=2,
                     time_to_next_hours=69.95, observed_at=observed.timestamp())
        self.tracker.complete_execution(run["execution_id"], plant_data=plant)
        self.tracker.reload_tracking_data()
        self.assertEqual(self.tracker.get_next_run_time(), datetime.fromtimestamp(observed.timestamp()+86400))
        self.assertEqual(self.tracker.tracking_data["last_execution"]["time_to_next"]["hours"], 69.95)
        run = self.tracker.start_execution()
        plant.update(mature_since=observed.timestamp(), observed_at=observed.timestamp()+86500,
                     time_to_next_hours=45)
        self.tracker.complete_execution(run["execution_id"], plant_data=plant)
        self.assertEqual(self.tracker.get_next_run_time(),
                         datetime.fromtimestamp(plant["observed_at"] + 45.5*3600))

    def test_review_succeeds_without_overwriting_visit_or_schedule(self):
        run = self.tracker.start_execution()
        saved = self.tracker.complete_execution(run["execution_id"], plant_data={"time_to_next_hours": 8})
        path = Path(self.tracker.tracking_file)
        original = path.read_bytes()
        for reason in ("elder_review", "seed_sale", "seed_review"):
            run = self.tracker.start_execution()
            result = self.tracker.complete_execution(run["execution_id"], success=True,
                                                     execution_summary={"paused": reason})
            self.assertTrue(result["success"])
            self.assertEqual(result["status"], "paused")
            self.assertEqual(self.tracker.get_next_run_time(), saved["next_run_time"])
            self.assertEqual(path.read_bytes(), original)

    def test_due_time_and_legacy_records(self):
        past = datetime.now() - timedelta(hours=1)
        future = datetime.now() + timedelta(hours=1)
        self.tracker.tracking_data = {"next_run_time": future.isoformat()}
        self.assertFalse(self.tracker.is_time_to_run())
        self.tracker.tracking_data["last_execution"] = {"next_run_time": {"iso": past.isoformat()}}
        self.assertTrue(self.tracker.is_time_to_run())
        self.tracker.tracking_data["last_execution"]["next_run_time"] = {"iso": "bad date"}
        self.assertEqual(self.tracker.get_next_run_time(), future)
        self.tracker.tracking_data = {}
        self.assertTrue(self.tracker.is_time_to_run())

    def test_missed_reading_uses_retry_interval(self):
        run = self.tracker.start_execution()
        result = self.tracker.complete_execution(run["execution_id"], execution_summary={"plant_scan": "missed"})
        self.tracker.reload_tracking_data()
        self.assertEqual(self.tracker.get_next_run_time(), result["end_time"] + timedelta(hours=6))
        self.assertEqual(self.tracker.get_plant_status_history(), [])

    def test_ready_plant_keeps_one_hour_retry(self):
        run = self.tracker.start_execution()
        result = self.tracker.complete_execution(run["execution_id"], plant_data={"time_to_next_hours": 0})
        self.assertEqual(self.tracker.get_next_run_time(), result["end_time"] + timedelta(hours=1))
