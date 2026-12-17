"""Event-driven trivia progress. One arc per quiz, one tick per question."""
from datetime import datetime
import time

from PySide6.QtCore import QEasingCurve, QRectF, Qt, QTimer, QVariantAnimation
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import QWidget

from src.launcher_theme import DARK


def format_run_time(elapsed):
    hours, rest = divmod(int(elapsed), 3600)
    minutes, seconds = divmod(rest, 60)
    return (f"{hours:02}:" if hours else "") + f"{minutes:02}:{seconds:02}"


class RunTimer(QWidget):
    """Cumulative time for the visible batch. The dial makes one turn a minute."""
    def __init__(self):
        super().__init__()
        self.colors = DARK
        self.label = "Total run time"
        self.setFixedHeight(50)
        self.setToolTip("Time spent running this batch, including retries. Pauses between runs.")
        self.tick = QTimer(self, interval=200)
        self.tick.timeout.connect(self.advance)
        self.show_total(0)

    def show_total(self, seconds):
        self.tick.stop()
        self.base = seconds
        self.started = None
        self.setVisible(seconds > 0)
        self.advance()

    def start(self):
        self.started = time.monotonic()
        self.show()
        self.tick.start()
        self.advance()

    def advance(self):
        self.elapsed = self.base
        if self.started is not None:
            self.elapsed += time.monotonic() - self.started
        self.display = format_run_time(self.elapsed)
        self.setAccessibleName(f"{self.label} {self.display}")
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        muted = QColor(self.colors["muted"])
        accent = QColor(self.colors["success"]) if self.started is not None else muted
        painter.fillRect(0, 12, self.width(), 1, QColor(self.colors["field"]))
        painter.save()
        painter.translate(10, 35)
        painter.setPen(QPen(accent, 1.5, Qt.SolidLine, Qt.RoundCap))
        painter.drawLine(-2, -10, 2, -10)
        painter.drawEllipse(QRectF(-7.5, -7.5, 15, 15))
        painter.rotate(self.elapsed % 60 * 6)
        painter.drawLine(0, 0, 0, -4)
        painter.restore()
        box = QRectF(28, 20, self.width() - 28, 29)
        painter.setPen(muted)
        painter.drawText(box, Qt.AlignLeft | Qt.AlignVCenter, self.label)
        font = self.font()
        font.setPixelSize(19)
        font.setWeight(QFont.DemiBold)
        painter.setFont(font)
        painter.setPen(QColor(self.colors["text"]))
        painter.drawText(box, Qt.AlignRight | Qt.AlignVCenter, self.display)
        painter.end()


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
        self.quiz = self.question = self.answered = 0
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
            self.answered = 0
        elif event.code == "quiz.question":
            self.question = event.number
            self.answered = self.question - 1
        elif event.code == "quiz.results":
            # The site resumed mid-quiz. Reward confirmation is still separate.
            self.question = self.answered = 12
        elif event.code in ("quiz.read", "reward.start") and self.question > self.answered:
            # The worker emits quiz.read only after the guarded navigation click.
            self.answered = self.question
        elif event.code == "reward.returned" and self.quiz > self.completed:
            # The twelfth question alone doesn't confirm a finished quiz.
            self.completed = self.quiz
            self.answered = 12
        else:
            return
        self.motion.stop()
        self.fraction = 1.0
        if event.code in ("quiz.read", "reward.start", "reward.returned"):
            self.fraction = 0.0
            self.motion.start()
        self.refresh()

    @property
    def question_fill(self):
        if self.finished or self.answered < self.question:
            return self.answered
        return max(0, self.answered - 1 + self.fraction)

    @property
    def quiz_fill(self):
        return self.completed - (1 - self.fraction if self.finished else 0)

    def refresh(self):
        self.finished = self.quiz > 0 and self.quiz == self.completed
        if self.reset_at:
            self.title = "All quizzes complete"
            due = datetime.fromtimestamp(self.reset_at).strftime("%a, %I:%M %p").replace(" 0", " ")
            self.caption = f"Estimated reset · {due}"
        elif self.quiz:
            self.title = f"Quiz {self.quiz} of {self.total}"
            self.caption = f"Question {self.question} of 12" if self.question else "Opening quiz…"
            if self.answered == 12:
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
        active = QColor(self.colors["active"])
        rect = QRectF(5, 6, 76, 76)
        # Cap decorative segments for large custom databases.
        count = min(self.total or 1, 48)
        step = 360 / count
        gap = min(5, step / 4) if count > 1 else 0
        done = self.quiz_fill
        for i in range(count):
            start = round((90 - i * step - gap / 2) * 16)
            span = -round((step - gap) * 16)
            base = active if i == self.quiz - 1 else track
            painter.setPen(QPen(base, 4, Qt.SolidLine, Qt.FlatCap))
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
            painter.fillRect(tick, active if i == self.question - 1 else track)
            if self.question_fill > i:
                tick.setWidth(length * min(1, self.question_fill - i))
                painter.fillRect(tick, accent)
        painter.end()
