"""Latest automatic Couch Potatoes observation and recent history."""
import math
import time
from datetime import datetime

from PySide6.QtCore import QAbstractAnimation, Qt, QRectF, QEasingCurve, QTimer, QVariantAnimation, Signal
from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPen
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from src.garden_status import (CHECK_BUFFER_MINUTES, ITEMS, GrowthEstimate, mature_check_at,
                               growth_estimate, stage_check_at)
from src.launcher_theme import DARK
from src.launcher_widgets import button, pixmap


class Growth(QLabel):
    """One animated dial for the full growing cycle, including past readings."""
    def __init__(self):
        super().__init__()
        self.setFixedSize(112, 112)
        self.setAlignment(Qt.AlignCenter)
        self.colors = DARK
        self.percent = None
        self.motion = QVariantAnimation(self, duration=540)
        self.motion.setEasingCurve(QEasingCurve.OutCubic)
        self.motion.setStartValue(0.0)
        self.motion.setEndValue(1.0)
        self.motion.valueChanged.connect(lambda _: self.update())

    def show_progress(self, percent, *, complete=False, animate=False):
        if self.percent == percent and not animate:
            return
        self.percent = percent
        self.setVisible(percent is not None)
        if percent is not None:
            self.caption = "complete" if complete else "to Elder"
            self.setText(f"{percent:g}% {self.caption}")
            self.setAccessibleName(self.text() if complete else f"Estimated {percent:g}% toward Elder")
            if animate:
                self.motion.stop()
                self.motion.start()
        self.update()

    def showEvent(self, event):
        super().showEvent(event)
        if self.percent is not None:
            self.motion.stop()
            self.motion.start()

    def paintEvent(self, event):
        if self.percent is None:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        track = QRectF(5, 5, 102, 102)
        painter.setPen(QPen(QColor(self.colors["field"]), 6))
        painter.drawEllipse(track)
        sweep = self.percent / 100 * self.motion.currentValue()
        painter.setPen(QPen(QColor(self.colors["success"]), 6, Qt.SolidLine, Qt.RoundCap))
        if sweep > 0:
            painter.drawArc(track, 90*16, -round(360*16*sweep))
        font = self.font()
        font.setPixelSize(21)
        font.setWeight(QFont.DemiBold)
        painter.setFont(font)
        painter.setPen(QColor(self.colors["text"]))
        painter.drawText(QRectF(0, 30, 112, 31), Qt.AlignCenter, f"{self.percent:g}%")
        font.setPixelSize(12)
        font.setWeight(QFont.Normal)
        painter.setFont(font)
        painter.setPen(QColor(self.colors["muted"]))
        painter.drawText(QRectF(0, 60, 112, 20), Qt.AlignCenter, self.caption)
        painter.end()


class MissedRun(QFrame):
    def __init__(self):
        super().__init__(objectName="missedRun")
        row = QHBoxLayout(self)
        row.setContentsMargins(12, 10, 12, 11)
        row.setSpacing(10)
        self.icon = QLabel()
        row.addWidget(self.icon, 0, Qt.AlignTop)
        copy = QVBoxLayout()
        copy.setSpacing(3)
        heading = QHBoxLayout()
        heading.addWidget(QLabel("Missed gardening run", objectName="missedTitle"))
        heading.addStretch()
        self.when = QLabel(objectName="missedTime")
        heading.addWidget(self.when)
        copy.addLayout(heading)
        copy.addWidget(QLabel("Select <b>Launch Gardening</b> to check your plants now.",
                              objectName="plantHealth", wordWrap=True))
        row.addLayout(copy, 1)
        self.hide()

    def display(self, missed_at):
        self.missed_at = missed_at
        self.refresh_time()
        self.show()

    def refresh_time(self):
        stamp = ""
        if self.missed_at:
            due = datetime.fromtimestamp(self.missed_at)
            ago = (datetime.fromtimestamp(time.time()).date() - due.date()).days
            day = {0: "Today", 1: "Yesterday"}.get(ago, f"{due:%b} {due.day}")
            stamp = f"{day}, " + due.strftime("%I:%M %p").lstrip("0")
        self.when.setText(stamp)
        self.setAccessibleName(f"Missed gardening run {stamp}. Select Launch Gardening to check your plants now.")


