"""Paving, inlays and lawns drawn from the same street field as the sensor."""
import cv2 as cv
import numpy as np


def tiles(x, y, width, height):
    row = np.floor(y/height)
    u = x/width+row*.5
    cell = np.floor(u)
    edge = np.minimum((.5-abs(u-cell-.5))*width, (.5-abs(y/height-row-.5))*height)
    stone = np.sin(31*cell+77*row)*8+np.sin(2*cell+3*row)*5
    return stone+np.interp(edge, [0, .006, .012, .019, .026], [-58, -36, 15, 7, 0])


def paving(world, size=768):
    """RGB square, north at the bottom for GL. Covers a 20-unit square."""
    rng = np.random.default_rng(41)
    street = world.district
    result = np.empty((size, size, 3), np.uint8)
    x = np.arange(size, dtype=np.float32)[None, :]*20/size-10
    for i in range(0, size, 96):
        band = result[i:i+96]
        y = np.arange(i, i+len(band), dtype=np.float32)[:, None]*20/size-10
        edge = street.edge(x, y+street.middle)
        r = np.hypot(x, y)
        theta = np.arctan2(y, x)
        grass = 10*np.sin(9*x+np.cos(y*6))+6*np.cos(14*y+10*x)
        rgb = np.empty_like(band, dtype=np.float32)
        rgb[:] = (94, 151, 55)
        rgb += grass[:, :, None]
        path = (edge >= 0) & (edge < .78)
        cobble = edge < 0
        rgb[path] = (211, 182, 145)
        rgb[path] += tiles(x, y, .5, .36)[path, None]
        stagger = tiles(x+.016*np.sin(9*y), y+.023*np.cos(10*x), .23, .15)
        circle = tiles(theta*2.5, r, 2.5*np.pi/32, .15)
        rgb[cobble] = (181, 148, 100)
        rgb[cobble] += np.where(r < 3.52, circle, stagger)[cobble, None]
        bands = np.minimum(abs(edge+.25), abs(r-2.48))
        rgb[(bands < .105) & cobble] *= (.38, .71, .77)
        rgb[(abs(bands-.108) < .018) & cobble] = (236, 185, 89)
        rgb[(abs(r-2.48+.063*np.sin(theta*38)) < .011) & cobble] = (249, 207, 125)
        # Gold curb and inset stone border around the plaza green.
        rgb[abs(edge) < .06] = (196, 135, 42)
        rgb[abs(edge-.044) < .013] = (253, 219, 128)
        rgb[abs(edge-.758) < .023] = (145, 107, 72)
        for sign in (-1, 1):
            dy = y-sign*4.8
            dx = x-street.spine(street.middle+sign*4.8)
            radius = np.hypot(dx, dy)
            a = np.arctan2(dy, dx)
            rgb[radius < .85] *= (.36, .71, .85)
            rgb[(abs(radius-.85) < .026) | (abs(radius-.735) < .014)] = (244, 196, 107)
            rgb[radius < .67-.34*abs(np.sin(a*4))] = (230, 173, 59)
            rgb[radius < .56-.29*abs(np.sin(a*4))] = (255, 222, 138)
            rgb[radius < .195] = (50, 138, 129)
        rgb += rng.normal(0, 4, edge.shape)[:, :, None]
        band[:] = np.clip(rgb, 0, 255)
    return result


def district_map(world, seed, *, bare=False):
    """Illustrate the collision grid for inspection only, at three pixels per tile."""
    from src.navigation.terrain import GRASS, PATH, STREET
    from .streets import RESOLUTION

    rng = np.random.default_rng(seed)
    ox, oy = world.origin
    px = RESOLUTION*3
    rows, cols = world.tiles.shape
    labels = cv.resize(world.tiles, (cols*3, rows*3), interpolation=cv.INTER_NEAREST)
    if bare:
        labels.fill(GRASS)
    rgb = np.empty((*labels.shape, 3), np.uint8)
    # Draw in bands to bound peak memory even on the longest routes.
    x = np.arange(cols*3, dtype=np.float32)[None, :]/px
    for i in range(0, len(rgb), 96):
        ids = labels[i:i+96]
        y = np.arange(i, i+len(ids), dtype=np.float32)[:, None]/px
        base = np.empty((*ids.shape, 3), np.float32)
        base[:] = (87, 143, 69)
        base[ids == STREET] = (162, 132, 92)
        base[ids == PATH] = (220, 191, 145)
        noise = np.where(ids == STREET, tiles(x, y, .32, .19), tiles(x, y, .58, .39))
        noise[ids == GRASS] = rng.normal(0, 8, (ids == GRASS).sum())
        rgb[i:i+96] = np.clip(base+noise[:, :, None], 0, 255)
    if bare:
        return rgb
    curb = cv.distanceTransform(np.uint8(labels == STREET), cv.DIST_L2, 5)
    rgb[(curb > 0) & (curb <= 5)] = (65, 106, 98)
    rgb[(curb > 0) & (curb < 2)] = (255, 213, 113)
    for x, y in world.spine[1:-1]:
        center = round((x-ox)*px), round((y-oy)*px)
        for radius, color, stroke in ((44, (86, 118, 109), 6), (40, (248, 206, 120), 2),
                                      (48, (245, 200, 117), 1)):
            cv.circle(rgb, center, radius, color, stroke, cv.LINE_AA)
    # Closed facades enclose the reachable pavement. Paint roof ridges
    # only over solid cells so ornamental buildings never imply a shortcut.
    roofs = []
    exterior = np.zeros_like(labels)
    for b in world.boxes:
        l, r = (round((u-ox)*px) for u in (b.left, b.right))
        a, z = (round((v-oy)*px) for v in (b.bottom, b.top))
        cv.rectangle(rgb, (l, a), (r, z), (53, 42, 42), -1)
        cv.rectangle(exterior, (l, a), (r, z), 1, -1)
        roofs.append((l, a, r, z))
    cv.floodFill(exterior, None, (0, 0), 2)
    rgb[exterior == 2] = (34, 53, 49)
    saved = rgb.copy()
    woods = cv.dilate(np.uint8(exterior != 2), np.ones((100, 100), np.uint8))
    for y, x in rng.integers([0, 0], labels.shape, size=(labels.size//240, 2)):
        if woods[y, x] and exterior[y, x] == 2:
            for radius, color in ((12, (28, 48, 41)), (10, (46, 85, 64)), (7, (63, 108, 75))):
                cv.circle(rgb, (x, y), radius, color, -1, cv.LINE_AA)
    rgb[exterior != 2] = saved[exterior != 2]
    for l, a, r, z in roofs:
        if z-a < px*.6:
            center = ((l+r)//2, (a+z)//2)
            cv.circle(rgb, center, (z-a)//2, (73, 99, 74), -1)
            cv.circle(rgb, center, (z-a)//3, (158, 184, 85), -1)
            continue
        for left in range(l, r-4, 36):
            right, mid = min(left+36, r), (a+z)//2
            color = [(60, 130, 123), (146, 79, 59), (71, 114, 132)][rng.integers(3)]
            cv.rectangle(rgb, (left+2, a+2), (right-2, z-2), color, -1)
            cv.rectangle(rgb, (left+2, a+2), (right-2, mid), tuple(k+30 for k in color), -1)
            cv.line(rgb, (left+2, mid), (right-2, mid), (230, 177, 97), 2)
    return rgb
