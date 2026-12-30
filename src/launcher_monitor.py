"""Small non-activating status window for game workers."""
from base64 import b64decode
import ctypes
from ctypes import wintypes
import sys
import time

from PySide6.QtCore import QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QGuiApplication, QPainter, QPainterPath, QPixmap, QRegion
from PySide6.QtWidgets import QHBoxLayout, QLabel, QVBoxLayout, QWidget

from src.launcher_progress import format_run_time
from src.launcher_theme import GoldFrame, body_font
from src.widget_position import client_rect


def exclude_from_capture(window):
    """Require actual exclusion rather than the black rectangle on older Windows."""
    if sys.platform != "win32" or sys.getwindowsversion().build < 19041:
        return False
    user = ctypes.windll.user32
    handle = wintypes.HWND(int(window.winId()))
    affinity = wintypes.DWORD()
    exclude = 0x11  # WDA_EXCLUDEFROMCAPTURE
    return bool(user.SetWindowDisplayAffinity(handle, exclude)
                and user.GetWindowDisplayAffinity(handle, ctypes.byref(affinity))
                and affinity.value == exclude)


class TriviaMeters(QWidget):
    """Render the launcher's existing progress state on the passive window."""

    def __init__(self, progress):
        super().__init__()
        self.progress = progress
        self.setFixedHeight(82)
        progress.motion.valueChanged.connect(self.update_frame)
        self.hide()

    def update_frame(self, _):
        self.update()

    def refresh(self):
        p = self.progress
        self.quiz = f"Quiz {p.quiz} of {p.total}" if p.quiz else "Current quiz"
        self.question = f"Question {p.question} of 12" if p.question else "Waiting"
        if p.answered == 12:
            self.question = "12 of 12 answered"
        self.session = f"{p.completed} of {p.total} complete" if p.total else "Loading quizzes"
        self.setAccessibleName(f"{self.quiz}. {self.question}. Session {self.session}.")
        self.update()

    def paintEvent(self, event):
        p = self.progress
        colors = p.colors
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        font = painter.font()
        font.setPixelSize(13)
        painter.setFont(font)

        def row(top, title, value, count, progress, current):
            box = QRectF(0, top, self.width(), 21)
            painter.setPen(QColor(colors["text"]))
            painter.drawText(box, Qt.AlignVCenter | Qt.AlignLeft, title)
            painter.setPen(QColor(colors["muted"]))
            painter.drawText(box, Qt.AlignVCenter | Qt.AlignRight, value)
            segments = min(count, 36) or 1
            fill = progress * segments / max(1, count)
            step = (self.width()+3) / segments
            painter.setPen(Qt.NoPen)
            for i in range(segments):
                tick = QRectF(i*step, top+26, step-3, 5)
                painter.setBrush(QColor(colors["active" if i == current - 1 else "track"]))
                painter.drawRoundedRect(tick, 2, 2)
                if fill > i:
                    tick.setWidth(tick.width()*min(1, fill-i))
                    painter.setBrush(QColor(colors["success"]))
                    painter.drawRoundedRect(tick, 2, 2)

        row(1, self.quiz, self.question, 12, p.question_fill, p.question)
        row(42, "Session", self.session, p.total, p.quiz_fill, p.quiz)
        painter.end()


