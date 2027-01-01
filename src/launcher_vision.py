"""Click-through route diagnostics. Game observations never include these pixels."""
import json
import time
from math import hypot, radians, tan, tau

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QImage, QPainter, QPainterPath, QPen, QPolygonF
from PySide6.QtWidgets import QWidget

from src.launcher_overlay import game_rect
from src.navigation.camera import FloorCamera, steering_arc
from src.navigation.local_map import STEERING_RESERVE

# Published by the Qt thread, read only by the paired phone preview thread.
_current = None
LIFETIME = 1.25
MANUAL_LIFETIME = .45
REVEAL = .16


def _lifetime(sample):
    return MANUAL_LIFETIME if sample.get("manual") else LIFETIME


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


def _clip_ground(p, sample):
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


def _draw_ground(p, sample):
    camera = FloorCamera(*sample.get("camera", ()))
    p.save()
    _clip_ground(p, sample)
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


def _pull_color(distance):
    return QColor("#ff5447" if distance <= 1 else "#ff993b" if distance < 1.5 else "#ffd472")


def _draw_prediction(p, sample, camera):
    """Draw a continuous ground path with a dashed guide behind the avatar."""
    path = sample.get("path", ())
    p.save()
    colors = ("#65ffae", "#ffb338", "#ff554b")
    # The wizard hides almost the entire straight-ahead projection. Keep
    # a translucent dashed guide through the avatar and solid paint on ground.
    p.save()
    p.setClipRect(QRectF(1510, 390, 420, 800))
    for i, ((x, y, _), (u, v, risk)) in enumerate(zip(path, path[1:])):
        if i % 3 != 2:
            ink = QColor(colors[risk])
            ink.setAlpha(165)
            p.setPen(QPen(ink, 6, Qt.SolidLine, Qt.RoundCap))
            p.drawLine(QPointF(x, y), QPointF(u, v))
    p.restore()
    _clip_ground(p, {"floor": sample.get("path_floor", []), "figures": sample.get("figures", [])})
    for shadow in (True, False):
        for (x, y, _), (u, v, risk) in zip(path, path[1:]):
            width = 4+11*(y-camera.horizon)/(camera.feet-camera.horizon)
            pen = QPen(QColor(8, 25, 22, 155) if shadow else QColor(colors[risk]),
                       width+5 if shadow else width)
            pen.setCapStyle(Qt.RoundCap)
            p.setPen(pen)
            p.drawLine(QPointF(x, y), QPointF(u, v))
    p.restore()
    if path:
        p.save()
        x, y, risk = path[-1]
        p.setPen(QPen(QColor("#1a2425"), 3))
        p.setBrush(QColor(colors[risk]))
        p.drawEllipse(QPointF(x, y), 12 if risk == 2 else 8, 12 if risk == 2 else 8)
        p.restore()


def _draw_territory(p, sample):
    """One amber ground layer, preserving clear gaps inside a patrol loop."""
    patch = QPainterPath()
    for contour in sample["territory"]:
        points = [QPointF(*point) for point in contour]
        patch.moveTo((points[-1]+points[0])*.5)
        for a, b in zip(points, points[1:]+points[:1]):
            patch.quadTo(a, (a+b)*.5)
        patch.closeSubpath()
    p.save()
    _clip_ground(p, {"floor": sample["path_floor"], "figures": sample.get("figures", [])})
    p.fillPath(patch, QColor(255, 126, 17, 76))
    p.setPen(QPen(QColor(82, 34, 5, 160), 7))
    p.drawPath(patch)
    p.setPen(QPen(QColor("#ff9b40"), 3.5))
    p.drawPath(patch)
    p.restore()


