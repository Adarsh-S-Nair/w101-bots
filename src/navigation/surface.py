"""Infer a walkable strip beside a depth boundary from the current view."""
from dataclasses import dataclass

import cv2
import numpy as np


@dataclass(frozen=True)
class Strip:
    side: int
    offset: int
    aim: int
    support: int
    inside: bool = False


def _fit(mask, relief, sign):
    # Join small holes at changes of lighting and seams across the path.
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((3, 6), np.uint8))
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((21, 19), np.uint8))
    _, labels, stats, _ = cv2.connectedComponentsWithStats(mask)
    for i, (x, y, width, height, area) in enumerate(stats[1:], 1):
        if height < 65 or width < 23 or area < 1500 or y > 88 or y+height < 135 or x+width < 255:
            continue
        span = labels == i
        rows = np.flatnonzero(span.sum(axis=1) >= 9)
        if len(rows) < 60:
            continue
        outer = (400 - np.argmax(span[rows], axis=1))*4
        # Trim outliers in a fit of the near boundary projected ahead.
        line = np.polyfit(rows, outer, 1)
        valid = abs(np.polyval(line, rows)-outer) < 65
        if valid.sum() < 55 or np.ptp(rows[valid]) < 60:
            continue
        line = np.polyfit(rows[valid], outer[valid], 1)
        near, far = np.polyval(line, [146, 50])
        if not (150 < near < 925 and -100 < far < 940 and -1.5 < line[0] < 7):
            continue
        # Sample outside the strip at several distances. A texture
        # change alone cannot define the edge of the playable area.
        ys = np.arange(80, 156, 3)
        xs = np.polyval(line, ys)[:, None]+np.arange(70, 305, 30)
        cols = np.rint(relief.shape[1]/2 + sign*xs/6.75).astype(int)
        z = relief[np.rint((480+ys*4)*182/1200).astype(int)[:, None],
                   cols.clip(0, relief.shape[1]-1)]
        support = int(np.count_nonzero(z.max(axis=1) > .30))
        if support >= 10:
            # A wall panel can be as smooth as the path. Check relief
            # *inside* the proposed strip as well as the bank outside.
            inner = np.polyval(line, ys)-80
            usable = inner >= 135
            if usable.sum() >= 10:
                rows = np.rint((480+ys[usable]*4)*182/1200).astype(int)
                ix = np.rint(relief.shape[1]/2 + sign*inner[usable]/6.75).astype(int)
                if np.median(abs(relief[rows, ix])) > .32:
                    continue
            yield Strip(sign, round(sign*(near-340)), round(sign*(far-162)), support)
        elif support <= 3 and 300 < near < 580 and 65 < far < 315:
            # Hugging a wall can hide all of the material on that side
            # behind the avatar. Use the opposite edge of the SAME strip
            # only with contiguous raised ground alongside and open floor
            # between us and the visible seam. Never infer a crossing.
            view = relief[:, ::sign]
            mid = view.shape[1]//2
            bank = view[106:155, mid-70:mid-39]
            floor = view[106:155, mid+24:mid+44]
            if np.mean(bank > .32) > .83 and np.mean(abs(floor) < .28) > .90:
                yield Strip(-sign, round(sign*(near-340)), round(sign*(far-162)), 10, True)


def nearby_bearing(smooth):
    # A long patch near the avatar can extend past the depth crop.
    # Point the camera at it so the bank beyond it comes into view.
    choices = []
    for sign in (-1, 1):
        patch = smooth[48:156, ::sign][:, 438:660].astype(np.uint8)
        mask = cv2.morphologyEx(patch, cv2.MORPH_CLOSE, np.ones((16, 7), np.uint8))
        _, labels, stats, _ = cv2.connectedComponentsWithStats(mask)
        for i, (x, y, width, height, area) in enumerate(stats[1:], 1):
            if height < 90 or area < 4600 or x > 95:
                continue
            _, cols = np.nonzero(labels[:48] == i)
            if len(cols) >= 1000:
                choices.append(sign*int(4*(38+np.median(cols))))
    return choices[0] if len(choices) == 1 else 0


