"""Gardening-specific focus, ownership and interruption checks."""
import logging
import math
import time

from src.utils.mouse import glide, stroke_duration

log = logging.getLogger("w101_bot")


class InputStop(RuntimeError):
    """Keep the input that stopped a guarded action available to the caller."""

    LEFT = "Left mouse button"

    def __init__(self, control, message="Preview stopped by F8 or mouse button.", *, reason=None):
        super().__init__(message)
        self.control = control
        self.reason = reason or f"{control} detected."


class PointerInterrupted(RuntimeError):
    """The observed cursor no longer matches the last commanded point."""

    def __init__(self, message, *, delta=None):
        super().__init__(message)
        self.delta = delta


def guarded_cursor(plot):
    """Only cursor motion, with focus, user input and ownership checks at every step."""
    import win32api
    import win32con
    import win32gui

    def down(key):
        return win32api.GetAsyncKeyState(key) & 0x8000

    origin = win32gui.GetCursorPos()
    expected = origin
    controls = ((win32con.VK_F8, "F8"), (win32con.VK_RBUTTON, "Right mouse button"),
                (win32con.VK_MBUTTON, "Middle mouse button"), (win32con.VK_LBUTTON, InputStop.LEFT))

    def check_input():
        plot.check()
        for key, label in controls:
            if down(key):
                raise InputStop(label)

    def verify(actual):
        if actual != expected:
            delta = actual[0]-expected[0], actual[1]-expected[1]
            log.warning("Garden cursor interrupted: delta=(%d,%d)", *delta)
            raise PointerInterrupted("Mouse moved or game took control of the cursor.", delta=delta)

    def check():
        check_input()
        verify(win32gui.GetCursorPos())

    def sleep(seconds):
        end = time.perf_counter() + seconds
        while True:
            check()
            remaining = end - time.perf_counter()
            if remaining <= 0:
                return
            time.sleep(min(0.02, remaining))

    def send(dest):
        nonlocal expected
        window = win32gui.WindowFromPoint(dest)
        if not window or win32gui.GetAncestor(window, 2) != win32gui.GetForegroundWindow():
            raise RuntimeError("Path leaves the game window.")
        win32api.SetCursorPos(dest)
        # A delayed cursor update can briefly report the exact previous point.
        # Observe only, never resend a move or accept a different destination.
        actual = win32gui.GetCursorPos()
        if actual == expected:
            for _ in range(3):
                time.sleep(.01)
                check_input()
                actual = win32gui.GetCursorPos()
                if actual != expected:
                    break
        expected = dest
        verify(actual)

    def move(point, seconds=None, *, targeting=False):
        check()
        if targeting and seconds is None:
            # The game samples the targeting circle more slowly than Windows
            # updates the pointer. Pace only the stroke from the icon to the bed.
            distance = math.dist(expected, point)
            seconds = min(1.6, .28 + distance / 1800)
        start = expected
        began = time.perf_counter()
        updates = 0

        def step(dest):
            nonlocal updates
            send(dest)
            updates += 1

        glide(start, point, plot.area, step, sleep, seconds, clock=time.perf_counter)
        check()
        if targeting:
            log.info("Garden aim movement start=%s requested=%s verified=%s updates=%d elapsed=%.3fs",
                     start, point, expected, updates, time.perf_counter()-began)

    return origin, move, sleep
