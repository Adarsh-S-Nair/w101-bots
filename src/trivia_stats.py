"""Read only the fields needed for PC-wide trivia history. Never display raw logs."""
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from functools import lru_cache
import json
import math
import re

from src.launcher_activity import parse_event
from src.trivia_history import DAILY_LIMIT, TRACKER_PATH


@dataclass(frozen=True)
class Attempt:
    started: datetime
    seconds: float
    quizzes: int
    previous: int
    outcome: str
    detail: str


def _outcome(success, summary, count, previous):
    if summary.get("reward_unavailable"):
        return "No reward", "The site asked you to come back later."
    if success:
        if not count:
            return "No change", "No new quizzes were recorded."
        if count + previous >= DAILY_LIMIT:
            return "Completed", "All ten quizzes finished."
        return "Finished", "The run finished with fewer than ten quizzes."
    message = summary.get("message")
    if isinstance(message, str):
        if re.fullmatch(r"Trivia reader stopped \([a-z]+\)", message):
            return "Failed", parse_event(message).detail
        if message.startswith("Reward flow not confirmed"):
            return "Failed", "The last reward could not be confirmed."
        if message.startswith("Unknown or ambiguous question"):
            return "Failed", "No unique match in the question database."
        if message.startswith("Trivia run interrupted"):
            return "Stopped", "The run was interrupted."
    return "Failed", "The run ended before completion."


def _count(value):
    if type(value) is not int or not 0 <= value <= DAILY_LIMIT:
        raise ValueError
    return value


def _attempts(rows):
    runs = []
    warning = ""
    for row in rows:
        try:
            summary = row["execution_summary"]
            if not isinstance(summary, dict) or type(row["success"]) is not bool:
                raise ValueError
            if summary.get("mode", "reward") != "reward":
                continue
            started = datetime.fromisoformat(row["start_time"])
            if started.tzinfo is not None:
                started = started.astimezone().replace(tzinfo=None)
            seconds = float(row["duration_seconds"])
            if not math.isfinite(seconds) or seconds < 0:
                raise ValueError
            count = _count(summary["trivias_completed"])
            previous = _count(summary.get("previously_completed", 0))
            if count + previous > DAILY_LIMIT:
                raise ValueError
            outcome, detail = _outcome(row["success"], summary, count, previous)
            runs.append(Attempt(started, seconds, count, previous, outcome, detail))
        except (ValueError, KeyError, TypeError, OverflowError, OSError):
            warning = "Some incomplete records were skipped."
    return sorted(runs, key=lambda r: r.started, reverse=True), warning


def completed_days(data):
    """Keep local reward dates even when retries push older runs out of History."""
    saved = data.get("completed_days")
    days = set()
    for value in saved if isinstance(saved, list) else ():
        try:
            days.add(date.fromisoformat(value))
        except (TypeError, ValueError):
            continue
    runs, _ = _attempts(data["executions"])
    days.update(r.started.date() for r in runs if r.outcome == "Completed")
    return days


def load_attempts(path=None):
    """Read the worker's finalised attempts without importing it or opening an account."""
    try:
        data = json.loads((path or TRACKER_PATH).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return [], ""
    except (ValueError, OSError):
        return [], "Couldn’t read the local run history."
    if not isinstance(data, dict) or not isinstance(data.get("executions"), list):
        return [], "Invalid local run history."
    return _attempts(data["executions"][-100:])


@lru_cache(maxsize=2)
def _reward_days(path, modified):
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not isinstance(data.get("executions"), list):
        raise ValueError
    return completed_days(data)


def daily_streak(path=None, today=None):
    """Today's batch can still be earned until local midnight."""
    path = path or TRACKER_PATH
    today = today or date.today()
    try:
        days = _reward_days(path, path.stat().st_mtime_ns)
    except FileNotFoundError:
        days = set()
    except (ValueError, OSError):
        return None
    earned = today in days
    day = today if earned else today - timedelta(days=1)
    count = 0
    while day in days:
        count += 1
        day -= timedelta(days=1)
    return dict(days=count, today=earned)


def last_week(runs, today):
    """Assign each attempt to its local start date, including any partial results."""
    days = {today - timedelta(days=i): 0 for i in range(6, -1, -1)}
    seconds = 0.0
    for run in runs:
        day = run.started.date()
        if day in days:
            days[day] += run.quizzes
            seconds += run.seconds
    return days, seconds