def check_time(check_at, now):
    """Local visit time and a relative countdown, including across midnight."""
    due = datetime.fromtimestamp(check_at)
    days = (due.date() - datetime.fromtimestamp(now).date()).days
    day = {0: "Today", 1: "Tomorrow"}.get(days, f"{due:%a, %b} {due.day}")
    clock = due.strftime("%I:%M %p").lstrip("0")
    hours, minutes = divmod(math.ceil((check_at - now) / 60), 60)
    duration = f"{hours}h {minutes:02d}m" if hours else f"{minutes}m"
    return f"{day}, {clock}", f"in {duration}"


def health_summary(reading):
    clear = "None currently"
    if reading.needs == (clear,) and reading.pests == clear:
        return "No needs or pests", "success"
    needs = "Needs unknown"
    pests = "Pests unknown"
    tone = "muted"
    if reading.needs == (clear,):
        needs = "No needs"
    elif reading.needs:
        needs = "Needs " + ", ".join(reading.needs).lower()
        tone = "warning"
    if reading.pests == clear:
        pests = "No pests"
    elif reading.pests:
        pests = "Pests present"
        tone = "warning"
    return f"{needs}   ·   {pests}", tone


class PreferenceList(QWidget):
    """Draw active effects or the always-visible list of missing likes."""
    ICONS = {"Garden Gnomes": "gnome", "King Parsley": "crown", "Ultra King Parsley": "crown",
             "This house": "house", "Litter": "bin", "Sandwich Station": "sandwich", "Pixie": "spark"}
    ACTIONS = {"Pixie": "Summon Pixie", "Garden Gnomes": "Tropical Garden Gnome",
               "This house": "Red Barn Farm", "Stinkweed": "Remove Stinkweed"}
    ROW = 28

    def __init__(self):
        super().__init__()
        self.rows = []
        self.fraction = 0
        self.colors = DARK
        self.icons = {}
        self.setFixedHeight(0)
        self.hide()

    def recolor(self, colors):
        if self.icons and self.colors == colors:
            return
        self.colors = colors
        self.icons = {name: pixmap(self.ICONS.get(name, "leaf"), colors["secondary"], 17)
                      for name in ITEMS}
        self.icons.update({action: self.icons[name] for name, action in self.ACTIONS.items()})
        self.update()

    def populate(self, reading, estimate):
        self.rows.clear()
        modifiers = estimate.modifiers
        for name, items in (("Likes", reading.likes), ("Dislikes", reading.dislikes)):
            if "King Parsley" in items and "Ultra King Parsley" in items:
                items = tuple(item for item in items if item != "Ultra King Parsley")
            if not items:
                self.rows.append((f"No {name.lower()} detected", None, None))
                continue
            self.rows.append((f"{name}   {len(items)}", None, "Stage time"))
            for item in sorted(items, key=lambda label: -abs(modifiers.get(label, 0))):
                percent = modifiers.get(item)
                change = None if percent is None else -percent
                label = "" if change is None else f"{change:+g}%".replace("-", "−")
                self.rows.append((item, change, label))
        self.suggestion_start = len(self.rows)
        removals = {name: value for name, value in estimate.suggestions.items() if name in reading.dislikes}
        if removals:
            self.rows.append(("Ways to speed up", None, "Potential savings"))
            self.add_suggestions(removals)
        self.finish_rows(self.fraction)

    def populate_missing(self, reading, estimate):
        self.rows.clear()
        self.suggestion_start = 0
        if estimate.next_stage:
            missing = {name: value for name, value in estimate.suggestions.items()
                       if name not in reading.dislikes}
            if missing:
                self.rows.append((f"Missing likes   {len(missing)}", None, "Potential savings"))
                self.add_suggestions(missing)
            else:
                self.rows.append(("All known likes detected", None, None))
        self.finish_rows(1 if self.rows else 0)

    def add_suggestions(self, suggestions):
        for name, amount in sorted(suggestions.items(), key=lambda item: -item[1]):
            self.rows.append((self.ACTIONS.get(name, name), -amount, f"{amount:g}%"))

    def finish_rows(self, fraction):
        self.setAccessibleName(", ".join(f"{name} {label or ''}" for name, _, label in self.rows))
        self.reveal(fraction)

    def reveal(self, fraction):
        self.fraction = fraction
        self.setFixedHeight(round((len(self.rows) * self.ROW + 8) * fraction))
        self.setVisible(fraction > 0)
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        for index, (name, change, label) in enumerate(self.rows):
            delay = 0.64 * index / max(1, len(self.rows) - 1)
            amount = min(1, max(0, (self.fraction - delay) / 0.36))
            if not amount:
                break
            painter.save()
            painter.setOpacity(amount)
            painter.translate(0, index * self.ROW + round((1 - amount) * 6))
            suggested = index >= self.suggestion_start
            heading = label in (None, "Stage time", "Potential savings")
            font = self.font()
            font.setPixelSize(12 if heading else 14)
            painter.setFont(font)
            painter.setPen(QColor(self.colors["muted" if heading else "text"]))
            if not heading:
                painter.drawPixmap(0, 5, self.icons[name])
            painter.drawText(0 if heading else 28, 0, self.width()-(100 if suggested else 170), self.ROW,
                             Qt.AlignLeft | Qt.AlignVCenter, name)
            if suggested and not heading:
                painter.setPen(QColor(self.colors["info"]))
            elif change is not None:
                color = QColor(self.colors["success" if change < 0 else "warning"])
                # Five segments span the largest configured effect (25%).
                for tick in range(5):
                    bar = QRectF(self.width()-127 + tick*14, 12, 10, 4)
                    painter.fillRect(bar, QColor(self.colors["track"]))
                    bar.setWidth(10 * min(1, max(0, abs(change)*amount/5 - tick)))
                    painter.fillRect(bar, color)
                painter.setPen(color)
            if label:
                painter.drawText(0, 0, self.width()-2, self.ROW,
                                 Qt.AlignRight | Qt.AlignVCenter, label)
            painter.restore()
        painter.end()


