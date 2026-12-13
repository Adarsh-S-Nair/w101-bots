"""Event-driven trivia progress. One arc per quiz, one tick per question."""
from datetime import datetime

from PySide6.QtCore import QEasingCurve, QRectF, Qt, QVariantAnimation
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QWidget

from src.launcher_theme import DARK


class TriviaProgress(QWidget):
    def __init__(self):
        super().__init__()
        self.setFixedHeight(88)
        self.colors = DARK
        self.motion = QVariantAnimation(self, duration=320)
        self.motion.setEasingCurve(QEasingCurve.OutCubic)
        self.motion.setStartValue(0.0)
        self.motion.setEndValue(1.0)
        self.motion.valueChanged.connect(self.update_frame)
        self.reset()

    def reset(self, total=0, completed=0, reset_at=None):
        self.motion.stop()
        self.fraction = 1.0
        self.total, self.completed = total, completed
        self.quiz = self.question = 0
        self.reset_at = reset_at
        self.refresh()

    def update_frame(self, value):
        self.fraction = value
        self.update()

    def consume(self, event):
        if event.code == "quiz.plan":
            self.total = event.total
        elif event.code == "quiz.resume":
            self.reset(event.total, event.number)
            return
        elif event.code == "quiz.open":
            self.total, self.quiz, self.question = event.total, event.number, 0
        elif event.code == "quiz.question":
            self.question = event.number
        elif event.code == "reward.returned" and self.quiz > self.completed:
            # The twelfth question alone doesn't confirm a finished quiz.
            self.completed = self.quiz
        else:
            return
        self.refresh()
        if event.code in ("quiz.question", "reward.returned"):
            self.motion.stop()
            self.motion.start()

    def refresh(self):
        self.finished = self.quiz > 0 and self.quiz == self.completed
        if self.reset_at:
            self.title = "All quizzes complete"
            due = datetime.fromtimestamp(self.reset_at).strftime("%a, %I:%M %p").replace(" 0", " ")
            self.caption = f"Estimated reset · {due}"
        elif self.quiz:
            self.title = f"Quiz {self.quiz} of {self.total}"
            self.caption = f"Question {self.question} of 12" if self.question else "Opening quiz…"
            if self.finished:
                self.caption = "12 questions complete"
        elif self.completed:
            self.title = f"{self.completed} of {self.total} complete"
            self.caption = "Resume with the next quiz"
        else:
            self.title = f"{self.total} quizzes" if self.total else "Quiz progress"
            self.caption = "12 questions per quiz"
        self.setAccessibleName(f"{self.completed} completed. {self.title}. {self.caption}.")
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        ink = QColor(self.colors["text"])
        muted = QColor(self.colors["muted"])
        track = QColor(self.colors["border"])
        accent = QColor(self.colors["success"])
        rect = QRectF(5, 6, 76, 76)
        # Cap decorative segments for large custom databases.
        count = min(self.total or 1, 48)
        step = 360 / count
        gap = min(5, step / 4) if count > 1 else 0
        done = self.completed - (1 - self.fraction if self.finished else 0)
        for i in range(count):
            start = round((90 - i * step - gap / 2) * 16)
            span = -round((step - gap) * 16)
            painter.setPen(QPen(track, 4, Qt.SolidLine, Qt.FlatCap))
            painter.drawArc(rect, start, span)
            filled = min(1, done * count / max(1, self.total) - i)
            if filled > 0:
                painter.setPen(QPen(accent, 4, Qt.SolidLine, Qt.FlatCap))
                painter.drawArc(rect, start, round(span * filled))

        def text(box, value, size, color, centered=False, bold=False):
            font = self.font()
            font.setPixelSize(size)
            font.setBold(bold)
            painter.setFont(font)
            painter.setPen(color)
            alignment = Qt.AlignCenter if centered else Qt.AlignLeft | Qt.AlignVCenter
            painter.drawText(QRectF(*box), alignment, value)

        text((5, 17, 76, 32), str(self.completed), 24, ink, True, True)
        text((5, 46, 76, 20), "done", 12, muted, True)
        x = 108
        width = self.width() - x
        summary = self.completed and not self.quiz
        text((x, 18 if summary else 7, width, 24), self.title, 16, ink, bold=True)
        text((x, 45 if summary else 33, width, 20), self.caption, 13, muted)
        if summary:
            painter.end()
            return
        length = (width - 11 * 4) / 12
        for i in range(12):
            tick = QRectF(x + i * (length + 4), 67, length, 5)
            painter.fillRect(tick, track)
            if self.finished or i < self.question - 1:
                painter.fillRect(tick, ink)
            elif i == self.question - 1:
                tick.setWidth(length * self.fraction)
                painter.fillRect(tick, accent)
        painter.end()
