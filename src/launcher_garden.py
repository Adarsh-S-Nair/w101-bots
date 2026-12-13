"""A history of individual Couch Potato tooltip readings, newest first."""
from datetime import datetime

from PySide6.QtCore import Qt, QRectF, QEasingCurve, QVariantAnimation, Signal
from PySide6.QtGui import QColor, QIcon, QPainter
from PySide6.QtWidgets import QFrame, QGridLayout, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from src.garden_status import STAGES
from src.launcher_theme import DARK
from src.launcher_widgets import button, pixmap


class Growth(QWidget):
    """Plot the current stage and, when readable, its green progress bar."""
    def __init__(self):
        super().__init__()
        self.colors = DARK
        self.setFixedHeight(48)
        self.stage = 0
        self.fraction = 0.0
        self.motion = QVariantAnimation(self, duration=360)
        self.motion.setEasingCurve(QEasingCurve.OutCubic)
        self.motion.setStartValue(0.0)
        self.motion.setEndValue(1.0)
        self.motion.valueChanged.connect(lambda _: self.update())

    def show_stage(self, stage, progress=None):
        self.stage = STAGES.index(stage) + 1 if stage else 0
        self.fraction = 1 if stage == "Elder" else (progress or 0) / 100
        self.setAccessibleName("Growth stage " + (stage or "unknown"))
        self.motion.stop()
        if self.stage:
            self.motion.start()
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        width = (self.width() - 18) / 4
        fill = self.motion.currentValue() * (self.stage - 1 + self.fraction)
        for i, name in enumerate(STAGES):
            x = i * (width + 6)
            track = QRectF(x, 9, width, 4)
            painter.fillRect(track, QColor(self.colors["border"]))
            if i < self.stage:
                track.setWidth(width * min(1, max(0, fill - i)))
                painter.fillRect(track, QColor(self.colors["success"]))
                if i == self.stage - 1 and self.stage < 4 and fill >= i:
                    painter.setPen(Qt.NoPen)
                    painter.setBrush(QColor(self.colors["success"]))
                    painter.drawEllipse(QRectF(max(0, track.right()-4), 7, 8, 8))
            current = self.stage == i + 1
            font = self.font()
            font.setPixelSize(12)
            font.setBold(current)
            painter.setFont(font)
            painter.setPen(QColor(self.colors["success" if current else "muted"]))
            painter.drawText(QRectF(x, 17, width, 22), Qt.AlignCenter, name)
        painter.end()


class GardenPanel(QWidget):
    resized = Signal()

    def __init__(self, scan):
        super().__init__()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        head = QHBoxLayout()
        head.setSpacing(8)
        self.leaf = QLabel()
        head.addWidget(self.leaf)
        head.addWidget(QLabel("Couch Potatoes", objectName="crop"))
        head.addStretch()
        self.scan = button("scan", " Scan plant", scan)
        self.scan.setToolTip("Read the plant you hover over in Wizard101. No gardening actions.")
        head.addWidget(self.scan)
        layout.addLayout(head)
        self.growth = Growth()
        layout.addWidget(self.growth)
        self.fields = QGridLayout()
        self.fields.setHorizontalSpacing(9)
        self.fields.setVerticalSpacing(9)
        self.fields.setColumnStretch(2, 1)
        self.values = {}
        self.icons = {}
        for i, name in enumerate(("State", "Needs", "Pests", "Likes", "Dislikes")):
            icon, value = QLabel(), QLabel()
            value.setWordWrap(True)
            value.setTextFormat(Qt.PlainText)
            self.icons[name], self.values[name] = icon, value
            self.fields.addWidget(icon, i, 0, Qt.AlignTop)
            self.fields.addWidget(QLabel(name, objectName="muted"), i, 1, Qt.AlignTop)
            self.fields.addWidget(value, i, 2)
        self.fields.setColumnMinimumWidth(1, 56)
        layout.addLayout(self.fields)
        layout.addSpacing(13)
        line = QFrame(objectName="divider")
        line.setFixedHeight(1)
        layout.addWidget(line)
        history = QHBoxLayout()
        self.stamp = QLabel(objectName="muted")
        history.addWidget(self.stamp)
        history.addStretch()
        self.older = button("older", "", lambda: self.show_index(self.index + 1))
        self.newer = button("newer", "", lambda: self.show_index(self.index - 1))
        for control, name in ((self.older, "Older scan"), (self.newer, "Newer scan")):
            control.setFixedSize(25, 26)
            control.setAccessibleName(name)
            control.setToolTip(name)
            history.addWidget(control)
        layout.addSpacing(6)
        layout.addLayout(history)
        self.recolor(DARK)
        self.load([])

    def recolor(self, colors):
        self.colors = self.growth.colors = colors
        self.growth.update()
        self.leaf.setPixmap(pixmap("leaf", colors["success"], 21))
        self.scan.setIcon(QIcon(pixmap("scan", colors["text"], 16)))
        self.older.setIcon(QIcon(pixmap("older", colors["muted"], 16)))
        self.newer.setIcon(QIcon(pixmap("newer", colors["muted"], 16)))
        icons = {"State": ("state", "muted"), "Likes": ("plus", "success"), "Pests": ("pest", "muted"),
                 "Dislikes": ("minus", "error"), "Needs": ("drop", "warning")}
        for name, (symbol, color) in icons.items():
            self.icons[name].setPixmap(pixmap(symbol, colors[color], 16))
        if hasattr(self, "records"):
            self.show_index(self.index)

    def load(self, records):
        self.records = records
        self.show_index(0)

    def show_index(self, index):
        self.index = min(max(0, index), max(0, len(self.records) - 1))
        reading = self.records[self.index] if self.records else None
        self.growth.show_stage(reading.stage if reading else None, reading.progress if reading else None)
        for key, label in self.values.items():
            text = ""
            if reading:
                if key == "State":
                    entries = [reading.stage, reading.condition]
                    if reading.progress is not None and reading.stage in STAGES[:-1]:
                        target = STAGES[STAGES.index(reading.stage) + 1]
                        entries.append(f"~{reading.progress}% toward {target}")
                elif key == "Pests":
                    entries = [reading.pests]
                else:
                    entries = getattr(reading, key.lower())
                if key in ("Likes", "Dislikes"):
                    entries = [name.replace(" ", "\u00a0") for name in entries]
                text = "\u00a0 ·  ".join(filter(None, entries))
            label.setText(text or ("Not seen" if reading else "—"))
            color = "text" if text else "muted"
            if key == "State" and reading and reading.condition in ("Wilting", "Dead"):
                color = "error"
            label.setStyleSheet("color: " + self.colors[color])
        if reading:
            when = datetime.fromtimestamp(reading.observed_at).strftime("%b %d, %I:%M:%S %p")
            source = "Screenshot" if reading.source == "image" else "Plant scan"
            position = f"  ·  {self.index + 1} of {len(self.records)}" if len(self.records) > 1 else ""
            self.stamp.setText(source + "  ·  " + when + position)
        else:
            self.stamp.setText("Open Gardening with G and hover over a plant to scan.")
        self.older.setVisible(len(self.records) > 1)
        self.newer.setVisible(len(self.records) > 1)
        self.older.setEnabled(self.index < len(self.records)-1)
        self.newer.setEnabled(self.index > 0)
        self.resized.emit()
