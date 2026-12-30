"""Local, opt-in gardening schedule and credential-free diagnostics."""
import ctypes
from dataclasses import asdict
from datetime import datetime
import json
import math
import re
import time
from uuid import uuid4

from src.garden_status import growth_estimate, stage_check_at
from src.launcher_activity import timestamp
from src.wizard_profiles import data_folder


def local_folder():
    return data_folder() / "gardening"


def desktop_blocker():
    """Require an unlocked input desktop and a minute without user input."""
    from ctypes import wintypes

    class LastInput(ctypes.Structure):
        _fields_ = [("size", wintypes.UINT), ("tick", wintypes.DWORD)]

    user = ctypes.windll.user32
    user.OpenInputDesktop.restype = wintypes.HANDLE
    desktop = user.OpenInputDesktop(0, False, 1)  # DESKTOP_READOBJECTS
    if not desktop:
        return "locked"
    try:
        name = ctypes.create_unicode_buffer(256)
        if not user.GetUserObjectInformationW(wintypes.HANDLE(desktop), 2, name, ctypes.sizeof(name), None):
            return "locked"
        if name.value != "Default":
            return "locked"
        # During activation Windows can briefly have no foreground window
        # even on the unlocked input desktop. Keep blocking until it settles.
        if not user.GetForegroundWindow():
            return "focus"
    finally:
        user.CloseDesktop(wintypes.HANDLE(desktop))
    info = LastInput(ctypes.sizeof(LastInput), 0)
    if not user.GetLastInputInfo(ctypes.byref(info)):
        return "locked"
    if (ctypes.windll.kernel32.GetTickCount() - info.tick) % (2 ** 32) < 60000:
        return "active"
    return ""


def next_visit(reading):
    if (not reading or reading.source != "game" or reading.condition or
            reading.progress is None or reading.needs != ("None currently",)
            or reading.pests != "None currently"):
        return None
    try:
        hours = growth_estimate(reading).hours
    except (ImportError, OSError, KeyError, AttributeError, ValueError, TypeError):
        return None
    if hours and hours > 0:
        return stage_check_at(reading.observed_at, hours, reading.stage, reading.mature_since)
    return None


def local_time(epoch):
    return datetime.fromtimestamp(epoch).astimezone().isoformat(timespec="seconds")


