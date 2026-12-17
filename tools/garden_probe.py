"""Standalone gardening diagnostics. Neither mode selects, clicks or casts a spell."""

import argparse
from datetime import datetime
from pathlib import Path
import re
import time

import cv2
import numpy as np
import yaml

from src.garden_auto import local_folder
from src.utils.game_session import detect_game
from src.utils.garden_cursor import guarded_cursor
from src.utils.garden_scan import game_area, garden_menu_open


ROOT = Path(__file__).resolve().parents[1]


def displacement(before, after):
    """Estimate where the plot center went, in screen pixels. Reject weak matches."""
    if before.shape != after.shape or np.array_equal(before, after):
        # Identical pixels could be a frozen frame during heavy lag.
        return None
    h, w = before.shape
    detector = cv2.ORB_create(nfeatures=1800)
    a, da = detector.detectAndCompute(before, None)
    b, db = detector.detectAndCompute(after, None)
    if da is None or db is None or len(db) < 2:
        return None
    pairs = cv2.BFMatcher(cv2.NORM_HAMMING).knnMatch(da, db, k=2)
    good = [m for m, n in pairs if m.distance < 0.72 * n.distance]
    if len(good) < 20:
        return None
    src = np.float32([a[m.queryIdx].pt for m in good])
    dst = np.float32([b[m.trainIdx].pt for m in good])
    transform, mask = cv2.estimateAffinePartial2D(src, dst, ransacReprojThreshold=3)
    if transform is None:
        return None
    points = src[mask.ravel() != 0]
    # A single plant, fixed HUD element or character isn't enough evidence.
    center = (w / 2, h / 2)
    if len(points) < max(20, len(src) * 0.55):
        return None
    hull = cv2.convexHull(points)
    if (cv2.contourArea(hull) < w * h * 0.12
            or cv2.pointPolygonTest(hull, center, False) < 0):
        return None
    dx, dy = transform @ (*center, 1) - center
    return round(float(dx), 1), round(float(dy), 1)


def target():
    settings = yaml.safe_load((ROOT / "config/garden_config.yaml").read_text(encoding="utf-8"))
    spell = settings["spell_casting"]
    return spell["target_x"], spell["target_y"]


class Plot:
    def __init__(self):
        self.session = detect_game()
        self.area = game_area(self.session)
        if not self.area:
            raise RuntimeError("Bring a single Wizard101 game window to the front.")
        x, y, w, h = self.area
        cx, cy = target()
        self.center = cx, cy
        self.radius = min(480, cx - x, cy - y, x + w - cx, y + h - cy)
        if self.radius < 200:
            raise RuntimeError("Configured cast point too close to or outside the game edge.")
        self.bounds = cx-self.radius, cy-self.radius, cx+self.radius, cy+self.radius

    def check(self):
        if game_area(self.session) != self.area:
            raise RuntimeError("Game lost focus or changed size or position.")

    def frame(self):
        from PIL import ImageGrab
        self.check()
        image = ImageGrab.grab(bbox=self.bounds, all_screens=True)
        self.check()
        return np.asarray(image.convert("RGB"))


def trials(move, capture, origin, center, sleep=time.sleep, clock=time.monotonic):
    """Repeat the same approach with one selection. Include a small final movement."""
    rows = []
    for label, duration, nudge in (("Baseline", 5, False), ("Fast", 1, False),
                                   ("Fast + nudge", 1, True)):
        if rows:
            move(origin, 1)
            sleep(1)
        start = clock()
        move(center, duration)
        if nudge:
            move((center[0] - 6, center[1]), 0.12)
            move(center, 0.12)
        arrived = clock()
        row = []
        for delay in (0, 0.5, 1.5, 3):
            sleep(max(0, arrived + delay - clock()))
            frame = capture()
            tile = cv2.resize(frame, (360, 360), interpolation=cv2.INTER_AREA)
            cv2.drawMarker(tile, (180, 180), (255, 255, 255), cv2.MARKER_CROSS, 15, 1)
            text = f"{label} {arrived-start:.1f}s   +{clock()-arrived:.2f}s"
            cv2.rectangle(tile, (0, 0), (359, 26), (18, 18, 18), -1)
            cv2.putText(tile, text, (8, 18), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 255, 255))
            row.append(tile)
        rows.append(np.hstack(row))
    move(origin, 1)
    return np.vstack(rows)


