"""Frame-bound diagnostics for the quest worker. Never issue input."""
from concurrent.futures import ThreadPoolExecutor, wait
from contextlib import contextmanager
import json
import os
import sys
import threading
import time
import weakref

PREFIX = "[W101:VISION]"
_view = threading.local()


def bind(game):
    if os.getenv("W101_QUEST_VISION") == "1":
        _view.client = (game.window, game.session.pid)
        from src.navigation.floor_preview import FloorHistory
        _view.history = FloorHistory()
        _view.area_history = FloorHistory()
        _view.frame = lambda: None
        _view.last = None
        _view.sequence = 0
        _view.pending = None
        _view.pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="floor-preview")


@contextmanager
def record_decisions(record):
    """Link reports to validated trial frames, including async depth results."""
    _view.record = record
    try:
        yield
    finally:
        _view.record = None
        pending = getattr(_view, "pending", None)
        if pending is not None:
            wait([pending], timeout=.5)


def _seen(frame):
    # OCR can run in another thread on an older image. Only use observations
    # made by the navigator, on the very frame behind this decision.
    if not getattr(_view, "client", None) or frame is None:
        return False
    if not hasattr(_view, "frame") or _view.frame() is not frame:
        _view.frame = weakref.ref(frame)
        _view.boxes = {}
        _view.risk = None
        _view.votes = None
        _view.foreground = None
        _view.banks = []
    return True


def rank(frame, x, y, w, h, group=False):
    if _seen(frame):
        _view.boxes[int(x)] = (int(y), int(w), int(h), group)


def terrain(frame, votes):
    if _seen(frame):
        _view.votes = votes


def foreground(frame, relief):
    if _seen(frame):
        _view.foreground = relief


def bank(frame, side, line, rows):
    if _seen(frame):
        # Invert the fitted inverse-depth crop back into client pixels.
        _view.banks.append([[round(1720 + side*(224-line[0]*y-line[1])*2016/298),
                             round(y*1200/182)] for y in (rows[0], rows[-1])])


def blocked_by(x):
    if getattr(_view, "client", None):
        _view.risk = int(x)


def _predictions(patrols, heading, end):
    """Reproject the crossing planner's tracks onto the standing camera."""
    if patrols is None:
        return [], None
    from src.navigation.local_map import FEET, FOCAL, HORIZON, rotation
    c, s = rotation(heading)

    def pixel(x, y):
        scale = 1 + y*c - x*s
        if scale >= .75:
            return round(1720+FOCAL*(x*c+y*s)/scale), round(HORIZON+(FEET-HORIZON)/scale)

    paths = []
    for track in patrols.tracks[:16]:
        if track.count >= 3 and track.last == patrols.last:
            start, future = pixel(track.x, track.y), pixel(*track.predict(.75))
            if start and future:
                paths.append([start, future])
    return paths, pixel(*end) if end is not None else None


def _send(sample):
    sample["sent"] = time.monotonic()
    sys.stdout.write(PREFIX + json.dumps(sample, default=int, separators=(",", ":")) + "\n")
    sys.stdout.flush()


def _area(frame, votes, sample, boxes, history, patrols=None):
    from src.navigation.walkable import polygons, walkable
    room = walkable(votes, boxes, banks=sample["banks"], obstacles=sample["obstacles"],
                    patrols=patrols, heading=sample["goal"], history=history, stamp=sample["at"], preview=True)
    if room.sum() < 1800 and frame.shape[:2] == (1440, 3440):
        # A dark tile seam can erode the whole visible lane. Confirm
        # matching paving on both flanks at a second exposure before
        # repairing uncertain texture. This never relaxes a movement veto.
        import cv2
        import numpy as np
        from src.navigation.terrain import BLOCKED, PATH, STREET, segment
        light = segment(cv2.convertScaleAbs(frame, alpha=1.23), observe=False)
        if all(light[106:135, x:x+19, PATH].mean() > .65 for x in (180, 231)):
            patch = ((votes[:, :, BLOCKED] < .90) & (votes[:, :, STREET] < .52)
                     & (light[:, :, PATH] > .55))
            adjusted = np.where(patch[:, :, None], light, votes)
            room = walkable(adjusted, boxes, banks=sample["banks"], obstacles=sample["obstacles"],
                            patrols=patrols, heading=sample["goal"], preview=True)
    sample["area"] = polygons(room)


def _depth_preview(frame, sample, boxes, history, foreground, area_history):
    # Depth-only steering doesn't need the terrain forest. Run this
    # optional display pass off the movement thread, never queue frames.
    import cv2
    from src.navigation.floor_preview import preview
    from src.navigation.terrain import MODEL, segment
    try:
        if MODEL.is_file():
            votes = segment(frame)
            _area(frame, votes, sample, boxes, area_history)
            sample["route"] = preview(votes, sample["banks"], None,
                                      sample["goal"], boxes, sample["obstacles"],
                                      sample["lane"], sample["steer"],
                                      history=history, stamp=sample["at"], foreground=foreground)
    except (RuntimeError, OSError, cv2.error):
        pass
    if time.monotonic()-sample["at"] < .45:
        _send(sample)


