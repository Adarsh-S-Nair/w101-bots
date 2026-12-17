"""Measure a garden view change with two manual pointer marks. No game input."""
import argparse
from datetime import datetime
import json
from pathlib import Path
import time

import cv2
import numpy as np

from src.garden_auto import local_folder
from src.utils.game_session import detect_game
from src.utils.garden_scan import game_area


def record():
    import ctypes
    import win32api
    import win32con
    import win32gui
    import winsound
    from PIL import ImageGrab

    ctypes.windll.user32.SetProcessDPIAware()
    folder = local_folder() / "probes" / datetime.now().strftime("turn-%Y%m%d-%H%M%S")
    deadline = time.monotonic() + 300
    session = area = bounds = None
    marks = []
    held = False
    print("Ready. Point at the same garden feature before and after a small turn.")
    print("Tap Left Shift once per mark. F8 cancels. Saving two local plot crops in", folder)
    while time.monotonic() < deadline:
        time.sleep(0.02)
        if win32api.GetAsyncKeyState(win32con.VK_F8) & 0x8000:
            raise RuntimeError("Stopped with F8.")
        down = bool(win32api.GetAsyncKeyState(win32con.VK_LSHIFT) & 0x8000)
        trigger, held = down and not held, down
        if not trigger:
            continue
        current = session or detect_game()
        rect = game_area(current)
        if not rect:
            continue
        if area and area != rect:
            raise RuntimeError("Game window moved or resized.")
        x, y, w, h = rect
        px, py = win32gui.GetCursorPos()
        if not (x <= px < x+w and y <= py < y+h):
            continue
        if win32gui.GetAncestor(win32gui.WindowFromPoint((px, py)), 2) != win32gui.GetForegroundWindow():
            continue
        if bounds is None:
            width, height = min(w, 1440), min(h, 960)
            left = max(x, min(x+w-width, px-width//2))
            top = max(y, min(y+h-height, py-height//2))
            bounds = left, top, left+width, top+height
            session, area = current, rect
        if not (bounds[0] <= px < bounds[2] and bounds[1] <= py < bounds[3]):
            print("Outside original crop. Turn back a little and retry.")
            winsound.Beep(330, 200)
            continue
        frame = ImageGrab.grab(bbox=bounds, all_screens=True).convert("L")
        if game_area(session) != area:
            raise RuntimeError("Game lost focus.")
        folder.mkdir(parents=True, exist_ok=True)
        frame.save(folder / f"view{len(marks)}.png")
        marks.append([px-bounds[0], py-bounds[1]])
        (folder / "marks.json").write_text(json.dumps(dict(bounds=bounds, marks=marks)))
        print("Saved mark", len(marks), "at", (px, py))
        winsound.Beep(760 if len(marks) == 1 else 1100, 150)
        if len(marks) == 2:
            return folder
    raise RuntimeError("Marking timed out.")


def relocate(before, after, anchor):
    """Estimate a new point from surrounding landmarks, without using mark #2."""
    if before.shape != after.shape or np.array_equal(before, after):
        return None
    height, width = before.shape
    mask = np.zeros_like(before)
    # A distant hill, the foreground fence and the plants move by different
    # amounts. Fit only a neighborhood around the chosen patch of ground.
    cv2.circle(mask, tuple(anchor), 115, 255, -1)
    cv2.circle(mask, tuple(anchor), 12, 0, -1)  # ignore any stationary pointer
    sift = cv2.SIFT_create(nfeatures=14500, contrastThreshold=0.006)
    a, da = sift.detectAndCompute(before, mask)
    b, db = sift.detectAndCompute(after, None)
    if da is None or db is None or min(len(da), len(db)) < 2:
        return None
    matcher = cv2.BFMatcher()
    def unique(d1, d2):
        return {m.queryIdx: m.trainIdx for m, n in matcher.knnMatch(d1, d2, k=2)
                if m.distance < 0.78 * n.distance}
    forward, backward = unique(da, db), unique(db, da)
    matches = [(a[i].pt, b[j].pt) for i, j in forward.items() if backward.get(j) == i]
    if len(matches) < 20:
        return None
    src, dst = np.float32(matches).transpose(1, 0, 2)
    model, inliers = cv2.findHomography(src, dst, cv2.RANSAC, 4)
    if model is None:
        return None
    valid = inliers.ravel() != 0
    if valid.sum() < max(20, len(src)*0.45):
        return None
    points, targets = src[valid], dst[valid]
    hull = cv2.convexHull(points)
    if cv2.pointPolygonTest(hull, tuple(anchor), True) < 20:
        return None
    mapped = cv2.perspectiveTransform(np.float32([[anchor]]), model)[0, 0]
    if not (30 < mapped[0] < width-30 and 30 < mapped[1] < height-30):
        return None
    # Check against an independent, simpler fit to nearby features.
    near = np.argsort(np.linalg.norm(points - anchor, axis=1))[:60]
    affine, _ = cv2.estimateAffine2D(points[near], targets[near])
    if affine is None:
        return None
    check = affine @ (*anchor, 1)
    if np.linalg.norm(check - mapped) > 6:
        return None
    return mapped, len(points), len(matches)


def comparison(views, first, second, predicted):
    """Two equal-scale crops with the same origin, so the shift is visible."""
    h, w = views[0].shape
    midpoint = np.mean([first, predicted] if second is None else [first, predicted, second], axis=0)
    size = min(600, h, w)
    left, top = np.clip(np.rint(midpoint-size/2).astype(int), 0, [w-size, h-size])
    panels = []
    for i, view in enumerate(views):
        image = cv2.cvtColor(view[top:top+size, left:left+size], cv2.COLOR_GRAY2RGB)
        def mark(point, color, radius):
            pos = tuple(np.rint(np.subtract(point, (left, top))).astype(int))
            cv2.circle(image, pos, radius, (0, 0, 0), 5, cv2.LINE_AA)
            cv2.circle(image, pos, radius, color, 3, cv2.LINE_AA)
        blue, gold = (85, 215, 255), (255, 186, 50)
        mark(first, blue, 10)
        if i:
            if second is not None:
                mark(second, gold, 15)
            mark(predicted, (95, 255, 140), 7)
        panel = cv2.copyMakeBorder(image, 54, 0, 0, 0, cv2.BORDER_CONSTANT, value=(22, 23, 26))
        labels = [(12, "Before turn" if not i else "Old position", blue)]
        if i:
            labels.append((170, "Predicted", (95, 255, 140)))
            if second is not None:
                labels.append((300, "Second mark", gold))
        for x, label, color in labels:
            cv2.putText(panel, label, (x, 33), cv2.FONT_HERSHEY_SIMPLEX, 0.62, color, 1, cv2.LINE_AA)
        panels.append(panel)
    return np.hstack(panels)


def analyze(folder, anchor=None):
    from PIL import Image
    data = json.loads((folder / "marks.json").read_text())
    origin = np.array(data["bounds"][:2])
    first, second = data["marks"]
    views = [np.asarray(Image.open(folder / f"view{i}.png").convert("L")) for i in range(2)]
    if anchor is not None:
        first, second = anchor, None
    elif first == second:
        print("Unchanged pointer. Cannot verify accuracy against the second mark.")
        second = None
    result = relocate(*views, first)
    if result is None:
        print("Inconclusive. Keep the entrance reset.")
        return
    point, count, total = result
    print(f"{count}/{total} matching features agree.")
    print("Predicted screen position", np.round(origin + point, 1))
    print("Predicted shift (dx, dy)", np.round(point-first, 1))
    if second is not None:
        print("Manual screen position", origin + second)
        print(f"Distance from second mark {np.linalg.norm(point - second):.1f} px")
    output = folder / ("comparison.png" if anchor is None else f"point-{first[0]}-{first[1]}.png")
    Image.fromarray(comparison(views, first, second, point)).save(output)
    print("Comparison saved to", output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay", type=Path, help="Analyze a saved two-mark folder offline")
    parser.add_argument("--point", nargs=2, type=int, metavar=("X", "Y"),
                        help="Use a pixel from the first saved crop instead of the pointer")
    args = parser.parse_args()
    if args.point and not args.replay:
        parser.error("--point requires --replay")
    try:
        analyze(args.replay or record(), args.point)
    except (OSError, RuntimeError, ValueError) as error:
        parser.exit(1, f"{error}\n")