def preview():
    import win32api
    import win32con
    from PIL import Image

    def down(key):
        return win32api.GetAsyncKeyState(key) & 0x8000

    print("With bots idle, select an area spell in the garden. Leave the cursor on its icon.")
    print("Tap Left Shift in the game within 90s. Hold F8 to stop. Do not click during the test.")
    print("Saves a sheet of 12 local plot crops. Cancel targeting yourself afterward.")
    deadline = time.monotonic() + 90
    while True:
        if down(win32con.VK_F8) or time.monotonic() >= deadline:
            raise RuntimeError("Preview canceled or timed out.")
        if down(win32con.VK_LSHIFT):
            session = detect_game()
            if session.kind == "client" and session.in_front():
                break
        time.sleep(0.03)
    plot = Plot()
    if not garden_menu_open(plot.session, plot.area):
        raise RuntimeError("Gardening menu not detected.")
    origin, move, sleep = guarded_cursor(plot)
    sheet = trials(move, plot.frame, origin, plot.center, sleep)
    folder = local_folder() / "probes"
    folder.mkdir(parents=True, exist_ok=True)
    output = folder / datetime.now().strftime("aim-%Y%m%d-%H%M%S.png")
    Image.fromarray(sheet).save(output)
    print(f"Done. Cancel targeting in the game. Compare the circles in {output}")


def new_lines(folder):
    """Follow only new worker messages, including a log created across midnight."""
    def today():
        return folder / datetime.now().strftime("w101_bot_%Y%m%d.log")

    initial = today()
    positions = {initial: initial.stat().st_size if initial.exists() else 0}
    deadline = time.monotonic() + 900
    print("Watching for the next gardening visit for up to 15 minutes. Ctrl+C stops.")
    while time.monotonic() < deadline:
        positions.setdefault(today(), 0)
        for path, offset in positions.items():
            if not path.exists():
                continue
            # Windows may cache the directory entry size until the worker closes.
            with path.open("rb") as stream:
                stream.seek(offset)
                for line in stream:
                    if not line.endswith(b"\n"):
                        break
                    positions[path] = stream.tell()
                    yield line.decode(errors="replace")
        time.sleep(0.1)


def watch(lines, make_plot=Plot):
    """Observe existing waits from another process. Never feed results back into the bot."""
    plot = baseline = before = None
    spell = None
    clicked = False
    for line in lines:
        if "gardening_automation:" not in line:
            continue
        match = re.search(r"Selecting spell '([A-Z_]+)'", line)
        if match:
            spell = match.group(1)
            before = None
            clicked = False
        elif "Moving mouse naturally to spell casting position" in line and spell:
            plot = plot or make_plot()
            before = cv2.cvtColor(plot.frame(), cv2.COLOR_RGB2GRAY)
            if baseline is None:
                baseline = before
            else:
                print(spell, "after reset vs first approach (dx, dy) px:", displacement(baseline, before))
        elif "Casting spell with left click" in line:
            clicked = True
        elif "Finished post-cast wait" in line and before is not None and clicked:
            after = cv2.cvtColor(plot.frame(), cv2.COLOR_RGB2GRAY)
            print(spell, "post-cast shift (dx, dy) px:", displacement(before, after))
            before = spell = None
        elif "Updating plant status at end" in line:
            if baseline is None:
                print("No care spell observed on this visit.")
            return
    print("Watch timed out.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("preview", "watch"),
                        help="preview moves the cursor and saves plot crops. watch only measures view shifts.")
    args = parser.parse_args()
    import ctypes
    ctypes.windll.user32.SetProcessDPIAware()
    try:
        if args.mode == "preview":
            preview()
        else:
            print("Positive shifts mean right/down. None means inconclusive.")
            watch(new_lines(ROOT / "logs"))
    except (RuntimeError, OSError, KeyboardInterrupt) as error:
        parser.exit(1, f"Stopped: {error}. Cancel any manual spell preview in the game.\n")


if __name__ == "__main__":
    main()
