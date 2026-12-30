"""Click-through route diagnostics. Game observations never include these pixels."""
import json
import time

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QImage, QPainter, QPainterPath, QPen, QPolygonF
from PySide6.QtWidgets import QWidget

from src.launcher_overlay import game_rect

# Published by the Qt thread, read only by the paired phone preview thread.
_current = None
LIFETIME = 1.0
GOLD, BLUE, MINT = "#ffda72", "#70d6ff", "#5affe1"
DARK = QColor(10, 20, 36, 218)


def _draw(p, sample):
    p.setRenderHint(QPainter.Antialiasing)
    p.scale(p.device().width()/3440, p.device().height()/1440)
    for polygons, fill, rim in ((sample["terrain"], QColor(42, 139, 255, 66), "#7dccff"),
                                (sample["room"], QColor(51, 240, 207, 72), MINT)):
        surface = QPainterPath()
        for contour in polygons:
            surface.addPolygon(QPolygonF([QPointF(*pt) for pt in contour]))
            surface.closeSubpath()
        p.setPen(QPen(QColor(rim), 3, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.setBrush(fill)
        p.drawPath(surface)
    for a, b in sample["banks"]:
        for color, width in ((DARK, 12), (QColor(MINT), 6)):
            p.setPen(QPen(color, width))
            p.drawLine(QPointF(*a), QPointF(*b))
    if sample["landing"]:
        landing = QPointF(*sample["landing"])
        p.setPen(QPen(QColor(BLUE), 5, Qt.DashLine))
        p.setBrush(Qt.NoBrush)
        p.drawLine(QPointF(1720, 1100), landing)
        p.drawEllipse(landing, 42, 18)
    for start, future in sample["tracks"]:
        p.setPen(QPen(QColor("#ffad54"), 5))
        p.setBrush(DARK)
        p.drawLine(QPointF(*start), QPointF(*future))
        p.drawEllipse(QPointF(*future), 10, 10)
    font = QFont("Segoe UI")
    font.setPixelSize(23)
    font.setBold(True)
    p.setFont(font)
    for region, score in zip(sample["obstacles"], sample["checks"]):
        p.setPen(QPen(QColor("#ff756e"), 3))
        p.setBrush(QColor(234, 67, 60, 48))
        p.drawRoundedRect(QRectF(*region), 8, 8)
        x, y, w, h = region
        right = x > 1720
        tag = QRectF(x+w+24 if right else x-252, y+h/2-22, 228, 44)
        p.drawLine(QPointF(x+w if right else x, y+h/2),
                   QPointF(tag.left() if right else tag.right(), y+h/2))
        p.setBrush(DARK)
        p.drawRoundedRect(tag, 10, 10)
        p.setPen(QColor("#ffb2a4"))
        p.drawText(tag, Qt.AlignCenter, f"Blocked vote  {score}%")
    if sample["lane"]:
        near, far = sample["lane"]
        p.setPen(QPen(QColor(BLUE), 7, Qt.DashLine))
        p.drawLine(1720+near, 1064, 1720+far, 680)
    if sample["target"] is not None:
        p.setPen(QPen(QColor(BLUE), 4, Qt.DashLine))
        p.drawLine(sample["target"], 240, sample["target"], 810)

    if sample["terrain"]:
        p.setPen(Qt.NoPen)
        p.setBrush(DARK)
        p.drawRoundedRect(QRectF(1484, 122, 472, 52), 16, 16)
        for x, text, color in ((1511, "Side floor", BLUE), (1715, "Steering room", MINT)):
            p.setBrush(QColor(color))
            p.setPen(Qt.NoPen)
            p.drawRoundedRect(QRectF(x, 140, 25, 16), 5, 5)
            p.setPen(QColor("white"))
            p.drawText(QRectF(x+38, 122, 200, 52), Qt.AlignVCenter, text)
    font.setPixelSize(24)
    p.setFont(font)
    for x, y, w, h, blocked in sample["boxes"]:
        group = x in sample["groups"]
        color = QColor("#ff6066" if blocked else "#ffad54")
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(color, 4))
        p.drawRoundedRect(QRectF(x-w/2-6, y-6, w+12, h+12), 10, 10)
        badge = QRectF(x-52, max(0, y-71 if w <= 5*h else y-41), 104, 34)
        p.setBrush(DARK)
        p.drawRoundedRect(badge, 9, 9)
        p.drawText(badge, Qt.AlignCenter, "AVOID" if blocked else "GROUP" if group else "MOB")

    p.setPen(QPen(QColor("#a48a51"), 2))
    p.setBrush(DARK)
    p.drawRoundedRect(QRectF(1260, 28, 920, 84), 24, 24)
    p.setPen(QColor("white"))
    p.drawText(QRectF(1270, 28, 346, 84), Qt.AlignCenter, sample["action"])
    for start, label, angle, color in ((1650, "Quest", sample["goal"], GOLD),
                                       (1920, "Plan", sample["steer"], BLUE)):
        p.setPen(QColor(color))
        text = "—" if angle is None else f"{abs(angle)}°" + (" R" if angle > 0 else " L" if angle < 0 else "")
        p.drawText(QRectF(start+42, 28, 210, 84), Qt.AlignVCenter, f"{label}  {text}")
        if angle is not None:
            p.save()
            p.translate(start, 70)
            p.rotate(angle)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(color))
            p.drawPolygon(QPolygonF([QPointF(0, -24), QPointF(17, 18),
                                     QPointF(0, 10), QPointF(-17, 18)]))
            p.restore()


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
            if _current and _current["client"] == sample["client"] and _current["at"] > sample["at"]:
                # An optional depth-only preview can finish after a newer decision.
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
