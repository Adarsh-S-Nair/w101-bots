"""Guarded navigation controls for a single Wizard101 client."""
from contextlib import contextmanager
import time

from src.utils.focused_game import FocusedGame


class NavigationGame(FocusedGame):
    """Only the map, forward and turning keys are available to navigation."""

    stopped_message = "Navigation stopped."
    allowed_keys = ("m", "w", "a", "d")
    clock = staticmethod(time.monotonic)
    _forward = False

    def hold(self, key, seconds):
        if not 0 < seconds <= 1.05:
            raise ValueError("Invalid navigation duration")
        with self.pressed(key):
            self.wait(seconds)

    @contextmanager
    def pressed(self, key):
        import win32api
        import win32con

        if key not in self.allowed_keys:
            raise ValueError("Invalid navigation input")
        keys = (win32con.VK_CONTROL, win32con.VK_MENU, win32con.VK_SHIFT, win32con.VK_LWIN,
                win32con.VK_RWIN, *map(ord, "MWASD"))
        # Only allow a steering tap to overlap our own forward key.
        if self._forward and key in ("a", "d"):
            keys = tuple(k for k in keys if k != ord("W"))
        if any(win32api.GetAsyncKeyState(k) & 0x8000 for k in keys):
            raise RuntimeError("Release the keyboard and try again.")
        vk = ord(key.upper())
        scan = win32api.MapVirtualKey(vk, 0)
        self.wait(0)
        try:
            win32api.keybd_event(vk, scan, 0, 0)
            if key == "w":
                self._forward = True
            yield
        finally:
            if key == "w":
                self._forward = False
            win32api.keybd_event(vk, scan, win32con.KEYEVENTF_KEYUP, 0)
