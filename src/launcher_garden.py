"""Latest automatic Couch Potatoes observation and recent history."""
from datetime import datetime

from PySide6.QtCore import Qt, QRectF, QEasingCurve, QVariantAnimation, Signal
from PySide6.QtGui import QColor, QIcon, QPainter, QPen
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from src.garden_status import STAGES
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
        self.stamp = QLabel(objectName="plantTime")
        history = QHBoxLayout()
        history.setSpacing(4)
        history.addWidget(self.stamp, 1)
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
        row = QHBoxLayout(self.preferences)
        row.setContentsMargins(0, 0, 4, 0)
        row.addWidget(QLabel("Plant preferences", objectName="plantCaption"))
        row.addStretch()
        self.counts = QLabel(objectName="muted")
        self.chevron = QLabel()
        row.addWidget(self.counts)
        row.addSpacing(8)
        row.addWidget(self.chevron)
        body.addWidget(self.preferences)
        self.listing = QWidget()
        columns = QHBoxLayout(self.listing)
        columns.setContentsMargins(0, 2, 0, 12)
        columns.setSpacing(18)
        self.values = {}
        for name in ("Likes", "Dislikes"):
            col = QVBoxLayout()
            col.setSpacing(7)
            col.addWidget(QLabel(name, objectName="muted"))
            value = QLabel()
            self.values[name] = value
            col.addWidget(value)
            col.addStretch()
            columns.addLayout(col, 1)
        self.listing.hide()
        body.addWidget(self.listing)
        self.colors = DARK
        self.load([])

    def recolor(self, colors):
        self.colors = self.growth.colors = colors
        stage_color = colors["error" if self.growth.tone == "error" else "secondary"]
        self.stage.setStyleSheet(f"color: {stage_color}")
        for value in self.values.values():
            tone = "muted" if value.text() == "None detected" else "text"
            value.setStyleSheet("color: " + colors[tone])
        self.growth.update()
        for arrow, name in ((self.older, "older"), (self.newer, "newer")):
            arrow.setIcon(QIcon(pixmap(name, colors["muted"], 16)))
        symbol = "check" if self.tone == "success" else "info"
        self.indicator.setPixmap(pixmap(symbol, colors[self.tone], 18))
        direction = "up" if self.preferences.isChecked() else "down"
        self.chevron.setPixmap(pixmap(direction, colors["muted"], 16))

    def toggle_preferences(self):
        self.listing.setVisible(self.preferences.isChecked())
        self.recolor(self.colors)
        self.resized.emit()

    def load(self, records):
        self.records = records
        self.show_index(0)

    def show_index(self, index):
        self.index = min(max(0, index), max(0, len(self.records) - 1))
        reading = self.records[self.index] if self.records else None
        self.growth.show_reading(reading)
        self.details.setVisible(bool(reading))
        self.stamp.setVisible(bool(reading))
        self.tone = "muted"
        if reading:
            stage = reading.stage or "Stage unknown"
            if reading.condition:
                stage = f"{stage}   ·   {reading.condition}" if reading.stage else reading.condition
            elif reading.stage in STAGES[:-1]:
                target = STAGES[STAGES.index(reading.stage) + 1]
                stage += f"   →   {target}"
            self.stage.setText(stage)
            when = datetime.fromtimestamp(reading.observed_at).strftime("%b %d, %I:%M %p")
            prefix = "Earlier reading" if self.index else "Last checked"
            self.stamp.setText(f"{prefix}   {when}")
            summary, self.tone = health_summary(reading)
            self.health.setText(summary)
            counts = []
            for name, value in self.values.items():
                items = getattr(reading, name.lower())
                value.setText("\n".join(items) or "None detected")
                if items:
                    noun = name.lower() if len(items) > 1 else name.lower()[:-1]
                    counts.append(f"{len(items)} {noun}")
            self.counts.setText("   ·   ".join(counts) or "None detected")
            self.preferences.setAccessibleName("Plant preferences, " + self.counts.text())
        else:
            self.stage.setText("Plant details update automatically after each gardening run.")
        self.older.setVisible(len(self.records) > 1)
        self.newer.setVisible(len(self.records) > 1)
        self.older.setEnabled(self.index < len(self.records)-1)
        self.newer.setEnabled(self.index > 0)
        self.recolor(self.colors)
        self.resized.emit()
