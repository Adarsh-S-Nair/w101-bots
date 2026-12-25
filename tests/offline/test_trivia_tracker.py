"""Exercise real tracker persistence in a temporary directory, no desktop imports."""
import ast
import json
import os
from datetime import datetime, timedelta
from pathlib import Path
from typing import Dict, Optional, Any, List
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock
from src.trivia_history import RESET_HOURS

path = Path(__file__).resolve().parents[2] / 'src/utils/bot_execution_tracker.py'
tree = ast.parse(path.read_text())
tree.body = [n for n in tree.body if isinstance(n, ast.ClassDef) and n.name in
             ('BotExecutionTracker', 'TriviaBotTracker')]
ns = dict(json=json, os=os, datetime=datetime, timedelta=timedelta, RESET_HOURS=RESET_HOURS,
          Dict=Dict, Optional=Optional, Any=Any, List=List, logger=Mock())
exec(compile(tree, str(path), 'exec'), ns)
Tracker = ns['TriviaBotTracker']

class TrackerTests(unittest.TestCase):
    def test_no_reward_does_not_restart_cooldown(self):
        with TemporaryDirectory() as folder:
            tracker = Tracker(folder)
            tracker.complete_execution(tracker.start_execution()['execution_id'], trivia_count=10)
            before = tracker.get_next_run_time()
            previous = tracker.tracking_data['last_successful_execution']
            tracker.complete_execution(tracker.start_execution()['execution_id'],
                                       execution_summary={'reward_unavailable': True})
            self.assertEqual(tracker.get_next_run_time(), before)
            self.assertEqual(tracker.tracking_data['last_successful_execution'], previous)

    def test_practice_cannot_replace_regular_run_or_start_a_cooldown(self):
        with TemporaryDirectory() as folder:
            reward = Tracker(folder)
            reward.complete_execution(reward.start_execution()['execution_id'], trivia_count=10)
            previous = Path(reward.tracking_file).read_bytes()
            practice = Tracker(folder, practice=True)
            practice.complete_execution(practice.start_execution()['execution_id'], trivia_count=10)
            self.assertIsNone(Tracker(folder, practice=True).get_next_run_time())
            self.assertEqual(previous, Path(reward.tracking_file).read_bytes())
            self.assertTrue(Path(practice.tracking_file).exists())

    def test_failure_survives_reload(self):
        with TemporaryDirectory() as folder:
            tracker = Tracker(folder)
            run = tracker.start_execution()
            tracker.complete_execution(run['execution_id'], success=False)
            loaded = Tracker(folder)
            self.assertFalse(loaded.get_last_execution_info()['success'])
            self.assertEqual(loaded.get_execution_stats()['failed_executions'], 1)
            self.assertIsNone(loaded.get_next_run_time())

    def test_streak_keeps_completion_when_retries_rotate_out_history(self):
        from src.trivia_stats import daily_streak
        with TemporaryDirectory() as folder:
            tracker = Tracker(folder)
            tracker.complete_execution(tracker.start_execution()['execution_id'], trivia_count=10)
            first = tracker.tracking_data["executions"][0]
            day = datetime.fromisoformat(first["start_time"]).date()
            tracker.tracking_data["executions"].extend([dict(first, success=False)] * 99)
            tracker.complete_execution(tracker.start_execution()['execution_id'], success=False)
            self.assertEqual(len(tracker.tracking_data["executions"]), 100)
            self.assertEqual(daily_streak(Path(tracker.tracking_file), day), dict(days=1, today=True))

    def test_failure_preserves_successful_schedule(self):
        with TemporaryDirectory() as folder:
            tracker = Tracker(folder)
            run = tracker.start_execution()
            tracker.complete_execution(run['execution_id'], success=True)
            scheduled = tracker.get_next_run_time()
            run = tracker.start_execution()
            tracker.complete_execution(run['execution_id'], success=False)
            loaded = Tracker(folder)
            self.assertEqual(loaded.get_next_run_time(), scheduled)
            self.assertTrue(loaded.tracking_data['last_successful_execution']['success'])
            self.assertEqual(len(loaded.get_execution_history()), 2)

    def test_legacy_success_schedule_preserved(self):
        with TemporaryDirectory() as folder:
            tracker = Tracker(folder)
            tracker.tracking_data = {'last_execution': {'success': True, 'next_run_time':
                {'iso': '2026-12-01T12:00:00'}}}
            run = tracker.start_execution()
            tracker.complete_execution(run['execution_id'], success=False)
            self.assertEqual(Tracker(folder).get_next_run_time(), datetime(2026,12,1,12))

    def test_write_error_is_not_success(self):
        with TemporaryDirectory() as folder:
            tracker = Tracker(folder)
            run = tracker.start_execution()
            tracker._save_tracking_data = Mock(return_value=False)
            with self.assertRaises(OSError):
                tracker.complete_execution(run['execution_id'], success=True)
