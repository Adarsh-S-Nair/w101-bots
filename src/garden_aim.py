"""Read-only visual measurements for the Red Barn Farm wooden platform."""

from dataclasses import dataclass

import cv2
import numpy as np


@dataclass
class Bed:
    outline: np.ndarray
    center: tuple
    width: int
    height: int
    estimated: bool = False


def _exclude_banners(hsv, colors, size):
    """Remove gold-framed HUD strips from the plant mask before blurring it."""
    top = hsv[:hsv.shape[0]//5]
    gold = cv2.inRange(top, (11, 80, 110), (36, 255, 255))
    # Bridge small gaps from antialiasing, then keep long horizontal rules.
    gold = cv2.morphologyEx(gold, cv2.MORPH_CLOSE, np.ones((1, size//4 | 1), np.uint8))
    rules = cv2.morphologyEx(gold, cv2.MORPH_OPEN, np.ones((1, 6*size+1), np.uint8))
    bars = cv2.connectedComponentsWithStats(rules)[2][1:]
    count = 0
    for x, y, width, height, _ in bars:
        if height > size:
            continue
        for bx, by, bw, bh, _ in bars:
            gap = by - y
            if bh > size or not 3*gap < width < 12*gap:
                continue
            # Scenery can extend one end of either gold rule after a turn.
            # Use only the shared span, never the protruding scenery.
            left, right = max(x, bx), min(x+width, bx+bw)
            overlap = right-left
            if overlap < .9*min(width, bw) or overlap < .65*max(width, bw):
                continue
            # A banner has a blue/purple panel between matching borders.
            # Never drop a whole top band or relax the bed's edge checks.
            panel = top[y:by, left:right]
            blue = cv2.inRange(panel, (105, 60, 40), (136, 255, 255))
            if np.count_nonzero(blue) < .2*blue.size:
                continue
            colors[y:by+bh, left:right] = 0
            count += 1
            break
    return count


def _rim_edge(rim, direction, size, *, top_margin=0):
    """Measure the outer edge of a supported patch of soil beside the planks."""
    # Slicing the search band can leave a single pixel of a distant object.
    # Apply the area and depth checks to each patch before choosing an edge.
    _, labels, stats, _ = cv2.connectedComponentsWithStats(rim.astype(np.uint8))
    edges = []
    for i, (x, y, width, height, area) in enumerate(stats[1:], 1):
        if area < size*size or height < size or y+height < top_margin+size:
            continue
        depth = min(width, size)
        start = x if direction < 0 else x + width - depth
        strip = labels[:, start:start+depth] == i
        if np.count_nonzero(strip.any(axis=1)) >= size:
            edge = int(x if direction < 0 else x + width - 1)
            edges.append((area, edge))
    if not edges:
        return None
    # A brown prop can pass the minimum checks outside the actual soil.
    # Prefer the largest continuous patch, breaking ties toward the outside.
    return max(edges, key=lambda item: (item[0], direction*item[1]))[1]


def _fit_front_rim(soil, planks, size, cx, bottom, spread, radius, depth):
    """Fit the projected bed to soil bordering the deck on both sides of the wizard."""
    # The outer steps give a first estimate. The couches can overhang one
    # side, and their moving lower edge is not the front edge of the soil.
    top = max(0, bottom-depth)
    end = min(len(soil)-size, bottom+round(.06*spread))
    half = round(.49*spread)
    cols = slice(cx-half, cx+half+1)
    border = ((soil[top:end, cols] != 0) & (soil[top+1:end+1, cols] == 0)
              & planks[top+size:end+size, cols])
    # Use one observation per column. Exclude the wizard and fence in the middle.
    columns = np.flatnonzero(border.any(axis=0))
    columns = columns[np.abs(columns-half) > .11*spread]
    if not columns.size:
        return None
    rows = end-1 - border[::-1, columns].argmax(axis=0)
    x, y = (columns-half)/spread, (rows-bottom)/spread
    sides = (x < 0, x > 0)
    relief = []
    for side in sides:
        if np.count_nonzero(side) < .15*spread:
            return None
        low, high = np.percentile(y[side], (5, 95))
        relief.append(high-low)
    # One side may be partly obscured, but two flat ledges cannot constrain a curve.
    if min(relief) < .2*depth/spread or max(relief) < .4*depth/spread:
        return None

    # Translate the existing projected ellipse in units of bed width.
    # Robust least squares downweights stray props and individual plot steps.
    # The measured side rims anchor the horizontal fit against perspective skew.
    r, d = radius/spread, depth/spread
    dx = dy = 0.
    anchor = .035*spread
    for _ in range(5):
        u = (x-dx)/r
        v = np.sqrt(np.maximum(.01, 1-u*u))
        residual = y - (dy + d*(v-1))
        weights = 1 / (1 + (residual/.02)**2)
        jacobian = np.stack((d*u/(r*v), np.ones_like(x)))
        normal = (jacobian*weights) @ jacobian.T
        normal[0, 0] += anchor
        delta = np.linalg.solve(normal, jacobian @ (weights*residual) - [anchor*dx, 0])
        dx, dy = dx+delta[0], dy+delta[1]
        if max(abs(dx), abs(dy)) > .04:
            return None
    predicted = dy + d*(np.sqrt(np.maximum(0, 1-((x-dx)/r)**2))-1)
    inliers = np.abs(y-predicted) < .025
    if any(np.mean(inliers[side]) < .6 for side in sides):
        return None
    return round(float(dx)*spread), round(float(dy)*spread)


def _upholstery(hsv):
    return cv2.inRange(hsv, (105, 70, 50), (123, 210, 180))


def _covered_bed(hsv, soil, size, diagnostics=None):
    """Mature Couch Potatoes obscure the soil except for the front and side rims."""
    h, w = soil.shape
    blue = _upholstery(hsv)
    hair = cv2.inRange(hsv, (0, 175, 65), (10, 255, 245))
    span = 3 * size
    colors = blue | hair
    banners = _exclude_banners(hsv, colors, size)
    if diagnostics is not None:
        diagnostics["hud_banners"] = banners
    canopy = (cv2.blur(colors, (span, span)) > 36).astype('uint8')
    # TVs and bright effects can split the outer couches from the main group.
    # Bridge horizontal gaps only. Validate the original colors and both soil
    # edges below, without filling the gap between the plants and the HUD.
    # A moving TV can leave a 105 px gap in a 960 px tall crop.
    canopy = cv2.morphologyEx(canopy, cv2.MORPH_CLOSE, np.ones((1, 6*size+1), np.uint8))
    _, labels, stats, _ = cv2.connectedComponentsWithStats(canopy)
    groups = [i for i in range(1, len(stats)) if stats[i, 4] > .035*w*h]
    if diagnostics is not None:
        diagnostics["canopy_groups"] = len(groups)
    if len(groups) != 1:
        return None
    group = groups[0]
    x, y, width, height, _ = map(int, stats[group])
    bottom = y + height
    # Floating effects can briefly join the orange heads in the blurred mask.
    # Measure the top where the group becomes broad. Keep the original front
    # rim and sides, which determine aim and must still pass all edge checks.
    rows = np.count_nonzero(labels[y:bottom, x:x+width] == group, axis=1)
    broad = np.flatnonzero(rows >= .16*width)
    if not len(broad):
        return None
    trim = int(broad[0])
    y += trim
    height -= trim
    aspect = width / height
    if diagnostics is not None:
        diagnostics.update(canopy_top=y, trimmed_top=trim, edge_margin=span,
                           canopy_aspect=round(aspect, 2))
    if min(x, w-x-width, y, h-bottom) < span or not 1.9 < aspect < 3.35:
        return None
    # Effects and hats can hide more heads on one side. Keep the overall
    # orange requirement and require a distinct patch on a sparse side.
    heads = hair[y:y+height//2, x:x+width]
    if np.mean(heads) < 24:
        return None
    needs_curve = False
    for start in (x, x + width//2):
        side = slice(start, start + width//2)
        orange = hair[y:y+height//2, side]
        density = np.mean(orange)
        upholstery = np.mean(blue[y+height//3:bottom, side])
        if upholstery < 32 or density < 9:
            return None
        # Turning can put the HUD and glow over the outer heads. Accept a
        # sparse side only with strong couch color and a fitted soil curve.
        if density < 12:
            if upholstery < 48:
                return None
            needs_curve = True
        if density < 24:
            areas = cv2.connectedComponentsWithStats(orange)[2][1:, cv2.CC_STAT_AREA]
            if areas.max() < .02 * orange.size:
                return None

    # Each outside rim must have exposed soil directly against the wooden deck.
    # Search locally so a foreground fence cannot define either side of the plot.
    wood = cv2.inRange(hsv, (9, 158, 45), (24, 255, 245))
    planks = cv2.blur(wood, (span, size)) > 160
    # A slight turn raises one side of the rim. Include one more kernel
    # above the band, while still requiring support inside the original band.
    band = slice(y + round(.62*height) - size, bottom)
    edges = []
    # From an angle the couches overhang the soil. Look farther under
    # them without extending the search outward onto the deck.
    outward, inward = round(.12*width), round(.22*width)
    for outer, direction in ((x, -1), (x + width, 1)):
        before, after = (outward, inward) if direction < 0 else (inward, outward)
        lo, hi = max(span, outer-before), min(w-span, outer+after)
        offset = direction*span
        rim = soil[band, lo:hi] & planks[band, lo+offset:hi+offset]
        end = _rim_edge(rim, direction, size, top_margin=size)
        if diagnostics is not None:
            side = "left" if direction < 0 else "right"
            diagnostics[f"{side}_rim"] = lo + end if end is not None else None
        if end is None:
            return None
        edges.append(lo + end)
    left, right = edges
    spread = right - left
    if not .83*width < spread < 1.03*width:
        return None
    # In the Gardening camera the exposed front rim is about 17% of a bed
    # width below the aim point. Check for soil on both sides of the wizard.
    # A TV or pet label can cover one of these two small sampling windows
    # even though the curved soil/deck boundary is visible on both sides.
    visible = sum(np.mean(soil[bottom-2*size:bottom+size, start:start+spread//7]) >= .1
                  for start in (left + spread//5, right - spread//3))
    if diagnostics is not None:
        diagnostics["front_windows"] = int(visible)
    if not visible:
        return None
    cx = (left + right)//2
    radius = round(.51*spread)
    depth = round(.16*spread)
    shift = _fit_front_rim(soil, planks, size, cx, bottom, spread, radius, depth)
    if diagnostics is not None:
        diagnostics["front_rim_shift"] = shift
    # Glow can shorten the visible canopy. Require a curved soil boundary
    # on both sides before accepting an unusually wide silhouette.
    if (needs_curve or aspect >= 3.1 or visible < 2) and shift is None:
        return None
    if shift is not None:
        cx += shift[0]
        bottom += shift[1]
        # Never exclude an observed side when the fitted center moves.
        radius = max(radius, cx-left, right-cx)
    cy = bottom - round(.17*spread)
    # The hidden rear remains an estimate. Still require independent ring checks.
    outline = cv2.ellipse2Poly((cx, bottom-depth), (radius, depth), 0, 0, 360, 5)
    return Bed(outline.reshape(-1, 1, 2), (cx, cy), radius*2, depth*2, estimated=True)


def _separate_fence(patch, size):
    """Peel off narrow joins until a full-width bed separates from the rail."""
    height, width = patch.shape
    # Camera angle changes the thickness of the apparent join. Compute distance
    # to the edge once, then try progressively narrower cores. Never remove a
    # bridge wider than a tenth of the original span or guess a missing side.
    distance = cv2.distanceTransform(np.pad(patch, 1), cv2.DIST_L2, 5)[1:-1, 1:-1]
    step = max(1, size // 2)
    for radius in range(step, width // 20 + 1, step):
        core = (distance > radius).astype('uint8')
        _, labels, stats, _ = cv2.connectedComponentsWithStats(core)
        matches = [i for i, (x, y, w, h, _) in enumerate(stats[1:], 1)
                   if y-radius < size and max(x, width-x-w)-radius <= .04*width
                   and y+h+radius <= height-size]
        if len(matches) == 1:
            # Restore the original boundary around just the separated core.
            outside = (labels != matches[0]).astype('uint8')
            return patch & (cv2.distanceTransform(outside, cv2.DIST_L2, 5) <= radius)
    return None


def _soil_pixels(hsv):
    return cv2.inRange(hsv, (12, 78, 53), (32, 161, 165))


def bare_soil(view, *, diagnostics=None):
    """Require a visible bed and exposed soil across its interior at the farm stop."""
    bed = find_bed(view, diagnostics=diagnostics)
    if bed is None or bed.estimated:
        return False
    h, w = view.shape[:2]
    if diagnostics is not None:
        diagnostics.update(center=bed.center, bed_size=(bed.width, bed.height))
    if (not .42*w < bed.width < .60*w or not .29*h < bed.height < .52*h
            or abs(bed.center[0]-w/2) > .1*w):
        return False
    interior = np.zeros((h, w), np.uint8)
    cv2.fillConvexPoly(interior, bed.outline, 255)
    # Exclude plank gaps along the scalloped rim and the wizard's hat.
    margin = round(.045*h) | 1
    interior = cv2.erode(interior, np.ones((margin, margin), np.uint8))
    interior[round(.51*h):, round(.455*w):round(.545*w)] = 0
    soil = _soil_pixels(cv2.cvtColor(view, cv2.COLOR_BGR2HSV))
    visible = interior != 0
    coverage = visible.mean()
    fraction = np.count_nonzero(soil[visible]) / max(1, visible.sum())
    if diagnostics is not None:
        diagnostics.update(visible=round(float(coverage), 4), soil=round(float(fraction), 4))
    if coverage < .075 or fraction < .96:
        return False
    # A lone plant may be too small to affect the overall fraction.
    gaps = cv2.connectedComponentsWithStats((visible & (soil == 0)).astype(np.uint8))[2]
    largest = int(gaps[1:, 4].max(initial=0))
    limit = .004*bed.width*bed.height
    if diagnostics is not None:
        diagnostics.update(largest_gap=largest, gap_limit=round(limit))
    return largest <= limit


def find_bed(view, *, diagnostics=None):
    """Find the broad, less saturated soil patch surrounded by orange planks (BGR)."""
    h, w = view.shape[:2]
    hsv = cv2.cvtColor(view, cv2.COLOR_BGR2HSV)
    soil = _soil_pixels(hsv)
    # An odd kernel keeps both the blur and the opening centered when mirrored.
    size = max(7, round(h * .024)) | 1
    mask = (cv2.blur(soil, (size, size)) > 86).astype('uint8')
    # Break thin connections to the fence at lower render resolutions.
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (size, size))
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, kernel)
    _, labels, stats, _ = cv2.connectedComponentsWithStats(mask)
    candidates = []
    clipped = sparse = missing_wood = separated = 0
    for i, (x, y, width, height, area) in enumerate(stats[1:], 1):
        if area < .035*w*h:
            continue
        if min(x, y, w-x-width) < size:
            clipped += 1
            continue
        patch = (labels[y:y+height, x:x+width] == i).astype('uint8')
        if h-y-height < size:
            patch = _separate_fence(patch, size)
            if patch is None or np.count_nonzero(patch) < .035*w*h:
                clipped += 1
                continue
            separated += 1
        elif not 1.4 < width/height < 5:
            continue
        # Remove narrow extensions from the flower pot and the foreground fence.
        rows = np.flatnonzero(patch.sum(axis=1) > .16*width)
        if not len(rows):
            sparse += 1
            continue
        top, bottom = int(rows[0]), int(rows[-1])
        depth = bottom - top
        if not 1.65 < width / max(depth, 1) < 4.8 or depth < .12*h:
            sparse += 1
            continue
        patch[:top] = patch[bottom+1:] = 0
        hull = cv2.convexHull(cv2.findNonZero(patch)) + np.int32([x, y])
        if np.count_nonzero(patch) < .52 * cv2.contourArea(hull):
            sparse += 1
            continue
        # Avoid mistaking a close-up of another brown object for the whole bed.
        margin = max(4, int(width*.05))
        mid = y + (top+bottom)//2
        for edge in (x, x+width+margin):
            wood = hsv[mid-depth//5:mid+depth//5, max(0, edge-margin):min(w, edge)]
            if not wood.size or np.mean(cv2.inRange(wood, (9, 158, 45), (24, 255, 245))) < 90:
                missing_wood += 1
                break
        else:
            # The far half of the bed occupies fewer pixels in the angled view.
            center = int(x + width//2), int(y + top + round(depth*.43))
            candidates.append(Bed(hull, center, int(width), depth))
    if not candidates:
        covered = _covered_bed(hsv, mask, size, diagnostics)
        if covered is not None:
            candidates.append(covered)
    if diagnostics is not None:
        diagnostics.update(width=w, height=h, candidates=len(candidates), clipped=clipped,
                           covered_bed=bool(len(candidates) == 1 and candidates[0].estimated),
                           shape_rejected=sparse, missing_planks=missing_wood, fence_separated=separated)
    return candidates[0] if len(candidates) == 1 else None


def same_view(before, after):
    if before.shape != after.shape:
        return False
    # Ignore animation and part of the frame occupied by the spell effect.
    unchanged = cv2.inRange(cv2.absdiff(before, after), (0, 0, 0), (13, 13, 13))
    return cv2.countNonZero(unchanged) > .64*unchanged.size


@dataclass
class Ring:
    ellipse: tuple
    offset: int
    left: int
    right: int
    rear_visible: bool
    outside: bool


def ring_pixels(before, after, *, exclude_couches=False):
    blue = after[:, :, 0].astype(np.int16)
    glow = (blue - before[:, :, 0] > 90) & (blue - after[:, :, 2] > 8)
    if exclude_couches:
        # Animated heads can uncover dark blue upholstery. It changes the
        # blue channel without producing the bright targeting glow.
        glow &= _upholstery(cv2.cvtColor(after, cv2.COLOR_BGR2HSV)) == 0
    return glow


def preview_side(before, after, bed):
    """Diagnostic only. A large one-sided glow cannot establish coverage."""
    mask = ring_pixels(before, after)
    split = bed.center[0]
    left, right = np.count_nonzero(mask[:, :split]), np.count_nonzero(mask[:, split:])
    if max(left, right) >= .015*bed.width*bed.height and max(left, right) > 9*min(left, right):
        return "left" if left > right else "right"
    return None


def stranded_arc(before, after, bed):
    """Locate a substantial blue arc cut off on one side of the capture.

    A second piece can be visible below the wizard on the opposite side.
    Counting all blue pixels by half then misses a stuck ring.
    """
    if not same_view(before, after) or partial_preview(before, after, bed):
        return None
    glow = ring_pixels(before, after)
    stats = cv2.connectedComponentsWithStats(glow.astype(np.uint8))[2][1:]
    sides = set()
    cx, cy = bed.center
    for x, y, width, height, area in stats:
        if (area < .012*bed.width*bed.height or width < .18*bed.width
                or height < .12*bed.height or y+height < cy-.4*bed.height):
            continue
        if x == 0 and x+width < cx-.1*bed.width:
            sides.add("left")
        if x+width == glow.shape[1] and x > cx+.1*bed.width:
            sides.add("right")
    return sides.pop() if len(sides) == 1 else None


def partial_preview(before, after, bed):
    """Recognize exposed pieces of a preview for mock cancellation only.

    Mature couches can hide an entire side. Look for substantial new blue
    strokes along the front rim on both halves, with one reaching an edge.
    This cannot establish the center, radius or coverage needed for a cast.
    """
    if not same_view(before, after):
        return False
    cx, cy = bed.center
    w, h = bed.width, bed.height
    mask = ring_pixels(before, after)
    # Restrict evidence to a band around the foreground half of the bed.
    top, bottom = max(0, cy - h//5), cy + round(.8*h)
    left, right = max(0, cx - round(.65*w)), cx + round(.65*w)
    region = mask[top:bottom, left:right].astype(np.uint8)
    _, labels, stats, _ = cv2.connectedComponentsWithStats(region)
    ids = [i for i, (_, _, width, _, area) in enumerate(stats[1:], 1)
           if area >= .002*w*h and width >= .06*w]
    if not ids:
        return False
    y, x = np.where(np.isin(labels, ids))
    dx, dy = (x + left - cx)/w, (y + top - cy)/h
    front = dy > .28
    return (len(x) >= .012*w*h
            and np.count_nonzero(front & (dx < -.14)) >= .002*w*h
            and np.count_nonzero(front & (dx > .14)) >= .002*w*h
            and np.count_nonzero((np.abs(dx) > .42) & (dy < .3)) >= .002*w*h)


def measure_ring(before, after, bed):
    """Fit the new blue-white arcs. Never equate an inferred arc with visible coverage."""
    if not same_view(before, after):
        return None
    glow = ring_pixels(before, after)
    _, labels, stats, _ = cv2.connectedComponentsWithStats(glow.astype('uint8'))
    # Sky and particle changes can form a separate blue blob far beyond the
    # circle. Reject whole disconnected components, never trim an arc to fit.
    keep = []
    cx, cy = bed.center
    for i, (left, top, width, height, area) in enumerate(stats[1:], 1):
        if area <= .002 * bed.width * bed.height:
            continue
        dx = max(0, left-cx, cx-left-width)
        dy = max(0, top-cy, cy-top-height)
        if (dx / (.85*bed.width))**2 + (dy / (1.1*bed.height))**2 <= 1:
            keep.append(i)
    y, x = np.where(np.isin(labels, keep))
    if len(x) < 100:
        return None
    points = np.float32(np.column_stack([x, y]))
    ellipse = cv2.fitEllipse(points)
    (cx, cy), (minor, major), angle = ellipse
    if not (.55*bed.width < major < 1.7*bed.width and .45*bed.height < minor < 2*bed.height
            and abs(angle-90) < 20 and abs(cy-bed.center[1]) < .8*bed.height):
        return None
    # Distinguish two arcs around the bed from a one-sided glow or floating text.
    def normalized(pts):
        theta = np.deg2rad(angle-90)
        c, s = np.cos(theta), np.sin(theta)
        return (pts - [cx, cy]) @ [[c, -s], [s, c]] / [major/2, minor/2]

    u, v = normalized(points).T
    on_arc = np.abs(np.hypot(u, v) - 1) < .14
    if on_arc.mean() < .7 or not all(np.count_nonzero(on_arc & side) > .025*len(u)
                                    for side in (u < -.8, u > .8, v > .7)):
        return None
    rear = np.count_nonzero(on_arc & (v < -.75)) > .06*len(u)
    # Only report geometric overflow as an estimate. The soil is raised, so the
    # silhouettes of plants, soil and the ground circle are at different heights.
    edge = normalized(bed.outline.reshape(-1, 2))
    visible = edge if rear else edge[edge[:, 1] > 0]
    outside = bool(len(visible) and np.max(np.linalg.norm(visible, axis=1)) > 1.08)
    left = round(bed.center[0]-bed.width/2 - (cx-major/2))
    right = round(cx+major/2 - (bed.center[0]+bed.width/2))
    return Ring(ellipse, round(cx-bed.center[0]), left, right, rear, outside)


def visible_ring(before, after, bed):
    """Only annotate fitted arcs close to newly visible blue-white pixels."""
    radius = max(3, round(.035 * bed.height))
    mask = ring_pixels(before, after).astype(np.uint8)
    return cv2.dilate(mask, np.ones((2*radius+1, 2*radius+1), np.uint8))


def far_edge_margin(bed, ring, visible):
    """Signed screen-space estimate for the far half, never a live cast check."""
    if not ring.rear_visible:
        return None
    (cx, cy), (a, b), angle = ring.ellipse
    ellipse = cv2.ellipse2Poly((round(cx), round(cy)), (round(a/2), round(b/2)),
                               round(angle), 0, 360, 2)
    # A few visible pixels on a single corner cannot confirm the back row.
    x, y = ellipse.T
    rear = y < cy - .32*a
    if np.any((x[rear] < 0) | (x[rear] >= visible.shape[1]) |
              (y[rear] < 0) | (y[rear] >= visible.shape[0])):
        return None
    for section in (x < cx-.13*b, abs(x-cx) <= .13*b, x > cx+.13*b):
        points = rear & section
        if not points.any() or visible[y[points], x[points]].mean() < .65:
            return None
    margin = min(cv2.pointPolygonTest(ellipse, (float(px), float(py)), True)
                 for px, py in bed.outline.reshape(-1, 2) if py <= bed.center[1])
    return int(np.floor(margin))


def draw_view(frame, bed, ring=None, *, visible=None):
    """Return a labeled crop of the game view, leaving the source pixels alone."""
    result = frame.copy()
    if bed:
        thickness = max(2, bed.width//350)
        cv2.polylines(result, [bed.outline], True, (74, 197, 253), thickness, cv2.LINE_AA)
        cv2.drawMarker(result, bed.center, (18, 18, 18), cv2.MARKER_CROSS, 45, 9)
        cv2.drawMarker(result, bed.center, (255, 255, 255), cv2.MARKER_CROSS, 43, 4)
        if ring:
            (cx, cy), (a, b), angle = ring.ellipse
            overlay = result.copy()
            for t in range(0, 360, 8):
                cv2.ellipse(overlay, (round(cx), round(cy)), (round(a/2), round(b/2)),
                            angle, t, t+4, (160, 251, 108), thickness, cv2.LINE_AA)
            if visible is None:
                return overlay
            cv2.copyTo(overlay, visible, result)
    return result
