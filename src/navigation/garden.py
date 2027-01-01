"""Mounted Red Barn Farm route from House Start to the calibrated deck."""
from dataclasses import dataclass
from typing import Optional

import cv2 as cv
import numpy as np

from src.utils.game_capture import GameFrame
from src.utils.garden_reentry import housing_hud_visible, travel_state
from src.utils.mouse import stroke_timer
from src.navigation.game import NavigationGame
from src.garden_auto import local_folder


# Two exposed strips of deck. Exclude the rampart, mount, plants and HUD.
LEFTS = (260, 2470)
TOP, WIDTH, HEIGHT = 630, 710, 430


class GardenRouteError(RuntimeError):
    """A navigation diagnostic safe to display in the launcher."""


def strips(frame):
    if frame.shape[:2] != (1440, 3440):
        raise ValueError("Expected a full 3440x1440 game view with Gardening closed.")
    return np.hstack([frame[TOP:TOP+HEIGHT, x:x+WIDTH] for x in LEFTS])


def features(tiles):
    detector = cv.SIFT_create(nfeatures=500, contrastThreshold=.006)
    points, descriptors = [], []
    for x, tile in zip(LEFTS, np.hsplit(tiles, 2)):
        hsv = cv.cvtColor(tile, cv.COLOR_BGR2HSV)
        wood = cv.inRange(hsv, (9, 138, 35), (25, 255, 245))
        if cv.countNonZero(wood) < .75 * wood.size:
            return None
        gray = cv.cvtColor(tile, cv.COLOR_BGR2GRAY)
        keys, desc = detector.detectAndCompute(gray, wood)
        if len(keys) < 10:
            return None
        points.extend((k.pt[0] + x, k.pt[1] + TOP) for k in keys)
        descriptors.append(desc)
    return np.float32(points), np.vstack(descriptors)


def compare(reference, tiles):
    """Return four projected deck displacements in pixels, or no reliable fix."""
    current = features(tiles)
    if reference is None or current is None:
        return None
    a, da = reference
    b, db = current

    def unique(src, dst):
        pairs = cv.BFMatcher().knnMatch(src, dst, k=2)
        return {m.queryIdx: m.trainIdx for m, n in pairs if m.distance < .78*n.distance}

    backward = unique(db, da)
    pairs = [(a[i], b[j]) for i, j in unique(da, db).items() if backward.get(j) == i]
    if len(pairs) < 20:
        return None
    src, dst = np.float32(pairs).transpose(1, 0, 2)
    model, mask = cv.findHomography(src, dst, cv.RANSAC, 4)
    if model is None or mask.sum() < .55 * len(src):
        return None
    # Require support across each strip, not many matches on a single seam.
    good = mask.ravel() != 0
    for x in LEFTS:
        side = src[good & (src[:, 0] >= x) & (src[:, 0] < x + WIDTH)]
        if len(side) < 10 or cv.contourArea(cv.convexHull(side)) < .08 * WIDTH * HEIGHT:
            return None
    anchors = np.float32([[(x + WIDTH/2, y) for x in LEFTS for y in (740, 940)]])
    offsets = (cv.perspectiveTransform(anchors, model) - anchors)[0]
    if not np.isfinite(offsets).all() or np.abs(offsets).max() > 200:
        return None
    return offsets


def deck_vertical(offsets):
    """Estimate depth from deck expansion when the camera has tilted slightly."""
    dx, dy = offsets.T
    # A measured step back contracted the upper/lower edges 81/125 px per
    # side and lifted them 24/59 px. A small camera pitch change shifts
    # the rows down together without that corresponding change in width.
    spread = (dx[2:] - dx[:2]) / 2
    predicted = spread * np.array([24/81, 59/125])
    shift = (dy[:2] + dy[2:]) / 2 - predicted
    # Only compensate coherent shifts within the measured camera range.
    # Keep individual left/right errors for the alignment checks.
    if (12 <= shift[1] <= 34 and abs(shift[0] - .66*shift[1]) <= 5
            and abs(spread[0] - .65*spread[1]) <= 8):
        return dy - np.tile(shift, 2)
    return dy


