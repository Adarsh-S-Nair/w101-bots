"""Collect regular Couch Potato drops after care, with Gardening closed."""
from datetime import datetime, timedelta
import logging
import time

import cv2
import numpy as np

from src.activity_timeline import _rows, _stamp
from src.automation.garden_backpack import harvest_space
from src.garden_auto import local_folder
from src.utils.game_capture import GameFrame
from src.utils.garden_cursor import guarded_cursor
from src.utils.garden_harvest import mature_prompt
from src.utils.garden_reentry import travel_state
from src.utils.garden_scan import hover_points, hovered_plant
from src.utils.garden_targeting import View, set_gardening
from src.utils.mouse import stroke_timer


log = logging.getLogger("w101_bot")


def pending_final_scan(config):
    """Resume only a recent, finished perimeter with no subsequent plant reading."""
    actions = config.get("garden_actions", {})
    if not (config.get("plot_plant_type") == "couch_potatoes" and actions.get("enabled")
            and actions.get("mature_harvest") is True):
        return False
    folder = local_folder()  # scoped to the verified wizard
    now = time.time()
    today = datetime.fromtimestamp(now).date()
    collecting = swept = None
    pending = False
    for day in (today - timedelta(days=1), today):
        for row in _rows(folder / f"{day}.jsonl"):
            code, run = row.get("code"), row.get("run")
            if code in ("garden.check_needs", "garden.cast", "garden.mature", "garden.collect",
                        "garden.harvest", "garden.replant", "garden.plant_all_step",
                        "garden.scan.saved", "scan.result") or row.get("fresh_scan") is True:
                collecting = swept = None
                pending = False
            if not isinstance(run, str) or not run:
                continue
            if code == "garden.collect":
                collecting = run
            elif code == "garden.mature_attempts" and run == collecting:
                # Zero X presses is also a completed sweep. Never infer one
                # from a cast, a single stop or a partial walk.
                try:
                    if 0 <= now - _stamp(row) <= 3600:
                        swept = run
                except (KeyError, TypeError, ValueError, OSError, OverflowError):
                    continue
            elif code == "run.end" and run == swept:
                pending = row.get("fresh_scan") is False
                collecting = swept = None
    return pending


def _route(legs):
    """Validate the entire mounted perimeter before sending any input."""
    route = []
    for leg in legs:
        if not isinstance(leg, dict) or set(leg) != {"turn", "forward"}:
            raise ValueError("Invalid harvest perimeter step.")
        turn, forward = float(leg["turn"]), float(leg["forward"])
        if not (-.55 <= turn <= .55 and .1 <= forward <= .5):
            raise ValueError("Invalid regular harvest step.")
        if turn:
            route.append(("a" if turn < 0 else "d", abs(turn), .55, False))
        route.append(("w", forward, .65, True))
    if not 1 <= len(legs) <= 10 or sum(step[1] for step in route) > 6:
        raise ValueError("Invalid regular harvest route.")
    return route


def _side_view(view):
    # Keep the mount, pickup text and harvest banner out of the comparison.
    frame = cv2.resize(view.capture(), (574, 240), interpolation=cv2.INTER_AREA)
    return np.hstack((frame[40:225, :148], frame[40:225, -148:]))


def _observe(view, wait, reader=mature_prompt):
    import win32gui
    # A single obscured frame used to abort the entire sweep. Wait in place
    # for matching fresh observations after a gap. Focus and input guards
    # still abort immediately, and an unreadable HUD never means empty soil.
    previous = None
    for attempt in range(16):
        wait(.18 if attempt else 0)
        view.check()
        frame = GameFrame(view.session, win32gui.GetForegroundWindow(), view.area)
        hud = frame.capture((0, 960, 3440, 480))
        farm = travel_state(hud[:, 2293:]) if hud is not None else "obstructed"
        wait(0)
        if farm == "house":
            state = reader(hud)
            wait(0)
            if not attempt or state == previous or state == "other":
                return state
            previous = state
        else:
            if not attempt:
                log.info("Waiting for harvest controls (%s)", farm)
            previous = None
    raise RuntimeError("Lost the farm view during the harvest route.")


