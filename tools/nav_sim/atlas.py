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