class GardenAuto:
    """Persist an armed visit or a pause. Consume a visit before launching."""
    def __init__(self, folder=None):
        # Previews and embedded/test windows have no access to real schedules.
        self.folder = folder
        self.enabled = False
        self.quit_after_auto = False
        self.due = self.observed = self.missed_at = None
        self.reason = "off"
        self.run = None
        self.blocker = ""
        self.log_failed = False
        self.last_check = None
        if folder:
            try:
                data = json.loads((folder / "schedule.json").read_text(encoding="utf-8"))
                self.enabled = data["enabled"] is True
                self.quit_after_auto = data.get("quit_after_auto") is True
                if self.enabled:
                    self.reason = "paused"
                    if data.get("state") == "expired":
                        # A missed visit is informational only. Never put it back on the timer.
                        self.reason = "expired"
                        missed = data.get("missed_at")
                        if isinstance(missed, (int, float)) and 0 < missed < 32503680000:
                            self.missed_at = missed
                        return
                    due, observed = data["due"], data["observed"]
                    if (isinstance(due, (int, float)) and isinstance(observed, (int, float))
                            and 0 < observed < due < 32503680000 and math.isfinite(due)):
                        self.due, self.observed, self.reason = due, observed, "armed"
            except (OSError, KeyError, TypeError, ValueError):
                pass

    def record(self, code, **fields):
        if not self.folder:
            return
        stamp = timestamp()
        row = dict(time=stamp, code=code, **fields)
        if self.run:
            row.update(run=self.run, elapsed_s=round(time.monotonic() - self.started, 3))
        try:
            self.folder.mkdir(parents=True, exist_ok=True)
            with (self.folder / (stamp[:10] + ".jsonl")).open("a", encoding="utf-8") as stream:
                stream.write(json.dumps(row, ensure_ascii=False) + "\n")
        except OSError:
            self.log_failed = True

    def set_plan(self, enabled, reading=None, *, reason="needs_scan"):
        self.enabled, self.blocker = enabled, ""
        self.last_check = None
        self.missed_at = self.due if enabled and reason == "expired" else None
        self.due = next_visit(reading) if enabled else None
        if self.due and self.due <= time.time():
            self.due = None  # Enabling the toggle never fires an old visit.
        self.observed = reading.observed_at if self.due else None
        self.reason = "armed" if self.due else reason if enabled else "off"
        self._save()
        self.record("auto." + self.reason, due=local_time(self.due) if self.due else None)

    def refresh_mature_visit(self, reading):
        """Reconcile a future visit with the cycle history without reviving a missed run."""
        if (self.reason != "armed" or not self.due or not reading or reading.stage != "Mature"
                or reading.observed_at != self.observed):
            return
        due = next_visit(reading)
        if due and due != self.due and time.time() < min(due, self.due):
            self.set_plan(True, reading)

    def set_quit_after_auto(self, enabled):
        """Change the exit preference without rearming or moving a visit."""
        if not self.enabled or self.run:
            return
        self.quit_after_auto = enabled is True
        self._save()

    def _save(self):
        if self.folder:
            try:
                self.folder.mkdir(parents=True, exist_ok=True)
                path = self.folder / "schedule.json"
                temp = path.with_suffix(".tmp")
                temp.write_text(json.dumps(dict(enabled=self.enabled, quit_after_auto=self.quit_after_auto,
                                                due=self.due, observed=self.observed,
                                                state=self.reason, missed_at=self.missed_at)), encoding="utf-8")
                temp.replace(path)
            except OSError:
                self.due, self.enabled, self.reason = None, False, "storage"

    def pending(self, now):
        """Confirm the launcher is still polling without writing a line every tick."""
        if self.last_check is None or now - self.last_check >= 3600:
            self.record("auto.pending", due=local_time(self.due), remaining_s=round(self.due - now))
            self.last_check = now

    def begin(self, automatic):
        self.automatic = automatic
        self.run = uuid4().hex[:12]
        self.started = time.monotonic()
        self.wall_start = time.time()
        self.record("run.start", automatic=automatic, due=local_time(self.due) if self.due else None)
        if self.enabled:
            self.set_plan(True, reason="running")
        return not automatic or (self.enabled and not self.log_failed)

    def step(self, event, line):
        # Only the existing safe Activity vocabulary and typed counters may
        # reach the report. Never persist stdout, exceptions or OCR text.
        if event:
            self.record(**asdict(event))
        metrics = re.fullmatch(r".*Plant scan metrics: menu=(True|False) attempts=(\d{1,3}) "
                               r"frames=(\d{1,3}) panels=(\d{1,3}) titles=(\d{1,3})", line)
        if metrics:
            self.record("scan.metrics", menu=metrics[1] == "True", attempts=int(metrics[2]),
                        frames=int(metrics[3]), panels=int(metrics[4]), titles=int(metrics[5]))
        warning = re.match(r"^\[W101:WARNING:([a-z_]{1,48}):(\d{1,6})\]", line)
        if warning and not event:
            self.record("worker.warning", source=f"{warning[1]}.py:{warning[2]}")

    def end(self, status, reading):
        fresh = reading and reading.observed_at >= self.wall_start
        if fresh:
            self.record("scan.result", **asdict(reading))
        ok = status == "Completed" and fresh
        if self.enabled:
            self.set_plan(True, reading if ok else None, reason="needs_scan" if ok else "paused")
        self.record("run.end", status=status, fresh_scan=bool(fresh), schedule=self.reason)
        self.run = None
