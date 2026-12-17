"""Camera movement simulations. No game, desktop capture or cursor control."""

import unittest

import cv2
import numpy as np

from tools.garden_relocate import relocate


class RelocationTests(unittest.TestCase):
    def setUp(self):
        self.anchor = [345, 250]
        pixels = np.random.default_rng(31).integers(0, 256, (480, 720), dtype=np.uint8)
        self.view = cv2.GaussianBlur(pixels, (5, 5), 1.3)

    def test_small_turn_with_changed_plants_at_target(self):
        for shift in (100, -85):
            with self.subTest(shift=shift):
                warp = np.array([[.98, .05, shift], [-.03, 1.02, 12], [.000044, -.000018, 1.]])
                after = cv2.warpPerspective(self.view, warp, (720, 480))
                truth = cv2.perspectiveTransform(np.float32([[self.anchor]]), warp)[0, 0]
                cv2.circle(after, tuple(truth.astype(int)), 70, 0, -1)
                point, count, total = relocate(self.view, after, self.anchor)
                self.assertLess(np.linalg.norm(point - truth), 2)
                self.assertLessEqual(count, total)

    def test_no_guess_when_frozen_unrelated_or_off_screen(self):
        for after in (self.view, np.zeros_like(self.view), np.flipud(self.view),
                      cv2.warpAffine(self.view, np.float32([[1, 0, 460], [0, 1, 0]]), (720, 480))):
            with self.subTest():
                self.assertIsNone(relocate(self.view, after, self.anchor))

    def test_matching_one_side_alone_cannot_locate_the_center(self):
        after = np.zeros_like(self.view)
        after[:, :300] = self.view[:, :300]
        self.assertIsNone(relocate(self.view, after, self.anchor))