class GameMonitor(GoldFrame):
    """Keep the opaque native surface separate from the translucent launcher."""

    RADIUS = 10
    error = Signal()

    def __init__(self, progress=None, *, placement=None, preview=False):
        flags = Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.WindowDoesNotAcceptFocus
        super().__init__(None, flags if preview else flags | Qt.WindowTransparentForInput)
        self.placement = placement
        self.bounds = None
        self.preview = preview
        self.drag = None
        self.movable = False
        self.held_timeout = 0
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WA_QuitOnClose, False)
        self.setAttribute(Qt.WA_StyledBackground)
        self.setObjectName("monitor")
        self.setFixedWidth(338)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 12, 16, 13)
        layout.setSpacing(6)
        header = QHBoxLayout()
        header.setSpacing(8)
        self.dot = QLabel()
        self.dot.setFixedSize(8, 8)
        self.title = QLabel(objectName="title")
        self.elapsed = QLabel(objectName="elapsed")
        for label in (self.dot, self.title, self.elapsed):
            header.addWidget(label)
        header.addStretch()
        self.stop_hint = QLabel("F8 to stop")
        header.addWidget(self.stop_hint)
        layout.addLayout(header)
        self.profile = QWidget()
        row = QHBoxLayout(self.profile)
        row.setContentsMargins(0, 1, 0, 1)
        row.setSpacing(9)
        self.photo = QLabel()
        self.photo.setFixedSize(40, 40)
        self.wizard_label = QLabel(objectName="wizardName", wordWrap=True)
        self.wizard_label.setTextFormat(Qt.PlainText)
        row.addWidget(self.photo)
        row.addWidget(self.wizard_label, 1)
        self.profile.hide()
        layout.addWidget(self.profile)
        self.meters = TriviaMeters(progress) if progress is not None else None
        if self.meters is not None:
            layout.addWidget(self.meters)
        self.detail = QLabel(wordWrap=True)
        self.detail.setTextFormat(Qt.PlainText)
        layout.addWidget(self.detail)
        self.timer = QTimer(self, interval=500)
        self.timer.timeout.connect(self.tick)
        self.notice_timer = QTimer(self, singleShot=True)
        self.notice_timer.timeout.connect(self.dismiss)
        for label in self.findChildren(QLabel):
            label.setAttribute(Qt.WA_TransparentForMouseEvents)

    def set_movable(self, enabled):
        """Switch hit testing on the existing HWND without losing capture exclusion."""
        if self.preview or self.movable == enabled:
            return
        # Change the live QWindow. Changing only the Win32 style leaves Qt
        # discarding mouse events, and QWidget.setWindowFlag hides the panel.
        if self.windowHandle():
            self.windowHandle().setFlag(Qt.WindowTransparentForInput, not enabled)
        self.movable = enabled
        if enabled:
            self.held_timeout = max(0, self.notice_timer.remainingTime())
            self.notice_timer.stop()
            self.setCursor(Qt.OpenHandCursor)
        else:
            self.drag = None
            self.unsetCursor()
            if self.held_timeout:
                self.notice_timer.start(max(self.held_timeout, 1400))
            self.held_timeout = 0

    def mousePressEvent(self, event):
        if self.preview and event.button() == Qt.RightButton:
            self.dismiss()
        elif (self.preview or self.movable) and self.bounds is not None and event.button() == Qt.LeftButton:
            self.drag = event.globalPosition().toPoint() - self.pos()
            self.setCursor(Qt.ClosedHandCursor)
            self.notice_timer.stop()

    def mouseMoveEvent(self, event):
        if self.drag is not None:
            point = event.globalPosition().toPoint() - self.drag
            target = self.placement.relative(self.bounds, self.size(), point)
            self.move(self.placement.point(self.bounds, self.size(), target))

    def mouseReleaseEvent(self, event):
        if event.button() != Qt.LeftButton or self.drag is None:
            return
        self.mouseMoveEvent(event)
        self.drag = None
        self.setCursor(Qt.OpenHandCursor)
        try:
            self.placement.save(self.placement.relative(self.bounds, self.size(), self.pos()))
        except OSError:
            self.error.emit()
        if self.preview:
            self.dismiss()

    def tick(self):
        self.elapsed.setText(format_run_time(time.monotonic() - self.started))
        if self.bounds is not None and self.drag is None:
            self.follow_game()

    def follow_game(self):
        area = self.placement.focused()
        if area and area.width() >= self.width() and area.height() >= self.height():
            self.bounds = area
        self.move(self.placement.point(self.bounds, self.size()))

    def showEvent(self, event):
        super().showEvent(event)
        if sys.platform != "win32" or QGuiApplication.platformName() != "windows":
            return
        # A translucent Qt window can lose Windows capture exclusion. Ask
        # the compositor for its shadow while keeping the client opaque.
        import win32con
        import win32gui
        handle = int(self.winId())
        style = win32gui.GetWindowLong(handle, win32con.GWL_STYLE)
        if not style & win32con.WS_THICKFRAME:
            win32gui.SetWindowLong(handle, win32con.GWL_STYLE, style | win32con.WS_THICKFRAME)
        margins = (ctypes.c_int * 4)(1, 1, 1, 1)
        ctypes.windll.dwmapi.DwmExtendFrameIntoClientArea(wintypes.HWND(handle), ctypes.byref(margins))

    def nativeEvent(self, kind, message):
        # Keep the native frame out of the layout and preserve the rounded mask.
        if sys.platform == "win32" and kind == b"windows_generic_MSG":
            code = wintypes.MSG.from_address(int(message)).message
            if code == 0x0021:  # WM_MOUSEACTIVATE: allow dragging without taking game focus
                return True, 3  # MA_NOACTIVATE
            if code == 0x0083:  # WM_NCCALCSIZE
                return True, 0
        return super().nativeEvent(kind, message)

    def _theme(self, colors):
        self.colors = colors
        self.setStyleSheet(
            f"#monitor {{ background: qlineargradient(x1:0, y1:0, x2:1, y2:1, "
            f"stop:0 {colors['glow']}, stop:1 {colors['surface']}); border: {self.RIM}px solid transparent; "
            f"border-radius: {self.RADIUS}px; }}"
            f"QWidget {{ color: {colors['muted']}; font: 500 13px '{body_font()}'; }}"
            f"#title {{ color: {colors['text']}; font-size: 15px; font-weight: 600; }}"
            f"#wizardName {{ color: {colors['brand']}; font-weight: 600; }}"
            f"#elapsed {{ color: {colors['secondary']}; }}"
        )

    def set_wizard(self, wizard=None, *, creating=None):
        self.photo.clear()
        self.photo.hide()
        self.wizard_label.clear()
        if wizard:
            self.wizard_label.setText(f"{wizard.name}\nLevel {wizard.level}  ·  {wizard.school}")
            if wizard.portrait.startswith("data:image/jpeg;base64,"):
                photo = QPixmap()
                try:
                    if photo.loadFromData(b64decode(wizard.portrait.split(",")[1], validate=True)):
                        self.photo.setPixmap(photo.scaled(40, 40, Qt.KeepAspectRatio, Qt.SmoothTransformation))
                        self.photo.show()
                except ValueError:
                    pass
        elif creating:
            name = ""
            if creating.parts:
                first, prefix, suffix = creating.parts
                name = f"{first.title()} {prefix.title()}{suffix.title()}  ·  "
            self.wizard_label.setText(name + creating.school)
        self.profile.setVisible(bool(wizard or creating))
        if self.timer.isActive():
            self._fit()

    def present(self, bot, colors, screen, *, run_timer=None, stream=False, wizard=None, creating=None):
        self.dismiss()
        self.set_wizard(wizard, creating=creating)
        self.stop_hint.show()
        self._theme(colors)
        self.title.setText("Pet scan" if bot == "pets" else bot.title())
        if self.meters is not None:
            self.meters.setVisible(bot == "trivia")
            if bot == "trivia":
                self.meters.refresh()
        self.started = time.monotonic()
        if run_timer is not None:
            self.started = run_timer.started - run_timer.base
        self.tick()
        self.set_step("Opening Chrome…" if bot == "trivia" else "Starting " + self.title.text() + "…")
        area = screen.availableGeometry()
        if self.placement and bot != "trivia":
            self.bounds = area
            self.follow_game()
        else:
            self.move(area.right() - self.width() - 11, area.top() + 12)
        if stream and sys.platform == "win32" and QGuiApplication.platformName() == "windows":
            # This HWND may have been excluded on the previous task.
            ctypes.windll.user32.SetWindowDisplayAffinity(wintypes.HWND(int(self.winId())), 0)
        elif not stream and not exclude_from_capture(self):
            return False
        self.show()
        self.timer.start()
        return True

    def set_step(self, text, level="info"):
        self.dot.setStyleSheet(f"background-color: {self.colors[level]}; border-radius: 4px;")
        self.detail.setText(text)
        self._fit()

    def _fit(self):
        self.layout().activate()
        self.setFixedHeight(self.layout().heightForWidth(self.width()))
        path = QPainterPath()
        path.addRoundedRect(self.rect(), self.RADIUS, self.RADIUS)
        self.setMask(QRegion(path.toFillPolygon().toPolygon()))
        if self.bounds is not None and self.drag is None:
            self.move(self.placement.point(self.bounds, self.size()))

    def dismiss(self):
        self.set_movable(False)
        self.notice_timer.stop()
        self.timer.stop()
        self.bounds = None
        self.hide()

    def show_run_result(self, bot, summary, detail, level):
        """Keep the outcome readable even when the final step and exit arrive together."""
        if self.meters is not None:
            self.meters.hide()
        status = {"success": "succeeded", "error": "failed", "warning": "warning",
                  "info": "paused"}[level]
        body = detail if level == "error" and detail else "\n".join(filter(None, (summary, detail)))
        self.show_result(f"{bot} {status}", body, level,
                         timeout=10000 if level in ("error", "warning") else 6000)

    def show_result(self, title, detail, level, *, timeout=None):
        """After scanning has ended, a brief result can safely appear over the game."""
        self.timer.stop()
        self.tick()
        self.stop_hint.hide()
        self.title.setText(title)
        self.set_step(detail, level)
        self.show()
        self.notice_timer.start(timeout or (8000 if level == "error" else 4000))


