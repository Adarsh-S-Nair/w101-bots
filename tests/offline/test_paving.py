import unittest

import numpy as np

from src.navigation import terrain
from src.navigation.arrow import ArrowRoute


class PavingTests(unittest.TestCase):
    def test_bridge_requires_broad_crosswise_grain(self):
        frame = np.full((1440, 3440, 3), (45, 95, 170), np.uint8)
        self.assertFalse(terrain._bridge_deck(frame).any())
        frame[:, ::16] = (95, 165, 220)
        self.assertFalse(terrain._bridge_deck(frame).any())
        frame[:] = (45, 95, 170)
        for y in range(600, 1190, 24):
            frame[y:y+12, 1860:2940] = (95, 165, 220)
        deck = terrain._bridge_deck(frame)
        self.assertTrue(deck[32, 135])
        self.assertFalse(deck[:, :110].any())

    def test_detached_and_distant_stone_does_not_open_a_route(self):
        p = np.zeros((50, 215), np.float32)
        p[:16] = 1
        p[24:31, 80:90] = 1
        p[24:31, 119:129] = 1
        self.assertFalse(terrain._paving_support(p).any())

    def test_wall_inside_paving_and_robe_stay_excluded(self):
        p = np.ones((50, 215), np.float32)
        p[25:34, 82:85] = 0
        support = terrain._paving_support(p)
        self.assertEqual(support[29, 90], 1)
        self.assertEqual(support[29, 83], 0)
        self.assertEqual(support[29, 107], 0)

    def test_commons_materials_with_shipped_classifier(self):
        # Rounded texture features sampled from a later plaza frame, a
        # separate Commons street, and a wall. No game pixels required.
        plaza = [161, 147, 170, 139.6, 144.2, 167.2, 24.9, 3.2, 3.8,
                 135.4, 139, 163.3, 41.7, 7.6, 6.7, 157.7, 63.5]
        street = [120, 121, 154, 165.2, 123.3, 158, 39.5, 2.4, 3.3,
                  156.7, 125.8, 158.1, 46.3, 3.3, 5.2, 155.6, 135.1]
        wall = [103, 129, 145, 101.7, 129.7, 144.4, 3, .9, .9,
                91.4, 130.8, 143.3, 14.2, 1.6, 1.8, 8.8, 26.1]
        features = np.empty((50, 215, 17), np.float32)
        features[:] = wall
        scores = np.zeros((50, 215, 4), np.float32)
        scores[:] = [.85, .05, .05, .05]
        before = scores.copy()
        terrain._refine_paving(scores, features)
        np.testing.assert_array_equal(scores, before)
        features[15:46, 60:99] = plaza
        features[15:46, 116:160] = street
        terrain._refine_paving(scores, features)
        self.assertGreater(scores[31, 80, terrain.STREET], .6)
        self.assertGreater(scores[31, 122, terrain.STREET], .6)
        np.testing.assert_array_equal(scores[:, :60], before[:, :60])
        np.testing.assert_array_equal(scores[:, :, 2:], before[:, :, 2:])
        np.testing.assert_allclose(scores.sum(axis=2), 1, atol=1e-6)

        # Exercise the steering check with the actual corrected scores.
        import cv2 as cv
        votes = np.zeros((180, 430, 4), np.float32)
        votes[50:150] = cv.resize(scores, (430, 100))
        for y0, y1, x0, x1 in terrain.AVATAR_MASK:
            votes[y0:y1, x0:x1] = 0
        route = ArrowRoute()
        route.patrols.update([], 0.)
        self.assertAlmostEqual(route.choose_turn(votes, 41, 0), 41, delta=2)
        votes[90:136, 231:274] = [1, 0, 0, 0]
        votes[90:136, 155:199] = [1, 0, 0, 0]
        self.assertIsNone(route.choose_turn(votes, 41, 1))
