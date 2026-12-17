"""Read only the fields needed for PC-wide trivia history. Never display raw logs."""
from dataclasses import dataclass
from datetime import datetime, timedelta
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
    runs = []
    warning = ""
    for row in data["executions"][-100:]:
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
