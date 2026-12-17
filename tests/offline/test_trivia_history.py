"""Use a temporary SQLite store and deterministic UTC instants."""
from datetime import datetime
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from src.trivia_history import HistoryError, QuizHistory, RESET_SECONDS, launcher_recent


class HistoryTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name, "quiz.sqlite3")
        self.tracker = Path(tmp.name, "trivia_execution.json")
        tracker_path = patch("src.trivia_history.TRACKER_PATH", self.tracker)
        tracker_path.start()
        self.addCleanup(tracker_path.stop)
        self.quizzes = ["one", "two", "three"]
        self.now = 1800000000
        self.history = QuizHistory("fake-account", self.quizzes, self.path)

    def test_backfill_old_run_once_using_quiz_and_time_then_resume(self):
        def attempt(key, start, names):
            return dict(execution_id=key, success=False, duration_seconds=396.166,
                        start_time=datetime.fromtimestamp(start).isoformat(),
                        end_time=datetime.fromtimestamp(start + 396.166).isoformat(),
                        execution_summary=dict(completed_trivias_list=names))

        # Simulate a pre-timer database and a mixed tracker with a failed run.
        with sqlite3.connect(self.path) as db:
            db.execute("CREATE TABLE quizzes (profile TEXT, quiz TEXT, completed_at REAL, "
                       "PRIMARY KEY (profile, quiz))")
            db.execute("INSERT INTO quizzes VALUES (?, 'one', ?)", (self.history.profile, self.now))
        match = attempt("first", self.now - 120, ["one"])
        self.tracker.write_text(json.dumps({"executions": [
            None, {}, attempt("past", self.now - 1000, ["one"]),
            attempt("other", self.now - 120, ["two"]), match, match]}))
        self.assertEqual(self.history.recent(self.now).elapsed_seconds, 396.166)
        self.tracker.unlink()
        resumed = QuizHistory("FAKE-ACCOUNT", self.quizzes, self.path)
        self.assertEqual(resumed.recent(self.now + 1800).elapsed_seconds, 396.166)
        resumed.record_time("retry", 14)
        resumed.record("two", self.now + 2400)
        resumed.record_time("second", 60)
        resumed.record_time("second", 65)
        self.assertAlmostEqual(resumed.recent(self.now + 2500).elapsed_seconds, 475.166)
        self.assertEqual(resumed.recent(self.now + RESET_SECONDS).elapsed_seconds, 65)

    def test_time_stays_with_account_and_full_batch_until_reset(self):
        self.history.record_time("no-confirmations", 15)
        for i, name in enumerate(self.quizzes):
            self.history.record(name, self.now + 60 * i)
            self.history.record_time(str(i), 60)
        other = QuizHistory("other", self.quizzes, self.path)
        other.record("one", self.now)
        self.assertEqual(other.recent(self.now).elapsed_seconds, 0)
        reset = self.now + 120 + RESET_SECONDS
        self.assertEqual(self.history.recent(reset - 1).elapsed_seconds, 180)
        self.assertEqual(self.history.recent(reset).elapsed_seconds, 0)
        self.history.record("one", reset)
        self.assertEqual(self.history.recent(reset).elapsed_seconds, 0)
        with sqlite3.connect(self.path) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM attempts").fetchone()[0], 0)

    def test_practice_is_separate_from_reward_time_even_across_reset(self):
        for i, name in enumerate(self.quizzes):
            self.history.record(name, self.now+i)
            self.history.record_time(str(i), (400, 300, 243)[i])
        before = self.history.recent(self.now+10)
        self.assertEqual(before.elapsed_seconds, 943)
        self.history.record_practice(544)
        after = self.history.recent(self.now+15)
        self.assertEqual(after.completed, before.completed)
        self.assertEqual(after.next_change, before.next_change)
        self.assertEqual(after.elapsed_seconds, before.elapsed_seconds)
        self.assertEqual(after.last_practice_seconds, 544)
        expired = self.history.recent(after.next_change)
        self.assertFalse(expired.full)
        self.assertEqual(expired.elapsed_seconds, 0)
        self.assertEqual(expired.last_reward_seconds, 943)
        self.assertEqual(expired.last_practice_seconds, 544)
        other = QuizHistory("other", self.quizzes, self.path).recent(self.now)
        self.assertEqual((other.last_reward_seconds, other.last_practice_seconds), (0, 0))

    def test_existing_reward_run_archived_on_first_read_after_reset(self):
        for i, name in enumerate(self.quizzes):
            self.history.record(name, self.now+i)
        self.history.record_time("one", 943)
        recent = self.history.recent(self.now+RESET_SECONDS+5)
        self.assertEqual(recent.last_reward_seconds, 943)
        self.assertFalse(recent.completed)

    def test_early_confirmed_reward_starts_a_fresh_resumable_batch(self):
        for i, name in enumerate(self.quizzes):
            self.history.record(name, self.now+i)
        self.history.record_time("first", 943)
        before = self.history.recent(self.now+5)
        other = QuizHistory("other", self.quizzes, self.path)
        other.record("one", self.now)
        self.history.record("two", self.now+60, replace_batch_due=before.next_change)
        self.history.record_time("second", 30)
        new = self.history.recent(self.now+61)
        self.assertEqual(new.completed, {"two"})
        self.assertEqual(new.elapsed_seconds, 30)
        self.assertEqual(new.last_reward_seconds, 943)
        self.assertEqual(new.next_change, self.now + 60 + RESET_SECONDS)
        self.assertEqual(other.recent(self.now+61).completed, {"one"})
        with self.assertRaises(HistoryError):
            self.history.record("one", self.now+62, replace_batch_due=before.next_change)
        self.assertEqual(self.history.recent(self.now+63), new)

    def test_damaged_legacy_tracker_preserves_confirmations(self):
        self.tracker.write_text("incomplete")
        self.history.record("one", self.now)
        recent = self.history.recent(self.now)
        self.assertEqual(recent.completed, {"one"})
        self.assertEqual(recent.elapsed_seconds, 0)

    def test_resume_after_restart_and_expire_individually(self):
        self.history.record("one", self.now)
        self.history.record("two", self.now + 60)
        self.history.record("two", self.now + 100)
        loaded = QuizHistory("FAKE-ACCOUNT", self.quizzes, self.path)
        partial = loaded.recent(self.now + 120)
        self.assertEqual(partial.completed, {"one", "two"})
        self.assertFalse(partial.full)
        self.assertEqual(partial.next_change, self.now + RESET_SECONDS)
        self.assertEqual(loaded.recent(partial.next_change).completed, {"two"})
        self.assertFalse(loaded.recent(partial.next_change + 60).completed)
        self.assertNotIn(b"fake-account", self.path.read_bytes())

    def test_full_batch_clears_together_at_last_confirmation_plus_interval(self):
        for i, name in enumerate(self.quizzes):
            self.history.record(name, self.now + i * 60)
        reset = self.now + 120 + 20 * 3600
        recent = self.history.recent(reset - 1)
        self.assertTrue(recent.full)
        self.assertEqual(recent.next_change, reset)
        self.assertEqual(self.history.recent(reset).completed, set())
        with sqlite3.connect(self.path) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM quizzes").fetchone()[0], 0)

    def test_account_switch_and_unknown_quiz(self):
        self.history.record("one", self.now)
        other = QuizHistory("different", self.quizzes, self.path)
        self.assertFalse(other.recent(self.now).completed)
        with self.assertRaises(ValueError):
            self.history.record("unknown", self.now)
        self.assertEqual(self.history.recent(self.now).completed, {"one"})

    def test_reusing_same_quiz_after_reset(self):
        self.history.record("one", self.now)
        self.history.record("one", self.now + RESET_SECONDS)
        recent = self.history.recent(self.now + RESET_SECONDS)
        self.assertEqual(recent.completed, {"one"})
        self.assertEqual(recent.next_change, self.now + 2 * RESET_SECONDS)

    def test_launcher_reads_the_worker_store_with_a_fake_account(self):
        quiz = "austin_texas"
        QuizHistory("fake-account", [quiz], self.path).record(quiz, self.now)
        with patch("src.trivia_history.database_path", return_value=self.path), \
                patch("src.account.account_name", return_value="fake-account") as name, \
                patch("src.trivia_history.time.time", return_value=self.now + 60):
            self.assertEqual(launcher_recent().completed, {quiz})
            name.return_value = "other"
            self.assertFalse(launcher_recent().completed)

    def test_corrupt_history_is_not_treated_as_an_empty_batch(self):
        self.path.write_bytes(b"invalid history")
        with self.assertRaises(HistoryError):
            self.history.recent()

    def test_ten_quizzes_cap_for_larger_plans(self):
        range_names = [str(i) for i in range(11)]
        history = QuizHistory("test", range_names, self.path)
        for name in range_names[:10]:
            history.record(name, self.now)
        recent = history.recent(self.now + 1)
        self.assertEqual(recent.total, 10)
        self.assertTrue(recent.full)
