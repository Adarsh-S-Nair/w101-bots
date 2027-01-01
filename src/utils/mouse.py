"""Shared smooth pointer strokes for the desktop bot workers."""

from contextlib import contextmanager
import math
import random
import sys
import time


@contextmanager
def stroke_timer():
    """Use a finer sleep interval only while a legacy Windows Python moves."""
    timer = None
    if sys.platform == "win32" and sys.version_info < (3, 11):
        import ctypes
        winmm = ctypes.windll.winmm
        if winmm.timeBeginPeriod(1) == 0:
            timer = winmm
    try:
        yield
    finally:
        if timer is not None:
            timer.timeEndPeriod(1)


def stroke_duration(distance):
    """Give small aim adjustments a short stroke and longer reaches more time."""
    return min(.30, .04 + .0055 * math.sqrt(distance))


def stroke_control(start, end, area, *, targeting=False):
    """Vary the bend and its position, keeping the control point in bounds."""
    x, y, width, height = area
    dx, dy = end[0]-start[0], end[1]-start[1]
    if targeting:
        along, offset, limit = random.uniform(.44, .56), random.uniform(.04, .09), 100
    else:
        along, offset, limit = random.uniform(.30, .70), random.uniform(.10, .22), 220
    bend = random.choice((-1, 1)) * min(offset, limit / max(1, math.hypot(dx, dy)))
    cx, cy = start[0] + dx*along, start[1] + dy*along
    # Near an edge, bend inward rather than flattening against the boundary.
    if not targeting and not (x <= cx-dy*bend < x+width and y <= cy+dx*bend < y+height):
        bend = -bend
    return (min(x+width-1, max(x, cx - dy*bend)),
            min(y+height-1, max(y, cy + dx*bend)))


def stroke_point(start, control, end, fraction):
    # Reach peak speed slightly before halfway and ease into the exact endpoint.
    t = fraction + .3*fraction*(1-fraction)
    u = t*t*(3-2*t)
    return tuple(round((1-u)**2*a + 2*(1-u)*u*b + u*u*c)
                 for a, b, c in zip(start, control, end))


@stroke_timer()
def glide(start, end, area, send, wait, seconds=None, *, clock=time.perf_counter, targeting=False):
    """Follow a single eased Bézier stroke. Only the path varies, never the target."""
    if start == end:
        return
    if seconds is None:
        seconds = stroke_duration(math.dist(start, end))
    control = stroke_control(start, end, area, targeting=targeting)
    started = clock()
    steps = max(1, round(seconds*(120 if targeting else 200)))
    last = start
    # Sample by elapsed time so the cursor catches up after a slow frame.
    for i in range(1, steps+1):
        wait(max(0, started + seconds*i/steps - clock()))
        fraction = min(1., (clock()-started)/seconds) if seconds > 0 else 1.
        point = end if i == steps else stroke_point(start, control, end, fraction)
        if point != last:
            send(point)
            last = point
        if fraction >= 1:
            break


def _desktop(gui):
    if sys.platform != "win32":
        return (0, 0, *gui.size()), lambda: None
    import win32api
    import win32con
    import win32gui
    area = tuple(win32api.GetSystemMetrics(i) for i in (
        win32con.SM_XVIRTUALSCREEN, win32con.SM_YVIRTUALSCREEN,
        win32con.SM_CXVIRTUALSCREEN, win32con.SM_CYVIRTUALSCREEN))
    window = win32gui.GetForegroundWindow()

    def check():
        if not window or win32gui.GetForegroundWindow() != window:
            raise RuntimeError("Window changed during mouse movement.")
        if any(win32api.GetAsyncKeyState(key) & 0x8000 for key in (
                win32con.VK_F8, win32con.VK_LBUTTON, win32con.VK_RBUTTON, win32con.VK_MBUTTON)):
            raise RuntimeError("Mouse movement interrupted.")

    return area, check


def move_to(x, y, *, gui=None, speed=1.0):
    """Move via the worker's guarded backend. Return a check for delayed clicks."""
    if gui is None:
        import pyautogui as gui
    area, check_window = _desktop(gui)
    expected = tuple(gui.position())
    end = (int(x), int(y))

    def check():
        check_window()
        if tuple(gui.position()) != expected:
            raise RuntimeError("Pointer moved unexpectedly.")

    def send(point):
        nonlocal expected
        check()
        gui.moveTo(*point, _pause=False)
        # House Start can still report the previous pixel after a move.
        # Only wait for that exact stale sample. Never resend or click off target.
        actual = tuple(gui.position())
        for _ in range(3):
            if actual != expected:
                break
            time.sleep(.01)
            check_window()
            actual = tuple(gui.position())
        if actual != point:
            raise RuntimeError("Pointer moved unexpectedly.")
        expected = point

    if not math.isfinite(speed) or speed <= 0:
        raise ValueError("Mouse speed must be positive and finite.")
    seconds = stroke_duration(math.dist(expected, end)) / speed
    glide(expected, end, area, send, time.sleep, seconds, clock=time.perf_counter)
    check()
    return check


def click(x, y, *, delay=.035, gui=None, guard=None, triple=False, speed=1.0, pause_after=True):
    """Approach once, then revalidate focus and the exact destination before clicking."""
    if gui is None:
        import pyautogui as gui
    check = move_to(x, y, gui=gui, speed=speed)
    if delay:
        time.sleep(delay)
    if guard:
        guard()
    check()
    options = {} if pause_after else {"_pause": False}
    if triple:
        gui.tripleClick(**options)
    else:
        gui.click(x, y, **options)
