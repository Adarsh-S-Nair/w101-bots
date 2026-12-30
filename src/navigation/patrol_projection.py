"""Find a patrol's visible silhouette and the ground below it at HUD scale."""
import cv2 as cv
import numpy as np


def moving_contact(mask, x, y, h):
    """Locate a distant moving body at rest, even if it ends above five glyphs."""
    if mask is None or abs(x-1720) < 180:
        return None
    # MotionFloor works at quarter resolution. Stay close to this rank
    # so adjacent patrols, wisps and motion below a wall don't join it.
    top = round((y+2.3*h)/4)
    left, right = max(0, round((x-1.45*h)/4)), round((x+1.45*h)/4)
    patch = mask[top:top+round(2.2*h), left:right]
    rows = np.flatnonzero(patch.sum(axis=1) >= 2)
    if len(rows) < .24*h or rows[0] > .53*h:
        return None
    gaps = np.flatnonzero(np.diff(rows) > 3)
    end = rows[gaps[0]] if len(gaps) else rows[-1]
    if end-rows[0] < .22*h or rows[-1]-end > .35*h:
        return None
    return (top+int(end)+1)*4


def compact_body(frame, x, y, h):
    """Find a small, isolated figure below a high rank, independent of ground color."""
    if not 20 <= h <= 48 or x < 2*h or x+2*h > frame.shape[1]:
        return None
    left, top = max(0, x-3*h), y+2*h
    # Color contrast relative to the surrounding paving separates small
    # bodies from broad luminance edges such as signposts and retaining walls.
    patch = frame[top:y+9*h, left:x+3*h]
    if patch.shape[0] != 7*h:
        return None
    small = cv.resize(patch, None, fx=.5, fy=.5, interpolation=cv.INTER_AREA)
    lab = cv.cvtColor(small, cv.COLOR_BGR2LAB).astype(np.float32)
    diff = lab-cv.blur(lab, (25, 25))
    mask = ((np.linalg.norm(diff[:, :, 1:], axis=2) > 18) & (diff[:, :, 0] < -22))
    mask = cv.morphologyEx(mask.astype(np.uint8), cv.MORPH_CLOSE, np.ones((5, 5), np.uint8))
    _, labels, stats, _ = cv.connectedComponentsWithStats(mask)
    candidates = []
    for i, (u, v, w, size, area) in enumerate(stats[1:], 1):
        offset = left+2*u+w-x
        if abs(offset) > 1.55*h or area < 16:
            continue
        # A taller or lower second component may be the rest of a nearer
        # body. Refuse to use just its head to infer a long distance.
        if (u == 0 or u+w == small.shape[1] or size*2 > 1.65*h
                or (2*(v+size) > 3.4*h and area > 32)):
            return None
        if (.4*h <= 2*v <= 1.8*h and .4*h <= 2*w <= 2.2*h
                and 2*size >= .55*h and area >= .22*w*size):
            candidates.append((v+size, i, offset))
    if not candidates:
        return None
    bottom, index, offset = max(candidates)
    mask = cv.dilate((labels == index).astype(np.uint8), np.ones((5, 5), np.uint8))
    contours, _ = cv.findContours(mask, cv.RETR_EXTERNAL, cv.CHAIN_APPROX_SIMPLE)
    outline = cv.approxPolyDP(max(contours, key=cv.contourArea), 1., True).reshape(-1, 2)
    return int(x+offset), int(top+2*bottom), (outline*2+[left, top]).tolist()


def figure(frame, x, y, height, anchor):
    """Return the estimated ground contact and a display-only foreground contour."""
    # Work below the rank text at a fixed scale of 10 pixels per glyph.
    # Keep the search local even when a distant figure has a very large label.
    h = int(height)
    left, top = int(x-4*h), int(y+2.7*h)
    bottom = int(min(1192, y+14*h, max(y+11*h, anchor+2*h)))
    if bottom > frame.shape[0] or h < 12 or left < 0 or left+8*h > frame.shape[1] or bottom-top < 3*h:
        return x, anchor, []
    patch = cv.resize(frame[top:bottom, left:left+8*h], (80, round((bottom-top)*10/h)),
                      interpolation=cv.INTER_AREA)
    gray = cv.cvtColor(patch, cv.COLOR_BGR2GRAY)
    mean = cv.blur(gray, (23, 23))
    # Look for a compact dark ellipse separated from the lower body.
    # Requiring a figure above it rejects most paving seams and shadows.
    dark = (gray < np.minimum(65, mean*.58)).astype(np.uint8)
    shadow = None
    for u, v, w, size, area in cv.connectedComponentsWithStats(dark)[2][1:]:
        if (v >= 23 and 8 <= w <= 39 and 2 <= size <= 13 and 2.4 <= w/size <= 10
                and area > .45*w*size and abs(u+w/2-40) < 16
                and dark[max(0, v-40):v-3, 24:56].sum() > 24):
            shadow = u+w/2, v+size/2
            break
    # Find a connected, contrasting figure below the label. Strong dark,
    # bright and saturated edges all work against the muted road surface.
    hsv = cv.cvtColor(patch, cv.COLOR_BGR2HSV)
    diff = cv.absdiff(gray, mean)
    vivid = (hsv[:, :, 1] > 112) & (gray < 105) & ((hsv[:, :, 0] > 80) | (hsv[:, :, 0] < 14))
    fg = ((dark != 0) | vivid | (gray > 223) | ((diff > 37) & (gray < 78))).astype(np.uint8)
    if shadow:
        fg[round(shadow[1])-5:] = 0
    fg[fg.sum(axis=1) > 43] = 0
    fg[:2] = 0
    fg[:, :6] = fg[:, -6:] = 0
    fg = cv.morphologyEx(fg, cv.MORPH_CLOSE, np.ones((7, 6), np.uint8))
    n, labels, stats, _ = cv.connectedComponentsWithStats(fg)
    candidates = []
    for i in range(1, n):
        u, v, w, size, area = stats[i]
        if (w < 7 or w > 69 or size < 9 or v > 32 or area < 40
                or abs(u+w/2-40) > 21 or u == 0 or u+w >= 80):
            continue
        candidates.append((area/(1+abs(u+w/2-40)*.1), i))
    if not candidates:
        return x, anchor, []
    i = max(candidates)[1]
    u, v, w, size, _ = stats[i]
    mask = cv.dilate((labels == i).astype(np.uint8), np.ones((5, 6), np.uint8))
    contours, _ = cv.findContours(mask, cv.RETR_EXTERNAL, cv.CHAIN_APPROX_SIMPLE)
    outline = cv.approxPolyDP(max(contours, key=cv.contourArea), .85, True).reshape(-1, 2)
    outline = np.rint(outline*h/10+[left, top]).astype(int).tolist()
    if shadow and 0 < shadow[1]-v-size < 28:
        return round(left+shadow[0]*h/10), round(top+shadow[1]*h/10), outline
    # A partial silhouette can occlude paint without giving us a
    # reliable foot position. Retain the motion or label estimate then.
    if 12 <= size <= 88 and abs(top+(v+size)*h/10-anchor) < 4.5*h:
        return round(left+(u+w/2)*h/10), round(top+(v+size+4)*h/10), outline
    return x, anchor, outline
