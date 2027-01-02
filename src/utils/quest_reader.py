"""Quest Helper and quest journal recognition at 3440 × 1440, normal UI scale."""
from dataclasses import dataclass
from functools import lru_cache
import re
from typing import Optional

import cv2
import numpy as np

from src.utils.local_ocr import recognize


def _yellow(image):
    return cv2.inRange(image, (0, 170, 200), (120, 255, 255))


def _line(mask, mode=7):
    if cv2.countNonZero(mask) < 50:
        return ""
    ink = cv2.resize(mask, None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC)
    page = cv2.copyMakeBorder(255-ink, 14, 14, 14, 14, cv2.BORDER_CONSTANT, value=255)
    return " ".join(recognize(page, mode).split())


def _read(mask, mode=7):
    return re.sub("[^a-z0-9]", "", _line(mask, mode).lower())


def _star(patch):
    # A filled gold star has five tips and deep notches. Ignore the straight
    # trim and the much smaller lettering along the top of the quest card.
    contours, _ = cv2.findContours(_yellow(patch), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    for contour in contours:
        _, _, w, h = cv2.boundingRect(contour)
        if 29 <= w <= 73 and 29 <= h <= 73 and .75 <= w/h <= 1.3:
            hull = cv2.contourArea(cv2.convexHull(contour))
            corners = cv2.approxPolyDP(contour, .025 * cv2.arcLength(contour, True), True)
            if hull and 9 <= len(corners) <= 11 and .45 < cv2.contourArea(contour)/hull < .88:
                return True
    return False


@dataclass(frozen=True)
class Card:
    kind: str
    x: int
    y: int
    tracked: bool


def journal_open(frame):
    if frame.shape[:2] not in ((1440, 3439), (1440, 3440)):
        return False
    world = frame[180:220, 2060:2295]
    # A fresh wizard has no world filter. The five quest category counters
    # still appear on the left, even when every count is zero.
    if cv2.countNonZero(_yellow(world)) < 420 and not all(
            cv2.countNonZero(_yellow(frame[y-22:y+22, 1061:1105])) >= 100
            for y in (375, 490, 603, 717, 829)):
        return False
    tabs = frame[308:855, 985:1055]
    blue = cv2.inRange(tabs, (105, 35, 0), (255, 190, 100))
    # Water and yellow windows in the Commons can satisfy both color
    # counts. The journal tabs extend down to the last category.
    return cv2.countNonZero(blue) >= 4000 and cv2.countNonZero(blue[-105:]) >= 100


def journal(frame):
    """Read only the visible quest page. Never choose a random side quest."""
    if not journal_open(frame):
        return None
    cards = []
    for y in (275, 780):
        for x in (1410, 1990):
            title = frame[y-17:y+18, x-185:x+185]
            if cv2.countNonZero(cv2.inRange(title, (0, 0, 51), (70, 57, 161))) < 3000:
                continue
            marker = frame[y+36:y+83, x-178:x-131]
            tracked = (cv2.countNonZero(_yellow(marker)) > 155 and
                       cv2.countNonZero(cv2.inRange(marker, (90, 35, 0), (255, 190, 100))) > 180)
            kind = "other"
            if (_star(frame[y-69:y+22, x-275:x-186]) and
                    _star(frame[y-69:y+22, x+186:x+275])):
                kind = "main"
            elif x == 1410 and y == 275:
                # Quest Finder's green bullseye and large yellow exclamation.
                icon = frame[351:467, 1350:1465]
                if (cv2.countNonZero(_yellow(icon)) > 800 and
                        cv2.countNonZero(cv2.inRange(icon, (0, 80, 0), (115, 255, 90))) > 900):
                    kind = "finder"
            cards.append(Card(kind, x, y, tracked))
    main = [c for c in cards if c.kind == "main"]
    if len(main) == 1:
        return main[0]
    if len(cards) == 1 and cards[0].kind == "finder":
        return cards[0]
    return None


def _paper(patch):
    paper = cv2.inRange(patch, (50, 100, 140), (215, 242, 255))
    return cv2.countNonZero(paper) > .68 * paper.size


def prompt_open(frame):
    """The small interaction scroll lifts the entire Quest Helper by 251 px."""
    if not (_paper(frame[1140:1175, 1400:1980]) and _paper(frame[1195:1290, 1495:2010])):
        return False
    # The sidewalk beside the scroll can be the same color as parchment.
    # Look inside the prompt for a dark glyph on the silver X key instead.
    key = frame[1215:1246, 1650:1685]
    silver = cv2.inRange(cv2.cvtColor(key, cv2.COLOR_BGR2HSV), (0, 0, 135), (179, 45, 255))
    return cv2.countNonZero(silver) > silver.size * .4 and cv2.countNonZero(_black(key)) >= 80


def _black(patch):
    return cv2.inRange(patch, (0,)*3, (70,)*3)


def _friendly_regions(frame, *, wide=False):
    """Green label regions with client-relative bounds, including fragments."""
    half = 1600 if wide else 910
    mask = cv2.inRange(frame[:810, 1720-half:1720+half], (0, 206, 0), (90, 255, 110))
    grouped = cv2.dilate(mask, np.ones((3, 16), np.uint8))
    for x, y, w, h, _ in cv2.connectedComponentsWithStats(grouped)[2][1:]:
        offset = x+w//2-half
        if 48 < w < 810 and 12 < h < 65 and w > 2*h and abs(offset) < (1400 if wide else 620):
            yield x-half, y, mask[y:y+h, x:x+w]


def peripheral_speaker(frame, objective):
    """Allow a stationary look only toward a unique exact peripheral name."""
    matches = []
    for x, _, label in _friendly_regions(frame, wide=True):
        h, w = label.shape
        if h < 19 or w < 3*h:
            continue
        name = _read(label)
        if len(name) >= 5 and re.match("talkto" + name + r"(?:in|at|on|$)", objective):
            matches.append(x+w//2)
    if len(matches) == 1 and abs(matches[0]) >= 620:
        return matches[0]


def friendly_labels(frame):
    """Central green nameplates, excluding the HUD. No OCR while running."""
    for x, _, label in _friendly_regions(frame):
        h, w = label.shape
        if w > 70 and w > 3*h:
            yield x+w//2, label


def peripheral_marker(frame):
    """Recover only the side of a faded arrow when the tail blends into paving."""
    if not prompt_open(frame):
        return None
    patch = frame[889:1059, 1560:1880].astype(np.int16)
    inside, outside = _arrow_edges(4)
    diff = patch[inside]-patch[outside]
    gold = np.minimum(diff[:, :, :, 1], diff[:, :, :, 2])-diff[:, :, :, 0]
    support = np.clip(gold, 0, 30).mean(axis=2)/30
    best = support.mean(axis=1).argmax()
    angle = 2*best-180
    # Require both wings, both notches and at least one shaft edge.
    if (not 40 <= abs(angle) <= 115 or support[best].mean() < .53
            or support[best, [0, 1, 5, 6]].min() < .4
            or support[best, [2, 4]].max() < .75):
        return None
    matches = []
    for left, y, label in _friendly_regions(frame, wide=True):
        h, w = label.shape
        offset = left+w//2
        if (620 <= abs(offset) and offset*angle > 0 and w >= 4*h
                and _quest_badge(frame, offset, y, h)):
            matches.append(offset)
    return matches[0] if len(matches) == 1 else None


def _split_speaker(regions, objective):
    """Recover a centered steering hint behind another NPC, never an arrival."""
    matches = []
    for x, y, label in regions:
        h, w = label.shape
        if not -320 < x < 0:
            continue
        for right, top, tail in regions:
            height, width = tail.shape
            gap = right-x-w
            center = (x+right+width)//2
            if (not 0 < gap < 6*h or abs(center) > 130
                    or abs(y-top) > 4 or abs(h-height) > 4):
                continue
            # The two glyphs bordering the obstruction can be clipped.
            # Require at least four intact characters at each outer end.
            first, last = _read(label), _read(tail)
            if (min(len(first), len(last)) >= 4
                    and re.match("talkto" + first[:4] + "[a-z]{1,12}" + last[-4:]
                                 + r"(?:in|at|on|$)", objective)):
                matches.append(center)
    return matches[0] if len(matches) == 1 else None


def visible_speaker(frame, objective, *, nearby=False):
    """A steering hint only. Interaction still requires exact prompt OCR."""
    if not objective.startswith("talkto"):
        return False
    for offset, label in sorted(friendly_labels(frame), key=lambda item: abs(item[0]))[:3]:
        text = _read(label)
        # A quest badge can obscure the first few glyphs of the name.
        # Require a long intact ending before a location delimiter.
        if len(text) >= 5 and re.match("talkto" + text + r"(?:in|at|on|$)", objective):
            return True
        # At close range foreground scenery can split a label. Allow
        # a shorter intact suffix only near the center of the view.
        length = 7 if nearby and abs(offset) < 350 else 10
        if len(text) > length and re.match("talkto[a-z]{1,10}" + text[-length:] + r"(?:in|at|on|$)", objective):
            return True
    return False


def _quest_badge(frame, offset, y, h):
    if not 20 <= h <= 45 or y < 4*h:
        return False
    x = 1720+offset
    badge = frame[y-4*h:y, x-2*h:x+2*h]
    red = cv2.inRange(badge, (0, 0, 150), (75, 90, 255))
    return cv2.countNonZero(_yellow(badge)) >= h*h and cv2.countNonZero(red) >= .55*h*h


def centered_quest_marker(frame, objective):
    """Close-range steering evidence only, never a substitute for the talk scroll."""
    matches = 0
    for left, y, label in _friendly_regions(frame):
        h, w = label.shape
        offset = left+w//2
        if abs(offset) > 80 or not _quest_badge(frame, offset, y, h):
            continue
        name = _read(label)
        if len(name) >= 5 and objective.startswith("talkto"+name[:5]):
            matches += 1
    return matches == 1


def speaker_offset(frame, objective):
    """Use a unique steering hint only. The talk prompt must still match exactly."""
    offsets = []
    for offset, label in friendly_labels(frame):
        name = _read(label)
        if len(name) >= 5 and re.match("talkto" + name + r"(?:in|at|on|$)", objective):
            offsets.append(offset)
        elif (abs(offset) < 350 and len(name) > 7
              and re.match("talkto[a-z]{1,10}" + name[-7:] + r"(?:in|at|on|$)", objective)):
            offsets.append(offset)
    if not offsets and prompt_open(frame):
        return _split_speaker(list(_friendly_regions(frame)), objective)
    return offsets[0] if len(offsets) == 1 else None


def raised_distance(frame):
    """Single translucent digit over the robe, only for a raised talk scroll."""
    if not prompt_open(frame):
        return None
    patch = frame[955:988, 1665:1775, 1]
    contrast = cv2.morphologyEx(patch, cv2.MORPH_BLACKHAT, np.ones((9, 9), np.uint8))
    ink = cv2.inRange(contrast, 35, 255)
    # A second digit would have strokes outside the central glyph.
    if max(cv2.countNonZero(ink[:, start:start+12]) for start in (32, 65)) > 25:
        return None
    ink[:, :45] = ink[:, 62:] = 0
    # A diagonal robe edge can join the lower curve of the digit.
    # Preserve the right stroke and try the HUD's baseline first.
    trimmed = ink.copy()
    trimmed[:5] = trimmed[26:] = 0
    digits = _digits(trimmed) or _digits(ink)
    if not digits:
        # A high-contrast robe seam through the translucent arrow can
        # attach a narrow stroke above or below the single central digit.
        clean = cv2.inRange(contrast, 55, 255)
        clean[:, :45] = clean[:, 61:] = 0
        digits = _digits(cv2.morphologyEx(clean, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8)))
    if not digits:
        # The robe seam may extend a glyph below its baseline or split
        # its top bar. Keep the two-digit exclusion above and require
        # both OCR modes to agree after reconnecting a narrow break.
        clean = cv2.inRange(contrast, 40, 255)
        clean[:4] = clean[27:] = 0
        clean[:, :45] = clean[:, 62:] = 0
        digits = _digits(cv2.morphologyEx(clean, cv2.MORPH_CLOSE, np.ones((2, 3), np.uint8)))
    if digits and digits[1] == 1:
        text = _read(digits[0], 7)
        if len(text) == 1 and text in "123456789" and text == _read(digits[0], 8):
            return int(text)


def talk_hint(frame):
    """The passive X-to-talk hint, distinct from an open dialogue."""
    return (_read(_black(frame[1211:1266, 1825:2003])) == "totalk" and
            _read(_black(frame[1215:1246, 1650:1685])) == "x")


@lru_cache(maxsize=8)
def _prompt_text(ink, shape):
    return _read(np.frombuffer(ink, np.uint8).reshape(shape))


def prompt_title_ink(frame):
    return _black(frame[1140:1175, 1400:1980]).tobytes()


def unrelated_prompt(frame, objective):
    """Fast rejection only. Never establish arrival from a cached title."""
    name = _prompt_text(prompt_title_ink(frame), (35, 580))
    return len(name) >= 3 and not objective.startswith("talkto" + name)


def chest_prompt(frame):
    """A passive loot prompt, never permission to interact."""
    def text(patch):
        mask = _black(patch)
        return _prompt_text(mask.tobytes(), mask.shape)

    return (prompt_open(frame)
            and text(frame[1140:1175, 1400:1980]) == "woodenchest"
            and text(frame[1211:1266, 1825:2003]) == "toopen"
            and text(frame[1215:1246, 1650:1685]) == "x")


def other_talk_prompt(frame, objective):
    """A different, legible talk scroll can be passed in movement-only trials."""
    if not prompt_open(frame) or not objective.startswith("talkto"):
        return None
    name = _read(_black(frame[1140:1175, 1400:1980]))
    if (len(name) >= 6 and not objective.startswith("talkto" + name)
            and talk_hint(frame)):
        return name


def talk_target(frame, objective):
    if not prompt_open(frame) or not objective.startswith("talkto"):
        return None
    name = _read(_black(frame[1140:1175, 1400:1980]))
    if len(name) < 3 or not re.match("talkto" + name + r"(?:in|at|on|$)", objective):
        return None
    if talk_hint(frame):
        return name


def dialogue_open(frame):
    """Require the full scroll and a labeled action button before entering dialogue."""
    return (_paper(frame[1117:1175, 1280:2300]) and
            _paper(frame[1199:1368, 1314:2397]) and _paper(frame[1195:1290, 2100:2380]) and
            not prompt_open(frame) and
            any(cv2.countNonZero(button) >= 100 for button in _dialogue_buttons(frame)))


def _dialogue_buttons(frame):
    # The forward button may move when Back is also present.
    strip = frame[1385:1434, 1280:2410]
    red = cv2.inRange(strip, (0, 0, 70), (100, 70, 215))
    for x, _, w, h, area in cv2.connectedComponentsWithStats(red)[2][1:]:
        if 180 <= w <= 260 and h >= 32 and area >= 2500:
            yield _yellow(strip[:, x:x+w])


def dialogue_ink(frame):
    # Ignore the animated portrait and scene. Only the printed page and
    # action label should change between Space presses.
    if not dialogue_open(frame):
        return None
    body = _black(frame[1199:1368, 1314:2397])
    if cv2.countNonZero(body) < 100:
        return None
    buttons = list(_dialogue_buttons(frame))
    if not buttons:
        return None
    return np.concatenate([_black(frame[1117:1175, 1280:2300]).ravel(),
                           body.ravel(), *(b.ravel() for b in buttons)])


def dialogue_action(frame, speaker=None, cache=None):
    # Repeated More/Back buttons and speaker headings only need OCR once
    # per conversation. Never reuse the action decision or the page body.
    def label(mask):
        if cache is None:
            return _read(mask)
        key = mask.shape, mask.tobytes()
        if key in cache:
            return cache[key]
        value = _read(mask)
        if value and len(cache) < 24:
            cache[key] = value
        return value

    if not dialogue_open(frame):
        return None
    name = label(_black(frame[1117:1175, 1280:2300]))
    if len(name) < 3 or (speaker and name != speaker):
        return None
    actions = [label(button) for button in _dialogue_buttons(frame)]
    forward = [a for a in actions if a not in ("back", "previous")]
    if len(forward) == 1 and forward[0] in ("more", "next", "continue", "done", "finish", "complete", "accept"):
        return forward[0]


def caption(frame, *, raised=None):
    """Only the yellow Quest Helper line, above the XP bar."""
    # The carpet and other scenery can also be gold. Keep the centered line
    # of bright lettering and discard disconnected patches outside the words.
    if raised is None:
        raised = prompt_open(frame)
    offset = 251 if raised else 0
    return caption_mask(frame[1312-offset:1349-offset, 1080:2360])


def caption_mask(strip):
    ink = cv2.inRange(strip, (0, 225, 225), (50, 255, 255))
    grouped = cv2.dilate(ink, np.ones((5, 31), np.uint8))
    _, labels, stats, _ = cv2.connectedComponentsWithStats(grouped)
    for i, (x, y, w, h, _) in enumerate(stats[1:], 1):
        if x <= 640 < x+w and h >= 15:
            ink[labels != i] = 0
            return ink
    return np.zeros_like(ink)


def same_caption(reference, current):
    # Compare the location of the actual letters. An extra fleck of scenery
    # is not evidence that the objective text moved or disappeared.
    overlap = cv2.countNonZero(cv2.bitwise_and(reference, current))
    return overlap >= .91 * max(cv2.countNonZero(reference), cv2.countNonZero(current), 1)


def display_objective(mask):
    """Preserve spelling, word breaks and counts from the visible helper."""
    line = _line(mask)
    if 4 <= len(line) <= 150 and sum(c.isalpha() for c in line) >= 4:
        return line


def objective(mask):
    text = _read(mask)
    return text if sum(c.isalpha() for c in text) >= 4 else None


def sidewalk(frame):
    """Look for continuous pale paving between grass and a golden curb."""
    # Prefer the sidewalk already underfoot over one across the road.
    near = _pavement(frame[720:960, 80:3360], near=True)
    if near is not None and abs(near) <= 500:
        return near
    return _pavement(frame[520:720, 80:3360], near=False)


@dataclass(frozen=True)
class Edge:
    # Side is the outer wall/lawn, not the current steering correction.
    side: int
    offset: int
    underfoot: bool = False
    paved: bool = False
    continuous: bool = False
    lookahead: Optional[int] = None


@dataclass(frozen=True)
class Curb:
    side: int
    foot: int
    lookahead: int


def _curbs(frame):
    """Fit the border between gold curb and pale paving in perspective.

    Each scan line votes at most once for a candidate. A short patch,
    horizontal crossing or occlusion by the avatar can't define a lane.
    Coordinates are relative to the avatar at the original UI scale.
    """
    strip = cv2.resize(frame[570:1090, 80:3360], (410, 26), interpolation=cv2.INTER_AREA)
    hsv = cv2.cvtColor(strip, cv2.COLOR_BGR2HSV)
    gold = cv2.inRange(hsv, (13, 120, 90), (26, 255, 255))
    stone = cv2.inRange(hsv, (12, 26, 150), (25, 112, 255))
    for side in (-1, 1):
        # Read inside to outside on both sides. Require enough paving
        # beyond the curb, leaving space for the character to walk.
        rows, ends = np.nonzero(np.diff(np.pad(gold[:, ::side].astype(int),
                                               ((0, 0), (1, 1))), axis=1))
        starts, ends = ends[::2], ends[1::2]
        rows = rows[::2]
        sums = cv2.integral(stone[:, ::side], sdepth=cv2.CV_32S)
        sums = np.diff(sums, axis=0)
        span = 20 + rows
        coverage = sums[rows, np.minimum(410, ends+span)] - sums[rows, ends]
        ok = ((ends-starts >= 3) & (ends-starts <= 24) & (coverage > 140*span))
        y = 580 + rows[ok]*20
        if len(y) < 10 or len(y) > 100:
            continue
        x = (ends[ok]-205)*8*side
        # Fit hypotheses from separated near and far samples. Exclude
        # slopes that would be a path crossing the wizard's direction.
        a, b = np.nonzero(y[None, :]-y[:, None] >= 240)
        slopes = (x[b]-x[a])/(y[b]-y[a])
        good = np.abs(slopes) <= 2
        if not good.any():
            continue
        a, slopes = a[good], slopes[good]
        errors = np.abs(x[:, None]-x[a] - (y[:, None]-y[a])*slopes)
        support = np.zeros((26, len(a)))
        np.maximum.at(support, rows[ok], np.maximum(0, 1-errors/72))
        best = np.argmax(support.sum(axis=0))
        keep = errors[:, best] < 55
        if len(np.unique(y[keep])) < 10:
            continue
        # A roughly half-width inset grows toward the feet as the path
        # widens in the image. Steer for the lane ahead, not the feet.
        far = near = np.polyfit(y[keep], x[keep], 1)
        if y[keep].max() < 950 or y[keep].min() > 730:
            # A corner needs two segments. They must meet within a
            # curb width and cover the missing end of the visible path.
            missing_near = y[keep].max() < 950
            joint = y[keep].max() if missing_near else y[keep].min()
            beyond = y > joint if missing_near else y < joint
            anchor = np.polyval(far, joint)
            distal = beyond & (abs(y-joint) >= 100)
            branches = (x[distal]-anchor)/(y[distal]-joint)
            branches = branches[abs(branches) <= 2]
            if not len(branches):
                continue
            residual = np.abs(x[:, None]-anchor - (y[:, None]-joint)*branches)
            second = np.argmax((residual[beyond] < 55).sum(axis=0))
            other = beyond & (residual[:, second] < 55)
            if (len(np.unique(y[other])) < 6 or np.min(abs(y[other]-joint)) > 50
                    or min(y[keep | other]) > 730 or max(y[keep | other]) < 950):
                continue
            segment = np.polyfit(y[other], x[other], 1)
            if abs(np.polyval(segment, joint)-np.polyval(far, joint)) > 65:
                continue
            if missing_near:
                near = segment
            else:
                far = segment
        foot = round(np.polyval(near, 1030) + side*350)
        lookahead = round(np.polyval(far, 660) + side*180)
        yield Curb(side, foot, lookahead)


def flank(frame):
    """A full curb outside the tracking range is a turn cue only."""
    candidates = [c for c in _curbs(frame)
                  if 820 < c.side*c.foot < 1800 and c.side*c.lookahead > 560]
    if candidates:
        return min(candidates, key=lambda c: abs(c.foot)).lookahead


def road_edges(frame):
    """Examine both sides separately. Keep the physical side through bends."""
    near = _paving(frame[720:960, 80:3360], near=True)
    feet = _paving(frame[960:1090, 80:3360], near=True)
    far = _paving(frame[520:720, 80:3360], near=False)
    curves = {c.side: c for c in _curbs(frame)}
    edges = []
    for side in (-1, 1):
        foot = feet.get(side)
        here = foot is not None and abs(foot) <= 210
        ahead = near.get(side, far.get(side))
        curb = curves.get(side)
        if curb and (abs(curb.foot) <= 820 or side in near):
            # Prefer the line over the median patch only when both are on
            # the same path. A lawn or wall can hide the edge of the strip.
            middle = round((curb.foot + curb.lookahead)/2)
            if side not in near or abs(near[side]-middle) <= 320:
                connected = abs(curb.foot) <= 740 and abs(curb.lookahead) <= 740
                edges.append(Edge(side, middle, abs(curb.foot) <= 300,
                                  True, connected, curb.lookahead))
                continue
        if ahead is not None and (not here or abs(ahead-foot) <= 500):
            # Follow a curb beside the wizard through a bend even when
            # the center of the paving isn't underneath the avatar yet.
            connected = (side in near and foot is not None and abs(foot) <= 740
                         and abs(ahead-foot) <= 320 and abs(ahead) <= 740)
            edges.append(Edge(side, ahead, here, True, connected))
        elif here:
            edges.append(Edge(side, foot, True, True))
    if not any(e.underfoot for e in edges):
        edges.extend(e for e in _boundaries(frame) if not any(p.side == e.side for p in edges))
    return edges


def travel_edge(frame):
    edges = road_edges(frame)
    if edges:
        return min(edges, key=lambda e: (not e.underfoot, abs(e.offset))).offset


def _boundaries(frame):
    # The horizon, HUD and avatar can all produce long spurious lines.
    # Look only beside the wizard, in the lower half of the visible ground.
    patch = cv2.resize(frame[560:1080, 80:3360], (820, 130), interpolation=cv2.INTER_AREA)
    smooth = cv2.GaussianBlur(patch, (5, 5), 1)
    lines = cv2.HoughLinesP(cv2.Canny(smooth, 22, 50), 1, np.pi/180, 30,
                            minLineLength=47, maxLineGap=14)
    if lines is None:
        return []
    candidates = []
    for x, y, a, b in lines[:, 0]:
        if abs(b-y) < 78:
            continue
        slope = (a-x)/(b-y)
        middle = x + (65-y)*slope - 410
        side = 1 if middle > 0 else -1
        if not 55 <= abs(middle) <= 355 or not -.15 <= slope*side <= 1.7:
            continue
        rows = np.arange(min(y, b), max(y, b))
        cols = np.rint(x + (rows-y)*slope).astype(int)
        if np.min((cols-410)*side) < 35 or cols.min() < 26 or cols.max() >= 794:
            continue
        # Require two distinct surfaces along most of the line. A narrow
        # painted stripe or a single object doesn't establish a road edge.
        inside = smooth[rows, cols-20*side].astype(float)
        outside = smooth[rows, cols+20*side].astype(float)
        contrast = np.median(outside-inside, axis=0)
        if (np.linalg.norm(contrast) < 48 or
                np.mean(np.linalg.norm(outside-inside-contrast, axis=1) < 48) < .7):
            continue
        # Stay inside an unfamiliar boundary, with room for the avatar.
        # A recognized gold curb with pale paving has its path outside.
        blue, green, red = np.median(inside, axis=0)
        paving = red > green > blue and green-blue > 55 and contrast[0] > 45
        aim = middle + (42 if paving else -55)*side
        candidates.append(Edge(side, round(4*aim), paved=bool(paving)))
    return candidates


def inside_curb(frame):
    """Signed turn toward the sidewalk tangent when facing into the road."""
    view = cv2.resize(frame[650:1210, 120:3320], (800, 140), interpolation=cv2.INTER_AREA)
    hsv = cv2.cvtColor(view, cv2.COLOR_BGR2HSV)
    gold = cv2.inRange(hsv, (17, 115, 100), (25, 255, 255))
    stone = cv2.inRange(hsv, (10, 18, 128), (29, 115, 255))
    lines = cv2.HoughLinesP(cv2.Canny(gold, 40, 90), 1, np.pi/360, 45,
                            minLineLength=85, maxLineGap=14)
    if lines is None:
        return
    fits = []
    for x, y, a, b in lines[:, 0]:
        if a-x < 85 or abs(b-y) > .9*(a-x) or min(y,b) < 7 or max(y,b) > 116:
            continue
        slope = (b-y)/(a-x)
        center = y + (400-x)*slope
        if not 20 <= center <= 158:
            continue
        cols = np.arange(x, a)
        rows = np.rint(y+(cols-x)*slope).astype(int)
        above = gold[rows[:, None]-np.arange(1, 7), cols[:, None]]
        below = stone[rows[:, None]+np.arange(4, 22), cols[:, None]]
        if above.mean() > 155 and below.mean() > 182:
            fits.append((a-x, slope))
    if fits:
        slope = max(fits)[1]
        return (-1 if slope > 0 else 1)*round(np.degrees(np.arctan2(.55, abs(slope))))


def crossing(frame):
    """Locate a curb seen head-on when the wizard is in the street."""
    if inside_curb(frame) is not None:
        return
    view = cv2.resize(frame[420:1180, 120:3320], (800, 190), interpolation=cv2.INTER_AREA)
    hsv = cv2.cvtColor(view, cv2.COLOR_BGR2HSV)
    gold = cv2.inRange(hsv, (17, 120, 110), (24, 255, 255))
    stone = cv2.inRange(hsv, (9, 15, 122), (30, 114, 255))
    # Look along long, shallow gold lines with pale paving above the
    # top lip. Reject gold medallions, lettering and isolated stripes.
    lines = cv2.HoughLinesP(cv2.Canny(gold, 40, 90), 1, np.pi/360, 50,
                            minLineLength=85, maxLineGap=12)
    if lines is None:
        return
    choices = []
    for x, y, a, b in lines[:, 0]:
        if a-x < 85 or abs(b-y) > .42*(a-x) or min(y,b) < 9 or max(y,b) >= 184:
            continue
        cols = np.arange(x, a)
        rows = np.rint(y+(cols-x)*(b-y)/(a-x)).astype(int)
        above = stone[rows[:, None]-np.arange(1, 7), cols[:, None]]
        below = gold[rows[:, None]+np.arange(1, 5), cols[:, None]]
        if below.mean() < 150 or above.mean() < 95:
            continue
        # Aim inside the nearest part of the segment. A long curb can
        # extend off one side of the view even when already centered.
        aim = int(max(x+40, min(400, a-40))*4 - 1600)
        depth = int(420+2*(y+b))
        choices.append((depth + min(160, a-x) - abs(aim)*.1, aim, depth))
    if choices:
        _, aim, depth = max(choices)
        return aim, depth


def paving_at_feet(frame):
    """Verify both visible flanks of the feet after crossing a gold curb."""
    for x in (1500, 1810):
        patch = frame[972:1100, x:x+130]
        stone = cv2.inRange(cv2.cvtColor(patch, cv2.COLOR_BGR2HSV),
                            (9, 15, 122), (30, 114, 255))
        # Pale cobblestones have similar hue but many high-contrast
        # joints. Sidewalk slabs have broad, smooth interiors.
        if (cv2.countNonZero(stone) < .72*stone.size
                or cv2.Canny(patch, 40, 80).mean() > 8):
            return False
    return True


def sidewalk_underfoot(frame, offset):
    """Verify a centered strip continues beneath us, not just across the road."""
    feet = _pavement(frame[960:1090, 80:3360], near=True)
    return feet is not None and abs(feet) <= 200 and abs(feet - offset) <= 160


def _pavement(patch, *, near):
    return min(_paving(patch, near=near).values(), key=abs, default=None)


def _paving(patch, *, near):
    strip = cv2.resize(patch, (410, 25), interpolation=cv2.INTER_AREA)
    hsv = cv2.cvtColor(strip, cv2.COLOR_BGR2HSV)
    grass = cv2.inRange(hsv, (32, 80, 70), (65, 255, 255))
    stone = cv2.inRange(hsv, (12, 26, 150), (25, 112, 255))
    curb = cv2.inRange(hsv, (13, 120, 90), (26, 255, 255))
    if near:
        # The centered wizard can wear green. A robe isn't the lawn beyond
        # the paving. Exclude only that silhouette from the grass evidence.
        center = grass.shape[1] // 2
        grass[:, center-14:center+14] = 0
    candidates = {}
    for direction in (1, -1):
        centers = []
        for y in range(2, 24, 2):
            lawn, paving, edge = (m[y-1:y+2, ::direction] for m in (grass, stone, curb))
            # The wizard can hide the middle of the nearer strip. Require
            # a wider paved span and more agreeing rows in that case.
            width = 62 if near else 18
            for x in np.flatnonzero(edge.mean(axis=0) > 150):
                if x < width or x+5 >= edge.shape[1] or edge[:, x:x+5].mean() < 130:
                    continue
                if paving[:, x-width:x].mean() < (82 if near else 175):
                    continue
                # Find the outer boundary. Occlusion by the wizard or an
                # intersection should give control back to the quest arrow.
                starts = np.flatnonzero(lawn[:, :x-18].mean(axis=0) > 150)
                if (len(starts) and (50 if near else 20) <= x-starts[-1] <= (135 if near else 110)
                        and paving[:, starts[-1]+1:x].mean() > (105 if near else 155)):
                    centers.append((int(starts[-1])+int(x))//2)
                    break
        if len(centers) >= (5 if near else 4) and max(centers)-min(centers) < 90:
            candidates[-direction] = (int(np.median(centers))-205)*8*direction
    return candidates


def heading(frame, *, dim=False, raised=None):
    """Clockwise degrees from straight ahead, or None for a partial/hidden arrow."""
    if raised is None:
        raised = prompt_open(frame)
    offset = 251 if raised else 0
    patch = frame[1140-offset:1310-offset, 1560:1880]
    if patch.shape[:2] != (170, 320):
        return None
    angle = _outline(_yellow(patch))
    if angle is None:
        # Gold scenery can attach to the arrow head. Isolate the
        # brightest face and still require the complete silhouette.
        angle = _outline(cv2.inRange(patch, (0, 210, 230), (75, 255, 255)))
    if angle is not None:
        return angle
    # Near the target the arrow becomes translucent. Cut the mask at sharp
    # color transitions so the carpet underneath cannot join its outline.
    gradient = cv2.morphologyEx(patch, cv2.MORPH_GRADIENT, np.ones((3, 3), np.uint8))
    faded = cv2.inRange(patch, (0, 98, 126), (155, 255, 255))
    faded[gradient.max(axis=2) >= 30] = 0
    angle = _outline(faded)
    if angle is None:
        angle = _faded_heading(patch, raised=raised)
    if angle is None and dim:
        # Against the Hatchery's dark floor even the face can fall below
        # 90 green. Require the complete arrow in relative yellow contrast.
        blue, green, red = cv2.split(patch.astype(np.int16))
        gold = (np.minimum(green, red) - blue > 22) & (np.abs(green - red) < 15)
        angle = _outline(np.uint8(gold) * 255)
    if angle is None and raised:
        # Translucent wings over a robe can put the narrow sample pair
        # on the same side of the edge. Retry across a wider band, with
        # the same shape, contrast and color requirements for any scroll.
        # The raised arrow can also be narrower and taller. On sideways
        # headings the tail then misses the normal outline by 20+ pixels.
        # Reproject the whole silhouette, retaining the edge and color tests.
        for radius, scale in ((6, 1.), (8, 1.), (5, .84), (5, .92)):
            angle = _faded_heading(patch, raised=True, radius=radius, scale=scale)
            if angle is not None:
                return angle
    if angle is None:
        angle = _translucent_heading(patch, raised)
    if angle is None and raised:
        # At interaction range the robe shows through the arrow. The two
        # horizontal shadow edges under its wings still identify straight ahead.
        green = frame[951:967, :, 1].astype(np.int16)
        if all(np.max(np.median(green[:-4, x:x+24] - green[4:, x:x+24], axis=1)) > 22
               for x in (1656, 1757)):
            return 0.
    return angle


@lru_cache(maxsize=10)
def _arrow_edges(radius=4, scale=1.):
    """Precompute paired samples just inside and outside each projected edge."""
    # Rotate the seven vertices in the plane of the HUD arrow before applying
    # perspective. The end closest to the camera is wider than the far end.
    angles = np.radians(np.arange(-180, 180, 2))[:, None]
    x, y = np.array([(0, 100), (76, 24), (37, 24), (48, -120),
                     (-48, -120), (-37, 24), (-76, 24)]).T
    right = x*np.cos(angles) + y*np.sin(angles)
    ahead = y*np.cos(angles) - x*np.sin(angles)
    slope = .47 if scale == 1. else .52
    projected = np.stack((scale*right, -slope*ahead), axis=-1)
    points = projected / (1 + .00155*ahead[..., None]) + (160, 80)
    edges = np.roll(points, -1, axis=1) - points
    inward = np.stack((-edges[..., 1], edges[..., 0]), axis=-1)
    inward /= np.linalg.norm(edges, axis=-1, keepdims=True)
    # Skip corners where a sample may land on the neighboring edge.
    samples = points[:, :, None, :] + edges[:, :, None, :] * np.linspace(.12, .88, 13)[:, None]

    def indices(offset):
        positions = np.rint(samples + offset*inward[:, :, None, :]).astype(np.intp)
        return positions[..., 1], positions[..., 0]

    return indices(radius), indices(-radius)


def _faded_heading(patch, *, raised=False, radius=4, scale=1.):
    # A gold stripe can join the arrow to the floor or split it in two.
    # Score contrast across the expected edges instead of requiring a single
    # connected region. Cap each sample so one bright stripe cannot dominate.
    inside, outside = _arrow_edges(radius, scale)
    green = patch[:, :, 1].astype(np.int16)
    contrast = green[inside] - green[outside]
    support = np.clip(contrast, 0, 36).mean(axis=2) / 36
    scores = support.mean(axis=1)
    best = scores.argmax()
    if scores[best] < .74:
        # On bright tile a translucent arrow can have very little green
        # contrast. Require an independent yellow edge at the same angle.
        gold = green - patch[:, :, 0].astype(np.int16)
        chroma = np.clip(gold[inside] - gold[outside], 0, 30).mean(axis=2) / 30
        color_best = chroma.mean(axis=1).argmax()
        if (scores[best] < .55 or abs((color_best-best+90) % 180-90) > 2 or
                np.count_nonzero(support[best] > .35) < 6):
            return None
        support, best = chroma, color_best
        scores = support.mean(axis=1)
    if scores[best] < .74 or np.count_nonzero(support[best] > .35) < 6:
        return None
    face = patch[inside[0][best], inside[1][best]]
    yellow = cv2.inRange(face, (0, 90, 124), (160, 255, 255))
    if cv2.countNonZero(yellow) < .7 * yellow.size:
        # At a talk prompt the robe shows through even a complete
        # silhouette. Require relative gold on the same supported edges.
        blue, green, red = cv2.split(face.astype(np.int16))
        if not raised or np.mean(np.minimum(green, red)-blue > 40) < .80:
            return None
    return float(2*best - 180)


def _translucent_heading(patch, raised):
    """Read faint faces against colored scenery in either tracker slot."""
    # The gold face boosts red more than green on grass, and both less
    # on stone. Test the change in yellow across the outline instead of
    # thresholding the absolute brightness of the face. The HUD bobs a
    # few pixels independently of the fixed distance label.
    blue, green, red = cv2.split(patch.astype(np.int16))
    gold = np.minimum(green, red) - blue
    best_score, angle = .76, None
    for scale in ((1., .84, .92) if raised else (1.,)):
        (iy, ix), (oy, ox) = _arrow_edges(7, scale)
        for shift in (0, 4, -4):
            inside = gold[iy+shift, ix]
            support = np.clip(inside - gold[np.minimum(oy+shift, len(gold)-1), ox], 0, 18).mean(axis=2)/18
            scores = support.mean(axis=1)
            best = scores.argmax()
            if (scores[best] > best_score and np.count_nonzero(support[best] > .45) >= 6
                    and np.mean(inside[best] > 20) >= .8):
                # Several adjacent headings can put every sample on the
                # correct side. Center that plateau even across +/-180.
                best_score = scores[best]
                shifts = np.arange(-5, 6)
                ties = shifts[scores[(best+shifts) % len(scores)] >= best_score-.045]
                angle = float(2*((best+ties.mean()) % len(scores))-180)
    return angle


def _outline(face):
    contours, _ = cv2.findContours(face, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    for contour in contours:
        if not 5500 <= cv2.contourArea(contour) <= 12500:
            continue
        # The inside corners separate the triangular head from the shaft.
        # Read the silhouette only, ignoring holes from the distance digits.
        poly = cv2.approxPolyDP(contour, 5, True)
        if len(poly) != 7:
            continue
        inside = sorted(set(range(7)) - set(cv2.convexHull(poly, returnPoints=False).ravel()))
        if len(inside) != 2:
            continue
        i, j = inside
        if j-i == 4:
            i, j = j, i+7
        if j-i != 3:
            continue
        # Undo the foreshortening of the tilted HUD plane before measuring yaw.
        points = np.roll(poly[:, 0].astype(float), 2-i, axis=0) - (160, 80)
        points = points * (1, 2.15) / (1 + .003 * points[:, 1:])
        tip = points[0]
        tail = points[3:5].mean(axis=0)
        axis = tip-tail
        length = np.linalg.norm(axis)
        if not 175 < length < 265 or np.linalg.norm((tip+tail)/2) > 30:
            continue
        # Both wings must extend beyond the neck on opposite sides.
        across = points @ np.array([-axis[1], axis[0]]) / length
        if (across[1]*across[6] >= 0 or
                any(abs(across[w]) < abs(across[n])+15 for w, n in ((1, 2), (6, 5)))):
            continue
        return float(np.degrees(np.arctan2(axis[0], -axis[1])))


def distance_ink(frame):
    """Exact silhouette for stationary, unobscured quest distance reads."""
    patch = frame[1206:1239, 1665:1775]
    if patch.size and patch[:, :, 1].mean() > 140:
        digits = _digits(cv2.inRange(patch, (0,)*3, (65,)*3))
        if digits:
            ink, count = digits
            return count, ink.shape, ink.tobytes()


def distance(frame, *, raised=None):
    """Read the fixed black label. Never accept a collapsed 11 as a single 1."""
    if raised is None:
        raised = prompt_open(frame)
    offset = 251 if raised else 0
    patch = frame[1206-offset:1239-offset, 1665:1775]
    # At zone gates the label can fade even with three digits left.
    # Recover the full centered number before thresholding can isolate
    # just the middle digit against the cobblestones.
    if not offset and patch[:, :, 1].max() < 250 and heading(frame, raised=raised) is not None:
        contrast = cv2.morphologyEx(patch[:, :, 1], cv2.MORPH_BLACKHAT, np.ones((11, 11), np.uint8))
        digits = _digits(cv2.inRange(contrast, 36, 255))
        if digits and digits[1] == 3:
            text = _read(digits[0], 7)
            if text.isdecimal() and len(text) == digits[1] and text == _read(digits[0], 8):
                return int(text)
    # The digits fade along with the arrow. Ignore shadows entering the crop.
    for ceiling in ((65, 65, 65), (95, 100, 142), (95, 95, 95)):
        digits = _digits(cv2.inRange(patch, (0,)*3, ceiling))
        if digits is None:
            continue
        mask, count = digits
        for mode in (7, 8):
            text = _read(mask, mode)
            if text.isdecimal() and len(text) == count:
                return int(text)
        # A rejected glyph count cannot be retried as a single digit.
        return None
    # On a fading arrow the ground shows through the black digits.
    # Recover local dark strokes only with a recognizable arrow and
    # two agreeing single-digit reads. Never infer a missing distance.
    if heading(frame, raised=raised) is not None:
        contrast = cv2.morphologyEx(patch[:, :, 1], cv2.MORPH_BLACKHAT, np.ones((9, 9), np.uint8))
        digits = _digits(cv2.inRange(contrast, 40, 255))
        if digits and digits[1] == 1:
            text = _read(digits[0], 7)
            if len(text) == 1 and text in "123456" and text == _read(digits[0], 8):
                return int(text)
        if raised and digits is None:
            # Dark folds in the robe can join the digit vertically. Recover
            # loss of yellow saturation across the complete label, keeping
            # the same single-glyph geometry and two independent OCR reads.
            blue, green, red = cv2.split(patch)
            chroma = cv2.subtract(cv2.min(green, red), blue)
            kernel = np.ones((9, 9), np.uint8)
            dark = cv2.morphologyEx(chroma, cv2.MORPH_BLACKHAT, kernel)
            ink = cv2.inRange(dark, 30, 255)
            ink = cv2.morphologyEx(ink, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))
            digits = _digits(ink)
            if digits and digits[1] == 1:
                text = _read(digits[0], 7)
                if len(text) == 1 and text in "123456789" and text == _read(digits[0], 8):
                    return int(text)
    return None


def _digits(ink):
    _, labels, stats, _ = cv2.connectedComponentsWithStats(ink)
    digits = []
    count = 0
    for i, (x, y, w, h, _) in enumerate(stats[1:], 1):
        if not (0 < x and x+w < ink.shape[1] and 16 <= h <= 24 and abs(y+h/2-16) <= 3):
            continue
        if 4 <= w <= 22:
            count += 1
        elif 27 <= w <= 36:
            # Some pairs (e.g. 48) touch at a serif. Require a thin join
            # near the middle AND two OCR digits for the full component.
            middle = labels[y:y+h, x+w//2-3:x+w//2+4]
            if np.count_nonzero(middle == i, axis=0).min() > 3:
                return None
            count += 2
        else:
            continue
        digits.append(i)
    if not 1 <= count <= 5:
        return None
    mask = np.isin(labels, digits).astype(np.uint8)*255
    x, y, w, h = cv2.boundingRect(mask)
    if abs(x + w/2 - 55) > 5:
        return None
    return mask[y:y+h, x:x+w], count
