"""Gardening-specific focus, ownership and interruption checks."""
import logging
import math
import time

from src.utils.mouse import glide, stroke_duration

log = logging.getLogger("w101_bot")


class InputStop(RuntimeError):
    """Keep the input that stopped a guarded action available to the caller."""

    LEFT = "Left mouse button"
    RIGHT = "Right mouse button"

    def __init__(self, control, message="Preview stopped by F8 or mouse button.", *, reason=None):
        super().__init__(message)
        self.control = control
        self.reason = reason or f"{control} detected."


class PointerInterrupted(RuntimeError):
    """The observed cursor no longer matches the last commanded point."""

    def __init__(self, message, *, delta=None, previous_point=None):
        super().__init__(message)
        self.delta = delta
        self.previous_point = previous_point


def guarded_cursor(plot):
    """Only cursor motion, with focus, user input and ownership checks at every step."""
    import win32api
    import win32con
    import win32gui

    def down(key):
        return win32api.GetAsyncKeyState(key) & 0x8000

    origin = win32gui.GetCursorPos()
    expected = origin
    previous = None
    controls = ((win32con.VK_F8, "F8"), (win32con.VK_RBUTTON, InputStop.RIGHT),
                (win32con.VK_MBUTTON, "Middle mouse button"), (win32con.VK_LBUTTON, InputStop.LEFT))

    def check_input():
        plot.check()
        for key, label in controls:
            if down(key):
                raise InputStop(label)

    def verify(actual):
        # Windows can briefly report the previous stroke point even after
        # reporting the new one. Observe only, and require exact recovery.
        for _ in range(6):
            if actual == expected or (actual != previous and math.dist(actual, expected) > 2):
                break
            time.sleep(.01)
            check_input()
            actual = win32gui.GetCursorPos()
        if actual != expected:
            delta = actual[0]-expected[0], actual[1]-expected[1]
            log.warning("Garden cursor interrupted: delta=(%d,%d) previous=%s expected=%s actual=%s",
                        *delta, previous, expected, actual)
            raise PointerInterrupted("Mouse moved or game took control of the cursor.", delta=delta,
                                     previous_point=previous if actual == previous else None)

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
        nonlocal expected, previous
        window = win32gui.WindowFromPoint(dest)
        if not window or win32gui.GetAncestor(window, 2) != win32gui.GetForegroundWindow():
            raise RuntimeError("Path leaves the game window.")
        win32api.SetCursorPos(dest)
        previous, expected = expected, dest
        verify(win32gui.GetCursorPos())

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

        # Keep fine horizontal ring corrections on the exact scanline.
        # A curved 15 px glide can introduce single-pixel vertical reversals.
        if targeting and start[1] == point[1] and 0 < abs(start[0]-point[0]) <= 32:
            step(point)
            sleep(.06)
        else:
            glide(start, point, plot.area, step, sleep, seconds, clock=time.perf_counter, targeting=targeting)
        check()
        if targeting:
            log.info("Garden aim movement start=%s requested=%s verified=%s updates=%d elapsed=%.3fs",
                     start, point, expected, updates, time.perf_counter()-began)

    return origin, move, sleep
