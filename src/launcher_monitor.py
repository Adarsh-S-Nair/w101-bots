"""Small non-activating status window for game workers."""
import ctypes
from ctypes import wintypes
import sys
import time

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QPainterPath, QRegion
from PySide6.QtWidgets import QHBoxLayout, QLabel, QVBoxLayout, QWidget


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


class GameMonitor(QWidget):
    """Keep the opaque native surface separate from the translucent launcher."""

    def __init__(self):
        super().__init__(None, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint
                         | Qt.WindowDoesNotAcceptFocus | Qt.WindowTransparentForInput)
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
        self.dot = QLabel("●")
        self.title = QLabel(objectName="title")
        self.elapsed = QLabel(objectName="elapsed")
        for label in (self.dot, self.title, self.elapsed):
            header.addWidget(label)
        header.addStretch()
        header.addWidget(QLabel("F8 to stop"))
        layout.addLayout(header)
        self.detail = QLabel(wordWrap=True)
        layout.addWidget(self.detail)
        self.timer = QTimer(self, interval=500)
        self.timer.timeout.connect(self.tick)

    def tick(self):
        minutes, seconds = divmod(int(time.monotonic() - self.started), 60)
        self.elapsed.setText(f"{minutes:02d}:{seconds:02d}")

    def present(self, bot, colors, screen):
        self.colors = colors
        self.setStyleSheet(
            f"#monitor {{ background: {colors['surface']}; border: 1px solid {colors['border']}; "
            "border-radius: 10px; }"
            f"QLabel {{ color: {colors['muted']}; font: 13px 'Segoe UI'; }}"
            f"#title {{ color: {colors['text']}; font-size: 15px; font-weight: 600; }}"
            f"#elapsed {{ color: {colors['secondary']}; }}"
        )
        self.title.setText(bot.title())
        self.started = time.monotonic()
        self.tick()
        self.set_step("Starting " + bot + "…")
        area = screen.availableGeometry()
        self.move(area.right() - self.width() - 11, area.top() + 12)
        if not exclude_from_capture(self):
            return False
        self.show()
        self.timer.start()
        return True

    def set_step(self, text, level="info"):
        self.dot.setStyleSheet("color: " + self.colors["success" if level == "info" else level])
        self.detail.setText(text)
        self.layout().activate()
        self.setFixedHeight(self.layout().heightForWidth(self.width()))
        path = QPainterPath()
        path.addRoundedRect(self.rect(), 10, 10)
        self.setMask(QRegion(path.toFillPolygon().toPolygon()))

    def dismiss(self):
        self.timer.stop()
        self.hide()
