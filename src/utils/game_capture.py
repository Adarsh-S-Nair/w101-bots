"""One focused game window and a short-lived region cache per observer pass."""
from threading import Lock

from src.utils.game_session import game_area, passive_client


def observe_window():
    session = passive_client()
    if session.kind != "client":
        return session.kind, None
    import win32gui

    window = win32gui.GetForegroundWindow()
    area = game_area(session)
    if not area or win32gui.GetForegroundWindow() != window:
        return "background", None
    return "focused", GameFrame(session, window, area)


class GameFrame:
    def __init__(self, session, window, area):
        self.session, self.window, self.area = session, window, area
        self.width, self.height = area[2:]
        self._regions = {}
        self._lock = Lock()

    def current(self):
        import win32gui
        return (game_area(self.session) == self.area and
                win32gui.GetForegroundWindow() == self.window)

    def capture(self, rect):
        import win32gui

        left, top, width, height = self.area
        x, y, w, h = rect
        if min(x, y) < 0 or x + w > width or y + h > height or min(w, h) <= 0:
            return None
        # Only serialize the actual window access. OCR never holds this lock.
        with self._lock:
            if not self.current():
                return None
            if any(win32gui.WindowFromPoint((left+x+dx, top+y+dy)) != self.window
                   for dx in (0, w//2, w-1) for dy in (0, h//2, h-1)):
                return None
            if rect not in self._regions:
                pixels = _grab(self.window, rect)
                if not self.current():
                    return None
                pixels.setflags(write=False)
                self._regions[rect] = pixels
            return self._regions[rect]


def capture_client(window, rect):
    """Direct client pixels for workers that render diagnostics over the game."""
    import win32gui
    try:
        return _grab(window, rect)
    except (win32gui.error, OSError) as exc:
        raise RuntimeError("Game capture unavailable") from exc


def _grab(window, rect):
    import ctypes
    import numpy as np
    import win32con
    import win32gui

    x, y, width, height = rect
    handle = win32gui.GetDC(window)
    try:
        dest = win32gui.CreateCompatibleDC(handle)
        try:
            bitmap = win32gui.CreateCompatibleBitmap(handle, width, height)
            try:
                previous = win32gui.SelectObject(dest, bitmap)
                try:
                    win32gui.BitBlt(dest, 0, 0, width, height, handle, x, y, win32con.SRCCOPY)
                finally:
                    win32gui.SelectObject(dest, previous)
                pixels = np.empty((height, width, 4), np.uint8)
                copied = ctypes.windll.gdi32.GetBitmapBits(ctypes.c_void_p(int(bitmap)), pixels.nbytes,
                                                           ctypes.c_void_p(pixels.ctypes.data))
                if copied != pixels.nbytes:
                    raise OSError("Incomplete game capture")
                return pixels[:, :, :3]
            finally:
                win32gui.DeleteObject(bitmap)
        finally:
            win32gui.DeleteDC(dest)
    finally:
        win32gui.ReleaseDC(window, handle)
