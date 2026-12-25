"""Home and local trivia history for the desktop launcher."""
from datetime import datetime, timedelta
import math
import time

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from src.garden_auto import next_visit
from src.garden_status import growth_estimate
from src.launcher_garden import check_time, health_summary
from src.launcher_progress import format_run_time
from src.launcher_theme import DARK
from src.launcher_tiles import BotTile
from src.launcher_widgets import button, pixmap
from src.trivia_history import DAILY_LIMIT
from src.trivia_stats import last_week, load_attempts


def divider(layout):
    line = QFrame(objectName="divider")
    line.setFixedHeight(1)
    layout.addWidget(line)


def stamp(started):
    return f"{started:%b} {started.day}   ·   " + started.strftime("%I:%M %p").lstrip("0")


class Dashboard(QWidget):
    selected = Signal(str)
    expired = Signal()

    def __init__(self):
        super().__init__()
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(0)
        self.rows = {}
        self.garden_stage = None
        for name in ("Trivia", "Gardening", "Farming", "Pets"):
            if self.rows:
                divider(box)
            row = BotTile(name, lambda checked, key=name: self.selected.emit(key))
            self.rows[name] = row
            box.addWidget(row)
        self.clock = QTimer(self, interval=1000)
        self.clock.timeout.connect(self.tick)

    def showEvent(self, event):
        super().showEvent(event)
        self.clock.start()

    def hideEvent(self, event):
        self.clock.stop()
        super().hideEvent(event)

    def tick(self):
        # Count down locally between slower storage and plant status refreshes.
        now = time.time()
        for row in self.rows.values():
            if row.meter and row.deadline is not None:
                if row.deadline <= now:
                    self.expired.emit()
                    return
                row.tick(now)

    def recolor(self, colors):
        for row in self.rows.values():
            row.recolor(colors)

    def _trivia(self, recent, now):
        tile = self.rows["Trivia"]
        if recent is None:
            tile.meter.set_reading(0, "muted", DAILY_LIMIT)
            tile.timing("Unavailable", tone="warning")
            tile.display("Couldn’t load progress", "Open Trivia")
            return
        done, total = len(recent.completed), recent.total or DAILY_LIMIT
        tone = "success" if recent.full else "active"
        tile.meter.set_reading(done / total, tone, total)
        count = f"{done}/{total} quizzes"
        elapsed = format_run_time(recent.elapsed_seconds)
        if recent.full:
            if recent.next_change and recent.next_change > now:
                tile.countdown(recent.next_change, now, "Estimated reset", check_time(recent.next_change, now)[0])
            else:
                tile.timing("Complete")
            tile.display(count, f"Run time  {elapsed}" if recent.elapsed_seconds else "")
        elif done:
            tile.timing(elapsed, "Time elapsed", "Resume Trivia")
            tile.display(count, f"{total - done} remaining")
        else:
            tile.timing("Ready")
            last = format_run_time(recent.last_reward_seconds)
            tile.display(count, f"Last run  {last}" if recent.last_reward_seconds else "Start a new batch")

    @property
    def garden_action(self):
        return None if self.rows["Gardening"].deadline else "Check now"

    def refresh_garden(self, reading, schedule, scan_missed, now):
        tile = self.rows["Gardening"]
        self.garden_stage = reading.stage if reading else None
        due = schedule.due or next_visit(reading)
        problem = ""
        if schedule.reason == "storage":
            problem = "Schedule unavailable"
        elif schedule.reason == "expired":
            problem = "Missed visit"
        elif schedule.enabled and not schedule.due:
            problem = "Auto-run paused"
        elif scan_missed:
            problem = "Rescan needed"
        elif reading:
            if reading.condition or reading.stage == "Elder":
                problem = reading.condition or "Harvest ready"
            elif health_summary(reading)[1] == "warning":
                problem = "Care needed"
            elif not due:
                problem = "Check plants"

        percent = remaining = None
        if reading and reading.stage == "Elder":
            percent = 100
        elif reading and reading.progress is not None and not reading.condition:
            try:
                estimate = growth_estimate(reading)
                remaining = estimate.elder_remaining(now - reading.observed_at)
                percent = estimate.elder_percent(remaining)
            except (ImportError, OSError, ValueError, KeyError, TypeError, AttributeError):
                pass
        stage = reading.stage if reading and reading.stage else "Stage unknown"
        value = stage if percent is None or stage == "Elder" else f"{stage}  ·  {int(percent)}% to Elder"
        urgent = problem or (due and due <= now)
        self.garden_visit = now if urgent else due
        tile.meter.set_reading((percent or 0) / 100, "warning" if urgent else "success")
        note = ""
        if urgent:
            tile.timing("Check now", problem or "Visit due", "Open Gardening", "warning")
        elif due:
            tile.countdown(due, now, "Next check", check_time(due, now)[0])
            if remaining:
                hours, minutes = divmod(math.ceil(remaining / 60), 60)
                note = f"Est. Elder in {hours}h {minutes:02d}m"
        else:
            tile.timing("No scan yet")
            note = "Open Gardening"
        mode = "Manual"
        if schedule.enabled:
            mode = "Auto-run on" if schedule.due else "Paused"
        tile.display(value if reading else "Couch Potatoes", note, mode)

    def refresh(self, recent, schedule, reading, mode, pets, scan_missed, now=None):
        now = time.time() if now is None else now
        self._trivia(recent, now)
        self.refresh_garden(reading, schedule, scan_missed, now)
        self.rows["Pets"].show_pet(pets)
        farming = self.rows["Farming"]
        farming.session_changed(farming.session, mode)


