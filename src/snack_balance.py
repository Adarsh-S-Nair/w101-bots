"""Verified mega snack stock and Gardening estimates. Never part of a training budget."""
from dataclasses import replace
from datetime import date, timedelta
from functools import lru_cache
import json
import re
import time

from src.activity_timeline import INVALID, SNACKS, _archive, _rows, _stamp
from src.garden_status import STAGES, growth_estimate

DAY = 86400
WINDOW = 14 * DAY
HISTORY = "snack-history.jsonl"
INVENTORY = "mega-snacks.json"
FEED = re.compile(r"(\d{1,4}) × (?:" + "|".join(map(re.escape, SNACKS)) + ")")


def snack_report(path):
    """Last tray, adjusted only for a matching confirmed feed, never extrapolated."""
    result = None
    for row in _rows(path):
        if row.get("event") == "step" and str(row.get("message")).startswith("Mega snacks "):
            line = row["message"]
            matches = [re.search(re.escape(name) + r" (\d{1,3})\b", line) for name in SNACKS]
            if all(matches):
                ordered = sorted(zip(SNACKS, matches), key=lambda pair: pair[1].start())
                result = dict(counts={name: int(m[1]) for name, m in ordered},
                              when=row.get("time"), verified=False)
            else:
                result = None
        elif result and row.get("event") == "feed_verified" and not result["verified"]:
            name = row.get("snack")
            if name in SNACKS and result["counts"][name] > 0:
                result["counts"][name] -= 1
                result["verified"] = True
                result["when"] = row.get("time")
    return result


def _batches(folder):
    # Import only the exact count line the old timeline wrote for verified feeds.
    batches = {}
    for item in _archive(folder):
        if item["bot"] != "Pets" or item["title"] != "Pet training":
            continue
        for line in item["details"]:
            parts = [FEED.fullmatch(s) for s in line.split(" · ")]
            if all(parts):
                end = item["at"] // 1000
                batches[end] = dict(end=end, start=end - item["seconds"], used=sum(int(m[1]) for m in parts))
                break
    for item in _rows(folder / HISTORY):
        if (all(type(item.get(k)) is int for k in ("start", "end", "used"))
                and 0 < item["start"] <= item["end"] and 0 <= item["used"] <= 9999
                and (item.get("stock") is None or type(item["stock"]) is int)):
            batches[item["end"]] = item
    path = folder / "pet-train-latest.jsonl"
    rows = list(_rows(path))
    if rows and rows[0].get("event") == "start":
        try:
            used = sum(r.get("event") == "feed_verified" and r.get("snack") in SNACKS for r in rows)
            tray = snack_report(path)
            if used or tray:
                end = int(_stamp(rows[-1]))
                batches[end] = dict(start=int(_stamp(rows[0])), end=end, used=used,
                                    stock=sum(tray["counts"].values()) if tray and tray["verified"] else None,
                                    pending=bool(tray and not tray["verified"]))
                if tray and tray["verified"]:
                    batches[end]["counts"] = tray["counts"]
                    batches[end]["checked"] = _stamp(dict(time=tray["when"]))
        except INVALID:
            pass
    return sorted(batches.values(), key=lambda b: b["end"])


def archive_training(folder):
    """Keep feed totals even when the next run replaces the report and Activity rolls over."""
    try:
        now = time.time()
        batches = [b for b in _batches(folder) if b["end"] <= now]
        if not batches:
            return
        # A single older timestamp establishes coverage even after a training break.
        recent = [b for b in batches if b["end"] >= now - WINDOW]
        if len(recent) < len(batches):
            recent.insert(0, dict(start=batches[0]["start"], end=batches[0]["start"], used=0))
        tmp = folder / "snack-history.tmp"
        tmp.write_text("".join(json.dumps(b) + "\n" for b in recent), encoding="utf-8")
        tmp.replace(folder / HISTORY)
    except INVALID:
        pass  # Optional history must never block a run.


def _harvest_runs(folder, now, since=0):
    """Manual passes also log a total after the stops."""
    runs = {}
    today = date.fromtimestamp(now)
    earliest = max(now - WINDOW, since)
    for offset in range(15):
        day = today - timedelta(days=offset)
        if day < date.fromtimestamp(earliest):
            break
        path = folder / "gardening" / f"{day}.jsonl"
        for row in _rows(path):
            code, run = row.get("code"), row.get("run")
            if code not in ("garden.elder_stop", "garden.elder_pass", "garden.harvested") or not isinstance(run, str):
                continue
            match = re.search(r"\b(\d{1,3}) X presses$", str(row.get("title")))
            if not match:
                continue
            try:
                at = _stamp(row)
            except INVALID:
                continue
            if earliest <= at <= now:
                event = runs.setdefault(run, dict(at=at, stops=0))
                event["at"] = max(at, event["at"])
                if code != "garden.elder_stop":
                    event["total"] = int(match[1])
                else:
                    event["stops"] += int(match[1])
    for event in runs.values():
        count = event.get("total", event["stops"])
        if count:
            yield event["at"], count


