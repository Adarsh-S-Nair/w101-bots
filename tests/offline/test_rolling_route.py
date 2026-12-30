"""Live quest steering with synthetic terrain and a keyboard-free game."""
import unittest
from unittest.mock import patch

import numpy as np

from src.navigation import passage
from src.navigation.ground import Scene
from src.navigation.local_map import CENTER, Track
from src.navigation.rolling import RollingRoute
from src.navigation.terrain import AVATAR_MASK, BLOCKED, GRASS, STREET
from tests.offline.test_questing import FakeGame


def floor(material=GRASS):
    votes = np.zeros((180, 430, 4), np.float32)
    votes[:, :, material] = 1.
    for top, bottom, left, right in AVATAR_MASK:
        votes[top:bottom, left:right] = 0.
    return votes


class RollingTests(unittest.TestCase):
    def setUp(self):
        self.route = RollingRoute()
        self.frame = np.zeros((1440, 3440, 3), np.uint8)
        labels = patch.object(passage.combat, "patrol_labels", return_value=[])
        labels.start()
        self.addCleanup(labels.stop)

    def test_subcell_motion_keeps_enemy_velocity_and_never_wraps_cells(self):
        r = self.route
        r.grid.samples[:, :] = 1
        r.grid.votes[:, :, GRASS] = 1
        r.patrols.update([(1., 2., 1.)], 0)
        for _ in range(4):
            r._shift(-.025, .05)
        r.patrols.update([(1.1, 1.8, 1.)], .2)
        self.assertEqual(len(r.patrols.tracks), 1)
        t = r.patrols.tracks[0]
        self.assertAlmostEqual(t.vx, 0.)
        self.assertAlmostEqual(t.vy, 0.)
        self.assertFalse(r.grid.samples[:, 0].any())
        self.assertFalse(r.grid.votes[-2:].any())
        self.assertTrue(r.grid.samples[:-2, 1:].all())

    def test_motion_uses_quest_axes_and_breaks_on_unreliable_tracking(self):
        r = self.route
        r.observe(self.frame, floor(), 90, 0, False)
        r.patrols.tracks.append(Track(1., 0., 0))
        with patch.object(r.flow, "advance", side_effect=[.2, None]):
            self.assertTrue(r.observe(self.frame, floor(), 90, .2, True))
            self.assertAlmostEqual(r.patrols.tracks[0].x, 1.2)
            self.assertFalse(r.observe(self.frame, floor(), 90, .4, True))

    def test_stale_or_newly_blocked_ground_overrides_clear_history(self):
        for barrier in (floor(STREET), floor(BLOCKED), np.zeros_like(floor())):
            r = RollingRoute()
            for i in range(5):
                r.observe(self.frame, floor(), 0, i*.1, False)
            self.assertEqual(r.choose(12, .4)[0], 0)
            self.assertIsNone(r.choose(12, 1.)[0])
            r.observe(self.frame, barrier, 0, .5, False)
            self.assertIsNone(r.choose(12, .5)[0])

    def test_post_on_right_leaves_a_supported_left_flank(self):
        r = self.route
        r.observe(self.frame, floor(), 0, 0, False)
        r.view[CENTER+9:, CENTER-1:CENTER+3] = (1, 0, 0, 0)
        steer, target = r.choose(12, 0)
        self.assertLess(steer, -12)
        self.assertLess(target[0], 0)

    def test_partial_motion_above_hat_refines_only_supported_lane(self):
        # The observed rank is a long way down the lane, partly hidden
        # behind the avatar. A single motion sample cannot clear it.
        mask = np.zeros((300, 860), np.uint8)
        mask[126:131, 428:432] = 1
        for supported, width, expected in ((True, 231, True), (False, 231, False),
                                           (True, 430, False)):
            r = RollingRoute()
            passage.combat.patrol_labels.return_value = [(1727, 421, np.ones((24, width), np.uint8))]
            with patch.object(r.patrols.motion, "update", return_value=mask):
                for tick in range(9):
                    stamp = tick*.2
                    r.observe(self.frame, floor(), 2, stamp, False, lane=supported)
                    if tick <= 2:
                        self.assertFalse(r.patrol_clear(-5, stamp))
                self.assertEqual(r.patrol_clear(-5, stamp+.1), expected)
                self.assertFalse(r.patrol_clear(-5, stamp+.6))

    def test_small_occluded_rank_requires_intact_stable_line(self):
        r = self.route
        name = np.zeros((24, 232), np.uint8)
        for x in range(10, 220, 20):
            name[2:22, x:x+6] = 255
        passage.combat.patrol_labels.return_value = [(1853, 423, name)]
        for tick in range(6):
            stamp = tick*.35
            r.observe(self.frame, floor(), 7, stamp, False, lane=True)
            if tick < 3:
                self.assertFalse(r.patrol_clear(5, stamp))
        self.assertTrue(r.patrol_clear(5, stamp+.1))
        bound = r.patrols.motion.size_limit(1705, 350, name, stamp+.1, 0, True)
        self.assertEqual(bound, 424+6.5*22)
        r.patrols.motion.offsets.append((stamp, 1853, 423, 24, 11))
        r.observe(self.frame, floor(), 7, stamp+.2, False, lane=True)
        self.assertFalse(r.patrol_clear(5, stamp+.2))
        self.assertIsNone(r.patrols.motion.size_limit(1853, 423, np.zeros_like(name), stamp+.2))

    def test_large_high_rank_and_turn_invalidate_distant_estimate(self):
        r = self.route
        motion = r.patrols.motion
        motion.update(self.frame, 0, 0)
        motion.contacts.append((0, 1720, 421, 24, 231, 596))
        passage.combat.patrol_labels.return_value = [(1720, 100, np.ones((40, 231), np.uint8))]
        r.observe(self.frame, floor(), 15, .2, False, lane=True)
        self.assertFalse(motion.contacts)
        self.assertFalse(r.patrol_clear(0, .2))

    def test_aligned_route_chooses_a_shorter_supported_stride(self):
        r = self.route
        r.observe(self.frame, floor(), 44, 0, False)
        self.assertGreater(r.choose(12, 0)[0], 16)
        self.assertLessEqual(abs(r.choose(12, 0, aligned=True)[0]), 16)

    def test_predicted_intercept_vetoes_coasting_even_before_label_is_close(self):
        r = self.route
        r.observe(self.frame, floor(), 0, 0, False)
        threat = Track(1.65, .7, 0, vx=-.9, count=5)
        r.patrols.tracks.append(threat)
        self.assertFalse(r.patrol_clear(0, 0))
        threat.vx = .9
        self.assertTrue(r.patrol_clear(0, 0))
        threat.x = .8
        self.assertEqual(r.choose(12, 0), (None, "Patrol ahead"))

    def run_frames(self, headings, game, model):
        with patch.object(passage, "_frame", side_effect=[self.frame]*(len(headings)-1)+[None]), \
                patch.object(passage.read, "heading", side_effect=headings), \
                patch.object(passage, "segment", return_value=floor()), \
                patch.object(passage.vision, "report"):
            return passage.follow_shelter(game, None, self.frame, 120, model, 10)

    def test_correction_keeps_forward_held_until_prompt(self):
        game = FakeGame()
        self.assertTrue(self.run_frames([12, 12, 8, 3], game, lambda _: Scene(clearance=True)))
        self.assertEqual(game.keys.count("w"), 1)
        self.assertEqual(game.steering, ["d"])
        self.assertFalse(game.forward)

    def test_sharp_look_cannot_launch_on_old_view_or_blocked_depth(self):
        game = FakeGame()
        self.run_frames([-40, -40, -4, -4], game, lambda _: Scene(clearance=False))
        self.assertEqual(game.keys, ["a"])

    def test_stale_inference_and_lost_focus_release_keys(self):
        game = FakeGame()

        def slow(_):
            game.wait(.6)
            return Scene(clearance=True)

        self.run_frames([0, 0], game, slow)
        self.assertFalse(game.keys)
        with patch.object(RollingRoute, "patrol_clear", side_effect=[True]*3+[RuntimeError("stop")]):
            with self.assertRaisesRegex(RuntimeError, "stop"):
                self.run_frames([0, 0, 0], game, lambda _: Scene(clearance=True))
        self.assertEqual(game.keys, ["w"])
        self.assertFalse(game.forward)
