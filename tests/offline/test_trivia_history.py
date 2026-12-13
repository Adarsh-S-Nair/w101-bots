"""Use a temporary SQLite store and deterministic UTC instants."""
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
        self.quizzes = ["one", "two", "three"]
        self.now = 1800000000
        self.history = QuizHistory("fake-account", self.quizzes, self.path)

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
        reset = self.now + 120 + 22 * 3600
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