def inspection_angle(frame):
    """Find a candidate for a stationary look. Never clear movement here."""
    small = cv2.resize(frame[480:1200, 120:3320], (800, 180), interpolation=cv2.INTER_AREA)
    light = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
    texture = cv2.morphologyEx(light, cv2.MORPH_GRADIENT, np.ones((3, 3), np.uint8))
    smooth = cv2.blur(texture, (7, 7)) < 10
    offset = nearby_bearing(smooth)
    if offset:
        return round(np.degrees(np.arctan(offset/1200))*1.4)
    scores = [smooth[55:160, ::-s][:, :105].mean() for s in (-1, 1)]
    if max(scores) >= .30 and abs(scores[0]-scores[1]) >= .15:
        return -95 if scores[0] > scores[1] else 95
    # When looking out from a boundary the route may be visible
    # only alongside the feet. Choose the better supported tangent.
    feet = [smooth[137:, ::-s][:, :205].mean() for s in (-1, 1)]
    if max(feet) > .50 and abs(feet[0]-feet[1]) > .35:
        return -95 if feet[0] > feet[1] else 95
    return 0


def adjacent_band(data, relief, side):
    """Confirm a low platform passing diagonally just in front of the avatar."""
    mid = relief.shape[1]//2
    z = relief[:, ::side]
    upper = z[108:158, mid+24:mid+63]
    lower = z[135:160, mid-80:mid-32]
    rise = np.median(upper) - np.median(lower)
    if not (.08 < rise < .26 and np.mean(abs(lower) < .10) > .94
            and np.mean(abs(upper - np.median(upper)) < .085) > .92
            and np.mean(z[73:91, mid+30:mid+92] > .30) > .72):
        return False
    # Match the near material to the segment beyond the avatar. The
    # two outside corners should be different, even on flat-looking turf.
    patch = data[:, ::side]
    seed = np.median(patch[91:114, 441:491], axis=(0, 1))
    match = cv2.inRange(patch, seed-[31, 5, 5], seed+[31, 5, 5]) > 0
    return (match[83:116, 438:486].mean() > .74
            and match[34:62, 335:367].mean() > .60
            and match[105:144, 304:364].mean() < .20
            and match[30:56, 438:486].mean() < .20)


def oblique_bank(frame, relief, *, adjacent=False):
    """Look for a path running diagonally underfoot into a nearby bank."""
    data = cv2.cvtColor(cv2.resize(frame[480:1200, 120:3320], (800, 180),
                                  interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2YCrCb)
    mid = relief.shape[1]//2
    for side in (-1, 1):
        if adjacent:
            if adjacent_band(data, relief, side):
                return side
            continue
        view = relief[:, ::-side]
        # Verify raised ground beyond the approach, with a clear floor
        # directly below. Texture alone never authorizes a join.
        if (np.mean(view[84:108, mid-89:mid-54] > .30) < .75 or
                np.mean(abs(view[135:161, mid-87:mid-24]) < .24) < .91):
            continue
        patch = data[:, ::-side]
        seed = np.median(patch[105:140, 307:349], axis=(0, 1))
        mask = cv2.inRange(patch, seed-[31, 5, 5], seed+[31, 5, 5])
        # Require matching material by the feet and on the far side
        # of the avatar, ending on opposite sides of the projected line.
        # The neighboring terrain can share a portion of the same
        # palette. Require contrast across the diagonal in both rows.
        near = np.mean(mask[98:144, 308:360] > 0)
        far = np.mean(mask[40:78, 437:460] > 0)
        opposite = np.mean(mask[105:144, 443:475] > 0)
        if (near > .68 and far > .58 and near-opposite > .36 and far-opposite > .20 and
                np.mean(mask[40:67, 309:351] > 0) < .25):
            return side
    return 0


def surface(frame, relief):
    """Learn the dominant smooth material either side of the avatar."""
    small = cv2.resize(frame[480:1200, 120:3320], (800, 180), interpolation=cv2.INTER_AREA)
    data = cv2.cvtColor(small, cv2.COLOR_BGR2YCrCb)
    diff = cv2.morphologyEx(data[:, :, 0], cv2.MORPH_GRADIENT, np.ones((3, 3), np.uint8))
    flat = cv2.blur(diff, (7, 7)) < 10
    candidates = []
    for sign in (-1, 1):
        side = data[:, ::-sign][:, :369]
        smooth = flat[:, ::-sign][:, :369]
        sample = side[70:150, 250:365][smooth[70:150, 250:365]]
        if len(sample) < 850:
            continue
        chroma = sample[:, 1:].astype(int)
        bins = (chroma[:, 0]//5)*52 + chroma[:, 1]//5
        seed = np.array(divmod(np.bincount(bins).argmax(), 52))*5+2
        cluster = sample[np.all(abs(chroma-seed) <= 6, axis=1)]
        if len(cluster) < 750:
            continue
        center = np.median(cluster, axis=0)
        mask = cv2.inRange(side, center-[34, 4, 5], center+[34, 4, 5])
        mask[~smooth] = 0
        candidates.extend(_fit(mask, relief, sign))
    return max(candidates, key=lambda s: (not s.inside, s.support), default=None)
