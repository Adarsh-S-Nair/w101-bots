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
        hint = ""
        if self.percent is not None:
            target = STAGES[STAGES.index(reading.stage) + 1]
            hint = f"About {self.percent}% toward {target}"
            self.motion.start()
        self.setAccessibleName(hint or "Couch Potatoes")
        self.setToolTip(hint)
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        accent = QColor(self.colors[self.tone])
        painter.translate(47, 47)
        filled = 50 if self.complete else round((self.percent or 0) * self.motion.currentValue() / 2)
        painter.save()
        for tick in range(50):
            painter.setPen(QPen(accent if tick < filled else QColor(self.colors["track"]), 2))
            painter.drawLine(0, -45, 0, -36 if tick % 5 == 0 else -39)
            painter.rotate(7.2)
        painter.restore()
        if self.percent is None:
            symbol = "check" if self.complete else "leaf"
            painter.drawPixmap(-16, -16, pixmap(symbol, accent.name(), 32))
        else:
            font = self.font()
            font.setPixelSize(20)
            font.setBold(True)
            painter.setFont(font)
            painter.setPen(QColor(self.colors["text"]))
            painter.drawText(QRectF(-36, -20, 72, 40), Qt.AlignCenter, f"{self.percent}%")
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
    """Reveal each plant effect as the section expands."""
    ICONS = {"Garden Gnomes": "gnome", "King Parsley": "crown", "Ultra King Parsley": "crown",
             "This house": "house", "Litter": "bin", "Sandwich Station": "sandwich", "Pixie": "spark"}
    ROW = 30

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
        self.update()

    def populate(self, reading, modifiers):
        self.rows.clear()
        for name, items in (("Likes", reading.likes), ("Dislikes", reading.dislikes)):
            if not items:
                self.rows.append((f"No {name.lower()} detected", None, None))
                continue
            self.rows.append((f"{name}   {len(items)}", None, "Stage time"))
            for item in sorted(items, key=lambda label: -abs(modifiers.get(label, 0))):
                percent = modifiers.get(item)
                change = None if percent is None else -percent
                label = "" if change is None else f"{change:+g}%".replace("-", "−")
                self.rows.append((item, change, label))
        self.setAccessibleName(", ".join(f"{name} {label or ''}" for name, _, label in self.rows))
        self.reveal(self.fraction)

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
            heading = label is None or label == "Stage time"
            font = self.font()
            font.setPixelSize(12 if heading else 14)
            painter.setFont(font)
            painter.setPen(QColor(self.colors["muted" if heading else "text"]))
            if not heading:
                painter.drawPixmap(0, 6, self.icons[name])
            painter.drawText(0 if heading else 28, 0, self.width()-150, self.ROW,
                             Qt.AlignLeft | Qt.AlignVCenter, name)
            if change is not None:
                color = QColor(self.colors["success" if change < 0 else "warning"])
                # Five segments span the largest configured effect (25%).
                for tick in range(5):
                    bar = QRectF(self.width()-127 + tick*14, 13, 10, 4)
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
        info.addWidget(QLabel("Couch Potatoes", objectName="crop"))
        self.stage = QLabel(objectName="plantCaption", wordWrap=True)
        info.addWidget(self.stage)
        self.clock = QLabel()
        self.remaining = QLabel(objectName="plantTime")
        self.remaining.setToolTip("Estimated from the growth bar and detected likes and dislikes. "
                                  "The next gardening run confirms the stage.")
        self.note = QLabel(objectName="timeNote")
        self.deadline = None
        self.timer = QTimer(self, interval=1000)
        self.timer.timeout.connect(self.tick)
        history = QHBoxLayout()
        history.setSpacing(6)
        history.addWidget(self.clock)
        history.addWidget(self.remaining)
        history.addWidget(self.note)
        history.addStretch()
        self.older = button("older", "", lambda: self.show_index(self.index + 1))
        self.newer = button("newer", "", lambda: self.show_index(self.index - 1))
        for control, name in ((self.older, "Older reading"), (self.newer, "Newer reading")):
            control.setFixedSize(26, 24)
            control.setAccessibleName(name)
            control.setToolTip(name)
            history.addWidget(control)
        info.addLayout(history)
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
        self.preferences.setToolTip("Each effect applies to the remaining stage time. "
                                    "The combined effect is rounded.")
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
        self.expand = QVariantAnimation(self, duration=360)
        self.expand.setStartValue(0.0)
        self.expand.setEndValue(1.0)
        self.expand.setEasingCurve(QEasingCurve.InOutCubic)
        self.expand.valueChanged.connect(self.animate_preferences)
        body.addWidget(self.listing)
        self.colors = DARK
        self.effect_tone = "muted"
        self.load([])

    def recolor(self, colors):
        self.colors = self.growth.colors = colors
        stage_color = colors["error" if self.growth.tone == "error" else "secondary"]
        self.stage.setStyleSheet(f"color: {stage_color}")
        self.clock.setPixmap(pixmap("clock", colors["success"], 16))
        self.counts.setStyleSheet("color: " + colors[self.effect_tone])
        self.listing.recolor(colors)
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

    def tick(self):
        left = max(0, math.ceil(self.deadline - time.time())) if self.deadline else 0
        if not left:
            self.timer.stop()
            self.clock.hide()
            self.remaining.hide()
            if self.index:
                self.note.setText(f"Earlier reading   ·   {self.index + 1} of {len(self.records)}")
            else:
                self.note.setText("Estimate elapsed" if self.deadline else "")
            self.note.setVisible(bool(self.note.text()))
            return
        days, rest = divmod(left, 86400)
        hours, rest = divmod(rest, 3600)
        minutes, seconds = divmod(rest, 60)
        prefix = f"{days}d " if days else ""
        self.remaining.setText(f"{prefix}{hours:02d}:{minutes:02d}:{seconds:02d}")
        self.note.setText("est. remaining")
        self.note.show()
        self.clock.show()
        self.remaining.show()
        if self.isVisible() and not self.timer.isActive():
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
        self.deadline = None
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
            summary, self.tone = health_summary(reading)
            self.health.setText(summary)
            self.listing.populate(reading, estimate.modifiers)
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
        self.tick()
        self.older.setVisible(len(self.records) > 1)
        self.newer.setVisible(len(self.records) > 1)
        self.older.setEnabled(self.index < len(self.records)-1)
        self.newer.setEnabled(self.index > 0)
        self.recolor(self.colors)
        self.resize_panel()
