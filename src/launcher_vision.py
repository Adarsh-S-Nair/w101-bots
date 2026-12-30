"""Click-through route diagnostics. Game observations never include these pixels."""
import json
import time
from math import hypot, radians, tan, tau

from PySide6.QtCore import QPointF, Qt, QTimer
from PySide6.QtGui import QColor, QImage, QPainter, QPainterPath, QPen, QPolygonF
from PySide6.QtWidgets import QWidget

from src.launcher_overlay import game_rect
from src.navigation.camera import FloorCamera, steering_arc
from src.navigation.local_map import STEERING_RESERVE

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
    # Project the steering tangent through the avatar, then follow
    # the corridor instead of fitting an arc to its last visible row.
    if "camera" in sample:
        camera = FloorCamera(*sample["camera"])
        side, forward, _ = steering_arc([steer], running=sample.get("running", False))
        return list(zip(*camera.pixel(side[0, 0, :21], forward[0, 0, :21])))
    slope = 1192*tan(radians(max(-55, min(55, steer)))) / (1100-370)
    rows = sample.get("route") or ()
    if not rows and action == "Crossing":
        return []
    # These maneuvers hold forward only. A curved patch of grass or
    # paving next to an NPC does not indicate a planned turn.
    if action in ("Following verge", "Passing obstacle", "Passing speaker", "Crossing"):
        end = y0-200 if not rows else rows[-1][0]
        for y, left, right in rows:
            if y <= y0-200 and not left <= x0 <= right:
                end = y+8
                break
        return [(x0, y0), (x0, end)] if end < y0 else []

    # The first 200 pixels are mostly behind the avatar. Don't bend
    # toward a detached patch there, particularly on very short routes.
    bounds, centers = [], []
    for y, left, right in rows:
        depth = y0-y
        if depth < 200:
            continue
        aim = x0+slope*depth
        if not bounds and ((steer > 0 and right < x0-24) or (steer < 0 and left > x0+24)):
            break
        # Allow for the perspective of a bend but stop before a sudden
        # sideways jump inconsistent with the current bearing.
        if max(left-aim, aim-right) > depth*.4+abs(aim-x0):
            break
        bounds.append((y, left, right))
        centers.append(.6*max(left, min(right, aim))+.2*(left+right))
    if not bounds:
        length = min(192, y0-rows[-1][0]) if rows else 200
        return [(x0, y0), (x0+slope*length, y0-length)] if length > 0 else []

    # Smooth one 64-pixel section at a time. Keep control points
    # inside the current bounds and always include the last sample.
    length = y0-bounds[0][0]
    path = [(x0, y0), (x0+slope*length*.45, y0-length*.45)]
    for i in (*range(0, len(bounds)-1, 8), len(bounds)-1):
        y, lo, hi = bounds[i]
        section = centers[max(0, i-7):i+8]
        # Leave room for the stroke on both sides when possible.
        inset = min(12, (hi-lo)/2)
        x = min(hi-inset, max(lo+inset, sum(section)/len(section)))
        path.append((x, y))
    return path


def _curve(points, previous=None, progress=1.):
    # Interpolate at equal depths only. A new stop or shorter path
    # must take effect immediately, even during a frame transition.
    old = ({y: x for x, y in previous}
           if previous and progress < 1 and len(points) > 2 else {})
    curve = []
    for x, y in points:
        dx = old.get(y, x)-x
        if abs(dx) < 16 and y <= 930:
            x += dx*(1-progress)
        curve.append(QPointF(x, y))
    line = QPainterPath(curve[0])
    for a, b in zip(curve, curve[1:]):
        line.quadTo(a, (a+b)*.5)
    line.lineTo(curve[-1])
    return line


def _footprint(camera, x, anchor, radius, sweep=(0., 0.)):
    """Project a ground circle, optionally swept along a patrol's predicted motion."""
    import numpy as np
    lateral, ahead = camera.ground(x, anchor)
    t = np.arange(64)*tau/64
    dx, dy = sweep
    u, v = np.cos(t), np.sin(t)
    leading = u*dx+v*dy > 0
    px, py = camera.pixel(lateral+radius*u+leading*dx, ahead+radius*v+leading*dy)
    return QPolygonF([QPointF(u, v) for u, v in zip(px, py)])


def _draw_ground(p, sample):
    camera = FloorCamera(*sample.get("camera", ()))
    p.save()
    if "floor" in sample:
        clip = QPainterPath()
        for contour in sample["floor"]:
            clip.addPolygon(QPolygonF([QPointF(*point) for point in contour]))
            clip.closeSubpath()
        p.setClipPath(clip)
    if sample.get("figures"):
        # Subtract the union so overlapping silhouettes never create
        # an even/odd hole through which the ground can paint a body.
        visible = QPainterPath()
        visible.addRect(0., 0., 3440., 1440.)
        for contour in sample["figures"]:
            cutout = QPainterPath()
            cutout.addPolygon(QPolygonF([QPointF(*point) for point in contour]))
            cutout.closeSubpath()
            visible = visible.subtracted(cutout)
        p.setClipPath(visible, Qt.IntersectClip)
    # Merge intersecting ground footprints before painting. The reserve
    # should never draw stripes across another patrol or stack opacity.
    core, buffer, near = QPainterPath(), QPainterPath(), QPainterPath()
    contacts = QPainterPath()
    sweeps = sample.get("sweeps", ())
    for i, (x, anchor, row, radius) in enumerate(sample["zones"]):
        if anchor <= camera.horizon+45:
            continue
        zone, outer = QPainterPath(), QPainterPath()
        zone.addPolygon(_footprint(camera, x, anchor, radius))
        sweep = sweeps[i] if i < len(sweeps) else (0., 0.)
        outer.addPolygon(_footprint(camera, x, anchor, radius+STEERING_RESERVE, sweep))
        zone.closeSubpath()
        outer.closeSubpath()
        core, buffer = core.united(zone), buffer.united(outer)
        contact = QPainterPath()
        contact.addPolygon(_footprint(camera, x, anchor, .14))
        contact.closeSubpath()
        contacts = contacts.united(contact)
        u, v = camera.ground(x, row)
        if min(hypot(u, v), hypot(u+sweep[0], v+sweep[1]))-radius < .9:
            near = near.united(zone)
    p.fillPath(buffer, QColor(255, 171, 45, 28))
    p.strokePath(buffer, QPen(QColor(255, 199, 95, 210), 3, Qt.DashLine, Qt.RoundCap))
    p.fillPath(core.subtracted(near), QColor(255, 148, 25, 48))
    p.fillPath(near, QColor(255, 45, 28, 78))
    p.strokePath(core, QPen(QColor(60, 15, 0, 135), 9))
    p.strokePath(core, QPen(QColor(255, 167, 52), 5))
    p.strokePath(near, QPen(QColor(255, 77, 55), 5))
    # A small contact ring underneath the figure identifies the ground
    # center. Perspective shifts it away from the ellipse's screen center.
    p.fillPath(contacts, QColor(57, 18, 0, 68))
    p.strokePath(contacts, QPen(QColor(255, 224, 148, 205), 2.5))
    p.restore()


def _draw(p, sample, previous=None, progress=1.):
    points = _line(sample)
    if not points and not sample.get("zones"):
        return
    p.setRenderHint(QPainter.Antialiasing)
    p.scale(p.device().width()/3440, p.device().height()/1440)
    p.setBrush(Qt.NoBrush)
    if sample.get("zones"):
        _draw_ground(p, sample)
    if not points:
        return
    line = _curve(points, previous, progress)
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
        if not _line(_current) and not _current.get("zones"):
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
