"""Shared window ownership, cancellation, cursor guard and game-only capture."""
import time

import cv2
import numpy as np

from src.utils.game_session import detect_game, game_area
from src.utils.garden_cursor import InputStop, guarded_cursor


class FocusedGame:
    """Activate one client and stop on changes of window, focus or input."""
    stopped_message = "Stopped."
    pause_on_motion = False

    def __init__(self, canceled=lambda: False, *, report=lambda message: None, expected_session=None):
        import ctypes
        import win32gui
        try:
            ctypes.windll.user32.SetProcessDpiAwarenessContext(-4)
        except AttributeError:
            ctypes.windll.user32.SetProcessDPIAware()
        self.canceled = canceled
        self.report = report
        self.session = detect_game()
        if expected_session is not None:
            # An automatic handoff must never activate a different or background client.
            if (self.session != expected_session or self.session.kind != "client"
                    or not self.session.in_front()):
                raise RuntimeError("Wizard101 session changed or lost focus. Skipped Save & Exit.")
        elif self.session.kind != "client" or not self.session.activate():
            raise RuntimeError("Enter the world with one Wizard101 character and try again.")
        self.window = win32gui.GetForegroundWindow()
        self.area = game_area(self.session)
        if not self.area:
            raise RuntimeError("Couldn’t locate the game window.")
        self._wait_for_cursor(report)
        _, self.move, self.wait = guarded_cursor(self)

    def _wait_for_cursor(self, report, *, recovering=False):
        """Wait for a stable pointer while continuing to check stop inputs."""
        import win32api
        import win32con
        import win32gui

        buttons = (win32con.VK_LBUTTON, win32con.VK_RBUTTON, win32con.VK_MBUTTON)
        still_since = time.monotonic()
        deadline = None if self.pause_on_motion else still_since + (1 if recovering else 4)
        quiet = .6 if recovering and self.pause_on_motion else .2
        previous = win32gui.GetCursorPos()
        notified = False
        while True:
            self.check()
            if win32api.GetAsyncKeyState(win32con.VK_F8) & 0x8000:
                raise InputStop("F8", self.stopped_message)
            if any(win32api.GetAsyncKeyState(key) & 0x8000 for key in buttons):
                raise RuntimeError("Mouse button pressed. Release it and retry.")
            point = win32gui.GetCursorPos()
            now = time.monotonic()
            if point != previous:
                previous, still_since = point, now
                if not notified:
                    report("Waiting for the mouse to stop moving…")
                    notified = True
            if now - still_since >= quiet:
                return
            if deadline is not None and now >= deadline:
                raise RuntimeError("The pointer kept moving. Leave the mouse still and retry.")
            time.sleep(.02)

    def check(self):
        import win32gui
        if self.canceled():
            raise RuntimeError(self.stopped_message)
        if win32gui.GetForegroundWindow() != self.window or game_area(self.session) != self.area:
            raise RuntimeError("Wizard101 moved or lost focus.")

    def frame(self):
        from PIL import ImageGrab
        self.wait(0)
        x, y, w, h = self.area
        image = ImageGrab.grab(bbox=(x, y, x+w, y+h), all_screens=True)
        self.wait(0)
        return cv2.cvtColor(np.asarray(image), cv2.COLOR_RGB2BGR)
