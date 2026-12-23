"""Calibrate or inspect the mounted farm view. Only --ride sends movement keys."""

import argparse
from datetime import datetime
from pathlib import Path
import time

import cv2
import numpy as np

from src.garden_auto import local_folder
from src.navigation.garden import (HEIGHT, LEFTS, TOP, WIDTH, classify, compare, features,
                                   ride_from_entrance, strips)


def wait_for_start():
    """Allow time to switch from the terminal to the game before starting."""
    import ctypes
    import win32api
    import win32con
    from src.utils.game_session import detect_game, game_area

    ctypes.windll.user32.SetProcessDPIAware()
    print("Tap and release Left Shift in Wizard101 within 90s. F8 stops.", flush=True)
    deadline = time.monotonic() + 90
    session = None
    while time.monotonic() < deadline:
        if win32api.GetAsyncKeyState(win32con.VK_F8) & 0x8000:
            raise RuntimeError("Stopped by F8.")
        shift = win32api.GetAsyncKeyState(win32con.VK_LSHIFT) & 0x8000
        if shift and session is None:
            session = detect_game()
            area = game_area(session)
            if not area or area[2:] != (3440, 1440):
                raise RuntimeError("Expected one foreground 3440x1440 Wizard101 client.")
        if session is not None:
            if game_area(session) != area:
                raise RuntimeError("Game lost focus or moved.")
            if not shift:
                return session, area
        time.sleep(.025)
    raise RuntimeError("Timed out waiting for Left Shift.")


def observe():
    """Observe a manual ride. Send no keys or clicks."""
    import win32api
    import win32con
    from PIL import ImageGrab
    from src.utils.game_session import game_area

    print("Ride manually for 10 seconds after starting.")
    session, area = wait_for_start()
    x, y = area[:2]
    bounds = (x, y+TOP, x+3440, y+TOP+HEIGHT)
    start = time.monotonic()
    while time.monotonic() < start + 10:
        if win32api.GetAsyncKeyState(win32con.VK_F8) & 0x8000:
            return
        if game_area(session) != area:
            raise RuntimeError("Game lost focus or moved.")
        frame = np.asarray(ImageGrab.grab(bbox=bounds, all_screens=True).convert("RGB"))
        if game_area(session) != area:
            raise RuntimeError("Game lost focus or moved.")
        tiles = np.hstack([frame[:, left:left+WIDTH] for left in LEFTS])
        yield f"{time.monotonic()-start:.2f}s", cv2.cvtColor(tiles, cv2.COLOR_RGB2BGR)
        time.sleep(.04)


def read(path):
    image = cv2.imread(str(path))
    if image is None:
        raise ValueError(f"Cannot read {path}")
    return image


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--calibrate", type=Path, help="Save only the deck strips from a stopped view")
    parser.add_argument("--watch", action="store_true", help="Measure a manual approach for ten seconds")
    parser.add_argument("--ride", action="store_true", help="Ride from the World Gate to the deck, then stop")
    parser.add_argument("images", nargs="*", type=Path, help="Full views to check offline")
    args = parser.parse_args()
    if args.ride:
        if args.calibrate or args.images or args.watch:
            parser.error("Use --ride on its own.")
        try:
            print("Automatic movement from the Red Barn Farm World Gate to the plot.")
            wait_for_start()
            ride_from_entrance(print)
            print("Deck alignment confirmed. Stopped before gardening.")
        except (OSError, ValueError, RuntimeError) as error:
            parser.exit(1, f"{error}\n")
        return
    if not (args.calibrate or args.images or args.watch):
        parser.error("Supply --calibrate, --watch, --ride or at least one game image.")
    folder = local_folder() / "probes"
    target = folder / "garden-stop.png"
    try:
        tiles = strips(read(args.calibrate)) if args.calibrate else read(target)
        if tiles.shape != (HEIGHT, WIDTH*2, 3):
            raise ValueError("Invalid reference dimensions. Recalibrate at the plot.")
        reference = features(tiles)
        if reference is None:
            raise ValueError("Both sides of the wooden deck must be visible. Check the camera.")
        if args.calibrate:
            folder.mkdir(parents=True, exist_ok=True)
            if not cv2.imwrite(str(target), tiles):
                raise OSError("Could not save the reference.")
            print("Saved deck strips to", target)
        for path in args.images:
            print(path.name, report(reference, strips(read(path))))
        if args.watch:
            log = folder / datetime.now().strftime("approach-%Y%m%d-%H%M%S.txt")
            print("Saving measurements only to", log)
            with log.open("x", encoding="utf-8") as output:
                for elapsed, sample in observe():
                    line = report(reference, sample)
                    print(elapsed, line, file=output, flush=True)
                    print(elapsed, line)
    except (OSError, ValueError, RuntimeError) as error:
        parser.exit(1, f"{error}\n")


def report(reference, tiles):
    delta = compare(reference, tiles)
    if delta is None:
        return "unverified"
    return f"{classify(delta)}  left/right (dx,dy) {delta.astype(float).round(1).tolist()}"


if __name__ == "__main__":
    main()