def classify(offsets):
    if offsets is None:
        return "unverified"
    dx, dy = offsets[:, 0], deck_vertical(offsets)
    # The portal exit is about 9 px right of the manual reference. Separate
    # this sideways shift from the two sides expanding as we move forward.
    if abs(dx.mean()) > 18 or np.max(np.abs(dy[:2]-dy[2:])) > 8:
        return "misaligned"
    # Allow one mounted frame on either side. Reversing a small overshoot
    # can move the lower edge back by two frames and miss the stop again.
    if np.abs(dx-dx.mean()).max() <= 36 and np.abs(dy).max() <= 16:
        return "aligned"
    if dy.max() < 0 and dy[1::2].mean() < -9 and dx[:2].min() > dx[2:].max():
        return "short"
    if dy.min() > 0 and dy[1::2].mean() > 9 and dx[:2].max() < dx[2:].min():
        return "past"
    return "misaligned"


class FarmGame(NavigationGame):
    allowed_keys = ("w", "a", "s", "d")


def _deck_reference():
    path = local_folder() / "probes" / "garden-stop.png"
    if not path.is_file():
        return None
    image = cv.imread(str(path))
    if image is None or image.shape != (HEIGHT, WIDTH*2, 3):
        raise GardenRouteError("Calibrate the stop with tools.garden_stop first.")
    reference = features(image)
    if reference is None:
        raise GardenRouteError("Invalid deck calibration. Check both sides of the deck.")
    return reference


def _farm_game(report, wait):
    from src.utils.game_session import detect_game

    def canceled():
        # Preserve the caller's stop/ownership checks during a return trip.
        if wait is not None:
            wait(0)
        return False

    session = detect_game()
    if session.kind != "client" or not session.in_front():
        raise GardenRouteError("Wizard101 must be in front at the farm.")
    return FarmGame(canceled, report=report)


def align_after_walk(report, *, wait=None):
    """Use only the saved stopping point, never the entrance or portal detector."""
    reference = _deck_reference()
    if reference is None:
        return
    report("Comparing both sides of the deck")
    return approach(_farm_game(report, wait), reference, report)


def ride_from_entrance(report, *, wait=None):
    """Load the user's local calibration before taking control. No timed fallback."""
    reference = _deck_reference()
    if reference is None:
        raise GardenRouteError("Calibrate the stop with tools.garden_stop first.")
    return ride(_farm_game(report, wait), reference, report)


def _region(frame, x, y, w, h):
    """Use the same farm landmarks on full screenshots and guarded live crops."""
    if isinstance(frame, np.ndarray):
        return frame[y:y+h, x:x+w]
    return frame.capture((x, y, w, h))


def farm_controls(frame):
    return housing_hud_visible(_region(frame, 3260, 1010, 180, 200),
                               _region(frame, 0, 1140, 340, 300))


def view(game):
    frame = game.frame()
    if frame.shape[:2] == (1440, 3440):
        state = travel_state(frame[960:, 2293:])
        if state == "house" or (state == "loading" and farm_controls(frame)):
            return frame
    raise GardenRouteError("Expected the 3440x1440 farm with Gardening closed.")


def entrance(frame):
    # Silo, barn and the World Gate prompt at the normal mounted spawn.
    barn = _region(frame, 2050, 295, 335, 215)
    prompt = _region(frame, 1460, 1185, 570, 110)
    if barn is None or prompt is None:
        return False

    def fraction(region, low, high):
        hsv = cv.cvtColor(region, cv.COLOR_BGR2HSV)
        return cv.countNonZero(cv.inRange(hsv, low, high)) / (region.shape[0]*region.shape[1])

    return (fraction(barn[:170, :70], (0, 155, 70), (9, 255, 225)) > .70 and
            fraction(barn[135:215, 150:335], (0, 155, 70), (9, 255, 225)) > .60 and
            fraction(barn[55:115, 210:330], (0, 0, 20), (179, 70, 90)) > .80 and
            fraction(prompt, (8, 40, 130), (26, 160, 255)) > .60)


def move(game, key, duration):
    if key not in FarmGame.allowed_keys or not 0 < duration <= {"w": .50, "a": .18, "d": .18, "s": .05}[key]:
        raise ValueError("Invalid approach step.")
    with stroke_timer(), game.pressed(key):
        game.wait(duration)
    game.wait(.22)


