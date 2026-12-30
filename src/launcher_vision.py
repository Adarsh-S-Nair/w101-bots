"""Click-through route diagnostics. Game observations never include these pixels."""
import json
import time

from PySide6.QtCore import QPointF, Qt, QTimer
from PySide6.QtGui import QColor, QImage, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QWidget

from src.launcher_overlay import game_rect

# Published by the Qt thread, read only by the paired phone preview thread.
_current = None
LIFETIME = 1.25
REVEAL = .16


def _opacity(age):
    # Fade stale telemetry out instead of blinking off between camera samples.
    return max(0., min(1., (LIFETIME-age)/.30))


_WALK = {"Following edge", "Following path", "Following quest", "Following open ground",
         "Following verge", "Passing obstacle", "Passing speaker", "Approaching NPC", "Crossing"}


def _line(sample):
    """Project only the next steering decision. A survey has no committed path."""
    action = sample.get("action")
    if any(box[-1] for box in sample.get("boxes", ())):
        return []
    x0, y0 = 1720, 1128
    if action == "Tracking quest mob" and sample.get("target") is not None:
        return [(x0, y0), (x0, 962), (sample["target"], 760)]
    steer = sample.get("steer")
    if action not in _WALK or steer is None:
        return []
    # Follow the steering tangent through the robe, then ease toward
    # the end of the connected corridor. A single arc suppresses the
    # side-to-side jitter of individual occluded cross-sections.
    from math import radians, tan
    slope = 1192*tan(radians(max(-55, min(55, steer)))) / (1100-370)
    rows = sample.get("route") or ()
    if not rows:
        if action == "Crossing":
            return []
        # A short direction cue on a verified step without a floor mesh.
        return [(x0, y0), (x0+70*slope, y0-104), (x0+200*slope, y0-200)]
    y1, left, right = rows[-1]
    depth = y0-y1
    if depth <= 0:
        return []
    end = (left+right)/2
    control = x0+slope*depth/2
    # Constrain the fitted arc by the visible middle of the bend.
    for i in (len(rows)//2, 2*len(rows)//3):
        y, lo, hi = rows[i]
        t = (y0-y)/depth
        if .25 < t < .8 and y < 930:
            base = x0*(1-t)**2 + end*t*t
            weight = 2*t*(1-t)
            control = min((hi-base)/weight, max((lo-base)/weight, control))
    # An occluded midsection must not reverse the intended turn.
    if (control-x0)*steer < 0:
        control = x0+slope*depth/4
    return [(x0, y0), (control, y0-depth/2), (end, y1)]


def _draw(p, sample, previous=None, progress=1.):
    points = _line(sample)
    if not points:
        return
    p.setRenderHint(QPainter.Antialiasing)
    p.scale(p.device().width()/3440, p.device().height()/1440)
    # Smooth small changes between nearby decisions. Never extend a shortened
    # route, or tween a large turn through an intervening obstacle.
    curve = []
    for i, (x, y) in enumerate(points):
        if previous and progress < 1:
            px, py = previous[i]
            if abs(px-x) < 90 and abs(py-y) < 80:
                x += (px-x)*(1-progress)
                y += max(0, py-y)*(1-progress)
        curve.append(QPointF(x, y))
    line = QPainterPath(curve[0])
    line.quadTo(curve[1], curve[2])
    p.setBrush(Qt.NoBrush)
    for width, color in ((25, QColor(0, 41, 92, 150)), (17, QColor(0, 151, 252, 240)),
                         (7, QColor(172, 248, 255))):
        p.setPen(QPen(color, width, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.drawPath(line)


def decorate_preview(pixels, frame):
    """Paint on the resized phone copy, never on an input to the model."""
    sample = _current
    if (sample and sample["client"] == [frame.window, frame.session.pid]
            and time.monotonic()-sample["at"] < LIFETIME):
        h, w = pixels.shape[:2]
        image = QImage(pixels.data, w, h, pixels.strides[0], QImage.Format_BGR888)
        with QPainter(image) as painter:
            painter.setOpacity(_opacity(time.monotonic()-sample["at"]))
            _draw(painter, sample)


class QuestVision(QWidget):
    def __init__(self):
        super().__init__(None, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint |
                         Qt.WindowDoesNotAcceptFocus | Qt.WindowTransparentForInput)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WA_QuitOnClose, False)
        self.previous = None
        self.received = 0.
        self.timer = QTimer(self, interval=33)
        self.timer.timeout.connect(self.refresh)

    def dismiss(self):
        global _current
        self.previous = None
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
                if (sample.get("action") == "Observing ground"
                        and sample["at"]-previous[0] < .50 and _line(_current)
                        and not sample.get("boxes")):
                    return
            self.previous = (_line(_current) if _current and self.isVisible()
                             and _current["client"] == sample["client"] else None)
            self.received = time.monotonic()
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
        if not _line(_current):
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

        age = time.monotonic()-_current["at"]
        if self.previous and time.monotonic()-self.received >= REVEAL:
            self.previous = None
            self.update()
        elif self.previous or age >= LIFETIME-.30:
            self.update()

    def paintEvent(self, event):
        if _current:
            with QPainter(self) as painter:
                now = time.monotonic()
                painter.setOpacity(_opacity(now-_current["at"]))
                _draw(painter, _current, self.previous, (now-self.received)/REVEAL)
