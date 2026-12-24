"""Present the existing launcher over a focused, windowed Wizard101 client."""
import ctypes
from ctypes import wintypes
import sys
import time

from PySide6.QtCore import QObject, QRect, Qt, QTimer
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import QApplication, QWidget

from src.widget_position import WidgetPosition, client_rect
from src.utils.game_session import passive_client

if sys.platform == "win32":
    import win32gui
    import win32process


class OverlayPosition(WidgetPosition):
    DEFAULT = (.5, .5)


class Shade(QWidget):
    def paintEvent(self, event):
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor(6, 9, 17, 120))
        panel = self.parent().shell.geometry()
        top = panel.bottom() + 16
        if top + 36 > self.height():
            top = panel.top() - 48
        if top >= 4:
            font = painter.font()
            font.setPixelSize(13)
            painter.setFont(font)
            text = "Shift + Tab   Return to game      ·      Ctrl + R   Reload"
            width = painter.fontMetrics().horizontalAdvance(text) + 32
            left = max(0, min(panel.center().x() - width // 2, self.width() - width))
            box = QRect(left, top, width, 32)
            painter.setRenderHint(QPainter.Antialiasing)
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(10, 13, 20, 175))
            painter.drawRoundedRect(box, 16, 16)
            painter.setPen(QColor("#f0f1f4"))
            painter.drawText(box, Qt.AlignCenter, text)
        painter.end()

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.parent().overlay.leave()


def game_rect(game):
    """Recheck the original client while the launcher has keyboard focus."""
    handle, pid = game
    try:
        if (win32gui.IsWindowVisible(handle) and not win32gui.IsIconic(handle)
                and win32process.GetWindowThreadProcessId(handle)[1] == pid):
            return client_rect((*win32gui.ClientToScreen(handle, (0, 0)),
                                *win32gui.GetClientRect(handle)[2:]))
    except win32gui.error:
        pass
    return None


class GameOverlay(QObject):
    HOTKEY = 0x571

    def __init__(self, window):
        super().__init__(window)
        self.window = window
        self.shade = Shade(window)
        self.shade.hide()
        self.shade.lower()
        self.placement = OverlayPosition(window.widget_position.path.with_name("game-overlay.json"))
        self.drag = None
        self.area = self.game = self.bound = None
        self.restore_until = 0
        self.last_foreground = None
        self.game_in_front = False
        self.conflict = False
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.poll)
        self.monitors = (window.pet_notice, window.game_monitor, window.debug.monitor)
        for panel in self.monitors:
            panel.error.connect(window.account.position_error)
        window.debug.worker_changed.connect(self.worker_changed)

    @property
    def active(self):
        return self.area is not None

    def place_panel(self, fractions=None):
        w = self.window
        point = self.placement.point(w.rect(), w.shell.size(), fractions)
        w.shell.move(point)
        w.shadow_surface.move(point)
        if not w.sidebar.isHidden():
            w.place_sidebar()
        self.shade.update()

    def drag_panel(self, cursor, *, release=False):
        if self.drag is None:
            return
        w = self.window
        point = w.mapFromGlobal(cursor) - self.drag
        fractions = self.placement.relative(w.rect(), w.shell.size(), point)
        self.place_panel(fractions)
        if release:
            self.drag = None
            self.save_position(fractions)

    def save_position(self, fractions):
        try:
            self.placement.save(fractions)
        except OSError:
            self.placement.fractions = fractions
            self.window.schedule.record("overlay.position_save_failed")

    def available(self):
        w = self.window
        return not (w.process or w.pets.library.worker or w.debug.worker or w.pinned
                    or (getattr(w, "play_all", None) and w.play_all.active)
                    or w.closing or w.reloading or QApplication.activeModalWidget())

    def start(self):
        if sys.platform == "win32" and QApplication.platformName() == "windows":
            self.timer.start(75)
            if self.active:
                # On reload, the old launcher has just handed focus back to
                # Wizard101. The replacement window may still be activating.
                self.restore_until = time.monotonic() + 1.5
            self.poll()

    def bind(self, enabled):
        # Register only while the game or its overlay is in front. Windows
        # consumes the chord so Tab doesn't also move focus inside the game.
        handle = int(self.window.winId()) if enabled else None
        if not enabled:
            self.conflict = False
        if handle == self.bound or self.conflict:
            return
        user = ctypes.windll.user32
        if self.bound:
            user.UnregisterHotKey(wintypes.HWND(self.bound), self.HOTKEY)
            self.bound = None
        if handle:
            if user.RegisterHotKey(wintypes.HWND(handle), self.HOTKEY, 0x4004, 0x09):
                self.bound = handle  # MOD_NOREPEAT | MOD_SHIFT, VK_TAB
            else:
                self.conflict = True
                self.window.schedule.record("overlay.shortcut_unavailable", shortcut="Shift+Tab")

    def update_drag(self, area, ctrl):
        for panel in self.monitors:
            enabled = bool(area and panel.isVisible() and panel.bounds is not None
                           and (ctrl or panel.drag is not None))
            if enabled:
                panel.bounds = area
            panel.set_movable(enabled)
        self.window.pets.library.watch.hold = self.window.pet_notice.movable

    def poll(self):
        w = self.window
        if self.active:
            foreground = win32gui.GetForegroundWindow()
            front = foreground == int(w.winId())
            self.bind(self.available() and front)
            area = game_rect(self.game)
            if not area or w.isMinimized():
                self.leave(focus=False)
                return
            if front:
                self.restore_until = 0
            elif not (QApplication.activeModalWidget() or QApplication.activePopupWidget()):
                if (self.restore_until and time.monotonic() < self.restore_until
                        and (not foreground or foreground == self.game[0])):
                    if self.available():
                        self.focus(int(w.winId()))
                else:
                    if self.restore_until:
                        w.schedule.record("overlay.restore_lost_focus")
                    self.leave(focus=False)
                    return
            if area != self.area:
                self.area = area
                w.fit_window()
            return

        # With no live widget, only check the foreground handle. Resolve the
        # process on focus changes and verify it again on the hotkey itself.
        foreground = win32gui.GetForegroundWindow()
        visible = any(panel.isVisible() and panel.bounds is not None for panel in self.monitors)
        area = None
        if visible or foreground != self.last_foreground:
            self.last_foreground = foreground
            area = w.widget_position.focused()
            self.game_in_front = bool(area)
        self.bind(self.game_in_front and self.available())
        interval = 24 if visible and area else 75
        if self.timer.interval() != interval:
            self.timer.setInterval(interval)
        ctrl = visible and area and ctypes.windll.user32.GetAsyncKeyState(0x11) & 0x8000
        self.update_drag(area, ctrl)

    def restore(self, args):
        """A reload knows its original client even before Windows settles focus."""
        if len(args) != 4 or args[0] != "--overlay" or args[3] not in ("0", "1"):
            return
        previous = (int(args[1]), int(args[2]))
        if sys.platform != "win32":
            return
        try:
            session = passive_client()
        except (OSError, win32gui.error):
            self.window.schedule.record("overlay.restore_unavailable")
            return
        if session.kind != "client" or session.pid != previous[1]:
            self.window.schedule.record("overlay.restore_client_changed")
            return
        area = game_rect(previous)
        if not area:
            self.window.schedule.record("overlay.restore_window_unavailable")
            return
        self.open(previous, area, minimized=args[3] == "1")

    def toggle(self):
        if not self.available():
            return
        if self.active:
            if win32gui.GetForegroundWindow() == int(self.window.winId()):
                self.leave()
        else:
            target = self.window.widget_position.focused_game(refresh=True)
            if target:
                self.open(*target)

    def open(self, game, area, minimized=None):
        w = self.window
        if self.active or not area or not self.available():
            return
        self.game, self.area = game, area
        self.last_foreground = None
        self.game_in_front = False
        self.position = w.normalGeometry().topLeft() if w.isMinimized() else w.pos()
        self.minimized = w.isMinimized() if minimized is None else minimized
        self.update_drag(None, False)
        w.widget_preview.dismiss()
        w.pet_notice.dismiss()
        w.game_monitor.dismiss()
        w.bar.controls["minimize"].hide()
        w.reset_sidebar()
        if w.isMinimized():
            w.showNormal()
        w.fit_window()
        self.shade.show()
        w.reveal()
        if self.timer.isActive():
            self.focus(int(w.winId()))

    @staticmethod
    def focus(handle):
        try:
            win32gui.SetForegroundWindow(handle)
        except win32gui.error:
            pass

    def leave(self, *, focus=True):
        if not self.active:
            return
        w = self.window
        game = self.game
        self.area = self.game = None
        self.restore_until = 0
        self.drag = None
        self.shade.hide()
        w.bar.controls["minimize"].show()
        w.reset_sidebar()
        w.fit_window()
        w.move(self.position)
        if focus and self.timer.isActive() and game_rect(game):
            self.focus(game[0])
        if self.minimized:
            w.showMinimized()
        w.observer.wake()

    def worker_changed(self):
        if self.window.debug.worker:
            self.leave()

    def stop(self):
        self.bind(False)
        self.timer.stop()
        self.update_drag(None, False)