def depart(game):
    # The HUD loads before the arrival animation releases movement. Wait for
    # a steady gate view instead of starting the walk during the transition.
    stable_since = None
    deadline = game.clock() + 7
    while game.clock() < deadline:
        if entrance(view(game)):
            if stable_since is None:
                stable_since = game.clock()
            elif game.clock() - stable_since >= .55:
                return
        else:
            stable_since = None
        game.wait(.16)
    raise GardenRouteError("Start at the Red Barn Farm World Gate facing the barn.")


@dataclass(frozen=True)
class Portal:
    center: float
    width: float
    pad: Optional[float]


def portal(frame):
    """Measure the glowing arch and, when exposed, its thin floor pad."""
    return _portal(frame[:790, 1060:2380])


def _portal(crop):
    # Ignore the HUD and sky beyond the barn approach. Measure both edges
    # because the rider can occlude most of one half of the arch.
    left = 1060
    hsv = cv.cvtColor(crop, cv.COLOR_BGR2HSV)
    cyan = cv.inRange(hsv, (80, 60, 240), (103, 255, 255))
    if cv.countNonZero(cyan) < 350:
        return None
    # The glowing plot also produces cyan specks. Measure only around
    # substantial arch pieces, allowing for gaps behind the rider and a
    # detached base. Follow both edges as they spread apart during the ride.
    parts = cv.connectedComponentsWithStats(cyan)[2][1:]
    arch = [(x, x+w) for x, y, w, h, pixels in parts
            if h >= 24 and y < 640 and pixels >= 200]
    if not arch:
        return None
    cyan[:, :max(0, min(x for x, _ in arch)-60)] = 0
    cyan[:, max(end for _, end in arch)+60:] = 0
    rows, cols = np.nonzero(cyan)
    if len(cols) < 350:
        return None
    x0, x1 = np.percentile(cols, [1, 99])
    y0, y1 = np.percentile(rows, [1, 99])
    width = x1 - x0
    if not (15 < width < 770 and y1-y0 > 85 and y0 < 650 and y1 > 395):
        return None
    pads = [x+w/2 for x, y, w, h, pixels in parts
            if 38 <= w <= 285 and 8 <= h <= 65 and w >= 2.5*h and y >= 610
            and pixels >= 300 and cv.countNonZero(cyan[y-440:y-65, max(0, x-60):x+w+60]) >= 450]
    if len(pads) > 1:
        return None
    center = left + (x0+x1)/2
    pad = left + pads[0] if pads else None
    if pad is not None and abs(center-pad) > .45*width:
        return None
    return Portal(center, width, pad)


def read_portal(game):
    # A new observer per sample avoids reusing a cached image while moving.
    game.wait(0)
    crop = GameFrame(game.session, game.window, game.area).capture((1060, 0, 1320, 790))
    game.wait(0)
    if crop is None:
        raise GardenRouteError("Portal view obstructed or game window changed.")
    return _portal(crop)


def acquire_portal(game):
    # The mounted idle animation can hide the arch for more than ten
    # captures. Wait in place for it to clear, keeping the two-frame check.
    deadline = game.clock() + 3
    previous = None
    while game.clock() < deadline:
        target = read_portal(game)
        if target and 1500 <= target.center <= 1630 and target.width < 105:
            if previous and abs(target.center-previous.center) <= 32:
                return target
            previous = target
        else:
            previous = None
        game.wait(.05)
    raise GardenRouteError("Could not confirm the blue portal from the entrance. Stopped before moving.")


