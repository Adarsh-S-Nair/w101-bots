"""Click-through route diagnostics. Game observations never include these pixels."""
import json
import time

from PySide6.QtCore import QPointF, Qt, QTimer
from PySide6.QtGui import QColor, QLinearGradient, QImage, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QWidget

from src.launcher_overlay import game_rect

# Published by the Qt thread, read only by the paired phone preview thread.
_current = None
LIFETIME = 1.0


def _draw(p, sample):
    rows = sample.get("route")
    if not rows:
        return
    p.setRenderHint(QPainter.Antialiasing)
    p.scale(p.device().width()/3440, p.device().height()/1440)
    # One closed path for both displays. Midpoint curves ease the turns
    # between successive width estimates without overshooting the bends.
    left = [QPointF(a, y) for y, a, _ in rows]
    right = [QPointF(b, y) for y, _, b in reversed(rows)]
    ribbon = QPainterPath(left[0])
    for side in (left, right):
        ribbon.lineTo(side[0])
        for a, b in zip(side, side[1:]):
            ribbon.quadTo(a, (a+b)*.5)
        ribbon.lineTo(side[-1])
    ribbon.closeSubpath()

    near, far = rows[0][0], rows[-1][0]
    fill = QLinearGradient(0, near, 0, far)
    rim = QLinearGradient(0, near, 0, far)
    for stop, opacity in ((0, 0), (.12, 110), (.55, 145), (.82, 104), (1, 0)):
        fill.setColorAt(stop, QColor(0, 126, 255, opacity))
        rim.setColorAt(stop, QColor(105, 215, 255, int(opacity*1.5)))
    p.setBrush(fill)
    p.setPen(QPen(rim, 3, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    p.drawPath(ribbon)


def decorate_preview(pixels, frame):
    """Paint on the resized phone copy, never on an input to the model."""
    sample = _current
    if (sample and sample["client"] == [frame.window, frame.session.pid]
            and time.monotonic()-sample["at"] < LIFETIME):
        h, w = pixels.shape[:2]
        image = QImage(pixels.data, w, h, pixels.strides[0], QImage.Format_BGR888)
        with QPainter(image) as painter:
            _draw(painter, sample)


class QuestVision(QWidget):
    def __init__(self):
        super().__init__(None, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint |
                         Qt.WindowDoesNotAcceptFocus | Qt.WindowTransparentForInput)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WA_QuitOnClose, False)
        self.timer = QTimer(self, interval=100)
        self.timer.timeout.connect(self.refresh)

    def dismiss(self):
        global _current
        self.timer.stop()
        self.hide()
        _current = None

    def receive(self, line):
        global _current
        try:
            sample = json.loads(line)
            if not 0 <= time.monotonic()-sample["at"] < LIFETIME:
                return
            if _current and _current["client"] == sample["client"]:
                # A depth pass can finish late. Two decisions may share
                # one tick of the Windows monotonic clock.
                previous = _current["at"], _current.get("sequence", 0)
                if (sample["at"], sample.get("sequence", 0)) <= previous:
                    return
            _current = sample
            self.refresh()
            if _current:
                self.timer.start()
                self.update()
        except (ValueError, KeyError, TypeError, OverflowError):
            self.dismiss()

    def refresh(self):
        import win32gui
        if (not _current or time.monotonic()-_current["at"] >= LIFETIME
                or win32gui.GetForegroundWindow() != _current["client"][0]):
            self.dismiss()
            return
        if not _current.get("route"):
            # Keep the timestamp so a late worker cannot revive an old route.
            self.hide()
            return
        rect = game_rect(_current["client"])
        if not rect or rect.isEmpty():
            self.dismiss()
            return
        if rect != self.geometry():
            self.setGeometry(rect)
        if not self.isVisible():
            # QuestGame and the companion sample the game client DC directly.
            # Require a layered, click-through surface before displaying it.
            import win32con
            flags = win32gui.GetWindowLong(int(self.winId()), win32con.GWL_EXSTYLE)
            needed = win32con.WS_EX_LAYERED | win32con.WS_EX_TRANSPARENT
            if flags & needed == needed:
                self.show()

    def paintEvent(self, event):
        if _current:
            with QPainter(self) as painter:
                _draw(painter, _current)
