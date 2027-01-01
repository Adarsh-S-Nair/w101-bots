"""Read solo PvE turns at the original 3440 x 1440 game UI scale."""
from dataclasses import dataclass, replace
from difflib import SequenceMatcher
from functools import lru_cache
from pathlib import Path
import re

import cv2
import numpy as np

from src import quest_vision as vision
from src.quest_combat import ATTACKS, Enemy, choose_attack
from src.enemy_catalog import token
from src.utils.local_ocr import recognize
from src.utils.pet_reader import _text as block_text


TEMPLATES = Path(__file__).resolve().parents[2] / "assets/templates/farming"
NAMES = (*ATTACKS, "Heartbeat", "Fireblade", "Epic", "Sharpened Blade")


@dataclass(frozen=True)
class Turn:
    health: int
    pips: int
    enemy: Enemy
    centers: tuple[int, ...]
    names: tuple
    enabled: tuple[bool, ...]

    def plan(self, battle=None):
        spells = battle.spells if battle else ATTACKS
        hand = [spells.get(name) if active else None for name, active in zip(self.names, self.enabled)]
        available = min(self.pips, battle.mana) if battle else self.pips
        return choose_attack(hand, available, self.health, [self.enemy])


def counter(frame, slots):
    x = slots[0] - 125
    ink = cv2.inRange(frame[724:751, x-54:x+54], (0, 190, 190), (60, 255, 255))
    # At 2x, a narrow 11 can look like "i1". Retry at native resolution
    # rather than substituting letters for digits.
    for scale in (2, 1):
        match = re.fullmatch(r"(\d+)\s*of\s*(\d+)", _text(ink, scale).lower())
        if match:
            break
    if match:
        remaining, total = map(int, match.groups())
        if 0 <= remaining <= total <= 100:
            return remaining, total


def _rank_ink(scene):
    # High-threat ranks use saturated red, including the smaller subtitle.
    # Keep the subtitle and glyph checks so wisps alone are not a patrol.
    warm = cv2.inRange(scene, (0, 150, 210), (75, 255, 255))
    red = cv2.inRange(scene, (0, 0, 170), (98, 90, 255))
    # Distant yellow lettering fades against the scenery. Include its
    # darker core before grouping, keeping the same rank and glyph tests.
    faded = cv2.inRange(scene, (0, 169, 165), (95, 255, 255))
    return cv2.bitwise_or(cv2.bitwise_or(warm, red), faded)


def _joined_rank(label, below):
    """Find a smaller subtitle joined to the name by overlapping lettering."""
    h, w = label.shape
    if h < 36 or w < 4*h:
        return None
    rows = np.count_nonzero(label, axis=1)
    lo, hi = round(.46*h), round(.74*h)
    cut = lo + int(rows[lo:hi].argmin())
    if rows[cut] > min(.12*w, .35*np.percentile(rows[:cut], 75),
                       .35*np.percentile(rows[cut+1:], 75)):
        return None
    # Require several independent smaller letters, not a stripe of trim.
    # The second subtitle may be separate from the grouped pixels.
    subtitle = np.vstack((label[cut+1:], below[:max(0, 2*cut-h)]))
    stats = cv2.connectedComponentsWithStats(subtitle)[2][1:]
    heights = stats[:, cv2.CC_STAT_HEIGHT]
    if np.count_nonzero((heights >= .36*cut) & (heights <= .85*cut)) >= 3:
        return cut + 1


def _stacked_rank(label, below):
    """Recover a crowd when the lower name touches the upper subtitle."""
    h, w = label.shape
    if h < 44 or w < 5*h or not .12 <= cv2.countNonZero(label)/label.size <= .70:
        return None
    parts = cv2.connectedComponentsWithStats(label)[2][1:]
    y, height = parts[:, 1], parts[:, 3]
    glyphs = (height >= .30*h) & (height <= .65*h)
    high = glyphs & (y < .24*h) & (y+height <= .67*h)
    low = glyphs & (y >= .28*h) & (y+height >= .68*h)
    if min(high.sum(), low.sum()) < 4:
        return None
    # Require two distinct baselines and smaller lettering underneath.
    # Keep the whole group's width, even when only one rank is readable.
    baseline = round(float(np.median((y+height)[low])))
    if baseline-np.median((y+height)[high]) < .16*h:
        return None
    subtitle = np.vstack((label[baseline+2:], below[:round(.45*h)]))
    heights = cv2.connectedComponentsWithStats(subtitle)[2][1:, 3]
    if ((heights >= .15*h) & (heights <= .38*h)).sum() < 3:
        return None
    return min(h, int(np.percentile(height[glyphs], 85))+3)