def ride_through_portal(game, report):
    """Follow the growing arch and steer without releasing forward movement."""
    initial = acquire_portal(game)
    report(f"Riding toward portal x={initial.center:.0f}, width={initial.width:.0f}")
    widest = initial.width
    turn = None
    corrected = False
    close = False
    lost_after_turn = False
    with stroke_timer(), game.pressed("w"):
        start = seen = progress = game.clock()
        while True:
            game.wait(.012)
            target = read_portal(game)
            now = game.clock()
            if now-seen > .32:
                # The teleport can hide the arch before a full close-up, or
                # the first post-teleport capture can take longer than .32s.
                # Release W and let the stationary deck check decide. Never
                # steer on the stale sample or extend the ride to search.
                if turn is not None and seen > turn:
                    lost_after_turn = True
                    break
                raise GardenRouteError("Lost sight of the portal while riding.")
            if now-start > 4 or (turn is not None and now-turn > 1.6):
                raise GardenRouteError("Portal crossing timed out.")
            if now-progress > .8:
                raise GardenRouteError("Portal is not getting closer. Check for a blocked path.")
            if target is None:
                # The arch vanishes on teleport. Only the deck can confirm arrival.
                if close and now-seen >= .075:
                    break
                continue
            seen = now
            x, width = target.center, target.width
            if width >= widest + 7:
                widest, progress = width, now
            if turn is None:
                if not 1300 <= x <= 1640 or width > 225:
                    raise GardenRouteError("Portal left the entrance lane before turning.")
                # Clear the fence before turning. Allow for lateral drift during
                # the turn and for the mounted camera lagging behind the rider.
                if x <= 1445 and width >= 130:
                    turn = now
                    with game.pressed("a"):
                        game.wait(min(.20, (1720-x+90)/2000))
                    turn_x, turn_width = x, width
                continue
            error = x - 1720
            if abs(error) > 450 or (now-turn > .55 and abs(error) > 230):
                # A fading arch can leave just one edge on screen after
                # teleport. Release W now and let both deck strips decide.
                if close or widest >= 320:
                    break
                raise GardenRouteError(f"Could not line up with the portal (x={x:.0f}, width={width:.0f}).")
            if not close and not corrected and now-turn > .50 and 75 < abs(error) and width < 340:
                with game.pressed("a" if error < 0 else "d"):
                    game.wait(min(.05, (abs(error)-20)/2400))
                corrected = True
            # A single fading edge must not erase a confirmed close approach.
            close = close or (width >= 320 and abs(error) <= 165)
            if close and width >= 490:
                game.wait(.075)
                break
    if lost_after_turn:
        report("Portal faded after turning. Checking for the garden deck.")
    report(f"Portal turn x={turn_x:.0f}, width={turn_width:.0f}, corrected={corrected}, "
           f"last x={x:.0f}, width={width:.0f}, widest={widest:.0f}, "
           f"gap={now-seen:.2f}s, ride={game.clock()-start:.2f}s")


def measure(game, reference):
    """Wait for the mounted camera to stop and both deck strips to agree."""
    previous = None
    # The teleport can take several seconds. Faster captures must not
    # exhaust the observation budget before the destination renders.
    deadline = game.clock() + 5
    while game.clock() < deadline:
        delta = compare(reference, strips(view(game)))
        if delta is not None and previous is not None and np.max(np.abs(delta-previous)) < 5:
            return (delta + previous) / 2
        previous = delta
        game.wait(.14)
    raise GardenRouteError("No stable match on both sides of the deck. Stopped in place.")


def approach(game, reference, report):
    previous = None
    for step in range(6):
        delta = measure(game, reference)
        state = classify(delta)
        depth = float(deck_vertical(delta)[1::2].mean())
        report(f"Deck {state} · lower edge {depth:+.1f} px · horizontal bias {delta[:,0].mean():+.1f} px "
               f"· raw offsets {delta.astype(float).round(1).tolist()}")
        if state == "aligned":
            return delta
        if state not in ("short", "past") or step == 5:
            raise GardenRouteError("Could not line up both sides of the deck. Stopped in place.")
        if previous is not None and abs(depth) >= abs(previous) - 2:
            raise GardenRouteError("The last step did not get closer. Check for a blocked path.")
        # With this mount a 20 ms tap moved the lower deck by about 18 px.
        # Reduce the step near the goal and remeasure after every release.
        duration = min(.036, max(.018, abs(depth)*.00065))
        key = "w" if state == "short" else "s"
        report(f"Adjusting {key.upper()} for {duration*1000:.0f} ms")
        move(game, key, duration)
        previous = depth


def ride(game, reference, report=print):
    if reference is None:
        raise GardenRouteError("Calibrate the deck before riding.")
    report("Checking Red Barn Farm entrance")
    depart(game)
    report("Looking for the blue portal")
    ride_through_portal(game, report)
    report("Comparing both sides of the deck")
    return approach(game, reference, report)
