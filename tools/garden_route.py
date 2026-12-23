"""Startup and navigation for the isolated mock worker. Never load live care modules."""
import logging
import os
import random
import time

from src.launcher_activity import parse_event
from src.utils.game_session import detect_game, guard_scheduled_input
from src.utils.garden_scan import hovered_plant
from src.utils.garden_targeting import View, set_gardening
from src.utils.mouse import stroke_timer
from tools.garden_aim import send, stopped


class StartupProgress(logging.Handler):
    """Only send the launcher's known, credential-free activity descriptions."""
    failure = None

    def emit(self, record):
        event = parse_event(record.getMessage())
        if event and event.code.startswith(("game.", "login.", "garden.")):
            if event.level == "error":
                self.failure = event.title
            else:
                send(step="Getting ready", detail=event.title)


def check_stop():
    if stopped.is_set():
        raise KeyboardInterrupt


def require(result, message):
    check_stop()
    if not result.success:
        raise RuntimeError(message)


def travel(framework, housing, movement, progress):
    """Use the normal core workflow, house entrance and configured walking route."""
    session = detect_game()
    if session.kind == "client":
        # The Gardening screen can hide the spellbook marker used by resume_game.
        if not session.activate():
            raise RuntimeError("Couldn’t bring Wizard101 to the front.")
        set_gardening(View(session, stopped), False)
    check_stop()
    startup = framework.run_core_workflow()
    require(startup, progress.failure or "Couldn’t enter Wizard101. Check the game and saved account.")
    session = detect_game()
    if session.kind != "client" or not session.in_front():
        raise RuntimeError("Couldn’t confirm the active game after startup.")
    view = View(session, stopped)
    send(step="Red Barn Farm", detail="Traveling to the farm entrance.")
    require(housing.execute(), "Couldn’t reach the farm entrance. Check that home travel is available.")
    view.check()
    send(step="Walking to the garden", detail="Following the configured route from the entrance.")
    from src.navigation.garden import GardenRouteError
    walk = movement.navigate_to_garden()
    # Only surface known route messages. Other exceptions may contain private details.
    require(walk, str(walk.error) if isinstance(walk.error, GardenRouteError)
            else "The walk to the garden was interrupted.")
    # Go Home can switch to the dorm from an equipped house. A missing bed
    # is a vision failure, never a reason to restart the housing workflow.
    set_gardening(view, True)
    return view


def prepare():
    from config import config
    from src.automation.housing_navigation import HousingNavigationAutomation
    from src.automation.movement_automation import MovementAutomation
    from src.core.bot_framework import BotFramework
    from src.utils.logger import logger

    # Match main.py's environment handling before the patcher is spawned.
    for name in ("WIZARD101_USERNAME", "WIZARD101_PASSWORD"):
        os.environ.pop(name, None)
    check_stop()
    guard_scheduled_input(config.LAUNCHER_PATH)
    progress = StartupProgress()
    # The console formatter decorates records with ANSI codes. Keep the file
    # logger and send only structured progress to the debug panel.
    console = [handler for handler in logger.handlers if not isinstance(handler, logging.FileHandler)]
    for handler in console:
        logger.removeHandler(handler)
    logger.addHandler(progress)
    try:
        framework = BotFramework("gardening")
        housing = HousingNavigationAutomation(framework.ui_detector, "red_barn_farm")
        movement = MovementAutomation(framework.ui_detector)
        return travel(framework, housing, movement, progress)
    finally:
        logger.removeHandler(progress)
        for handler in console:
            logger.addHandler(handler)


def turn(view, wait):
    import pyautogui
    key = random.choice(("a", "d"))
    # At the same zoom a 63 ms turn shifted the bed 145 px. Live casts
    # shifted it about 19–27 px, or roughly a 10 ms tap.
    millis = random.randint(8, 12)
    send(step="Simulating a cast", detail=f"Tapping {key.upper()} for {millis} ms, then finding the bed again.")
    # The prior preview was already canceled and verified. Keep the toolbar
    # and camera in place, as in the live cycle.
    wait(0)
    view.check()
    # Keep short waits precise on legacy Windows Python. Disable PyAutoGUI's
    # extra 100 ms pause and always release the key on interruption.
    with stroke_timer():
        started = time.perf_counter()
        try:
            pyautogui.keyDown(key, _pause=False)
            wait(millis/1000)
        finally:
            pyautogui.keyUp(key, _pause=False)
        elapsed = (time.perf_counter() - started)*1000
    logging.getLogger("w101_bot").info("Mock turn key=%s requested=%dms elapsed=%.1fms",
                                      key.upper(), millis, elapsed)
    wait(.55)
    # Only press G if the game itself closed the menu during movement.
    set_gardening(view, True)
    return dict(key=key.upper(), ms=millis)


def inspect_plant(view, cursor, center):
    """Read an optional final tooltip without writing live plant history or schedules."""
    from src.utils.garden_reader import OcrUnavailable
    send(step="Reading the garden", detail="Checking a plant without changing the saved care schedule.")
    origin, move, wait = cursor
    x, y = view.bounds[:2]
    move((x+center[0], y+center[1]), .45)
    try:
        wait(.85)
        try:
            reading = hovered_plant(view.session)
        except (OcrUnavailable, OSError):
            return None
        if reading:
            return dict(stage=reading.stage, progress=reading.progress, needs=reading.needs, pests=reading.pests)
    finally:
        move(origin, .45)