def _red_pair(patch):
    """Recover the two red text bands when glow joins the name and rank."""
    core = cv2.inRange(patch, (0, 0, 180), (60, 60, 255))
    lines = cv2.dilate(core, np.ones((1, 16), np.uint8))
    stats = cv2.connectedComponentsWithStats(lines)[2][1:]
    for x, y, w, h, area in stats:
        if not (16 <= h <= 48 and 3.5*h < w < 24*h and area > .5*w*h):
            continue
        for u, v, width, height, pixels in stats:
            if (h < v-y < 1.7*h and .42*h < height < .9*h
                    and 2*h < width < 7*h and pixels > .45*width*height
                    and abs(u+width/2-x-w/2) < 1.4*h):
                return x+w//2, y, core[y:y+h, x:x+w]


def _ranked(frame, *, wide=False):
    """Red, yellow or orange world labels with smaller rank lettering underneath."""
    start = 0 if wide else 500
    scene = frame[:850, start:frame.shape[1]-start]
    ink = _rank_ink(scene)
    grouped = cv2.dilate(ink, np.ones((3, 21), np.uint8))
    for x, y, w, h, _ in cv2.connectedComponentsWithStats(grouped)[2][1:]:
        if not (48 < w < 1100 and 16 < h < 68 and 1 < w/h < 32):
            continue
        label = ink[y:y+h, x:x+w]
        # Red shingle seams can form whole rows of apparent letters.
        # Keep faint yellow ranks and text with a saturated red core.
        if wide:
            patch = scene[y:y+h, x:x+w]
            if not np.any((label != 0) & ((patch[:, :, 1] < 65) | (patch[:, :, 1] >= 150)
                                         | (patch[:, :, 2] > 215))):
                continue
            # A small, faded distant name cannot sit down by the robe.
            # Sunlit stones can produce the same pale yellow fragments.
            if y > 600 and y > 26*h and not np.any((label != 0) & (patch[:, :, 0] < 60)):
                continue
        if wide and h >= 36 and w >= 2.7*h:
            # The broad red mask can merge an elite rank with a wisp
            # or the name above it. Keep the fallback out of target OCR.
            pair = _red_pair(scene[y:y+2*h, x:x+w])
            if pair is not None:
                center, top, letters = pair
                yield int(x+center+start), y+top, cv2.copyMakeBorder(
                    letters, 0, 3, 0, 0, cv2.BORDER_CONSTANT)
                continue
        if h >= 36 and cv2.countNonZero(ink[y+h:y+2*h, x:x+w]) < .03*w*h:
            split = _joined_rank(label, ink[y+h:y+2*h, x:x+w])
            if split is None and wide:
                # Avoidance only. Never use an overlapping name for OCR.
                extent = _stacked_rank(label, ink[y+h:y+2*h, x:x+w])
                if extent is not None:
                    yield int(x+w//2+start), y+h-extent, label[-extent:]
                    continue
            if split is not None:
                h = split
                label = label[:h]
        # Dilation also links scattered gold pixels in flowerbeds. Require
        # the ink density of a line of lettering before flagging a hazard.
        if not .12 <= cv2.countNonZero(label) / label.size <= .75:
            continue
        # Roof trim can fill a label-sized box but has no separate
        # letter-height components. Count glyphs before trusting the rank.
        components = cv2.connectedComponentsWithStats(label)[2][1:]
        letters = np.count_nonzero(components[:, cv2.CC_STAT_HEIGHT] > h*.55)
        if letters < 2:
            continue
        rank = ink[y+h:y+2*h, x:x+w]
        if cv2.countNonZero(rank) >= .03*w*h:
            # Gold scallops above a continuous molding can look like a
            # name. A single stripe spanning the crop isn't rank text.
            if w >= 4*h and letters <= 3:
                parts = cv2.connectedComponentsWithStats(rank)[2][1:]
                if len(parts) == 1 and parts[0, cv2.CC_STAT_WIDTH] >= .95*w:
                    continue
            # Christmas bulbs can form two tiny lobes with another
            # light below. A single spot at one edge isn't a subtitle.
            if letters == 2 and w < 2*h and np.count_nonzero(rank.any(axis=0)) < .5*h:
                continue
            # A red wisp can break into two bright lobes above a second
            # streak. Only reject that compact shape with a pink glow
            # across both rows. Preserve short red names and partial ranks.
            if wide and letters == 2 and w < 3*h:
                glow = cv2.inRange(scene[y:y+2*h, x:x+w], (96, 96, 220), (210, 210, 255))
                if all(cv2.countNonZero(part) > .15*w*h for part in (glow[:h], glow[h:])):
                    continue
            yield int(x+w//2+start), y, label


def near_lane_rank(frame):
    """Guard a short lateral return. Include large peripheral ranks."""
    for x, y, label in _ranked(frame, wide=True):
        h, w = label.shape
        if abs(x-frame.shape[1]//2)-w/2 < 780 or h >= 42 or y+14*h >= 860:
            return True
    return False


def any_rank(frame):
    # Inspect both peripheral regions as well before entering open ground.
    return next(_ranked(frame, wide=True), None) is not None


def _nameplates(frame):
    for x, _, label in _ranked(frame):
        yield x, label


def _rank_centers(frame, x, y, label):
    """Separate overlapping names by their smaller, independently spaced rank rows."""
    h, w = label.shape
    if w < 12*h:
        return [(x, False)]
    left = x-w//2
    # A second name at a different depth can leave its rank partially
    # outside the first name's subtitle band. Retry wide, unsplit groups
    # with a taller crop and bridge the spaces between subtitle words.
    group = False
    for start, end, join in ((1., 2., .36), (.90, 2.25, .70)):
        patch = frame[y+round(start*h):y+round(end*h), left:left+w]
        ink = _rank_ink(patch)
        if start < 1.:
            # Recover faded edges only around existing lettering, and
            # only after a wide ranked name has already been confirmed.
            warm = cv2.inRange(patch, (0, 140, 190), (95, 255, 255))
            span = 2*(h//3)+1
            ink |= warm & cv2.dilate(ink, np.ones((span, span), np.uint8))
        bands = cv2.dilate(ink, np.ones((2, max(4, round(h*join))), np.uint8))
        stats = cv2.connectedComponentsWithStats(bands)[2][1:]
        centers = sorted((int(left+i+width/2-.55*h), bool(width > 4*h))
                         for i, _, width, height, _ in stats
                         if width >= 1.8*h and .4*h <= height <= .95*h)
        group |= any(wide for _, wide in centers)
        if len(centers) >= 2 and all(b[0]-a[0] >= 2*h for a, b in zip(centers, centers[1:])):
            return centers
    return [(x, group)]


def _label_height(label):
    """Estimate a single line's height when several rank names touch."""
    h = label.shape[0]
    if h < 28:
        return h
    stats = cv2.connectedComponentsWithStats(label)[2][1:]
    heights = stats[:, cv2.CC_STAT_HEIGHT]
    letters = heights[heights > .35*h]
    # Two rows can also touch vertically. Only split when both baselines
    # have several independent, comparably sized glyphs.
    single = (heights > .35*h) & (heights < .59*h)
    top = heights[single & (stats[:, cv2.CC_STAT_TOP] < .18*h)]
    bottom = heights[single & (stats[:, cv2.CC_STAT_TOP] >= .32*h)]
    if min(len(top), len(bottom)) >= 5 and abs(np.median(top)-np.median(bottom)) <= 3:
        return int(max(top.max(), bottom.max())) + 3
    # Dilation adds two pixels to the ungrouped lettering. Keep the
    # original extent if tall glyphs plausibly belong to a nearer enemy.
    if len(letters) < 8 or np.percentile(letters, 75) >= .80*h:
        return h
    return min(h, int(np.ceil(np.percentile(letters, 80))) + 3)


def patrol_labels(frame, *, wide=False):
    """Keep OCR on the original label. Only avoidance uses the separate rank anchors."""
    for x, y, label in _ranked(frame, wide=wide):
        h, w = label.shape
        centers = _rank_centers(frame, x, y, label)
        height = _label_height(label)
        for center, group in centers:
            # For split names, mark the smaller subtitle instead of guessing
            # the full width of each overlapping name.
            if len(centers) == 1:
                vision.rank(frame, center, y+h-height, w, height, group)
            else:
                vision.rank(frame, center, y+h, (5 if group else 4)*h, height, group)
            yield center, y, label


def patrols(frame):
    """Read geometry without waiting for text recognition."""
    center = frame.shape[1] // 2
    # Conservative screen-space extent below a rank label. This is
    # only a near/far cue for a short step on visible paving. It never
    # certifies an open street or changes identification for pursuit.
    return tuple((x-center, mask.shape[0], y+14*mask.shape[0]) for x, y, mask in patrol_labels(frame)
                 if mask.shape[0] >= 21)


def distant_group(frame):
    """Detect merged distant ranks. This is never a target identification."""
    center = frame.shape[1]//2
    found = False
    for x, y, mask in _ranked(frame):
        h, w = mask.shape
        if abs(x-center) > w/2 + 470:
            continue
        if h > 31 or y+14*h >= 780:
            return False
        if w < 13*h:
            continue
        left = x-w//2
        rank = frame[y+h:y+2*h, left:left+w]
        ink = _rank_ink(rank)
        bands = cv2.dilate(ink, np.ones((2, 14), np.uint8))
        stats = cv2.connectedComponentsWithStats(bands)[2][1:]
        # Require separate rank lines below the merged text. One long
        # name, or an unreadable foreground mob, cannot clear this test.
        if sum(1 for _, _, width, height, _ in stats
               if 1.6*h <= width <= 4.5*h and .4*h <= height <= .9*h) >= 2:
            found = True
    return found


def _shape(mask):
    return cv2.resize(mask[1:-1, 10:-10], (120, 24), interpolation=cv2.INTER_AREA)


def _obstructed(plates, center, x, height):
    # Labels expand as creatures come closer. Test the swept corridor from
    # the avatar to the target, including patrols outside the forward cone.
    for other, mask in plates:
        h = mask.shape[0]
        if other == x and h == height:
            continue
        if h < max(20, height*.85):
            continue
        margin = min(380, 9*h)
        if min(center, x)-margin <= other <= max(center, x)+margin:
            return True
    return False


class StreetTracker:
    """A fresh OCR identification anchors a short visual track of one mob."""
    def __init__(self, enemy):
        self.enemy = enemy
        self.name = token(enemy.name)
        self.template = None
        self.matches = 0
        self.blocked = False
        self.close_patrol = False
        self.height = 0

    def _same(self, shape):
        return (self.template is not None
                and cv2.matchTemplate(shape, self.template, cv2.TM_CCOEFF_NORMED)[0, 0] >= .80)

    def confirm(self, frame, previous):
        """A second, independent frame must show the target and a clear path."""
        center = frame.shape[1] // 2
        plates = list(_nameplates(frame))
        candidates = [(x, mask) for x, mask in plates if abs(x-previous) <= 340
                      and .72*self.height <= mask.shape[0] <= self.height*1.4
                      and self._same(_shape(mask))]
        if len(candidates) != 1:
            return None
        x, mask = candidates[0]
        if not _obstructed(plates, center, x, mask.shape[0]):
            return x

    def locate(self, frame, previous=None):
        center = frame.shape[1]//2
        aim = previous if previous is not None else center
        plates = list(_nameplates(frame))
        self.blocked = self.close_patrol = False
        for x, mask in plates:
            h = mask.shape[0]
            if abs(x-center) < max(340, 12*h) and h >= 24:
                self.blocked = True
                self.close_patrol |= h >= 32

        def priority(pair):
            x, mask = pair
            return abs(x-aim) - (4 if previous is not None else 15)*mask.shape[0]

        for x, mask in sorted(plates, key=priority):
            h, w = mask.shape
            if not .39 < (w-20)/(h-2)/len(self.name) < 1.23:
                continue
            if _obstructed(plates, center, x, h):
                continue
            shape = _shape(mask)
            if (previous is not None and abs(x-previous) <= 360 and self.matches < 5
                    and .65*self.height <= h <= self.height*1.5 and self._same(shape)):
                self.matches += 1
            elif token(_text(mask, 2)) == self.name:
                self.template = shape
                self.matches = 0
            else:
                continue
            self.height = h
            self.blocked = self.close_patrol = False
            return x


@lru_cache(maxsize=4)
def _icon(name):
    return cv2.imread(str(TEMPLATES / (name + ".png")))


def _matches(frame, name, x, y):
    icon = _icon(name)
    if icon is None:
        return False
    h, w = icon.shape[:2]
    patch = frame[y-3:y+h+3, x-3:x+w+3]
    if patch.shape[0] < h or patch.shape[1] < w:
        return False
    return cv2.minMaxLoc(cv2.matchTemplate(patch, icon, cv2.TM_CCOEFF_NORMED))[1] > .92


def choosing(frame):
    return (_matches(frame, "pass", 1279, 857) and _matches(frame, "first_enemy", 145, 52)
            and _matches(frame, "first_player", 2624, 1334))


def same_card(reference, frame, x):
    """Check the chosen card again after slow OCR, before hovering enlarges it."""
    if not choosing(frame) or centers(reference) != centers(frame):
        return False
    card = np.s_[637:804, x-51:x+51]
    return cv2.absdiff(reference[card], frame[card]).mean() < 3


def hovered_card(reference, frame, x):
    """An enlarged card can cover Pass and the card counter while choosing."""
    if (x not in centers(reference) or not _matches(frame, "first_enemy", 145, 52)
            or not _matches(frame, "first_player", 2624, 1334)):
        return False
    # Match the exact art from the twice-verified hand at the pointer.
    art = reference[672:720, x-34:x+34]
    if max(cv2.meanStdDev(art)[1].ravel()) < 10:
        return False
    enlarged = frame[585:814, x-106:x+106]
    return any(cv2.matchTemplate(enlarged, cv2.resize(art, (w, round(w*48/68))),
                                 cv2.TM_CCOEFF_NORMED).max() > .90 for w in range(142, 166, 2))


def time_left(frame):
    timer = cv2.inRange(frame[435:549, 1630:1810], (0, 170, 200), (120, 255, 255))
    text = _text(timer, scale=2)
    return int(text) if re.fullmatch(r"[0-9]{1,2}", text) and int(text) <= 30 else 0


def _text(ink, scale=3, mode=7):
    page = cv2.resize(255-ink, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
    return recognize(cv2.copyMakeBorder(page, 20, 20, 20, 20, cv2.BORDER_CONSTANT, value=255), mode).strip()


def _letters(text):
    return re.sub("[^a-z]", "", text.lower())


def _hp(patch):
    red = cv2.inRange(patch, (0, 0, 145), (90, 90, 255))
    match = re.fullmatch(r"(\d+)/(\d+)", _text(red).replace(",", "").replace(" ", ""))
    if match:
        current, maximum = map(int, match.groups())
        if 0 < current <= maximum:
            return current, maximum


def _pips(frame, x, y, fire=False):
    # Only Fire has multi-pip hits in the initial catalog. Credit bonus
    # Fire pips only on a confirmed Fire panel. Count other pips once.
    total = 0
    for i in range(7):
        cx = x + 30*i
        patch = frame[y-11:y+12, cx-11:cx+12]
        blue, green, red = cv2.split(patch)
        if np.mean(patch.min(axis=2) > 190) > .3:
            total += 1
        elif (np.mean((green > 210) & (red > 235)) > .32 or
              np.mean((green < 135) & (red > 200) & (blue < 100)) > .45):
            total += 2 if fire else 1
        else:
            break
    return total


def world_health(frame):
    yellow = cv2.inRange(frame[1235:1304, 33:188], (0, 180, 210), (80, 255, 255))
    value = block_text(yellow).strip()
    if re.fullmatch(r"[1-9]\d{0,4}", value):
        return int(value)


def opponent_name(frame):
    label = _text(cv2.inRange(frame[34:69, 215:427], (0,)*3, (70,)*3))
    short = token(label)
    if not label.rstrip().endswith(("...", "…")):
        return short
    # The solo enemy stands on the first ring, centered above its marker.
    # Never accept a prefix alone or a bystander's name outside that slot.
    if len(short) < 7:
        return ""
    labels = [mask for x, mask in _nameplates(frame[:420])
              if abs(x-1215) <= 80 and mask.shape[0] >= 28]
    if len(labels) == 1:
        full = token(_text(labels[0], 2))
        if full.startswith(short) and len(full) > len(short):
            return full
    return ""


def opponent(frame, expected):
    if not expected or not _matches(frame, "first_enemy", 145, 52):
        return None
    second = _icon("second_enemy")
    if second is None or cv2.matchTemplate(frame[:780, :1200], second, cv2.TM_CCOEFF_NORMED).max() > .83:
        return None
    name = opponent_name(frame)
    hp = _hp(frame[69:103, 215:427])
    if name == token(expected.name) and hp and hp[1] == expected.health:
        return replace(expected, health=hp[0], pips=_pips(frame, 222, 14))


def centers(frame):
    """The red Cards counter and the remaining hand are centered as one row."""
    candidates = []
    for count in range(1, 8):
        x = round(frame.shape[1]/2 - 1 - 62.5*count)
        red = cv2.inRange(frame[630:810, x-57:x+57], (0, 0, 55), (74, 70, 205))
        yellow = cv2.inRange(frame[691:719, x-39:x+39], (0, 206, 206), (45, 255, 255))
        if cv2.countNonZero(red) > .68*red.size and cv2.countNonZero(yellow) > 190:
            candidates.append(tuple(x + i*125 for i in range(1, count+1)))
    return candidates[0] if len(candidates) == 1 else ()


def _name(readings):
    # Require agreement across two thresholds. Keep blank slots in place.
    matches = []
    for name in NAMES:
        key = _letters(name)
        scores = [SequenceMatcher(None, key, word).ratio() for word in readings]
        threshold = .78 if len(key) >= 7 else 1
        if sum(s >= threshold for s in scores) >= 2:
            matches.append(name)
    return matches[0] if len(matches) == 1 else None


def hand(frame, slots, pool=None):
    # Every threshold votes, even if the first two agree. Independent OCR
    # processes may finish out of order, but each page preserves slot order.
    def page_text(settings):
        cutoff, scale = settings
        labels = [cv2.inRange(frame[640:656, x-52:x+53], (cutoff,)*3, (255,)*3) for x in slots]
        page = np.vstack([np.pad(m, ((4, 4), (5, 5))) for m in labels])
        return _text(page, scale=scale, mode=6).splitlines()

    readings = [[] for _ in slots]
    thresholds = ((140, 5), (155, 5), (230, 5), (240, 5), (225, 3), (247, 3))
    for lines in (pool.map if pool else map)(page_text, thresholds):
        if len(lines) == len(slots):
            for slot, line in zip(readings, lines):
                slot.append(_letters(line.replace("$", "S")))
    return tuple(_name(words) for words in readings)


def enabled(frame, x):
    # Unavailable cards still have colored school badges and accuracy text.
    return np.mean(np.ptp(frame[665:729, x-30:x+30], axis=2) > 40) > .25


def identify(frame, slots, titles, images):
    """Back up tiny title OCR with a unique match from the verified deck."""
    names = []
    for x, title in zip(slots, titles):
        art = cv2.cvtColor(frame[656:747, x-48:x+49], cv2.COLOR_BGR2GRAY)
        matches = [name for name, patch in images.items()
                   if any(cv2.matchTemplate(art, cv2.resize(patch, (w, w)),
                                            cv2.TM_CCOEFF_NORMED).max() > .76
                          for w in (64, 62, 66, 56, 58))]
        if not matches:
            names.append(title)
        elif len(matches) == 1 and title in (None, matches[0]):
            names.append(matches[0])
        else:
            names.append(None)
    return tuple(names)


def read_turn(frame, images=None, *, previous=None, expected, pool=None):
    if not choosing(frame):
        return None
    slots = centers(frame)
    if not slots:
        return None
    panel = frame[1350:1381, 2698:2894]
    if pool:
        enemy_read = pool.submit(opponent, frame, expected)
        hp_read = pool.submit(_hp, panel)
    else:
        enemy = opponent(frame, expected)
        hp = _hp(panel)
        if not enemy or not hp:
            return None
    fire = cv2.inRange(frame[1365:1421, 2593:2649], (0, 0, 160), (64, 75, 255))
    pips = _pips(frame, 2705, 1405, cv2.countNonZero(fire) > .08*fire.size)
    # Reuse title OCR only for byte-identical cards in consecutive captures
    # of this turn. Always read HP, pips and enemy identity on the new frame.
    if (previous and previous[1].centers == slots
            and all(np.array_equal(frame[637:804, x-53:x+54],
                                   previous[0][637:804, x-53:x+54]) for x in slots)):
        names = previous[1].names
    else:
        titles = hand(frame, slots, pool)
        names = identify(frame, slots, titles, images) if images else titles
    if pool:
        enemy, hp = enemy_read.result(), hp_read.result()
        if not enemy or not hp:
            return None
    return Turn(hp[0], pips, enemy, slots, names, tuple(enabled(frame, x) for x in slots))


def highlighted(frame, x):
    """The selected card is outlined and the first enemy is highlighted pink."""
    if choosing(frame) or x not in centers(frame) or not enabled(frame, x):
        return False
    rim = frame[630:633, x-58:x+58]
    pink = cv2.inRange(frame[360:478, 1140:1310], (110, 0, 225), (255, 165, 255))
    return np.mean(rim.min(axis=2) > 200) >= .5 and cv2.countNonZero(pink) > .12*pink.size


def targeting(frame, x):
    if not highlighted(frame, x):
        return False
    prompt = cv2.inRange(frame[554:602, 1476:2016], (200,)*3, (255,)*3)
    return _letters(_text(prompt, scale=2)).endswith("selecttarget")