class GardenPanel(QWidget):
    resized = Signal()

    def __init__(self):
        super().__init__()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 8)
        layout.setSpacing(0)
        self.missed = MissedRun()
        layout.addWidget(self.missed)
        layout.addSpacing(12)
        history = QHBoxLayout()
        history.setSpacing(10)
        history.addWidget(QLabel("Couch Potatoes", objectName="crop"))
        self.last_scan = QLabel("Last scan  ·", objectName="muted")
        history.addWidget(self.last_scan)
        self.stage = QLabel(objectName="plantCaption")
        history.addWidget(self.stage)
        history.addStretch()
        self.older = button("older", "", lambda: self.show_index(self.index + 1))
        self.newer = button("newer", "", lambda: self.show_index(self.index - 1))
        for control, name in ((self.older, "Older reading"), (self.newer, "Newer reading")):
            control.setFixedSize(26, 24)
            control.setAccessibleName(name)
            control.setToolTip(name)
            history.addWidget(control)
        layout.addLayout(history)
        layout.addSpacing(10)
        self.empty = QLabel("Plant details update automatically after each gardening run.",
                            objectName="muted", wordWrap=True)
        layout.addWidget(self.empty)
        self.scan_missed = False
        self.deadline = self.elder_deadline = None
        self.timer = QTimer(self, interval=1000)
        self.timer.timeout.connect(self.tick)

        self.details = QWidget()
        layout.addWidget(self.details)
        body = QVBoxLayout(self.details)
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(0)
        summary = QHBoxLayout()
        summary.setSpacing(22)
        self.growth = self.percent = Growth()
        summary.addWidget(self.growth, 0, Qt.AlignVCenter)
        timing = QVBoxLayout()
        timing.setSpacing(3)
        timing.addStretch()
        self.elder_remaining = QLabel(objectName="elderTime")
        caption = QHBoxLayout()
        caption.setSpacing(5)
        self.elder_label = QLabel("Time to Elder  ·", objectName="timeNote")
        self.note = QLabel(objectName="timeNote")
        caption.addWidget(self.elder_label)
        caption.addWidget(self.note)
        caption.addStretch()
        timing.addLayout(caption)
        timing.addWidget(self.elder_remaining)
        self.remaining = QLabel(objectName="timeNote")
        timing.addWidget(self.remaining)
        health = QHBoxLayout()
        health.setSpacing(6)
        self.indicator = QLabel()
        self.health = QLabel(objectName="plantHealth", wordWrap=True)
        health.addWidget(self.indicator)
        health.addWidget(self.health, 1)
        timing.addLayout(health)
        timing.addStretch()
        summary.addLayout(timing, 1)
        body.addLayout(summary)
        self.visit = QWidget()
        visit = QHBoxLayout(self.visit)
        visit.setContentsMargins(0, 16, 0, 0)
        visit.setSpacing(8)
        self.clock = QLabel()
        self.next_check = QLabel(objectName="caption")
        self.until_check = QLabel(objectName="timeNote")
        visit.addWidget(self.clock)
        visit.addWidget(QLabel("Next check", objectName="plantCaption"))
        visit.addStretch()
        visit.addWidget(self.next_check)
        visit.addWidget(self.until_check)
        body.addWidget(self.visit)
        body.addSpacing(17)
        line = QFrame(objectName="divider")
        line.setFixedHeight(1)
        body.addWidget(line)

        self.preferences = button("preferences", "", self.toggle_preferences)
        self.preferences.setFixedHeight(46)
        self.preferences.setCheckable(True)
        self.preferences.setFocusPolicy(Qt.TabFocus)
        row = QHBoxLayout(self.preferences)
        row.setContentsMargins(0, 0, 4, 0)
        row.addWidget(QLabel("Likes & dislikes", objectName="plantCaption"))
        row.addStretch()
        self.counts = QLabel(objectName="muted")
        self.chevron = QLabel()
        row.addWidget(self.counts)
        row.addSpacing(8)
        row.addWidget(self.chevron)
        body.addWidget(self.preferences)
        self.listing = PreferenceList()
        self.expand = QVariantAnimation(self, duration=160)
        self.expand.setStartValue(0.0)
        self.expand.setEndValue(1.0)
        self.expand.setEasingCurve(QEasingCurve.InOutQuad)
        self.expand.valueChanged.connect(self.animate_preferences)
        body.addWidget(self.listing)
        self.missing = PreferenceList()
        body.addWidget(self.missing)
        self.colors = DARK
        self.effect_tone = "muted"
        self.load([])

    def recolor(self, colors):
        self.colors = self.growth.colors = colors
        self.missed.icon.setPixmap(pixmap("alert", colors["warning"], 20))
        stage_color = colors["error" if self.unhealthy else "muted"]
        self.stage.setStyleSheet(f"color: {stage_color}")
        self.counts.setStyleSheet("color: " + colors[self.effect_tone])
        self.listing.recolor(colors)
        self.missing.recolor(colors)
        self.growth.update()
        for arrow, name in ((self.older, "older"), (self.newer, "newer")):
            arrow.setIcon(QIcon(pixmap(name, colors["muted"], 16)))
        symbol = "check" if self.tone == "success" else "info"
        self.indicator.setPixmap(pixmap(symbol, colors[self.tone], 18))
        self.clock.setPixmap(pixmap("clock", colors["secondary"], 16))
        self.rotate_chevron(self.listing.fraction)

    def rotate_chevron(self, fraction):
        icon = pixmap("down", self.colors["muted"], 16)
        canvas = icon.copy()
        canvas.fill(Qt.transparent)
        painter = QPainter(canvas)
        painter.setRenderHint(QPainter.SmoothPixmapTransform)
        painter.translate(8, 8)
        painter.rotate(-180 * fraction)
        painter.drawPixmap(-8, -8, icon)
        painter.end()
        self.chevron.setPixmap(canvas)

    def toggle_preferences(self):
        opening = self.preferences.isChecked()
        self.expand.setDirection(QAbstractAnimation.Forward if opening else QAbstractAnimation.Backward)
        if self.expand.state() != QAbstractAnimation.Running:
            self.expand.start()

    def animate_preferences(self, fraction):
        self.rotate_chevron(fraction)
        self.listing.reveal(fraction)
        self.resize_panel()

    def resize_panel(self):
        # Refresh both nested size hints before the frameless shell fixes its height.
        self.last_scan.setVisible(not self.missed.isHidden() and bool(self.records) and self.index == 0)
        self.details.layout().activate()
        self.details.updateGeometry()
        self.layout().activate()
        self.updateGeometry()
        self.resized.emit()

    @staticmethod
    def format_time(left):
        days, rest = divmod(left, 86400)
        hours, rest = divmod(rest, 3600)
        minutes, seconds = divmod(rest, 60)
        prefix = f"{days}d " if days else ""
        return f"{prefix}{hours:02d}:{minutes:02d}:{seconds:02d}"

    def update_visit(self, reading, now):
        self.visit.setVisible(bool(reading) and not self.index)
        if not reading or self.index:
            return False
        detail = tip = ""
        if self.scan_missed:
            label = "Rescan to update"
        elif self.unhealthy or self.tone == "warning":
            label = "Now · Tend plants"
        elif reading.stage == "Elder" or reading.condition == "Ready to harvest":
            label = "Now · Harvest"
        elif self.check_at is None:
            label = "Rescan for timing"
        elif self.tone != "success":
            label = "Verify needs and pests first"
        elif mature_check_at(reading.observed_at, self.estimate.hours, reading.stage, reading.mature_since):
            if now >= self.check_at:
                label = "Now · Check Mature plants"
            else:
                label, detail = check_time(self.check_at, now)
                detail = f"Mature care {detail}"
            tip = "Check needs, pests and regular harvests once, 24 hours after the first Mature scan."
        elif now >= self.check_at:
            label = f"Now · Check for {self.estimate.next_stage}"
        else:
            label, detail = check_time(self.check_at, now)
            tip = (f"Includes {CHECK_BUFFER_MINUTES} minutes after the estimated transition. "
                   f"Visit the garden to start the {self.estimate.next_stage} stage.")
        self.next_check.setText(label)
        self.until_check.setText(f"·  {detail}" if detail else "")
        self.until_check.setVisible(bool(detail))
        self.visit.setToolTip(tip)
        return bool(detail)

    def tick(self, *, animate=False):
        reading = self.records[self.index] if self.records else None
        now = max(time.time(), reading.observed_at if reading else 0)
        waiting_for_check = self.update_visit(reading, now)
        left = 0
        previous_note = self.note.text()
        percent = None
        note = ""
        elder_text = next_text = ""
        if self.index:
            note = f"Earlier reading   ·   {self.index + 1} of {len(self.records)}"
        if self.deadline is not None:
            # A visit starts the next stage. Don't count unconfirmed time in it.
            left = max(0, math.ceil(self.deadline - now))
            seconds = self.estimate.elder_remaining(now - reading.observed_at)
            elder_left = math.ceil(seconds)
            percent = self.estimate.elder_percent(seconds)
            if elder_left:
                elder_text = self.format_time(elder_left)
                note = "estimated"
                if self.estimate.next_stage != "Elder":
                    target = self.estimate.next_stage
                    next_text = f"{target} in {self.format_time(left)}" if left else f"{target} estimate elapsed"
                    if not left:
                        note = "paused until visit"
            else:
                note = "Elder estimate elapsed"
        elif reading and reading.stage == "Elder":
            percent = 100
        elif reading and reading.progress is not None and not reading.condition:
            percent = self.estimate.elder_percent()

        self.growth.show_progress(percent, complete=bool(reading and reading.stage == "Elder"), animate=animate)
        self.elder_label.setVisible(bool(elder_text))
        for label, text in ((self.elder_remaining, elder_text), (self.note, note), (self.remaining, next_text)):
            label.setText(text)
            label.setVisible(bool(text))
        if not left and not waiting_for_check:
            self.timer.stop()
        elif self.isVisible() and not self.timer.isActive():
            self.timer.start()
        if not animate and previous_note != note:
            self.resize_panel()

    def showEvent(self, event):
        super().showEvent(event)
        self.tick()

    def hideEvent(self, event):
        self.timer.stop()
        super().hideEvent(event)

    def load(self, records):
        self.scan_missed = False
        self.records = records
        self.show_index(0)

    def show_index(self, index):
        self.index = min(max(0, index), max(0, len(self.records) - 1))
        reading = self.records[self.index] if self.records else None
        self.details.setVisible(bool(reading))
        self.empty.setVisible(not reading)
        self.stage.setVisible(bool(reading))
        self.unhealthy = reading and reading.condition in ("Wilting", "Dead")
        self.deadline = self.elder_deadline = self.check_at = None
        self.tone = "muted"
        if reading:
            stage = reading.stage or "Stage unknown"
            if reading.condition:
                stage = f"{stage}   ·   {reading.condition}" if reading.stage else reading.condition
            self.stage.setText(stage)
            try:
                estimate = growth_estimate(reading)
            except (ImportError, OSError, ValueError, KeyError, TypeError, AttributeError):
                estimate = GrowthEstimate({})
            self.estimate = estimate
            if (not self.index and reading.progress is not None and estimate.hours is not None
                    and not reading.condition):
                self.deadline = reading.observed_at + estimate.hours * 3600
                self.elder_deadline = reading.observed_at + estimate.elder_hours * 3600
                self.check_at = stage_check_at(reading.observed_at, estimate.hours, reading.stage,
                                               reading.mature_since)
            summary, self.tone = health_summary(reading)
            self.health.setText(summary)
            self.health.setWordWrap(self.health.fontMetrics().horizontalAdvance(summary) > 232)
            self.listing.populate(reading, estimate)
            self.missing.populate_missing(reading, estimate)
            change = round((estimate.time_factor - 1) * 100)
            self.effect_tone = "muted"
            if change:
                self.effect_tone = "success" if change < 0 else "warning"
                self.counts.setText(f"{abs(change)}% {'less' if change < 0 else 'more'} time")
            elif reading.likes or reading.dislikes:
                amounts = ((len(reading.likes), "like"), (len(reading.dislikes), "dislike"))
                self.counts.setText("   ·   ".join(f"{n} {word}{'s' if n != 1 else ''}" for n, word in amounts))
            else:
                self.counts.setText("None detected")
            self.preferences.setAccessibleName("Likes and dislikes, " + self.counts.text())
        else:
            self.empty.setText("Plant details update automatically after each gardening run.")
        self.tick(animate=True)
        self.older.setVisible(len(self.records) > 1)
        self.newer.setVisible(len(self.records) > 1)
        self.older.setEnabled(self.index < len(self.records)-1)
        self.newer.setEnabled(self.index > 0)
        self.recolor(self.colors)
        self.resize_panel()