def _draw_patrols(p, sample):
    """Show immediate contacts over the longer-lived territory."""
    camera = FloorCamera(*sample["camera"])
    mapped = bool(sample.get("territory"))
    if mapped:
        _draw_territory(p, sample)
    labels = []
    p.save()
    _clip_ground(p, sample)
    for x, y, _, radius in sample["zones"]:
        lateral, ahead = camera.ground(x, y)
        distance = hypot(lateral, ahead)/radius
        color = _pull_color(distance)
        rim = _footprint(camera, x, y, radius)
        if mapped and distance > 1.5:
            p.setPen(QPen(QColor(255, 232, 170, 190), 2, Qt.DashLine))
        else:
            tint = QColor(color)
            tint.setAlpha(65 if distance <= 1 else 16)
            p.setBrush(tint)
            p.setPen(QPen(QColor(42, 18, 5, 165), 7))
            p.drawPolygon(rim)
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(color, 3.5))
        p.drawPolygon(rim)
        # The projected center is under the feet, not the midpoint of the
        # bounding rectangle. A concentric inner ring and ticks show depth.
        p.setPen(QPen(QColor("#fff2c7"), 2.5))
        p.drawPolygon(_footprint(camera, x, y, .13*radius))
        for dx, dy in ((0, 1), (0, -1), (1, 0), (-1, 0)):
            end = camera.pixel(lateral+radius*dx, ahead+radius*dy)
            start = camera.pixel(lateral+.9*radius*dx, ahead+.9*radius*dy)
            p.drawLine(QPointF(*start), QPointF(*end))
        labels.append((distance, x, y))
    for (x, y, _, _), (vx, vy) in zip(sample["zones"], sample.get("velocities", ())):
        lateral, ahead = camera.ground(x, y)
        end = QPointF(*camera.pixel(lateral+vx, ahead+vy))
        start = QPointF(x, y)
        length = hypot(end.x()-x, end.y()-y)
        if length < 9:
            continue
        direction = (end-start)/length
        across = QPointF(-direction.y(), direction.x())
        p.setPen(QPen(QColor(24, 12, 29, 205), 7))
        p.drawLine(start, end)
        p.setPen(QPen(QColor("#ffe8a4"), 3, Qt.DashLine))
        p.drawLine(start, end)
        p.setBrush(QColor("#ffe8a4"))
        p.setPen(QPen(QColor("#42201b"), 2))
        p.drawPolygon(QPolygonF([end, end-direction*15+across*7, end-direction*15-across*7]))
    p.restore()
    _draw_prediction(p, sample, camera)

    font = p.font()
    font.setPixelSize(22)
    font.setBold(True)
    p.setFont(font)
    used = []
    for distance, x, y in sorted(labels):
        color = _pull_color(distance)
        rect = QRectF(min(3344, max(6, x-45)), y+27, 90, 36)
        # Closely paired patrols need separate leaders beside one another.
        for _, other_x, other_y in labels:
            if 0 < abs(x-other_x) < 90 and abs(y-other_y) < 40:
                rect.moveLeft(min(3344, max(6, x-96 if x < other_x else x+6)))
                break
        while any(other.intersects(rect) for other in used):
            rect.translate(0, 41)
        if rect.bottom() > 1290:
            continue
        used.append(rect)
        p.setPen(QPen(color, 2))
        p.drawLine(QPointF(x, y+6), QPointF(rect.center().x(), rect.top()))
        p.setBrush(QColor(24, 16, 10, 225))
        p.drawRoundedRect(rect, 17, 17)
        p.setPen(QColor("#fff7dc"))
        p.drawText(rect, Qt.AlignCenter, f"{distance:.1f}×")
    status = f"Patrols  ·  {len(labels)}" if labels else "Patrols  ·  None detected"
    if sample.get("decision"):
        source = "Quest" if sample["has_arrow"] else "Forward"
        layer = "Orange · patrol area" if mapped else "Learning patrols"
        status = (f"{source} preview  ·  {sample['decision']}     |     {status}     |     "
                  f"{layer}     |     Radius  {sample['percent']}%")
    width = p.fontMetrics().horizontalAdvance(status)+46
    badge = QRectF(1720-width/2, 26, width, 44)
    p.setBrush(QColor(25, 17, 10, 218))
    p.setPen(QPen(QColor("#d69b46"), 2))
    p.drawRoundedRect(badge, 22, 22)
    p.setPen(QColor("#ffe5ae"))
    p.drawText(badge, Qt.AlignCenter, status)


def _draw(p, sample, previous=None, progress=1.):
    points = _line(sample)
    if not points and not sample.get("zones") and not sample.get("manual"):
        return
    p.setRenderHint(QPainter.Antialiasing)
    p.scale(p.device().width()/3440, p.device().height()/1440)
    p.setBrush(Qt.NoBrush)
    if sample.get("manual"):
        _draw_patrols(p, sample)
        return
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
            and time.monotonic()-sample["at"] < _lifetime(sample)):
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
        try:
            self.present(json.loads(line))
        except (ValueError, TypeError):
            self.dismiss()

    def present(self, sample):
        global _current
        try:
            if not 0 <= time.monotonic()-sample["at"] < _lifetime(sample):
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
        if (not _current or time.monotonic()-_current["at"] >= _lifetime(_current)
                or win32gui.GetForegroundWindow() != _current["client"][0]):
            self.dismiss()
            return
        if not _current.get("manual") and not _line(_current) and not _current.get("zones"):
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
