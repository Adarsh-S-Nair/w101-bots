"""Read-only stats tests with anonymous, temporary records."""
from datetime import date
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from src.trivia_stats import daily_streak, last_week, load_attempts


def attempt(day, count, previous=0, success=True, **extra):
    return dict(start_time=f"2026-12-{day:02}T17:03:00", duration_seconds=81.5,
                success=success, execution_summary=dict(trivias_completed=count,
                previously_completed=previous, **extra))


class StatsTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name, "tracker.json")

    def load(self, rows):
        source = json.dumps({"executions": rows})
        self.path.write_text(source, encoding="utf-8")
        result = load_attempts(self.path)
        self.assertEqual(self.path.read_text(encoding="utf-8"), source)
        return result

    def test_resumes_and_week_boundaries_count_new_quizzes_once(self):
        runs, warning = self.load([attempt(7, 10), attempt(8, 4, success=False),
                                   attempt(14, 6, 4), attempt(15, 10), attempt(13, 5, mode="practice")])
        self.assertFalse(warning)
        self.assertEqual([r.started.day for r in runs], [15, 14, 8, 7])
        self.assertEqual(runs[1].outcome, "Completed")
        days, seconds = last_week(runs, date(2026, 12, 14))
        self.assertEqual(list(days.values()), [4, 0, 0, 0, 0, 0, 6])
        self.assertEqual(seconds, 163)

    def test_no_reward_and_sanitized_failure(self):
        runs, _ = self.load([attempt(12, 0, reward_unavailable=True),
                             attempt(13, 0, success=False, message="secret browser text"),
                             attempt(14, 1, success=False, message="Trivia reader stopped (window)")])
        self.assertEqual(runs[-1].outcome, "No reward")
        self.assertNotIn("secret", repr(runs))
        self.assertIn("focus", runs[0].detail)

    def test_streak_includes_resumes_once_and_allows_today_to_finish(self):
        self.load([attempt(9, 10), attempt(11, 10), attempt(12, 4, success=False),
                   attempt(12, 6, 4), attempt(12, 10), attempt(13, 5, success=False),
                   attempt(13, 10, mode="practice"), attempt(13, 0, reward_unavailable=True)])
        self.assertEqual(daily_streak(self.path, date(2026, 12, 12)), dict(days=2, today=True))
        self.assertEqual(daily_streak(self.path, date(2026, 12, 13)), dict(days=2, today=False))
        self.assertEqual(daily_streak(self.path, date(2026, 12, 14)), dict(days=0, today=False))

    def test_streak_crosses_new_year_and_ignores_bad_dates(self):
        self.path.write_text(json.dumps(dict(completed_days=["2025-12-31", None, "oops"], executions=[
            dict(attempt(1, 10), start_time="2026-01-01T19:00:00")])))
        self.assertEqual(daily_streak(self.path, date(2026, 1, 1)), dict(days=2, today=True))
        self.path.write_text("not history")
        self.assertIsNone(daily_streak(self.path))

    def test_unavailable_and_malformed_data(self):
        self.assertEqual(load_attempts(self.path), ([], ""))
        self.path.write_text("not json")
        self.assertTrue(load_attempts(self.path)[1])
        runs, warning = self.load([None, {}, attempt(12, 11), attempt(12, 6, 6),
                                   dict(attempt(8, 1), duration_seconds="nan"), attempt(9, 2)])
        self.assertTrue(warning)
        self.assertEqual(len(runs), 1)
