"""Local, per-account quiz confirmations. Times are UTC Unix seconds."""
from contextlib import closing, contextmanager
from dataclasses import dataclass
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import time
from typing import FrozenSet, Optional

# Local estimate from player reports. The site can award repeats before 22 hours.
RESET_HOURS = 20
RESET_SECONDS = RESET_HOURS * 3600
DAILY_LIMIT = 10
TRACKER_PATH = Path(__file__).resolve().parents[1] / "bot_tracking/trivia_execution.json"


class HistoryError(Exception):
    """A local progress read or write failed."""


@dataclass(frozen=True)
class Recent:
    total: int = 0
    completed: FrozenSet[str] = frozenset()
    next_change: Optional[float] = None
    elapsed_seconds: float = 0.0
    last_reward_seconds: float = 0.0
    last_practice_seconds: float = 0.0

    @property
    def full(self):
        return self.total > 0 and len(self.completed) >= self.total


def database_path():
    local = os.environ.get("LOCALAPPDATA")
    if not local:
        raise HistoryError("Local application storage is unavailable")
    return Path(local) / "W101 Bot Launcher" / "trivia.sqlite3"


def _previous_attempts(confirmations):
    """Older tracker files have no account key. Require a matching quiz AND time."""
    try:
        data = json.loads(TRACKER_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return
    if not isinstance(data, dict) or not isinstance(data.get("executions"), list):
        return
    for run in data["executions"]:
        try:
            names = run["execution_summary"]["completed_trivias_list"]
            start = datetime.fromisoformat(run["start_time"]).timestamp()
            end = datetime.fromisoformat(run["end_time"]).timestamp()
            seconds = float(run["duration_seconds"])
            key = run["execution_id"]
            if not isinstance(key, str) or not isinstance(names, list) or not 0 < seconds <= RESET_SECONDS:
                continue
            matches = [t for quiz, t in confirmations.items() if quiz in names and start <= t <= end]
            if matches:
                yield key, max(matches), seconds
        except (KeyError, TypeError, ValueError, OverflowError, OSError):
            continue


class QuizHistory:
    def __init__(self, username, quizzes, path=None):
        self.profile = hashlib.sha256(username.strip().casefold().encode("utf-8")).hexdigest()
        self.plan = frozenset(quizzes)
        self.path = path or database_path()

    @contextmanager
    def _database(self):
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with closing(sqlite3.connect(self.path, timeout=2)) as db, db:
                db.execute("""CREATE TABLE IF NOT EXISTS quizzes (
                    profile TEXT NOT NULL, quiz TEXT NOT NULL, completed_at REAL NOT NULL,
                    PRIMARY KEY (profile, quiz))""")
                db.execute("""CREATE TABLE IF NOT EXISTS attempts (
                    profile TEXT NOT NULL, execution_id TEXT NOT NULL,
                    confirmed_at REAL NOT NULL, seconds REAL NOT NULL,
                    PRIMARY KEY (profile, execution_id))""")
                db.execute("""CREATE TABLE IF NOT EXISTS last_runs (
                    profile TEXT NOT NULL, mode TEXT NOT NULL, finished_at REAL NOT NULL,
                    seconds REAL NOT NULL, PRIMARY KEY (profile, mode))""")
                yield db
        except (OSError, sqlite3.Error):
            raise HistoryError("Could not access local quiz history") from None

    def recent(self, now=None):
        now = time.time() if now is None else now
        with self._database() as db:
            rows = dict(db.execute("SELECT quiz, completed_at FROM quizzes WHERE profile = ?",
                                   (self.profile,)))
            total = min(DAILY_LIMIT, len(self.plan))
            active = {k: t for k, t in rows.items() if k in self.plan and t <= now}
            # A completed batch stays together until its last quiz is due.
            # During a partial run each confirmation expires independently.
            latest = max(active.values(), default=0)
            batch = {k for k, t in active.items() if t > latest - RESET_SECONDS}
            complete = total and len(batch) >= total
            full = complete and now < latest + RESET_SECONDS
            cutoff = (latest if full else now) - RESET_SECONDS
            valid = {k: t for k, t in active.items() if t > cutoff}
            attempts = db.execute("SELECT confirmed_at, seconds FROM attempts WHERE profile = ?",
                                  (self.profile,)).fetchall()
            if not attempts and valid:
                for key, stamp, seconds in _previous_attempts(valid):
                    if db.execute("INSERT OR IGNORE INTO attempts VALUES (?, ?, ?, ?)",
                                  (self.profile, key, stamp, seconds)).rowcount:
                        attempts.append((stamp, seconds))
            # Preserve completed batches from older versions before cooldown
            # expiry removes the individual quiz timestamps and checkpoints.
            if complete:
                stamps = {active[name] for name in batch}
                seconds = sum(duration for stamp, duration in attempts if stamp in stamps)
                if seconds > 0:
                    self._save_run(db, "reward", latest, seconds)
            times = dict(db.execute("SELECT mode, seconds FROM last_runs WHERE profile = ?",
                                    (self.profile,)))
            if any(t <= cutoff for t in rows.values()):
                db.execute("DELETE FROM quizzes WHERE profile = ? AND completed_at <= ?",
                           (self.profile, cutoff))
            db.execute("DELETE FROM attempts WHERE profile = ? AND confirmed_at <= ?",
                       (self.profile, cutoff))
            due = (latest if full else min(valid.values())) + RESET_SECONDS if valid else None
            elapsed = sum(seconds for stamp, seconds in attempts if stamp in valid.values())
            return Recent(total, frozenset(valid), due, elapsed,
                          times.get("reward", 0), times.get("practice", 0))

    def _save_run(self, db, mode, finished, seconds):
        db.execute("""INSERT INTO last_runs VALUES (?, ?, ?, ?)
            ON CONFLICT(profile, mode) DO UPDATE SET
                seconds = excluded.seconds, finished_at = excluded.finished_at
            WHERE excluded.finished_at > last_runs.finished_at OR
                (excluded.finished_at = last_runs.finished_at AND excluded.seconds > last_runs.seconds)""",
                   (self.profile, mode, finished, seconds))

    def record_practice(self, seconds):
        """A full practice result has no effect on confirmations or eligibility."""
        with self._database() as db:
            self._save_run(db, "practice", time.time(), seconds)

    def record_time(self, execution_id, seconds):
        """Checkpoint this attempt against its latest confirmation, including on retries."""
        with self._database() as db:
            db.execute("""INSERT OR REPLACE INTO attempts
                SELECT profile, ?, completed_at, ? FROM quizzes WHERE profile = ?
                ORDER BY completed_at DESC LIMIT 1""", (execution_id, seconds, self.profile))

    def record(self, quiz, now=None, *, replace_batch_due=None):
        if quiz not in self.plan:
            raise ValueError("Unknown quiz")
        now = time.time() if now is None else now
        with self._database() as db:
            if replace_batch_due is not None:
                # Only a confirmed new reward may supersede the completed batch.
                # recent() archived its total before the worker started the quiz.
                db.execute("BEGIN IMMEDIATE")
                rows = db.execute("SELECT quiz, completed_at FROM quizzes WHERE profile = ?",
                                  (self.profile,))
                stamps = [stamp for name, stamp in rows if name in self.plan]
                latest = max(stamps, default=0)
                batch_size = sum(t > latest - RESET_SECONDS for t in stamps)
                if (latest + RESET_SECONDS != replace_batch_due
                        or batch_size < min(DAILY_LIMIT, len(self.plan))):
                    raise HistoryError("Completed batch changed while checking rewards")
                db.execute("DELETE FROM attempts WHERE profile = ?", (self.profile,))
                db.execute("DELETE FROM quizzes WHERE profile = ?", (self.profile,))
            # A repeated confirmation cannot extend an existing cooldown.
            db.execute("""INSERT INTO quizzes VALUES (?, ?, ?)
                ON CONFLICT(profile, quiz) DO UPDATE SET completed_at = excluded.completed_at
                WHERE quizzes.completed_at <= ?""",
                       (self.profile, quiz, now, now - RESET_SECONDS))


def launcher_recent():
    """Look up the selected profile only when there is local progress to display."""
    path = database_path()
    if not path.exists():
        return Recent()
    from src.account import account_name
    from src.launcher import ROOT
    import yaml
    username = account_name()
    if username is None:
        username = os.getenv("WIZARD101_USERNAME")
        if username is None and (ROOT / ".env").is_file():
            from dotenv import get_key
            username = get_key(str(ROOT / ".env"), "WIZARD101_USERNAME")
    if not username:
        return Recent()
    with (ROOT / "config/trivia_database.yaml").open(encoding="utf-8") as file:
        quizzes = yaml.safe_load(file)["trivias"]
    return QuizHistory(username, quizzes, path).recent()