def _key(wait, key, duration):
    import pyautogui
    import win32api
    import win32con
    if any(win32api.GetAsyncKeyState(k) & 0x8000 for k in (
            win32con.VK_CONTROL, win32con.VK_MENU, win32con.VK_SHIFT,
            win32con.VK_LWIN, win32con.VK_RWIN, *map(ord, "XWASD"))):
        raise RuntimeError("Release the keyboard before harvesting.")
    with stroke_timer():
        wait(0)
        try:
            pyautogui.keyDown(key, _pause=False)
            wait(duration)
        finally:
            pyautogui.keyUp(key, _pause=False)


def _sweep(route, observe, wait, *, inspect_perimeter=False, side_view=None, stage="mature"):
    """Check the front first. Require two fresh prompt matches for every X."""
    if stage not in ("mature", "elder"):
        raise ValueError("Unknown harvest stage.")
    label = "Elder" if stage == "elder" else "Regular"
    deadline = time.monotonic() + (120 if stage == "elder" else 90)
    attempts = 0
    moved = False

    def check():
        state = observe()
        if time.monotonic() >= deadline:
            raise RuntimeError(f"{label} harvest timed out.")
        if state not in (stage, "absent"):
            raise RuntimeError(f"Couch Potatoes prompt changed. {label} harvest stopped.")
        return state

    def collect(stop):
        nonlocal attempts
        start = attempts
        matched = False
        missing = 0
        while missing < 4:
            if check() == stage:
                missing = 0
                if matched:
                    if attempts >= 80:
                        raise RuntimeError(f"{label} harvest prompt did not clear.")
                    _key(wait, "x", .045)
                    attempts += 1
                    matched = False
                    wait(.22)
                    continue
                matched = True
            else:
                matched = False
                missing += 1
            wait(.08 if matched else .18)
        log.info("%s harvest stop %d: %d X presses", label, stop, attempts-start)

    stop = 0
    collect(stop)
    # A cleared front row says nothing about the far side of the plot.
    if attempts or inspect_perimeter:
        log.info("Collecting %s Couch Potatoes across the plot", label.lower())
        for key, duration, settle, harvest in route:
            if check() == stage:
                collect(stop)
            before = side_view() if harvest and side_view else None
            _key(wait, key, duration)
            moved = True
            wait(settle)
            if harvest:
                stop += 1
                if before is not None:
                    change = np.mean(cv2.absdiff(before, side_view()).max(axis=2) > 22)
                    log.info("%s harvest movement stop=%d change=%.3f", label, stop, change)
                    if change < .20:
                        if stage == "elder":
                            raise RuntimeError(f"Elder movement blocked at stop {stop}.")
                        raise RuntimeError("Regular harvest movement blocked. Check the plot.")
                collect(stop)
    return attempts, moved


def harvest_mature(session, config):
    """Only the live, non-Elder branch calls this, after successful care."""
    actions = config.get("garden_actions", {})
    if not (config.get("plot_plant_type") == "couch_potatoes" and actions.get("enabled")
            and actions.get("mature_harvest") is True):
        return 0, False
    view = View(session)
    if view.area[2:] != (3440, 1440):
        return 0, False
    route = _route(actions["mature_perimeter"])
    log.info("Checking for regular Couch Potatoes harvest")
    _, move, wait = guarded_cursor(view)
    # A fresh healthy Mature reading allows movement even if the front
    # plant shows a cooldown. It never authorizes an X press.
    inspect_perimeter = False
    for point in list(hover_points(view.area, config))[:3]:
        move(point, .35)
        wait(.75)
        reading = hovered_plant(session)
        wait(0)
        if not reading or not reading.stage:
            continue
        if (reading.source != "game" or reading.stage != "Mature"
                or reading.condition in ("Wilting", "Dead") or reading.pests == "Present"
                or set(reading.needs) - {"None currently"}):
            return 0, False
        inspect_perimeter = (reading.condition == "Ready to harvest" or
                             (reading.needs == ("None currently",) and reading.pests == "None currently"))
        break
    wait(0)
    set_gardening(view, False)
    wait(.5)
    if not harvest_space(view, move, wait):
        log.info("Regular harvest skipped because the backpack is full")
        return 0, False
    count, moved = _sweep(route, lambda: _observe(view, wait), wait,
                          inspect_perimeter=inspect_perimeter, side_view=lambda: _side_view(view))
    log.info("Regular harvest attempts: %d", count)
    return count, moved
