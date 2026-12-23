"""Read-only, keyboard accessible shortcuts on Home."""
from html import escape
from math import ceil

from PySide6.QtCore import QEasingCurve, QRectF, Qt, QVariantAnimation
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QSizePolicy, QVBoxLayout, QWidget

from src.launcher_theme import DARK
from src.launcher_widgets import Sidebar, pixmap, section_label
from src.pet_builds import ATTRIBUTES


class Meter(QWidget):
    """One segment per quiz, or one continuous track for growth toward Elder."""

    def __init__(self):
        super().__init__()
        self.setFixedHeight(10)
        self.colors = DARK
        self.set_reading(0, "muted")
        self.motion = QVariantAnimation(self, duration=420)
        self.motion.setStartValue(0.)
        self.motion.setEndValue(1.)
        self.motion.setEasingCurve(QEasingCurve.OutCubic)
        self.motion.valueChanged.connect(lambda _: self.update())

    def set_reading(self, fraction, tone, segments=1):
        self.fraction = min(1., max(0., fraction))
        self.tone = tone
        self.segments = max(1, segments)
        self.update()

    def showEvent(self, event):
        super().showEvent(event)
        self.motion.start()

    def hideEvent(self, event):
        self.motion.stop()
        super().hideEvent(event)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(Qt.NoPen)
        gap = 4
        step = (self.width() + gap) / self.segments
        filled = self.fraction * self.segments * self.motion.currentValue()
        for i in range(self.segments):
            rect = QRectF(i * step, 2, step - gap, 6)
            painter.setBrush(QColor(self.colors["track"]))
            painter.drawRoundedRect(rect, 3, 3)
            if filled > i:
                rect.setWidth(rect.width() * min(1., filled - i))
                painter.setBrush(QColor(self.colors[self.tone]))
                painter.drawRoundedRect(rect, 3, 3)
        painter.end()


def label(style, text=""):
    field = QLabel(text, objectName=style)
    field.setTextFormat(Qt.PlainText)
    return field


class BotTile(QPushButton):
    def __init__(self, name, callback):
        timed = name in ("Trivia", "Gardening")
        super().__init__(objectName="botRow")
        self.name = name
        self.clicked.connect(callback)
        self.setCursor(Qt.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.setFixedHeight(146 if timed else 80)
        self.colors, self.tone = DARK, "text"
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 17, 0, 17)
        box.setSpacing(0)
        head = QHBoxLayout()
        head.setSpacing(8)
        self.symbol = QLabel()
        self.symbol.setFixedSize(20, 20)
        self.title = label("botTitle", section_label(name))
        self.arrow = QLabel()
        self.status = label("tileStatus")
        head.addWidget(self.symbol)
        head.addWidget(self.title)
        head.addStretch()
        head.addWidget(self.status)
        head.addWidget(self.arrow)
        box.addLayout(head)
        box.addStretch()
        self.value = label("tileValue")
        self.meter = None
        if timed:
            self.deadline = None
            self.primary = label("tileTime")
            self.caption = label("tileCaption")
            self.when = label("tileNote")
            timing = QHBoxLayout()
            timing.addWidget(self.primary)
            timing.addStretch()
            detail = QVBoxLayout()
            detail.setSpacing(1)
            for item in (self.caption, self.when):
                detail.addWidget(item, 0, Qt.AlignRight)
            timing.addLayout(detail)
            box.addLayout(timing)
            box.addStretch()
            self.meter = Meter()
            box.addWidget(self.meter)
            box.addSpacing(5)
        foot = QHBoxLayout()
        foot.setSpacing(5)
        if name == "Pets":
            head.insertWidget(head.indexOf(self.status), self.value)
            self.caps, self.icons = [], []
            for _ in ATTRIBUTES:
                if self.icons:
                    foot.addStretch()
                icon, number = QLabel(), label("tileStat")
                self.icons.append(icon)
                self.caps.append(number)
                foot.addWidget(icon)
                foot.addWidget(number)
        else:
            self.note = label("tileNote")
            foot.addWidget(self.value)
            foot.addStretch()
            foot.addWidget(self.note)
        if name == "Farming":
            self.session = "unknown"
        box.addLayout(foot)
        for child in self.findChildren(QWidget):
            child.setAttribute(Qt.WA_TransparentForMouseEvents)

    def timing(self, primary, caption="", when="", tone="text"):
        self.deadline = None
        self.primary.setText(primary)
        self.caption.setText(caption)
        self.when.setText(when)
        self.tone = tone
        self.primary.setStyleSheet("color: " + self.colors[tone])

    def countdown(self, deadline, now, caption, when):
        self.timing("", caption, when)
        self.deadline = deadline
        self.tick(now)

    def tick(self, now):
        seconds = max(0, ceil(self.deadline - now))
        hours, rest = divmod(seconds, 3600)
        minutes, seconds = divmod(rest, 60)
        self.primary.setText(f"{hours:02}:{minutes:02}:{seconds:02}")

    def display(self, value, note, status=""):
        self.value.setText(value)
        if self.name != "Pets":
            self.note.setText(note)
        self.status.setText(status)
        fields = [self.title.text(), status]
        if self.meter:
            fields.extend([self.caption.text(), self.when.text() if self.deadline else self.primary.text()])
            if not self.deadline:
                fields.append(self.when.text())
        fields.extend([value, note])
        self.setAccessibleName(". ".join(filter(None, fields)))

    def session_changed(self, state, mode):
        self.session = state
        title, tone, hint = {
            "closed": ("Game closed", "muted", "Open the game first" if mode == "Already in game"
                       else "Will open Wizard101"),
            "launcher": ("Launcher open", "active", "Sign-in screen"),
            "client": ("Game open", "success", "Keep the game in front"),
            "multiple": ("Multiple windows", "warning", "Leave one game open"),
            "unknown": ("Status unavailable", "warning", "Check Wizard101"),
        }[state]
        self.status.setStyleSheet("color: " + self.colors[tone])
        self.display(mode, hint, title)

    def show_pet(self, pets):
        count = len(pets.builds)
        build = pets.original if pets.original in pets.builds else next(iter(pets.builds), None)
        if pets.read_error:
            build = None
        for i, number in enumerate(self.caps):
            number.setText(str(build.caps[i]) if build else "–")
        if build:
            title = self.value.fontMetrics().elidedText(build.name, Qt.ElideRight, 170)
            self.display(title, "", f"·  {count} goal{'s' if count != 1 else ''}")
            detail = " · ".join(f"{key} {v}" for key, v in zip(ATTRIBUTES, build.caps))
            self.setToolTip(f"<b>{escape(build.name)}</b> · {escape(build.body)}<br>Base caps · {detail}")
            self.setAccessibleName(f"Pets. {build.name}. {detail}. {count} saved goals.")
        else:
            self.display("Goals unavailable" if pets.read_error else "No saved goals", "")
            self.setToolTip("Check saved goals" if pets.read_error else "Plan your first pet")

    def recolor(self, colors):
        self.colors = colors
        self.symbol.setPixmap(pixmap(Sidebar.ICONS[self.name], colors["secondary"], 20))
        self.arrow.setPixmap(pixmap("newer", colors["dim"], 15))
        if self.meter:
            self.primary.setStyleSheet("color: " + colors[self.tone])
            self.meter.colors = colors
            self.meter.update()
        elif self.name == "Farming":
            self.session_changed(self.session, self.value.text())
        else:
            for icon, name in zip(self.icons, ATTRIBUTES):
                icon.setPixmap(pixmap(name, colors["muted"], 17))
