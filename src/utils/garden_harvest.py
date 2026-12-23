"""Couch Potato prompt matching and offline plot inspection."""
from functools import lru_cache

import cv2
import numpy as np

from src.garden_aim import find_bed
from src.utils.garden_reader import TEMPLATES
from src.utils.garden_scan import _match_icon


@lru_cache(maxsize=3)
def _prompt_template(name):
    template = cv2.imread(str(TEMPLATES / (name + ".png")))
    if template is None:
        raise RuntimeError("Missing Couch Potatoes harvest reference.")
    return template


def mature_prompt(hud):
    """Classify the bottom third of the calibrated game view before sending X."""
    return _prompt(hud, "mature_couch_potatoes", "mature")


def elder_prompt(hud):
    return _prompt(hud, "elder_couch_potatoes_ready", "elder")


def _prompt(hud, portrait, stage):
    if hud.shape != (480, 3440, 3):
        raise ValueError("Expected the 3440x1440 farm view.")
    # Both stages share the title and action. The portrait distinguishes them.
    title = _prompt_template("couch_potatoes_title")
    search = hud[80:308, 1100:2020]
    _, score, _, (x, y) = cv2.minMaxLoc(cv2.matchTemplate(search, title, cv2.TM_CCOEFF_NORMED))
    if score < .90:
        return "absent"
    x, y = x+1100, y+80
    for name, dx, dy in (("harvest_prompt", 70, 64), (portrait, -80, 58)):
        sample = _prompt_template(name)
        h, w = sample.shape[:2]
        region = hud[y+dy-4:y+dy+h+4, x+dx-4:x+dx+w+4]
        _, score, _, (u, v) = cv2.minMaxLoc(cv2.matchTemplate(region, sample, cv2.TM_CCOEFF_NORMED))
        if score < .90 or np.mean(cv2.absdiff(region[v:v+h, u:u+w], sample)) > 20:
            return "other"
    return stage


def _bed_in_frame(frame, cropped):
    # Use the same field of view as the spell aiming tool, then map back to the HUD.
    h, w = frame.shape[:2]
    x, y = (0, 0) if cropped else (w//6, h//12)
    bed = find_bed(frame if cropped else frame[y:3*h//4, x:w-x])
    if bed is None:
        return None
    return (bed.outline.reshape(-1, 2) + (x, y)).tolist()


def _clusters(frame, outline):
    """Group nearby cyan patches inside the bed. Return screen regions, not plant counts."""
    points = np.array(outline, np.int32)
    x, y, w, h = cv2.boundingRect(points)
    region = frame[y:y+h, x:x+w]
    hsv = cv2.cvtColor(region, cv2.COLOR_BGR2HSV)
    mask = cv2.inRange(hsv, (75, 40, 100), (102, 255, 255))
    inside = np.zeros_like(mask)
    cv2.fillPoly(inside, [points-(x, y)], 255)
    mask &= inside
    size = max(3, round(w*.012)) | 1
    dense = np.uint8(cv2.blur(mask, (size, size)) > 100)
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (size, size))
    groups = cv2.morphologyEx(dense, cv2.MORPH_CLOSE, kernel)
    boxes = []
    for u, v, a, b, area in cv2.connectedComponentsWithStats(groups)[2][1:]:
        if area > 3*size*size and min(a, b) > size:
            boxes.append(tuple(map(int, (x+u, y+v, a, b))))
    return boxes


def inspect_plot(frame, *, cropped=False):
    """Measure the scene and HUD separately. Saved garden crops omit the HUD."""
    if frame is None or frame.ndim != 3 or frame.shape[2] != 3 or min(frame.shape[:2]) < 240:
        raise ValueError("Use a full game screenshot.")
    outline = _bed_in_frame(frame, cropped)
    icon = None if cropped else _match_icon(cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY),
                                            "elder_couch_potatoes_ready.png")
    clusters = _clusters(frame, outline) if outline else []
    status = "plot unclear" if not outline else "possible Elders" if clusters else "no clear candidates"
    return dict(status=status, bed=outline, clusters=clusters, icon=icon)


def draw_preview(frame, result):
    preview = frame.copy()
    scale = max(.5, len(frame)/1200)
    pen = max(2, round(3*scale))
    if result["bed"]:
        cv2.polylines(preview, [np.int32(result["bed"])], True, (65, 191, 250), pen, cv2.LINE_AA)
    for x, y, w, h in result["clusters"]:
        cv2.rectangle(preview, (x, y), (x+w, y+h), (80, 255, 125), pen, cv2.LINE_AA)
    if result["icon"]:
        cv2.circle(preview, result["icon"], round(66*scale), (255, 150, 255), pen, cv2.LINE_AA)
    caption = f'Plot: {result["status"]}    |    Elder icon: {"visible" if result["icon"] else "unconfirmed"}'
    for color, stroke in [((15, 15, 15), pen+4), ((255, 255, 255), pen-1)]:
        cv2.putText(preview, caption, (18, round(46*scale)), cv2.FONT_HERSHEY_SIMPLEX,
                    scale, color, stroke, cv2.LINE_AA)
    return preview
