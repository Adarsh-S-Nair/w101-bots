"""Expandable activity rows and a copyable, sanitized per-run report."""
from collections import deque
from dataclasses import asdict
import json

from PySide6.QtCore import QAbstractAnimation, Qt, QTimer, QSize, QVariantAnimation
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QApplication, QHBoxLayout, QHeaderView, QLabel, QStyledItemDelegate,
                               QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

from src.launcher import ROOT
from src.launcher_activity import Event, timestamp
from src.launcher_widgets import button

LABELS = {"success": "Done", "warning": "Check", "error": "Error", "info": "Step"}
REPORT = ROOT / "logs" / "launcher-latest.jsonl"


class ActivityRows(QStyledItemDelegate):
    """Stagger visible rows on open and animate only the newest step during a run."""
    def __init__(self, rows):
        super().__init__(rows)
        self.rows = rows
        self.motion = QVariantAnimation(self)
        self.motion.setStartValue(0.0)
        self.motion.setEndValue(1.0)
        self.motion.valueChanged.connect(lambda _: rows.viewport().update())
        self.reveal_all = False

    def reveal(self, all_rows=False):
        self.motion.stop()
        if not self.rows.isVisible() or not self.rows.topLevelItemCount():
            return
        self.reveal_all = all_rows
        self.motion.setDuration(420 if all_rows else 260)
        self.motion.start()

    def paint(self, painter, option, index):
        if (self.motion.state() != QAbstractAnimation.State.Running or index.parent().isValid()
                or not self.reveal_all and index.row() != self.rows.topLevelItemCount() - 1):
            return super().paint(painter, option, index)
        elapsed = self.motion.currentTime()
        if self.reveal_all:
            elapsed -= min(5, max(0, option.rect.top() // 33)) * 32
        fraction = 1 - (1 - min(1, max(0, elapsed / 260))) ** 3
        painter.save()
        painter.setClipRect(option.rect)
        painter.setOpacity(0.25 + 0.75 * fraction)
        painter.translate(0, round(7 * (1 - fraction)))
        super().paint(painter, option, index)
        painter.restore()


class ActivityPanel(QWidget):
    def __init__(self):
        super().__init__()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 10, 0, 0)
        layout.setSpacing(4)
        tools = QHBoxLayout()
        self.caption = QLabel("No recent activity", objectName="muted")
        tools.addWidget(self.caption)
        tools.addStretch()
        self.copy = button("copy", "Copy details", self.copy_details)
        self.copy.setToolTip("Copy a diagnostic report without raw browser or account text")
        tools.addWidget(self.copy)
        self.clear_button = button("clear", "Clear", self.clear)
        tools.addWidget(self.clear_button)
        layout.addLayout(tools)
        self.rows = QTreeWidget(objectName="events")
        self.animator = ActivityRows(self.rows)
        self.rows.setItemDelegate(self.animator)
        self.rows.setAnimated(True)
        self.rows.setColumnCount(3)
        self.rows.setHeaderHidden(True)
        self.rows.setRootIsDecorated(False)
        self.rows.setIndentation(0)
        self.rows.setSelectionMode(QTreeWidget.NoSelection)
        self.rows.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.rows.setExpandsOnDoubleClick(False)
        self.rows.setCursor(Qt.PointingHandCursor)
        self.rows.header().setStretchLastSection(False)
        self.rows.header().setSectionResizeMode(1, QHeaderView.Stretch)
        self.rows.setColumnWidth(0, 55)
        self.rows.setColumnWidth(2, 74)
        self.rows.setFixedHeight(204)
        self.rows.itemClicked.connect(self.expand)
        layout.addWidget(self.rows)
        self.history = deque(maxlen=600)
        self.recording = False
        self.clear()

    def showEvent(self, event):
        super().showEvent(event)
        self.animator.reveal(all_rows=True)

    def hideEvent(self, event):
        self.animator.motion.stop()
        super().hideEvent(event)

    def start_run(self, report=None):
        self.clear()
        self.report = report or REPORT
        self.copy.setEnabled(False)  # The active bot also uses the clipboard.
        try:
            self.report.parent.mkdir(parents=True, exist_ok=True)
            self.report.write_text("", encoding="utf-8")
            self.recording = True
        except OSError:
            self.recording = False

    def restore(self, report):
        """Replay the last local activity without writing it back or changing its times."""
        self.recording = False
        self.clear()
        try:
            with report.open(encoding="utf-8") as stream:
                for line in deque(stream, maxlen=self.history.maxlen):
                    try:
                        data = json.loads(line)
                        stamp = data.pop("time")
                        event = Event(**data)
                        if event.level in LABELS and all(isinstance(value, str)
                                                         for value in (stamp, *data.values())):
                            self.add(event, stamp=stamp)
                    except (AttributeError, KeyError, TypeError, ValueError):
                        continue  # Ignore a partial line left by an interrupted worker.
        except (OSError, UnicodeError):
            pass

    def clear(self):
        self.animator.motion.stop()
        self.rows.clear()
        self.history.clear()
        self.caption.setText("No recent activity")

    def recolor(self, colors):
        self.colors = colors
        for i in range(self.rows.topLevelItemCount()):
            self.style_row(self.rows.topLevelItem(i))

    def style_row(self, row):
        level = row.data(1, Qt.UserRole)
        row.setForeground(0, QColor(self.colors[level]))
        row.setForeground(2, QColor(self.colors["muted"]))
        row.child(0).setForeground(0, QColor(self.colors["muted"]))

    def copy_details(self):
        if self.history:
            QApplication.clipboard().setText("\n".join(self.history))
            self.copy.setText("Copied")
            QTimer.singleShot(1500, self.copy, lambda: self.copy.setText("Copy details"))

    def expand(self, row, column):
        if row.parent() is None:
            row.setExpanded(not row.isExpanded())

    def add(self, event, *, stamp=None):
        stamp = stamp or timestamp()
        record = json.dumps({"time": stamp, **asdict(event)}, ensure_ascii=False)
        self.history.append(record)
        if self.recording:
            try:
                with self.report.open("a", encoding="utf-8") as file:
                    file.write(record + "\n")
            except OSError:
                self.recording = False
        self.caption.setText("Select a step for details")
        count = self.rows.topLevelItemCount()
        if count:
            previous = self.rows.topLevelItem(count - 1)
            if previous.data(0, Qt.UserRole) == event.code and (
                    event.code == "quiz.question" or previous.text(1) == event.title):
                self.rows.takeTopLevelItem(count - 1)
            elif count >= 200:
                self.rows.takeTopLevelItem(0)
        row = QTreeWidgetItem(self.rows, [LABELS[event.level], event.title, stamp[11:19]])
        row.setData(0, Qt.UserRole, event.code)
        row.setData(1, Qt.UserRole, event.level)
        row.setTextAlignment(2, Qt.AlignCenter)
        row.setSizeHint(0, QSize(55, 33))
        row.setToolTip(1, event.title)
        child = QTreeWidgetItem(row)
        child.setFirstColumnSpanned(True)
        detail = f"{event.code}   ·   {event.source}"
        if event.detail:
            detail = event.detail + "\n" + detail
        child.setText(0, detail)
        self.style_row(row)
        child.setSizeHint(0, QSize(0, 49 if event.detail else 30))
        self.rows.scrollToBottom()
        self.animator.reveal()