def refresh_ground(frame):
    """Update the display during long gaps between steering decisions."""
    if not getattr(_view, "client", None) or frame.shape[:2] != (1440, 3440):
        return
    if _view.last is None or time.monotonic()-_view.last[1] < .32:
        return
    if _view.pending is not None and not _view.pending.done():
        return
    from src.utils.quest_reader import heading
    report(frame, "Observing ground", heading(frame))


def _patrol_ground(mask, camera, zones, sweeps, votes=None):
    """Keep only floor connected to a contact within its projected footprint."""
    import cv2
    import numpy as np
    from src.navigation.local_map import STEERING_RESERVE
    from src.navigation.terrain import PATH, STREET

    visible = np.zeros_like(mask)
    angles = np.arange(32)*np.pi/16
    directions = np.array([np.cos(angles), np.sin(angles)])
    if votes is not None:
        road = cv2.blur(votes[:, :, STREET], (11, 11))
        path = cv2.blur(votes[:, :, PATH], (5, 5)) > .5
    for i, (x, anchor, _, radius) in enumerate(zones):
        if anchor <= camera.horizon+45:
            continue
        center = np.array(camera.ground(x, anchor))[:, None]
        sweep = np.array(sweeps[i] if i < len(sweeps) else (0., 0.))[:, None]
        rim = center+(radius+STEERING_RESERVE)*directions
        pixels = camera.pixel(*np.hstack((rim, rim+sweep)))
        hull = cv2.convexHull(np.rint(np.array(pixels).T/8).astype(np.int32))
        region = cv2.fillConvexPoly(np.zeros_like(mask), hull, 1) & mask
        # A silhouette may cover the exact center. Look just below the
        # boots for a seed, without jumping across a broad foreground wall.
        u, v = round(x/8), round(anchor/8)
        # A street contact and its uncertainty buffer can span several
        # surfaces in perspective. Keep the paint off a distinct path,
        # unless the mob is close or its measured motion reaches us.
        if votes is not None and 0 <= u < road.shape[1] and v < road.shape[0]:
            travel = np.clip(-float((center*sweep).sum())/max(1e-6, float((sweep*sweep).sum())), 0, 1)
            if (road[max(50, v), u] > .45 and not path[v, u]
                    and np.linalg.norm(center+travel*sweep) > radius+STEERING_RESERVE):
                region[path] = 0
        left, top = max(0, u-4), max(0, v-2)
        ys, xs = np.nonzero(region[top:v+6, left:u+5])
        if not len(xs):
            continue
        xs, ys = xs+left, ys+top
        best = np.argmin((xs-u)**2+(ys-v)**2)
        cv2.floodFill(region, None, (int(xs[best]), int(ys[best])), 2, flags=4)
        visible[region == 2] = 1
    return visible


