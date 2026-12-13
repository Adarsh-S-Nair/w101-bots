"""Latest automatic Couch Potatoes observation and recent history."""
import math
import time

from PySide6.QtCore import QAbstractAnimation, Qt, QRectF, QEasingCurve, QTimer, QVariantAnimation, Signal
from PySide6.QtGui import QColor, QIcon, QPainter, QPen
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from src.garden_status import ITEMS, STAGES, GrowthEstimate, growth_estimate
from src.launcher_theme import DARK
from src.launcher_widgets import button, pixmap


class Growth(QWidget):
    """A single turn represents progress to the next stage."""
    def __init__(self):
        super().__init__()
        self.setFixedSize(94, 94)
        self.colors = DARK
        self.percent = None
        self.motion = QVariantAnimation(self, duration=360)
        self.motion.setEasingCurve(QEasingCurve.OutCubic)
        self.motion.setStartValue(0.0)
        self.motion.setEndValue(1.0)
        self.motion.valueChanged.connect(lambda _: self.update())

    def show_reading(self, reading):
        self.motion.stop()
        self.percent = None
        self.complete = False
        self.tone = "success"
        if reading:
            if reading.condition in ("Wilting", "Dead"):
                self.tone = "error"
            elif reading.stage == "Elder":
                self.complete = True
            elif reading.stage in STAGES[:-1]:
                self.percent = reading.progress
        self.target = None
        if self.percent is not None:
            self.target = STAGES[STAGES.index(reading.stage) + 1]
            self.motion.start()
        self.setAccessibleName(f"{self.percent}% toward {self.target}" if self.target else "Couch Potatoes")
        self.update()

    def show_progress(self, percent):
        if self.percent == percent:
            return
        self.percent = percent
        self.setAccessibleName(f"Estimated {percent:g}% toward {self.target}")
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        accent = QColor(self.colors[self.tone])
        painter.translate(47, 47)
        filled = 50 if self.complete else (self.percent or 0) * self.motion.currentValue() / 2
        painter.save()
        for tick in range(50):
            end = -36 if tick % 5 == 0 else -39
            painter.setPen(QPen(QColor(self.colors["track"]), 2))
            painter.drawLine(0, -45, 0, end)
            if tick < filled:
                painter.setOpacity(min(1, filled - tick))
                painter.setPen(QPen(accent, 2))
                painter.drawLine(0, -45, 0, end)
                painter.setOpacity(1)
            painter.rotate(7.2)
        painter.restore()
        if self.percent is None:
            symbol = "check" if self.complete else "leaf"
            painter.drawPixmap(-16, -16, pixmap(symbol, accent.name(), 32))
        else:
            font = self.font()
            label = f"{self.percent:g}%"
            font.setPixelSize(17 if len(label) > 4 else 20)
            font.setBold(True)
            painter.setFont(font)
            painter.setPen(QColor(self.colors["text"]))
            painter.drawText(QRectF(-36, -20, 72, 40), Qt.AlignCenter, label)
        painter.end()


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
        layout.setContentsMargins(0, 8, 0, 8)
        layout.setSpacing(0)
        hero = QHBoxLayout()
        hero.setSpacing(22)
        self.growth = Growth()
        hero.addWidget(self.growth)
        info = QVBoxLayout()
        info.setSpacing(4)
        info.addStretch()
        history = QHBoxLayout()
        history.setSpacing(6)
        history.addWidget(QLabel("Couch Potatoes", objectName="crop"))
        history.addStretch()
        self.older = button("older", "", lambda: self.show_index(self.index + 1))
        self.newer = button("newer", "", lambda: self.show_index(self.index - 1))
        for control, name in ((self.older, "Older reading"), (self.newer, "Newer reading")):
            control.setFixedSize(26, 24)
            control.setAccessibleName(name)
            control.setToolTip(name)
            history.addWidget(control)
        info.addLayout(history)
        self.times = QHBoxLayout()
        self.times.setSpacing(12)
        self.stage = QLabel(objectName="plantCaption", wordWrap=True)
        self.remaining = QLabel(objectName="plantTime")
        self.note = QLabel(objectName="timeNote")
        self.elder_label = QLabel("Until Elder", objectName="plantCaption")
        self.elder_remaining = QLabel(objectName="elderTime")
        current = QVBoxLayout()
        current.setSpacing(2)
        current.addWidget(self.stage)
        current.addWidget(self.remaining)
        current.addWidget(self.note)
        self.times.addLayout(current, 1)
        elder = QVBoxLayout()
        elder.setSpacing(2)
        elder.addWidget(self.elder_label)
        elder.addWidget(self.elder_remaining)
        self.times.addLayout(elder)
        info.addLayout(self.times)
        self.deadline = self.elder_deadline = None
        self.timer = QTimer(self, interval=1000)
        self.timer.timeout.connect(self.tick)
        info.addStretch()
        hero.addLayout(info, 1)
        layout.addLayout(hero)

        self.details = QWidget()
        layout.addWidget(self.details)
        body = QVBoxLayout(self.details)
        body.setContentsMargins(0, 22, 0, 0)
        body.setSpacing(0)
        health = QHBoxLayout()
        health.setSpacing(9)
        self.indicator = QLabel()
        self.health = QLabel(objectName="plantHealth", wordWrap=True)
        health.addWidget(self.indicator)
        health.addWidget(self.health, 1)
        body.addLayout(health)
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
        stage_color = colors["error" if self.growth.tone == "error" else "secondary"]
        self.stage.setStyleSheet(f"color: {stage_color}")
        self.counts.setStyleSheet("color: " + colors[self.effect_tone])
        self.listing.recolor(colors)
        self.missing.recolor(colors)
        self.growth.update()
        for arrow, name in ((self.older, "older"), (self.newer, "newer")):
            arrow.setIcon(QIcon(pixmap(name, colors["muted"], 16)))
        symbol = "check" if self.tone == "success" else "info"
        self.indicator.setPixmap(pixmap(symbol, colors[self.tone], 18))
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
        return f"≈ {prefix}{hours:02d}:{minutes:02d}:{seconds:02d}"

    def tick(self):
        now = time.time()
        left = elder_left = 0
        if self.deadline is not None:
            reading = self.records[0]
            # Both clocks and the dial advance from the same observed point, even
            # across a restart or a sleeping computer. History stays as scanned.
            now = max(now, reading.observed_at)
            left = max(0, math.ceil(self.deadline - now))
            elder_left = max(0, math.ceil(self.elder_deadline - now))
            progress = reading.progress + 100 * (now - reading.observed_at) / self.stage_seconds
            self.growth.show_progress(min(99.9, round(progress, 1)) if left else 100)
        self.remaining.setVisible(left > 0)
        if left:
            self.remaining.setText(self.format_time(left))
        if self.elder_deadline != self.deadline:
            self.elder_remaining.setText(self.format_time(elder_left) if elder_left else "Estimate elapsed")
        if self.index:
            self.note.setText(f"Earlier reading   ·   {self.index + 1} of {len(self.records)}")
        else:
            self.note.setText("Estimate elapsed" if self.deadline and not left else "")
        self.note.setVisible(bool(self.note.text()))
        if not elder_left:
            self.timer.stop()
        elif self.isVisible() and not self.timer.isActive():
            self.timer.start()

    def showEvent(self, event):
        super().showEvent(event)
        self.tick()

    def hideEvent(self, event):
        self.timer.stop()
        super().hideEvent(event)

    def load(self, records):
        self.records = records
        self.show_index(0)

    def show_index(self, index):
        self.index = min(max(0, index), max(0, len(self.records) - 1))
        reading = self.records[self.index] if self.records else None
        self.growth.show_reading(reading)
        self.details.setVisible(bool(reading))
        self.deadline = self.elder_deadline = None
        self.tone = "muted"
        if reading:
            stage = reading.stage or "Stage unknown"
            if reading.condition:
                stage = f"{stage}   ·   {reading.condition}" if reading.stage else reading.condition
            elif reading.stage in STAGES[:-1]:
                target = STAGES[STAGES.index(reading.stage) + 1]
                stage += f"   →   {target}"
            self.stage.setText(stage)
            try:
                estimate = growth_estimate(reading)
            except (ImportError, OSError, ValueError, KeyError, TypeError, AttributeError):
                estimate = GrowthEstimate({})
            if (not self.index and reading.progress is not None and estimate.hours is not None
                    and not reading.condition):
                self.deadline = reading.observed_at + estimate.hours * 3600
                self.stage_seconds = estimate.stage_hours * 3600
                self.elder_deadline = reading.observed_at + estimate.elder_hours * 3600
            summary, self.tone = health_summary(reading)
            self.health.setText(summary)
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
            self.stage.setText("Plant details update automatically after each gardening run.")
        show_elder = self.elder_deadline != self.deadline
        self.elder_label.setVisible(show_elder)
        self.elder_remaining.setVisible(show_elder)
        self.times.setStretch(1, int(show_elder))
        self.tick()
        self.older.setVisible(len(self.records) > 1)
        self.newer.setVisible(len(self.records) > 1)
        self.older.setEnabled(self.index < len(self.records)-1)
        self.newer.setEnabled(self.index > 0)
        self.recolor(self.colors)
        self.resize_panel()