class WidgetPreview(GameMonitor):
    """Settings fallback when there isn't a live widget to drag."""

    finished = Signal()

    def __init__(self, placement):
        super().__init__(placement=placement, preview=True)
        self.elapsed.hide()
        self.stop_hint.hide()
        self.title.setText("Drag to move")
        self.setCursor(Qt.OpenHandCursor)
        self.timer.setInterval(150)

    def start(self, colors, screen):
        self._theme(colors)
        self.set_step("Switch to Wizard101 or drag here to save.", "active")
        self.bounds = screen.availableGeometry()
        self.follow_game()
        self.show()
        self.timer.start()
        self.notice_timer.start(60000)

    def tick(self):
        if self.drag is None:
            self.follow_game()

    def dismiss(self):
        self.drag = None
        self.setCursor(Qt.OpenHandCursor)
        super().dismiss()
        self.finished.emit()


class PetNotice(GameMonitor):
    """Click-through collection and kiosk feedback, only over the observed client."""

    def __init__(self, launcher):
        super().__init__(placement=launcher.widget_position)
        self.launcher = launcher
        self.elapsed.hide()
        self.stop_hint.hide()
        self.title.setTextFormat(Qt.PlainText)
        self.timer.setInterval(125)
        watch = launcher.pets.library.watch
        watch.notice.connect(self.notify)
        watch.cleared.connect(self.dismiss)

    def _focused(self):
        if not self.identity or self.identity[0] != "focused" or sys.platform != "win32":
            return False
        import win32gui
        status, pid, handle, _ = self.identity
        if win32gui.GetForegroundWindow() != handle:
            return False
        try:
            area = (*win32gui.ClientToScreen(handle, (0, 0)), *win32gui.GetClientRect(handle)[2:])
            self.identity = (status, pid, handle, area)
            return True
        except win32gui.error:
            return False

    def tick(self):
        # The observer can be busy with OCR. Don't leave a topmost notice
        # over a different app while waiting for the next captured frame.
        previous = self.identity
        if not self._focused() or (self.identity != previous and not self._place()):
            self.dismiss()

    def _place(self):
        area = client_rect(self.identity[3])
        margin = 2 * self.placement.INSET
        if area.width() < self.width() + margin or area.height() < self.height() + margin:
            return False
        self.bounds = area
        if self.drag is None:
            self.move(self.placement.point(area, self.size()))
        return True

    def notify(self, title, detail, level, duration):
        self.identity = self.launcher.observer.identity
        if not self._focused() or self.launcher.game_monitor.isVisible():
            self.dismiss()
            return
        self.notice_timer.stop()
        self._theme(self.launcher.colors)
        self.title.setText(title)
        self.set_step(detail, level)
        if not self._place():
            self.dismiss()
            return
        if self.isHidden() and not exclude_from_capture(self):
            return
        self.show()
        self.timer.start()
        if self.movable:
            self.held_timeout = duration
        elif duration:
            self.notice_timer.start(duration)