def _visible_ground(votes, camera, frame, zones=(), sweeps=()):
    """Clip projected paint at foreground objects, including the wizard."""
    import cv2
    import numpy as np
    from src.navigation.terrain import BLOCKED
    mask = ((votes.sum(axis=2) > .2) & (votes[:, :, BLOCKED] < .58)).astype(np.uint8)
    # Preserve narrow barriers between the foreground and distant ground.
    # Closing every small hole here used to bridge low walls and signposts.
    solid = cv2.blur(votes[:, :, BLOCKED], (3, 3)) > .58
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))
    mask[solid] = 0
    # The forest's fixed crop starts at row 400. During a run the horizon
    # rises above it. Extend only connected ground for the distant rim.
    start = min(50, round((camera.horizon+64)/8))
    mask[start:50] = mask[50]
    # The terrain model deliberately masks the avatar with rectangles.
    # Where ground continues on both sides, refine just that display cutout
    # from the current robe and background colours. Never change the votes.
    if (frame.shape[:2] == (1440, 3440) and mask[95:135, 185:195].mean() > .6
            and mask[95:135, 235:245].mean() > .6):
        patch = cv2.resize(frame[480:1184, 1520:1920], (100, 176), interpolation=cv2.INTER_AREA)
        labels = np.full(patch.shape[:2], cv2.GC_BGD, np.uint8)
        labels[9:170, 15:85] = cv2.GC_PR_BGD
        bottom = round((camera.feet-480)/4)
        labels[16:bottom, 40:60] = cv2.GC_PR_FGD
        labels[48:bottom-20, 29:71] = cv2.GC_PR_FGD
        # Thin hat and separated sleeves otherwise become road when
        # they differ in colour from the robe or the running pose shifts.
        labels[35:48, 47:53] = cv2.GC_FGD
        labels[69:bottom-32, 46:54] = cv2.GC_FGD
        try:
            cv2.grabCut(patch, labels, None, None, None, 1, cv2.GC_INIT_WITH_MASK)
            silhouette = cv2.morphologyEx(labels & 1, cv2.MORPH_CLOSE, np.ones((4, 4), np.uint8))
            cutout = cv2.resize(cv2.dilate(silhouette, np.ones((3, 3), np.uint8)),
                                (50, 88), interpolation=cv2.INTER_NEAREST)
            mask[60:148, 190:240] = 1-cutout
        except cv2.error:
            pass
    if zones:
        mask = _patrol_ground(mask, camera, zones, sweeps, votes)
    contours, _ = cv2.findContours(mask, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
    return [(cv2.approxPolyDP(c, .8, True).reshape(-1, 2)*8).tolist()
            for c in sorted(contours, key=cv2.contourArea, reverse=True)[:32]
            if cv2.contourArea(c) > 12]


def report(frame, action, heading=None, steer=None, *, lane=None, target=None,
           patrols=None, end=None, obstacles=(), crossing=None, zones=None,
           camera=None, ground=None, running=False, figures=(), sweeps=()):
    if not _seen(frame):
        return
    now = time.monotonic()
    if _view.last and _view.last[0] == action and now-_view.last[1] < .10:
        return
    _view.last = action, now
    _view.sequence += 1
    try:
        from src.navigation.floor_preview import crossing_preview, preview
        tracks, landing = _predictions(patrols, heading, end)
        if zones is None and frame.shape[:2] == (1440, 3440) and not _view.boxes:
            # Some planners only ask whether a rank exists. Collect the
            # full set for the surface even while waiting or turning.
            from src.utils.combat_reader import patrol_labels
            tuple(patrol_labels(frame, wide=True))
        # Keep visual history only between nearby same-lane observations.
        # A veto or inspection invalidates even an unfinished depth pass.
        if (crossing is not None or patrols is not None or obstacles or _view.risk is not None
                or action not in ("Following edge", "Following path", "Following quest", "Checking route")):
            from src.navigation.floor_preview import FloorHistory
            _view.history = FloorHistory()
            history = None
        else:
            history = _view.history
        if zones is not None or _view.risk is not None:
            ribbon = []
        elif crossing is not None:
            ribbon = crossing_preview(crossing)
        else:
            ribbon = preview(_view.votes, _view.banks, patrols, heading, _view.boxes,
                             obstacles, lane, steer, history=history, stamp=now,
                             foreground=_view.foreground)
        checks = []
        if obstacles and _view.votes is not None:
            from src.navigation.terrain import BLOCKED
            for x, y, w, h in obstacles:
                patch = _view.votes[y//8:(y+h)//8, x//8:(x+w)//8, BLOCKED]
                checks.append(round(float(patch.mean()) * 100))
        sample = dict(tracks=tracks, landing=landing, obstacles=obstacles,
                      client=_view.client, at=now, sequence=_view.sequence, action=action,
                      goal=None if heading is None else round(heading),
                      steer=None if steer is None else round(steer),
                      target=None if target is None else round(target),
                      groups=[x for x, box in _view.boxes.items() if box[3]][:16],
                      boxes=[(x, *box[:3], x == _view.risk) for x, box in _view.boxes.items()][:16],
                      banks=_view.banks, lane=lane, route=ribbon, checks=checks,
                      terrain=[], room=[])  # Older launchers expect both keys.
        sample["area"] = []
        if zones is not None:
            sample["zones"] = zones[:32]
            sample["figures"] = figures[:32]
            sample["sweeps"] = sweeps[:32]
            if camera is not None:
                sample["camera"] = [camera.horizon, camera.feet]
                sample["running"] = running
            # Keep measurements for replay without computing floor
            # contours or painting radii during a navigation trial.
            if getattr(_view, "record", None):
                recorded = sample.copy()
                sample.update(zones=[], sweeps=[], figures=[])
                _send(sample)
                recorded["sent"] = sample.get("sent", now)
                _view.record(frame, recorded)
                return
            if zones and ground is not None and camera is not None:
                sample["floor"] = _visible_ground(ground, camera, frame, sample["zones"], sample["sweeps"])
        elif _view.votes is not None:
            _area(frame, _view.votes, sample, _view.boxes, _view.area_history, patrols)
        if getattr(_view, "record", None):
            _view.record(frame, sample)
        if (_view.votes is None and patrols is None
                and _view.risk is None):
            if _view.pending is None or _view.pending.done():
                _view.pending = _view.pool.submit(_depth_preview, frame, sample, _view.boxes.copy(),
                                                  history, _view.foreground, _view.area_history)
        else:
            _send(sample)
    except (OSError, ValueError, TypeError, OverflowError):
        # Display problems must never hold up a key release.
        _view.client = None


def route(frame, heading, angle, pivot, strip=None):
    if not _seen(frame):
        return
    lane = None if strip is None else [strip.offset, strip.aim]
    if angle is None and _view.risk is not None:
        action = "Avoiding patrol"
    elif pivot:
        action = "Checking turn"
    elif angle is None:
        action = "Checking route"
    elif lane or _view.banks:
        action = "Following edge"
    else:
        action = "Following quest"
    report(frame, action, heading, pivot or angle, lane=lane)
