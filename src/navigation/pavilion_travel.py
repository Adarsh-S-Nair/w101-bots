"""Guarded inter-area travel before the existing Pet Pavilion walk."""
from functools import lru_cache
import math

import cv2 as cv
import numpy as np

from src.utils import quest_reader
from src.utils.garden_reentry import TEMPLATES, _icon, spellbook_scale, travel_state
from .pavilion import GRUMPY_GOBBLERS, PAVILION
from .vision import _ink, matches_prompt


@lru_cache(maxsize=1)
def _art():
    with np.load(TEMPLATES / "pavilion_travel.npz", allow_pickle=False) as data:
        return dict(data)


def _find(image, sample, threshold=.84):
    h, w = sample.shape[:2]
    if h > image.shape[0] or w > image.shape[1]:
        return None
    _, score, _, (x, y) = cv.minMaxLoc(cv.matchTemplate(image, sample, cv.TM_CCOEFF_NORMED))
    if score >= threshold:
        return x + w//2, y + h//2


def _hud(frame):
    h, w = frame.shape[:2]
    return frame[2*h//3:, 2*w//3:]


def _social_samples(scale, hovering):
    normal, enlarged = _icon_at("social", scale), _icon_at("social_hover", scale)
    yield normal
    yield enlarged
    if hovering:
        # During the 70 to 84 px zoom, neither endpoint may match. Small
        # interface scales need finer steps to keep the same match threshold.
        widths = (range(normal.shape[1], enlarged.shape[1]+1) if scale < 1
                  else (round(w*scale) for w in (74, 77, 81)))
        for size in widths:
            for name in ("social", "social_hover"):
                yield cv.resize(_art()[name], (size, size))


def _social_button(frame, scale, *, hovering=False):
    right = frame[:round(250*scale), -round(165*scale):]
    for sample in _social_samples(scale, hovering):
        point = _find(right, sample)
        if point:
            x, y = point
            # Dimmed modal backgrounds also match normalized correlation.
            if right[y-8:y+8, x-8:x+8].max() > 220:
                return frame.shape[1] - right.shape[1] + x, y


def _wait(game, read, reason, seconds=5):
    deadline = game.clock() + seconds
    while True:
        result = read(game.frame())
        if result is not None:
            return result
        if game.clock() >= deadline:
            raise RuntimeError(reason)
        game.wait(.18)


def _click(game, point, check, name):
    """Re-read the control under the pointer. Never resend an uncertain click."""
    target = tuple(a+b for a, b in zip(game.area, point))
    game.move(target, seconds=.10)
    game.wait(.08)
    live = check(game.frame())
    if live is None or math.dist(point, live) > 5:
        raise RuntimeError(f"{name} changed before the click. Check the game and retry.")
    game._click_at_cursor(target)
    game._confirm_release(name)
    game.wait(.075)


class _Panel:
    """Read centered game panels in reference UI units."""

    def __init__(self, frame, scale):
        self.scale = scale
        h, w = frame.shape[:2]
        self.cx, self.cy = w//2, h//2
        self.frame = frame

    def point(self, x, y):
        return self.cx + round((x-1720)*self.scale), self.cy + round((y-720)*self.scale)

    def crop(self, x, y, w, h):
        x0, y0 = self.point(x, y)
        x1, y1 = self.point(x+w, y+h)
        if min(x0, y0) < 0 or x1 > self.frame.shape[1] or y1 > self.frame.shape[0]:
            return np.empty((0, 0, 3), np.uint8)
        return cv.resize(self.frame[y0:y1, x0:x1], (w, h))

    def near(self, name, x, y, *, hover=False):
        sample = _art()[name]
        h, w = sample.shape[:2]
        region = self.crop(x-w//2-12, y-h//2-12, w+24, h+24)
        for factor in ((1., 1.2, 1.1) if hover else (1.,)):
            found = _find(region, cv.resize(sample, None, fx=factor, fy=factor), .76)
            if found:
                return self.point(x+found[0]-w//2-12, y+found[1]-h//2-12)

    def lettering(self, name, x, y):
        # Yellow and white hover lettering both have a bright green channel.
        sample = _art()[name][:, :, 1]
        h, w = sample.shape
        region = self.crop(x-w//2-10, y-h//2-8, w+20, h+16)[:, :, 1]
        for ratio in (1., .975, 1.025):
            match = _find(region, cv.resize(sample, None, fx=ratio, fy=ratio), .77)
            if match:
                return self.point(x-w//2-10+match[0], y-h//2-8+match[1])


class Social(_Panel):
    """Use the location fields on the Friendly Players list."""

    def open(self):
        return bool(self.near("friendly", 1715, 194) and self.near("tab", 1060, 332))

    def popup(self):
        return self.near("menu", 1718, 819)

    def popup_close(self):
        if self.open() and self.popup():
            return self.near("close", 1900, 935, hover=True)

    def same_player(self, previous, row):
        # The popup covers the right end of long names. Compare only the part
        # visible in both frames, allowing the row background to darken.
        y = 404+round(row*150.7)
        name = self.crop(1100, y, 375, 34)[:, :, 1]
        original = previous.crop(1100, y, 375, 34)[:, :, 1]
        return bool(name.size and name.shape == original.shape and original.std() > 5
                    and _find(name, original, .90))

    def location(self, row):
        return self.crop(1100, 455+round(row*150.7), 300, 33)

    def matches(self, row, name="pavilion"):
        # Yellow and white hover lettering have the same green channel.
        return _find(self.location(row)[:, :, 1], _art()[name][:, :, 1], .82) is not None

    def row_point(self, row):
        if self.open() and not self.popup() and self.matches(row):
            return self.point(1245, 471+round(row*150.7))

    def go(self, row, *, before_hover=None):
        if not self.open() or not self.popup() or not self.matches(row):
            return None
        title = self.crop(1536, 448, 364, 34)[:, :, 1] < 85
        if title.sum() < 50 or title.mean() > .75:
            return None
        if before_hover is None:
            # This highlight only lasts while the cursor is on the row.
            strip = self.crop(1100, 440+round(row*150.7), 340, 19)
            if not strip.size or cv.absdiff(strip, _art()["selected"]).mean() > 23:
                return None
        else:
            previous = before_hover.crop(1536, 448, 364, 34)[:, :, 1] < 85
            if not np.array_equal(title, previous) or not self.same_player(before_hover, row):
                return None
        return self.lettering("go", 1722, 594)

    def page(self):
        return self.crop(1627, 1186, 180, 60)[:, :, 1] < 85

    def control(self, name):
        if self.open() and not self.popup():
            x = 1906 if name == "next" else 2402
            center = self.crop(x-24, 1196, 48, 48)
            if center.size and cv.countNonZero(cv.inRange(center, (0, 0, 140), (120, 125, 255))) > 90:
                return self.near(name, x, 1220, hover=True)


def _list(game, scale, previous=None):
    started = game.clock()

    def loaded(frame):
        panel = Social(frame, scale)
        if not panel.open() or panel.popup():
            return None
        page = panel.page()
        if previous is not None and np.count_nonzero(page != previous) < 40:
            return None
        if any(cv.countNonZero(cv.inRange(panel.location(i), (0, 180, 180), (130, 255, 255))) > 50
               for i in range(5)):
            return panel
        # A quiet world can have no players. Only accept a settled, closable first page.
        if previous is None and game.clock()-started >= 4 and panel.control("close") and not panel.control("next"):
            return panel

    game.wait(.25)
    return _wait(game, loaded, "Friendly Players didn't load a readable page. Check Social and retry.")


def _social(game, scale, report, *, wizard_city=False):
    report("Looking for Pet Pavilion in Friendly Players…")
    frame = game.frame()
    if travel_state(_hud(frame)) not in ("ready", "cooldown"):
        raise RuntimeError("Social travel needs a clear game screen outside housing.")
    current = Social(frame, scale)
    if current.open() and current.popup():
        # Never trust a player menu left over from another run.
        report("Closing the previous player menu to recheck the Pavilion listing…")
        close = current.popup_close()
        if not close:
            raise RuntimeError("Close the player menu in Friendly Players and retry.")
        _click(game, close, lambda f: Social(f, scale).popup_close(), "Close player menu")
    elif not current.open():
        point = _social_button(frame, scale)
        if not point:
            raise RuntimeError("Couldn't find the Social button. Close other menus and retry.")

        def hovered_button(live):
            # Retry only a missing icon, never a moved control or a changed
            # screen. _click still checks the center and sends one mouse-down.
            for attempt in range(3):
                if attempt:
                    game.wait(.10)
                    live = game.frame()
                if travel_state(_hud(live)) not in ("ready", "cooldown") or Social(live, scale).open():
                    return None
                found = _social_button(live, scale, hovering=True)
                if found is not None:
                    return found
            raise RuntimeError("Couldn’t verify Social after hovering. No click sent.")

        _click(game, point, hovered_button, "Social")
    panel = _list(game, scale)
    for page in range(1, 31):
        report(f"Checking Friendly Players for Pet Pavilion · page {page}")
        for row in range(5):
            if panel.matches(row):
                point = panel.row_point(row)

                def listing(f):
                    live = Social(f, scale)
                    if live.same_player(panel, row):
                        return live.row_point(row)

                _click(game, point, listing, "Pet Pavilion row")

                def selected(f):
                    live = Social(f, scale)
                    if live.same_player(panel, row):
                        button = live.go(row)
                        if button:
                            return button, live

                point, menu = _wait(game, selected, "Couldn't verify Go to Player on the selected Pet Pavilion row.")
                report("Checking Go to Player for the Pet Pavilion listing…")
                _click(game, point, lambda f: Social(f, scale).go(row, before_hover=menu), "Go to Player")
                report("Going to Pet Pavilion · waiting for the loading screen…")
                _arrival(game, "Pet Pavilion", {"ready", "cooldown"})
                return True
            if not wizard_city:
                wizard_city = any(panel.matches(row, k) for k in ("world_tree", "bazaar", "boulevard"))
        point = panel.control("next")
        if not wizard_city and (page >= 2 or not point):
            point = panel.control("close")
            if not point:
                raise RuntimeError("Couldn't close Friendly Players safely.")
            _click(game, point, lambda f: Social(f, scale).control("close"), "Close Social")
            _wait(game, lambda f: True if not Social(f, scale).open() else None, "Social stayed open.")
            return False
        if not point or page == 30:
            break
        _click(game, point, lambda f: Social(f, scale).control("next"), "Next page")
        panel = _list(game, scale, panel.page())
    raise RuntimeError("No accessible Pet Pavilion player found. Retry later or enter the Pavilion manually.")


def _arrival(game, name, states):
    _wait(game, lambda f: True if not spellbook_scale(_hud(f)) else None,
          f"No loading screen for {name}. Travel wasn't repeated.", 16)
    _wait_for_world(game, name, states)


def _wait_for_world(game, name, states):
    _wait(game, lambda f: True if travel_state(_hud(f)) in states else None,
          f"Couldn't confirm arrival at {name}.", 60)
    game.wait(1.5)


def _hatchery_landmark(frame):
    # Either Doctor Purreau + Hatcher or the visible end of "Hatchery Scroll".
    # The map itself says "The Hatchery" even when standing outdoors.
    scene = frame[:1100]
    green = cv.inRange(scene, (0, 210, 0), (70, 255, 90))
    if _find(green, PAVILION.masks["purreau"], .75):
        return True
    white = cv.inRange(scene, (230, 230, 230), (255, 255, 255))
    scroll = PAVILION.masks["scroll_suffix"]
    # The floating label shrinks as we move away from the scroll toward the door.
    return any(_find(white, cv.resize(scroll, None, fx=s, fy=s, interpolation=cv.INTER_AREA), .78)
               for s in (1., .82, .91))


def _door_ahead(frame):
    """Match the gold fanlight above the double doors at close range only."""
    gold = cv.inRange(frame[:560, 1320:2120], (60, 146, 175), (220, 255, 255))
    view = cv.resize(gold, None, fx=.25, fy=.25, interpolation=cv.INTER_AREA)
    door = PAVILION.masks["hatchery_door"]
    for scale in (1., .9, 1.1, .8, 1.2, 1.35, 1.5):
        sample = cv.resize(door, None, fx=scale, fy=scale, interpolation=cv.INTER_LINEAR)
        match = _find(view, sample, .60)
        if match and abs(match[0] - view.shape[1] / 2) <= 36 * scale:
            return True
    return False


def _follow_hatchery_arrow(game, caption):
    """Use Quest Helper only as far as the first loading screen. Never interact."""
    deadline = game.clock() + 10
    lost = None
    door_seen = None
    crossing_until = None

    def direction(frame):
        nonlocal door_seen, crossing_until
        if not quest_reader.same_caption(caption, quest_reader.caption(frame)):
            door_seen = None
            return None
        now = game.clock()
        if crossing_until is not None:
            if now >= crossing_until:
                raise RuntimeError("Reached the Hatchery door but didn't see the Pavilion load.")
            return 0
        angle = quest_reader.heading(frame, dim=True)
        if angle is not None and abs(angle) > 14:
            door_seen = None
            return angle
        if _door_ahead(frame):
            door_seen = now
        # The arch can move out of view just before the arrow disappears.
        # Finish this one approach without releasing W or renewing the timer.
        if angle is None and door_seen is not None and now - door_seen < .65:
            crossing_until = now + 1.6
            return 0
        return angle

    while game.clock() < deadline:
        frame = game.frame()
        if not spellbook_scale(_hud(frame)):
            return
        angle = direction(frame)
        if angle is None:
            # Allow the door transition to start with all keys released.
            if lost is None:
                lost = game.clock()
            if game.clock() - lost > 1.5:
                raise RuntimeError("Lost the Hatchery exit arrow. Stopped before leaving the room.")
            game.wait(.1)
            continue
        lost = None
        if abs(angle) > 14:
            game.hold("d" if angle > 0 else "a", min(.55, abs(angle) / 155))
            game.wait(.15)
            continue
        with game.pressed("w"):
            while game.clock() < deadline:
                game.wait(.08)
                frame = game.frame()
                if not spellbook_scale(frame[1190:, 3160:]):
                    return
                angle = direction(frame)
                if angle is None or abs(angle) > 25:
                    break
                if abs(angle) > 8:
                    game.hold("d" if angle > 0 else "a", abs(angle) / 170)
    raise RuntimeError("Didn't reach the Hatchery exit in time. Stopped walking.")


def leave_hatchery(game, report):
    """Recover once from an indoor teleport. The caller must re-locate the outdoor marker."""
    frame = game.frame()
    if frame.shape[:2] not in ((1440, 3439), (1440, 3440)):
        return False  # Quest Helper reader requires normal UI at 3440 × 1440.
    box = PAVILION.locate(frame)
    if not box or box.scale != 1 or box.read(frame) is not None or spellbook_scale(_hud(frame)) != 1:
        return False
    identified = _hatchery_landmark(frame)
    report("Checking for the Hatchery…")
    game.hold("m", .07)
    game.wait(.45)
    scene = _wait(game, lambda f: f if not box.matches(_ink(f)) and spellbook_scale(_hud(f)) == 1 else None,
                  "Couldn't close the Pavilion map to check the Hatchery.")
    if not identified and not _hatchery_landmark(scene):
        raise RuntimeError("No Pavilion marker or Hatchery landmark. Stopped without walking.")
    caption = quest_reader.caption(scene)
    if cv.countNonZero(caption) < 150:
        raise RuntimeError("Can't see Quest Helper in the Hatchery. Enable the quest arrow and retry.")
    report("Following the quest arrow out of the Hatchery…")
    _follow_hatchery_arrow(game, caption)
    report("Waiting for the outdoor Pet Pavilion…")
    _wait_for_world(game, "Pet Pavilion", {"ready", "cooldown"})
    return True


def _map_probe(game, frame, report):
    """Leave a verified Pavilion map open for the walker. Undo only our own map toggle."""
    report("Checking the current map for Pet Pavilion…")
    game.hold("m", .07)
    # Read early on fast clients, keeping the last probe at 1.05 s.
    for _ in range(3):
        game.wait(.35)
        current = game.frame()
        if PAVILION.locate(current):
            return True

    def center(image):
        h, w = image.shape[:2]
        return cv.resize(image[h//3:2*h//3, w//3:2*w//3], (80, 60), interpolation=cv.INTER_AREA)

    before = center(frame)
    if cv.absdiff(before, center(current)).mean() < 20:
        raise RuntimeError("Couldn't confirm the map opened. Close menus and chat, then retry.")
    game.hold("m", .07)
    _wait(game, lambda f: True if cv.absdiff(before, center(f)).mean() < 20 else None,
          "Couldn't confirm the map closed. Close menus and retry.")
    return False


def reach_pavilion(game, report):
    """At most one house trip and one Go to Player. navigate verifies the final map."""
    report("Checking where your wizard is…")
    frame = game.frame()
    if GRUMPY_GOBBLERS.arrived(frame) or PAVILION.locate(frame):
        return
    scale = spellbook_scale(_hud(frame))
    if not scale:
        for candidate in (1., .75, .5, 1.25, .625, .875):
            if Spiral(frame, candidate).open():
                _select_wizard_city(game, candidate, report)
                _social(game, candidate, report, wizard_city=True)
                return
        # Preserve the navigator's normal map/closed-menu diagnostics.
        return
    if not _social_button(frame, scale) or _find(frame[:round(145*scale)], _icon_at("gardening", scale)):
        raise RuntimeError("Close Gardening and other menus before starting pet travel.")
    city_map = _city_map(frame, scale)
    if city_map:
        report("Closing the Wizard City overview…")
        game.hold("m", .07)
        game.wait(.45)
        frame = _wait(game, lambda f: f if not _city_map(f, scale) and _social_button(f, scale)
                      and spellbook_scale(_hud(f)) == scale else None, "The city map stayed open.")
    if travel_state(_hud(frame)) == "house" or _house_button(frame, "house_start", scale):
        if Social(frame, scale).open():
            raise RuntimeError("Close Social at home before starting the World Gate route.")
    else:
        if not city_map and not Social(frame, scale).open() and _map_probe(game, frame, report):
            return
        if _social(game, scale, report):
            return
        report("Wizard City unconfirmed · waiting for Home…")
        _wait(game, lambda f: True if travel_state(_hud(f)) == "ready" and _social_button(f, scale) else None,
              "Home is unavailable. Enter Wizard City or go to the World Gate and retry.", 45)
        game.home()
        _arrival(game, "your house", {"house"})
    _wizard_city(game, scale, report)
    _social(game, scale, report, wizard_city=True)


def _icon_at(name, scale):
    return cv.resize(_art()[name], None, fx=scale, fy=scale, interpolation=cv.INTER_AREA)


def _city_map(frame, scale):
    panel = _Panel(frame, scale)
    return bool(panel.near("city_map", 1717, 190) and panel.near("commons", 1792, 463))


def _housing_region(frame, scale):
    h, w = frame.shape[:2]
    left, top = max(0, w-round(860*scale)), h//4
    return frame[top:, left:], left, top


def _teleport_prompt(frame, scale):
    region, left, top = _housing_region(frame, scale)
    header = _find(region, _icon_at("teleport", scale))
    if header:
        return left+header[0], top+header[1]


def _house_button(frame, name, scale):
    if name == "outside_button":
        # Anchor to Teleport Where? so Inside can never substitute for Outside.
        header = _teleport_prompt(frame, scale)
        if not header:
            return None
        x, y = header
        dx = round(92*scale)
        if x < dx:
            return None
        y0 = y+round(59*scale)
        button = frame[y0:y+round(116*scale), x-dx:x+dx]
        if not button.size:
            return None
        red = cv.inRange(button, (0, 0, 100), (170, 170, 255))
        if cv.countNonZero(red) < .18*red.size:
            return None
        # Ignore the changing border and compare the letters in both states.
        normal = _icon(name, scale)[round(10*scale):round(51*scale), round(45*scale):round(195*scale)]
        for sample in (_icon_at("outside_hover", scale), normal):
            if _find(button[:, :, 1], sample[:, :, 1], .78):
                return x, y+round(87*scale)
        return None
    region, left, top = _housing_region(frame, scale)
    for factor in (1., 1.2, 1.1):
        sample = _icon(name, scale*factor)
        found = _find(region, sample, .80)
        if found:
            return left+found[0], top+found[1]


def _house_start(game, scale, report):
    def start(f):
        return _house_button(f, "house_start", scale)

    def outside(f):
        return _house_button(f, "outside_button", scale)

    frame = game.frame()
    if not start(frame):
        if travel_state(_hud(frame)) != "house":
            raise RuntimeError("Couldn't verify housing controls at the house.")
        report("Opening the housing menu…")
        game.hold("h", .07)
    if not _teleport_prompt(frame, scale):
        report("Returning to House Start…")
        point = _wait(game, start, "Couldn't find House Start. Check the housing menu.", 7)
        _click(game, point, start, "House Start")
    report("Checking Outside on the housing menu…")
    point = _wait(game, outside, "Couldn't find Outside in Teleport Where?", 7)
    _click(game, point, outside, "Outside")
    report("Waiting for the outside house view…")

    def after_click(f):
        if not _teleport_prompt(f, scale) and (start(f) or travel_state(_hud(f)) == "house"):
            return f

    frame = _wait(game, after_click, "Outside didn't close. Check the housing menu.", 12)
    if start(frame):
        game.hold("h", .07)
    _wait(game, lambda f: True if travel_state(_hud(f)) == "house" and _social_button(f, scale) else None,
          "Couldn't confirm the outside house view.", 18)
    game.wait(1.5)


def _gate(frame):
    return (travel_state(_hud(frame)) == "house" and
            matches_prompt(frame, _art()["gate"], _art()["interact"], (251, 84)))


class Spiral(_Panel):
    """Wizard City is the first world. An active Go button can refer to another page."""

    def open(self):
        return bool(self.near("spiral_title", 1718, 192) and self.near("worlds", 2141, 346))

    def city(self):
        if self.open() and self.near("world_tree_icon", 2004, 429):
            return self.lettering("wizard_city", 2208, 454)

    def selected(self):
        if not self.city():
            return False
        # The green tick sits over the lower right of the selected world's icon.
        corner = self.crop(1991, 444, 90, 88)
        green = cv.inRange(corner, (0, 105, 0), (155, 255, 30))
        return bool(_find(green, _art()["world_check"], .65))

    def go(self):
        if not self.selected():
            return None
        button = self.crop(2040, 1211, 214, 38)
        if not button.size:
            return None
        red = cv.inRange(button, (0, 0, 100), (170, 170, 255))
        if cv.countNonZero(red) > .2*red.size:
            return self.lettering("world_go", 2147, 1230)

    def previous(self):
        if self.open() and not self.city():
            return self.near("world_back", 2022, 1100, hover=True)

    def page(self):
        return self.crop(2080, 1065, 130, 62)[:, :, 1] < 85


def _select_wizard_city(game, scale, report):
    report("Finding Wizard City on the Spiral Map…")
    panel = Spiral(game.frame(), scale)
    for _ in range(10):
        if panel.city():
            break
        back = panel.previous()
        if not back:
            raise RuntimeError("Couldn't find Wizard City or the previous Spiral Map page.")
        before = panel.page()

        def previous(f):
            live = Spiral(f, scale)
            if live.open() and np.count_nonzero(live.page() != before) < 40:
                return live.previous()

        def changed(f):
            live = Spiral(f, scale)
            if live.open() and np.count_nonzero(live.page() != before) > 100:
                return live

        report("Turning back one page on the Spiral Map…")
        _click(game, back, previous, "Previous world page")
        _wait(game, changed, "The Spiral Map page didn't change.")
        game.wait(.35)
        panel = Spiral(game.frame(), scale)
    if not panel.city():
        raise RuntimeError("Couldn't find Wizard City on the Spiral Map.")
    if not panel.selected():
        report("Selecting Wizard City…")
        _click(game, panel.city(), lambda f: Spiral(f, scale).city(), "Wizard City")

    def confirmed(f):
        return Spiral(f, scale).go()

    go = _wait(game, confirmed, "Couldn't verify the green check beside Wizard City and Go to World.")
    report("Wizard City selected · traveling to Wizard City…")
    _click(game, go, confirmed, "Go to World")
    _arrival(game, "Wizard City", {"ready", "cooldown"})


def _wizard_city(game, scale, report):
    if not _gate(game.frame()):
        _house_start(game, scale, report)
        if not _gate(game.frame()):
            report("Checking the World Gate behind House Start…")
            if travel_state(_hud(game.frame())) != "house":
                raise RuntimeError("Housing controls disappeared before the World Gate.")
            game.hold("s", 1.)
            game.wait(.55)
    if not _gate(game.frame()):
        raise RuntimeError("Couldn't verify the World Gate prompt. Stand at the Spiral Door and retry.")
    report("Opening the World Gate…")
    game.interact()
    _wait(game, lambda f: True if Spiral(f, scale).open() else None, "The Spiral Map didn't open.", 8)
    game.wait(.4)
    _select_wizard_city(game, scale, report)
