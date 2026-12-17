"""Travel to the garden and rehearse the care spells without issuing a cast."""
import _thread
import ctypes
import json
import logging
import sys
import threading
import time

import cv2
import yaml

from src.garden_auto import local_folder
from src.launcher import ROOT
from src.utils.garden_spell_menu import SpellMenu
from src.utils.garden_targeting import care_plan, cleared, parked_cursor, set_gardening, target_spell
from tools.garden_aim import listen_for_stop, save_result, send, stopped
from tools.garden_route import inspect_plant, prepare, turn

log = logging.getLogger("w101_bot")


def watch_stop():
    """F8 and the launcher stop button also interrupt startup, sign-in and travel."""
    import win32api
    import win32con
    while not stopped.wait(.025):
        if win32api.GetAsyncKeyState(win32con.VK_F8) & 0x8000:
            stopped.set()
            break
    _thread.interrupt_main()


def care_steps():
    data = yaml.safe_load((ROOT / "config/plant_database.yaml").read_text(encoding="utf-8"))
    steps = data["plants"]["couch_potatoes"]["needs_handling"]["steps"]
    return care_plan(steps)


def rehearse(view, menu, cursor, folder, plan, fast, *, started=None):
    started = time.monotonic() if started is None else started
    reports = []
    previous = None
    movement = None
    for index, (category, spell) in enumerate(plan):
        label = spell.replace("_", " ").title()
        progress = f"{index+1}/{len(plan)}  ·  {label}"
        before, bed, after, ring, stable, duration = target_spell(
            view, menu, cursor, category, spell, progress, fast=fast, send=send, folder=folder)
        send(step=progress, detail=f"Canceling {label} and checking that the ring disappears.")
        menu.cancel(bed)
        confirmed = cleared(view, menu, before, after, ring, bed, folder=folder)
        report = save_result(folder / str(index), before, after, bed, ring, stable,
                             fast=fast, elapsed=duration)
        report.update(spell=label, canceled=confirmed, center=bed.center)
        if movement:
            report["turn"] = dict(**movement, dx=bed.center[0]-previous[0],
                                  dy=bed.center[1]-previous[1])
        previous = bed.center
        reports.append(report)
        state = dict(reports=reports, count=len(plan), seconds=round(time.monotonic()-started, 1),
                     complete=False)
        (folder / "cycle.json").write_text(json.dumps(state), encoding="utf-8")
        if not confirmed:
            raise RuntimeError(f"Couldn’t verify {label} was canceled. No further clicks.")
        menu.targeting = False
        far = report["far_margin_px"]
        clearance = "Far edge unverified" if far is None else f"Estimated far margin {far:+d} px"
        send(step=progress, detail=f"{label} canceled. {report['title']}. {clearance}.")
        if index+1 < len(plan):
            # Dismiss the plant tooltip before looking for the next bed.
            cursor[1](cursor[0], .45 if fast else 1)
            menu.wait(.4)
            movement = turn(view, menu.wait)
    state["plant"] = inspect_plant(view, cursor, previous)
    set_gardening(view, False)
    state.update(complete=True, seconds=round(time.monotonic()-started, 1))
    (folder / "cycle.json").write_text(json.dumps(state), encoding="utf-8")
    return state


def run():
    import winsound
    ctypes.windll.user32.SetProcessDPIAware()
    started = time.monotonic()
    plan = care_steps()
    send(step="Starting mock cycle", detail="Checking Wizard101 and opening the game if needed.")
    view = prepare()
    cursor = parked_cursor(view)
    menu = SpellMenu(view, cursor)
    folder = local_folder() / "probes" / "last-cycle"
    for name in ("missed-bed.png", "before-selection.png", "changed-view.png",
                 "first-miss.png", "stuck-preview.png", "after-cancel.png"):
        (folder / name).unlink(missing_ok=True)
    result = rehearse(view, menu, cursor, folder, plan, "--fast" in sys.argv, started=started)
    send(**result)
    winsound.Beep(1100, 240)


if __name__ == "__main__":
    if "--launcher" in sys.argv:
        threading.Thread(target=listen_for_stop, daemon=True).start()
    try:
        threading.Thread(target=watch_stop, daemon=True).start()
        run()
    except KeyboardInterrupt:
        log.info("Mock cycle stopped by user")
        send(error="Mock cycle stopped.")
    except (OSError, RuntimeError, cv2.error, KeyError, ValueError, yaml.YAMLError) as error:
        log.warning("Mock cycle stopped: %s", str(error) if isinstance(error, RuntimeError)
                    else type(error).__name__)
        send(error=str(error) if isinstance(error, RuntimeError) else "Couldn’t complete the rehearsal.")
        import winsound
        if not stopped.is_set():
            winsound.Beep(330, 300)
