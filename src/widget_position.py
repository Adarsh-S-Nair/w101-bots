"""Placement within the usable part of a Wizard101 client, in Qt coordinates."""
import json
import sys

from PySide6.QtCore import QPoint, QRect
from PySide6.QtGui import QGuiApplication


def client_rect(area):
    """Windows screen origins are physical, even when Qt scales the sizes."""
    client = QRect(*area)
    visible = QRect()
    largest = 0
    for screen in QGuiApplication.screens():
        box, scale = screen.geometry(), screen.devicePixelRatio()
        pixels = QRect(box.topLeft(), box.size() * scale)
        part = client.intersected(pixels)
        if part.isEmpty() or part.width() * part.height() <= largest:
            continue
        largest = part.width() * part.height()
        origin = box.topLeft() + (part.topLeft() - box.topLeft()) / scale
        visible = QRect(origin, part.size() / scale)
    return visible


class WidgetPosition:
    DEFAULT = (1.0, .22)
    INSET = 12

    def __init__(self, path):
        self.path = path
        self.fractions = self.DEFAULT
        self._foreground = None
        try:
            values = json.loads(path.read_text(encoding="utf-8"))
            if (isinstance(values, list) and len(values) == 2
                    and all(type(v) in (int, float) and 0 <= v <= 1 for v in values)):
                self.fractions = tuple(values)
        except (OSError, ValueError):
            pass

    def save(self, fractions=DEFAULT):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temp = self.path.with_suffix(".tmp")
        temp.write_text(json.dumps(fractions), encoding="utf-8")
        temp.replace(self.path)
        self.fractions = fractions

    def travel(self, area, size):
        # Measure the available travel rather than the entire screen so a
        # widget near an edge stays inside even when its message grows.
        dx = max(0, area.width() - size.width())
        dy = max(0, area.height() - size.height())
        pad = QPoint(min(self.INSET, dx // 2), min(self.INSET, dy // 2))
        return area.topLeft() + pad, max(0, dx - 2*self.INSET), max(0, dy - 2*self.INSET)

    def point(self, area, size, fractions=None):
        origin, dx, dy = self.travel(area, size)
        x, y = fractions or self.fractions
        return origin + QPoint(round(x * dx), round(y * dy))

    def relative(self, area, size, point):
        origin, dx, dy = self.travel(area, size)
        offset = point - origin
        return (max(0., min(1., offset.x() / dx)) if dx else self.fractions[0],
                max(0., min(1., offset.y() / dy)) if dy else self.fractions[1])

    def focused(self):
        """Run widgets can appear before the game starts or with observation off."""
        target = self.focused_game()
        return target[1] if target else None

    def focused_game(self, *, refresh=False):
        """Return the foreground game's (window, process) identity and visible area."""
        if sys.platform != "win32" or QGuiApplication.platformName() != "windows":
            return None
        import win32gui
        from src.utils.game_session import game_area, passive_client

        try:
            handle = win32gui.GetForegroundWindow()
            if not handle:
                return None
            if refresh or self._foreground != handle:
                self._session = passive_client()
                self._foreground = handle
            area = game_area(self._session)
            if area and win32gui.GetForegroundWindow() == handle:
                return (handle, self._session.pid), client_rect(area)
        except (OSError, win32gui.error):
            return None