def _harvests(folder, plants, now):
    """Group retries on one plot."""
    crops = []
    for at, count in sorted(_harvest_runs(folder, now)):
        if crops and at - crops[-1][0] < DAY:
            at, previous = crops.pop()
            count += previous
        crops.append((at, min(plants, count)))
    return crops


def _valid_counts(counts):
    return (isinstance(counts, dict) and set(counts) == set(SNACKS)
            and all(type(n) is int and 0 <= n <= 999 for n in counts.values()))


def save_inventory(folder, counts, source):
    """Replace the entire inventory only after a verified observation."""
    if source not in ("training", "harvest") or not _valid_counts(counts):
        return False
    try:
        path = folder / INVENTORY
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(dict(at=time.time(), counts=counts, source=source)), encoding="utf-8")
        tmp.replace(path)
        return True
    except OSError:
        return False


def snack_inventory(folder):
    """Keep the last known total visible even when a newer check is needed."""
    if not folder:
        return None
    now = int(time.time())
    today = date.fromtimestamp(now)
    paths = (folder / "pet-train-latest.jsonl", folder / HISTORY, folder / INVENTORY,
             folder / "gardening" / f"{today}.jsonl")
    try:
        revisions = tuple(p.stat().st_mtime_ns if p.exists() else None for p in paths)
        return _inventory(folder, now // 60, revisions)
    except INVALID:
        return None


@lru_cache(maxsize=4)
def _inventory(folder, minute, revisions):
    now = time.time()
    saved = next(_rows(folder / INVENTORY), {})
    if (not _valid_counts(saved.get("counts")) or saved.get("source") not in ("training", "harvest")
            or type(saved.get("at")) not in (int, float) or not 0 < saved["at"] <= now):
        saved = {}
    batches = [b for b in _batches(folder) if b["end"] <= now
               and (b["used"] or b.get("stock") is not None or b.get("pending"))]
    # Older installations keep the last verified tray in the training report.
    for batch in reversed(batches):
        checked = batch.get("checked", batch["end"])
        if (_valid_counts(batch.get("counts")) and type(checked) in (int, float)
                and saved.get("at", 0) < checked <= now):
            saved = dict(at=checked, counts=batch["counts"], source="training")
            break
    if not saved:
        return None
    at = saved["at"]
    stale = (at < now - WINDOW or bool(batches and batches[-1]["end"] > at and not batches[-1].get("counts"))
             or any(_harvest_runs(folder, now, since=at)))
    return dict(counts=saved["counts"], total=sum(saved["counts"].values()), at=at,
                source=saved["source"], stale=stale)


def last_verified_counts(folder):
    inventory = snack_inventory(folder)
    if inventory and not inventory["stale"] and min(inventory["counts"].values()) > 0:
        return inventory["counts"]


def snack_balance(folder, plants, reading):
    if folder:
        inventory = snack_inventory(folder)
        checked = (inventory["at"], inventory["total"]) if inventory else None
        return _balance(folder, plants, reading, int(time.time()) // 60, checked)


@lru_cache(maxsize=4)
def _balance(folder, plants, reading, minute, checked):
    now = time.time()
    batches = [b for b in _batches(folder) if 0 < b["start"] <= b["end"] <= now]
    recent = [b for b in batches if b["end"] >= now - WINDOW]
    days = min(WINDOW, now - batches[0]["start"]) / DAY if batches else 0
    used = sum(b["used"] for b in recent)
    trays = [b for b in recent if b.get("stock") is not None]
    if checked:
        # The latest check can be a book scan with no corresponding feed.
        at, total = checked
        trays = [b for b in trays if b["end"] < int(at)]
        trays.append(dict(end=at, stock=total))
    crops = _harvests(folder, plants, now)
    cycle = None
    if reading and reading.stage in STAGES and reading.condition not in ("Dead", "Wilting"):
        try:
            cycle = growth_estimate(replace(reading, stage="Seedling", progress=0)).cycle_hours / 24
        except INVALID:
            pass
    # Average complete Elder-to-Elder intervals, excluding the opening harvest.
    # If a harvest is late, include the extra idle time in the rate.
    if len(crops) >= 2:
        span = (crops[-1][0] - crops[0][0]) / DAY
        cycle = span / (len(crops) - 1)
        span += max(0, (now - crops[-1][0]) / DAY - cycle)
        produced = sum(count for _, count in crops[1:]) / span
    else:
        produced = plants / cycle if cycle else None
    return dict(days=days, used=used, spent=used / days if days >= 1 else None,
                produced=produced, cycle=cycle, plants=plants, harvests=len(crops),
                stock=trays[-1]["stock"] if trays else None, stockAt=trays[-1]["end"] if trays else None,
                change=trays[-1]["stock"] - trays[0]["stock"] if len(trays) > 1 else None,
                changeSince=trays[0]["end"] if len(trays) > 1 else None)