class Week(QWidget):
    """Seven local calendar days with counts and proportional bars."""
    def __init__(self):
        super().__init__()
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.columns = []
        for _ in range(7):
            col = QVBoxLayout()
            col.setSpacing(4)
            value, day = QLabel(), QLabel(objectName="weekDay")
            bar = QFrame(objectName="weekBar")
            bar.setFixedWidth(18)
            col.addStretch()
            for widget in (value, bar, day):
                col.addWidget(widget, 0, Qt.AlignHCenter)
            self.columns.append((value, bar, day))
            layout.addLayout(col, 1)
        self.setFixedHeight(92)

    def display(self, days, colors):
        high = max(1, max(days.values()))
        for (value, bar, day), (date, count) in zip(self.columns, days.items()):
            day.setText(date.strftime("%a"))
            value.setText(str(count) if count else "")
            bar.setFixedHeight(max(2, round(46 * count / high)))
            bar.setStyleSheet("background: " + colors["success" if count else "track"])
            day.setToolTip(f"{date:%b %d} · {count} quizzes")


class RunList(QWidget):
    """A week of totals and a paged list of all saved reward attempts."""
    PAGE = 4
    resized = Signal()

    def __init__(self):
        super().__init__()
        self.colors = DARK
        self.runs = []
        self.page = 0
        self.offset = 0
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(0)
        self.period = QLabel(objectName="muted")
        period_row = QHBoxLayout()
        period_row.addWidget(self.period)
        period_row.addStretch()
        self.earlier = button("pageButton", "", lambda: self.change_week(1))
        self.later = button("pageButton", "", lambda: self.change_week(-1))
        for control, name in ((self.earlier, "Previous week"), (self.later, "Next week")):
            control.setFixedSize(27, 26)
            control.setAccessibleName(name)
            control.setToolTip(name)
            period_row.addWidget(control)
        box.addLayout(period_row)
        box.addSpacing(6)
        stats = QHBoxLayout()
        self.values = []
        for name in ("Quizzes", "Est. crowns", "Run time"):
            col = QVBoxLayout()
            col.setSpacing(1)
            value = QLabel(objectName="statValue")
            self.values.append(value)
            col.addWidget(value)
            col.addWidget(QLabel(name, objectName="muted"))
            stats.addLayout(col, 1)
        box.addLayout(stats)
        self.week = Week()
        box.addWidget(self.week)
        self.note = QLabel(objectName="weekDay")
        box.addWidget(self.note)
        box.addSpacing(15)
        divider(box)
        pager = QHBoxLayout()
        pager.setSpacing(5)
        pager.addWidget(QLabel("All runs", objectName="overviewTitle"))
        pager.addStretch()
        self.range = QLabel(objectName="muted")
        pager.addWidget(self.range)
        self.prev = button("pageButton", "", lambda: self.turn(-1))
        self.next = button("pageButton", "", lambda: self.turn(1))
        for control, name in ((self.prev, "Newer runs"), (self.next, "Older runs")):
            control.setAccessibleName(name)
            control.setToolTip(name)
            control.setFixedSize(27, 36)
            pager.addWidget(control)
        box.addLayout(pager)
        self.rows = []
        for i in range(self.PAGE):
            row = button("overviewLink", "", lambda checked, index=i: self.expand(index))
            row.setCheckable(True)
            row.setFixedHeight(46)
            layout = QHBoxLayout(row)
            layout.setContentsMargins(0, 5, 0, 5)
            layout.setSpacing(8)
            labels = QVBoxLayout()
            labels.setSpacing(1)
            date, note = QLabel(), QLabel(objectName="weekDay")
            labels.addWidget(date)
            labels.addWidget(note)
            layout.addLayout(labels, 1)
            status, duration = QLabel(), QLabel(objectName="elapsedRun")
            layout.addWidget(status)
            duration.setMinimumWidth(67)
            duration.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
            layout.addWidget(duration)
            for label in row.findChildren(QLabel):
                label.setAttribute(Qt.WA_TransparentForMouseEvents)
            box.addWidget(row)
            self.rows.append((row, date, note, status, duration))
        self.detail = QLabel(objectName="muted", wordWrap=True)
        self.detail.hide()
        box.addWidget(self.detail)
        self.empty = QLabel(objectName="muted", wordWrap=True)
        box.addWidget(self.empty)

    def load(self):
        self.runs, warning = load_attempts()
        self.empty.setText(warning or "Your first Trivia run will appear here.")
        self.empty.setVisible(bool(warning) or not self.runs)
        self.page = 0
        self.offset = 0
        self.recolor(self.colors)

    def recolor(self, colors):
        self.colors = colors
        self.change_week(0)
        self.turn(0)

    def change_week(self, step):
        today = datetime.now().date()
        oldest = max(0, (today - self.runs[-1].started.date()).days // 7) if self.runs else 0
        self.offset = max(0, min(oldest, self.offset + step))
        days, seconds = last_week(self.runs, today - timedelta(weeks=self.offset))
        for control, enabled, icon in ((self.earlier, self.offset < oldest, "older"),
                                       (self.later, self.offset > 0, "newer")):
            control.setEnabled(enabled)
            control.setIcon(QIcon(pixmap(icon, self.colors["text" if enabled else "track"], 16)))
        first, last = min(days), max(days)
        period = str(last.year) if self.offset else "Last 7 days"
        self.period.setText(f"{period}   ·   {first:%b} {first.day} – {last:%b} {last.day}")
        total = sum(days.values())
        for label, text in zip(self.values, (str(total), str(total * 10), format_run_time(seconds))):
            label.setText(text)
        self.week.display(days, self.colors)
        self.note.setText("10 crowns per recorded quiz. Balance unverified.")

    def expand(self, index):
        run = self.runs[self.page * self.PAGE + index]
        for i, (row, *_) in enumerate(self.rows):
            if i != index:
                row.setChecked(False)
        self.detail.setText(f"{run.started:%b %d, %Y}   ·   {run.detail}")
        self.detail.setVisible(self.rows[index][0].isChecked())
        self.resized.emit()

    def turn(self, step):
        n = len(self.runs)
        self.page = max(0, min(self.page + step, (n-1) // self.PAGE))
        start = self.page * self.PAGE
        end = min(n, start + self.PAGE)
        self.range.setText(f"{start+1}–{end} of {n}" if n else "")
        self.detail.hide()
        for control, enabled, icon in ((self.prev, start > 0, "older"), (self.next, end < n, "newer")):
            control.setEnabled(enabled)
            control.setIcon(QIcon(pixmap(icon, self.colors["text" if enabled else "track"], 16)))
        for i, (row, date, note, status, duration) in enumerate(self.rows, start):
            row.setChecked(False)
            row.setVisible(i < n)
            if i >= n:
                continue
            run = self.runs[i]
            date.setText(stamp(run.started))
            label = f"{run.quizzes} new · {run.previous} earlier" if run.previous else (
                f"{run.quizzes} quiz" if run.quizzes == 1 else f"{run.quizzes} quizzes")
            note.setText(label)
            status.setText(run.outcome)
            tone = {"Completed": "success", "Failed": "error", "Finished": "success"}.get(run.outcome, "warning")
            status.setStyleSheet("color: " + self.colors[tone])
            duration.setText(format_run_time(run.seconds))
            row.setToolTip(f"{run.started:%Y-%m-%d} · {run.detail}")
            row.setAccessibleName(f"{date.text()}. {label}. {run.outcome}. {run.detail}")
        self.updateGeometry()
        if step:
            self.resized.emit()
