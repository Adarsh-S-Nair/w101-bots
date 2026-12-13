"""Local, per-account quiz confirmations. Times are UTC Unix seconds."""
from contextlib import closing, contextmanager
from dataclasses import dataclass
import hashlib
import os
from pathlib import Path
import sqlite3
import time
from typing import FrozenSet, Optional

# Wizard101 staff estimate about 22 hours. This is not a server-provided timer.
RESET_HOURS = 22
RESET_SECONDS = RESET_HOURS * 3600
DAILY_LIMIT = 10


class HistoryError(Exception):
    """A local progress read or write failed."""


@dataclass(frozen=True)
class Recent:
    total: int = 0
    completed: FrozenSet[str] = frozenset()
    next_change: Optional[float] = None

    @property
    def full(self):
        return self.total > 0 and len(self.completed) >= self.total


def database_path():
    local = os.environ.get("LOCALAPPDATA")
    if not local:
        raise HistoryError("Local application storage is unavailable")
    return Path(local) / "W101 Bot Launcher" / "trivia.sqlite3"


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
            if total and len(batch) >= total and now < latest + RESET_SECONDS:
                return Recent(total, frozenset(batch), latest + RESET_SECONDS)
            valid = {k: t for k, t in active.items() if t > now - RESET_SECONDS}
            if any(t <= now - RESET_SECONDS for t in rows.values()):
                db.execute("DELETE FROM quizzes WHERE profile = ? AND completed_at <= ?",
                           (self.profile, now - RESET_SECONDS))
            due = min(valid.values()) + RESET_SECONDS if valid else None
            return Recent(total, frozenset(valid), due)

    def record(self, quiz, now=None):
        if quiz not in self.plan:
            raise ValueError("Unknown quiz")
        now = time.time() if now is None else now
        with self._database() as db:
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
