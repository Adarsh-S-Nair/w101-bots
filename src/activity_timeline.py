"""Build the Home timeline from local reports and bounded task summaries."""
from collections import Counter, deque
from datetime import datetime
import json
import re
import time

from src.energy import CARE_COSTS
from src.mega_snacks import SNACK_XP
from src.trivia_stats import load_attempts

LIMIT = 100
SPELLS = {"garden.water": ("Downpour", CARE_COSTS["Water"]),
          "garden.music": ("Flute Ensemble", CARE_COSTS["Music"]),
          "garden.pests": ("Gusty Winds", CARE_COSTS["Pests"])}
AIM_FAILURES = {"garden.aim_changed", "garden.aim_unverified", "garden.aim_off_center"}
PET_TASKS = {"train": "Pet training", "scan": "Pet scan", "kiosk": "Kiosk search"}
SNACKS = tuple(SNACK_XP)
INVALID = (ValueError, TypeError, KeyError, AttributeError, OverflowError, OSError)


def _stamp(row):
    return datetime.fromisoformat(row["time"]).timestamp()


def _rows(path):
    try:
        with path.open(encoding="utf-8") as source:
            for line in source:
                try:
                    row = json.loads(line)
                    if isinstance(row, dict):
                        yield row
                except ValueError:
                    continue
    except (OSError, UnicodeError):
        return


def _entry(bot, title, end, status, summary, details, duration=0):
    return dict(id=f"{title}-{round(end*1000)}", bot=bot, title=title, at=int(end*1000),
                status=status, summary=summary, details=details, seconds=max(0, round(duration)))


def _pet(path, task):
    # Only use typed results. Intermediate steps include arbitrary worker messages.
    rows = list(_rows(path))
    if not rows or rows[0].get("event") != "start":
        return
    finish = next((r for r in reversed(rows) if r.get("event") == "finish"), None)
    if not finish:
        return
    status = {"success": "Done", "warning": "Check", "error": "Failed"}[finish["level"]]
    title, detail = finish["title"], finish["detail"]
    if "stopped" in title.lower():
        status = "Stopped"
    summary, details = title[:90], [detail[:240]]
    end = finish
    if task == "train":
        feeds = [r for r in rows if r.get("event") == "feed_verified"]
        snacks = Counter(r.get("snack") for r in feeds)
        if title.startswith("Trained ") and status == "Done":
            summary, details = detail[:110], [title[:90]]
        if feeds:
            counts = [f"{snacks[s]} × {s}" for s in SNACKS if snacks[s]]
            if counts:
                details.append(" · ".join(counts))
            details.append(f"Last verified XP · {int(feeds[-1]['xp']):,}")
        if rows[-1].get("event") == "save_exit.end":
            end = rows[-1]
            closed = end.get("closed") is True
            details.append("Saved and exited Wizard101" if closed else "Save & Exit did not finish")
            if not closed:
                status = "Check"
    return _entry("Pets", PET_TASKS[task], _stamp(end), status, summary, details,
                  _stamp(end)-_stamp(rows[0]))


def _garden(rows):
    start, end = rows[0], rows[-1]
    if start["code"] != "run.start" or end["code"] != "run.end":
        return
    result = end["status"]
    status = {"Completed": "Done", "Stopped": "Stopped"}.get(result, "Check")
    if result.startswith("Failed") or result in ("Launch failed", "Storage unavailable"):
        status = "Failed"
    aim_failed = any(r["code"] in AIM_FAILURES for r in rows)
    details = ["Scheduled visit" if start.get("automatic") else "Manual visit"]
    selected = scan = error = harvest = None
    casts = []
    for row in rows:
        code = row["code"]
        if code in SPELLS:
            selected = SPELLS[code]
        elif code == "garden.cast" and selected:
            casts.append(selected)
            selected = None
        elif code == "scan.result":
            scan = row
        elif code in ("garden.mature_attempts", "garden.elder_pass", "garden.harvested"):
            count = re.search(r"(\d+) X presses", row["title"])
            if count:
                kind = "Mature" if code == "garden.mature_attempts" else "Elder"
                harvest = f"{kind} harvest · {count[1]} attempts"
        elif row.get("level") == "error" and not error and code not in ("garden.care_failed", "bot.error"):
            error = row["title"]
    if casts:
        details.append("Cast attempts · " + ", ".join(name for name, _ in casts))
        details.append(f"Estimated energy · {sum(price for _, price in casts)}")
    if harvest:
        details.append(harvest)
    if scan:
        stage = scan.get("stage") or "Stage unknown"
        if scan.get("progress") is not None:
            stage += f" {int(scan['progress'])}%"
        clear = scan.get("needs") == ["None currently"] and scan.get("pests") == "None currently"
        details.append(f"{stage} · " + ("No needs or pests detected" if clear else "Check plant status"))
        if not clear and status == "Done":
            status = "Check"
    elif status == "Done":
        status = "Check"
        details.append("No fresh plant scan")
    if status in ("Stopped", "Failed"):
        summary = error or ("Visit stopped" if status == "Stopped" else "Visit failed")
        if selected and aim_failed:
            summary = f"{selected[0]} · Couldn’t verify aim"
        if not error and status == "Failed":
            last = next((r for r in reversed(rows) if r.get("level") == "info" and r.get("title")), None)
            if last:
                details.append("Last step · " + last["title"][:100])
        if selected:
            details.append(f"Stopped before casting {selected[0]}")
    elif result != "Completed":
        summary = harvest or result[:100]
    else:
        summary = harvest or (details[-1] if scan else "No fresh plant scan")
    item = _entry("Gardening", "Gardening", _stamp(end), status, summary, details, end.get("elapsed_s", 0))
    if status == "Failed" and aim_failed:
        item["aimFailure"] = True
    return item


