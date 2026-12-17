"""Isolated, opt-in aim test. No buttons, keyboard input or live gardening workflow."""
import json
import os
import sys
import threading
import time

import cv2

from src.garden_aim import draw_view, far_edge_margin, find_bed, partial_preview, visible_ring
from src.garden_auto import local_folder
from src.utils.game_session import detect_game
from src.utils.garden_scan import garden_menu_open
from src.utils.garden_cursor import guarded_cursor
from src.utils.garden_targeting import View, aim_ring


stopped = threading.Event()


def listen_for_stop():
    # The launcher writes a byte to cancel, or closes the pipe on exit.
    # A Windows venv can spawn a child that survives terminating its parent.
    try:
        os.read(sys.stdin.fileno(), 1)
    finally:
        stopped.set()


def send(**data):
    print(json.dumps(data), flush=True)


def save_result(folder, before, after, bed, ring, stable, manual=False, *, fast=False, elapsed=None):
    folder.mkdir(parents=True, exist_ok=True)
    visible = visible_ring(before, after, bed) if ring else None
    far = far_edge_margin(bed, ring, visible) if ring and stable else None
    if not ring:
        if partial_preview(before, after, bed):
            title = "Circle partly visible"
            detail = "The far edge could not be verified. Cancellation does not confirm coverage."
        else:
            title = "Circle not detected"
            detail = "The blue ring was unclear. Check the preview before retrying."
        metrics = "Coverage unknown   ·   Far edge unverified"
    else:
        missed = min(ring.left, ring.right) < 0 or ring.outside
        if not stable and not manual:
            title = "Circle still moving or unclear"
        elif far is not None and far < 0:
            title = "The circle may fall short at the far edge"
        elif missed:
            title = "Part of the bed may be outside the circle"
        elif far is None:
            title = "Sides look covered · Far edge hidden or unclear"
        elif far <= max(2, bed.height*.02):
            title = "Very little clearance at the far edge"
        else:
            title = "The circle appears to cover the estimated bed"
        outline = "Gold estimates the bed below the couches." if bed.estimated else "Gold outlines the soil."
        detail = (f"{outline} The cross marks the aim point. The dashed line estimates the ring. "
                  "Check the outer plants visually, especially where the ring is hidden.")
        state = "Manual preview" if manual else ("Stable" if stable else "Unverified")
        back = "Far edge unverified" if far is None else f"Far {far:+d} px"
        metrics = (f"{state}   ·   Left {ring.left:+d} px   ·   Right {ring.right:+d} px"
                   f"   ·   {back}   ·   Offset {ring.offset:+d} px")
    report = dict(title=title, detail=detail, metrics=metrics, measured=ring is not None,
                  far_margin_px=far)
    if elapsed is not None:
        speed = "Fast" if fast else "Original"
        report.update(speed=speed, preview_seconds=round(elapsed, 2),
                      metrics=f"{speed}   ·   {elapsed:.1f} s   ·   {metrics}")
    # Only keep the latest annotated pair. Avoid mixing it with an older report.
    path = folder / "result.json"
    path.unlink(missing_ok=True)
    for file, image in (("plot", draw_view(before, bed)),
                        ("preview", draw_view(after, bed, ring, visible=visible))):
        (folder / (file + ".png")).write_bytes(cv2.imencode(".png", image)[1].tobytes())
    path.write_text(json.dumps(report), encoding="utf-8")
    return report


def signal(session):
    import win32api
    import win32con
    deadline = time.monotonic() + 120
    released = False
    while time.monotonic() < deadline:
        if stopped.is_set():
            raise RuntimeError("Stopped by the launcher.")
        if win32api.GetAsyncKeyState(win32con.VK_F8) & 0x8000:
            raise RuntimeError("Stopped with F8.")
        down = win32api.GetAsyncKeyState(win32con.VK_LSHIFT) & 0x8000
        if released and down and session.in_front():
            return
        released = not down
        time.sleep(.02)
    raise RuntimeError("No signal received within two minutes.")


def preview(view, before, bed, *, fast=False, cycle_cursor=None):
    return aim_ring(view, before, bed, cycle_cursor or guarded_cursor(view), fast=fast,
                    restore=cycle_cursor is None, send=send)


def run():
    import ctypes
    import winsound
    ctypes.windll.user32.SetProcessDPIAware()
    session = detect_game()
    if session.kind != "client":
        raise RuntimeError("Open one Wizard101 game and stand facing the garden first.")
    signal(session)
    view = View(session, stopped)
    if not garden_menu_open(session, view.area):
        raise RuntimeError("Open the Gardening menu before the first signal.")
    before = view.capture()
    bed = find_bed(before)
    if bed is None:
        raise RuntimeError("Couldn’t isolate one complete bed. Include wooden planks on both sides.")
    send(step="Plot found", detail="Select Downpour. Leave the pointer on its icon and tap Left Shift again.")
    winsound.Beep(780, 140)
    signal(session)
    view.check()
    fast = "--fast" in sys.argv
    started = time.monotonic()
    after, ring, stable = preview(view, before, bed, fast=fast)
    elapsed = time.monotonic() - started
    report = save_result(local_folder() / "probes" / "last-aim", before, after, bed, ring, stable,
                         fast=fast, elapsed=elapsed)
    send(**report)
    winsound.Beep(1100, 240)


if __name__ == "__main__":
    if "--launcher" in sys.argv:
        threading.Thread(target=listen_for_stop, daemon=True).start()
    try:
        run()
    except (OSError, RuntimeError, cv2.error) as error:
        send(error=str(error) if isinstance(error, RuntimeError) else "Couldn’t capture or save the test.")
        import winsound
        if not stopped.is_set():
            winsound.Beep(330, 300)
