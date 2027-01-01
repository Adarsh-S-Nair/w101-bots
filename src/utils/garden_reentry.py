"""One guarded round trip for a targeting circle that survived a menu reset."""
from functools import lru_cache
import logging
from pathlib import Path
import time

import cv2
import numpy as np
from PIL import ImageGrab


log = logging.getLogger("w101_bot")
TEMPLATES = Path(__file__).resolve().parents[2] / "assets/templates/game"


@lru_cache(maxsize=24)
def _icon(name, scale):
    image = cv2.imread(str(TEMPLATES / (name + ".png")))
    if image is None:
        raise RuntimeError("Missing game travel artwork.")
    return cv2.resize(image, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)


def _visible(frame, name, scale):
    icon = _icon(name, scale)
    h, w = icon.shape[:2]
    if h > frame.shape[0] or w > frame.shape[1]:
        return False
    _, score, _, (x, y) = cv2.minMaxLoc(cv2.matchTemplate(frame, icon, cv2.TM_CCOEFF_NORMED))
    if score < .82:
        return False
    # Normalized matching alone can also accept a darkened cooldown icon.
    if name == "go_home":
        sample = frame[y:y+h, x:x+w]
        return sample.mean() >= .8*icon.mean() and np.mean(cv2.absdiff(sample, icon)) < 32
    return True


def spellbook_scale(frame):
    """Recognize the in-world spellbook at the game's supported UI scales."""
    for scale in (1, .75, .5, 1.25, .625, .875):
        if _visible(frame, "spellbook", scale):
            return scale
    return None


def travel_state(frame):
    """Recognize a housing HUD, an available Home outside housing, or a transition."""
    scale = spellbook_scale(frame)
    if scale is None:
        return "loading"
    if _visible(frame, "place_object", scale):
        return "house"
    return "ready" if _visible(frame, "go_home", scale) else "cooldown"


def housing_hud_visible(housing, orbs):
    """Recognize the house controls and orb cluster away from desktop toasts."""
    from src.utils.energy_reader import energy_patch

    return (housing is not None and orbs is not None and _visible(housing, "place_object", 1)
            and energy_patch(orbs) is not None)


def _state(view):
    x, y, w, h = view.area
    view.check()
    frame = ImageGrab.grab(bbox=(x+2*w//3, y+2*h//3, x+w, y+h), all_screens=True)
    view.check()
    return travel_state(cv2.cvtColor(np.asarray(frame), cv2.COLOR_RGB2BGR))


def _wait_for(view, wait, states, timeout, reason, *, consecutive=2):
    deadline = time.monotonic()+timeout
    count = 0
    while time.monotonic() < deadline:
        wait(0)
        state = _state(view)
        count = count+1 if state in states else 0
        if count >= consecutive:
            log.info("Garden travel confirmed %s (%s)", reason, state)
            return
        wait(.15)
    raise RuntimeError(f"Couldn’t confirm {reason}. Stopped without retrying travel.")


def _teleport(view, wait, key, destination, states):
    import pyautogui
    wait(0)
    view.check()
    pyautogui.press(key, _pause=False)
    _wait_for(view, wait, {"loading"}, 12, f"departure for {destination}", consecutive=1)
    _wait_for(view, wait, states, 60, f"arrival at {destination}")


def _walk(wait):
    from src.automation.movement_automation import MovementAutomation
    movement = MovementAutomation(None, wait=wait)
    if not movement.navigate_to_garden().success:
        raise RuntimeError("The return walk to the garden was interrupted.")


def reenter_farm(view, wait, send):
    """Use End then Home only after closing Gardening at a verified bed."""
    log.info("Garden leaving house after stuck preview")
    send(step="Resetting targeting", detail="The circle is still stuck. Leaving for the common area.")
    _wait_for(view, wait, {"house"}, 6, "housing controls")
    _teleport(view, wait, "end", "the common area", {"ready", "cooldown"})
    log.info("Garden waiting for Home cooldown")
    send(step="Waiting for Home", detail="Allowing 30 seconds for travel, then checking that Home is available.")
    wait(30)
    _wait_for(view, wait, {"ready"}, 30, "Home available outside housing")
    log.info("Garden returning home after stuck preview")
    send(step="Returning to the farm", detail="Going Home and following the usual walk to the garden.")
    _teleport(view, wait, "home", "the house", {"house"})
    wait(.75)
    _walk(wait)
    wait(0)