def _gardens(folder):
    pending = {}
    for path in sorted(folder.glob("????-??-??.jsonl"))[-14:]:
        for row in _rows(path):
            run = row.get("run")
            if not isinstance(run, str) or not isinstance(row.get("code"), str):
                continue
            pending.setdefault(run, []).append(row)
            if row["code"] == "run.end":
                try:
                    item = _garden(pending.pop(run))
                    if item:
                        yield item
                except INVALID:
                    continue


def _archive(folder):
    for item in _rows(folder / "activity.jsonl"):
        if (item.get("bot") in ("Pets", "Farming", "Questing", "Home", "Gear")
                and all(isinstance(item.get(k), str) for k in ("id", "title", "status", "summary"))
                and type(item.get("at")) is int and type(item.get("seconds")) is int
                and isinstance(item.get("details"), list) and all(isinstance(d, str) for d in item["details"])):
            # Legacy quest runs shared the Farming page. Keep actual battle history intact.
            if item["bot"] == "Farming" and item["title"] == "Questing":
                item = dict(item, bot="Questing")
            yield item


def remember(folder, item):
    """Retain only bounded summaries for tasks without durable history."""
    if not folder or not item:
        return
    try:
        entries = deque(_archive(folder), maxlen=LIMIT)
        entries.append(item)
        tmp = folder / "activity.tmp"
        tmp.write_text("".join(json.dumps(r) + "\n" for r in entries), encoding="utf-8")
        tmp.replace(folder / "activity.jsonl")
    except OSError:
        pass


def archive_pet(path):
    """Preserve the previous result before the next scan replaces its report."""
    try:
        task = path.stem.removeprefix("pet-").removesuffix("-latest")
        remember(path.parent, _pet(path, task))
    except INVALID:
        pass


def record_task(folder, bot, title, status, summary):
    remember(folder, _entry(bot, title, time.time(), status, summary, []))


def preview_path(folder, item):
    # The last-care crop is overwritten. Never show it for an earlier failure.
    path = folder / "gardening/probes/last-care/unverified-ring.png"
    try:
        info = path.stat()
        if (item.get("aimFailure") and item["bot"] == "Gardening" and info.st_size <= 12_000_000
                and 0 <= item["at"] - info.st_mtime * 1000 < 5000):
            return path
    except OSError:
        pass


def load_timeline(folder):
    if not folder:
        return []
    items = list(_archive(folder))
    for task in PET_TASKS:
        try:
            pet = _pet(folder / f"pet-{task}-latest.jsonl", task)
            if pet:
                items.append(pet)
        except INVALID:
            continue
    for item in _gardens(folder / "gardening"):
        if item.get("aimFailure"):
            item["preview"] = bool(preview_path(folder, item))
        items.append(item)
    for run in load_attempts()[0]:
        try:
            status = {"Completed": "Done", "Finished": "Done", "Failed": "Failed",
                      "Stopped": "Stopped"}.get(run.outcome, "Check")
            items.append(_entry("Trivia", "Trivia", run.started.timestamp()+run.seconds, status,
                                f"{run.quizzes} {'quiz' if run.quizzes == 1 else 'quizzes'} completed",
                                [run.detail], run.seconds))
        except INVALID:
            continue
    unique = {row["id"]: row for row in items}
    return sorted(unique.values(), key=lambda r: r["at"], reverse=True)[:LIMIT]
