import unittest
from unittest.mock import patch

import numpy as np

from src.navigation.camera import FloorCamera
from src.navigation.learned import LearnedNavigator
from src.navigation.temporal import (BLOCKED, PATHS, TIMES, WALK, YAW, Planner,
                                     SpatialMemory, Tracker, rotate, weights)
from tests.offline.test_questing import FakeGame
from tools.evaluate_motion import evaluate


class TemporalTests(unittest.TestCase):
    def setUp(self):
        self.votes = np.zeros((180, 430, 4), np.float32)
        self.camera = FloorCamera()

    def test_forecasts_ignore_origin_and_clock(self):
        def run(offset, start):
            tracker = Tracker(weights()[0])
            for i in range(8):
                x, y = offset + np.array([.2*i, 2])
                self.assertEqual(tracker.update([(x, y, .9)], start+.3*i, offset), [0])
            mean, sigma = tracker.predict(start+2.1, TIMES)
            self.assertGreater(mean[0, 2, 0]-x, .15)
            self.assertGreater(sigma[0, -1], sigma[0, 0])
            return mean-offset, sigma
        first = run(np.zeros(2), 0)
        second = run(np.array([63., -89.]), 12345678)
        for a, b in zip(first, second):
            np.testing.assert_allclose(a, b, atol=.0001)

    def test_association_reorder_occlusion_and_expiry(self):
        for offset in (0, 100):
            tracker = Tracker(weights()[0])
            obs = [(offset-2, 2, 1), (offset+2, 2, 1)]
            self.assertEqual(tracker.update(obs, 0, (offset, 0)), [0, 1])
            self.assertEqual(tracker.update(obs[::-1], .3, (offset, 0)), [1, 0])
            tracker.update([], .6)
            self.assertEqual(len(tracker.tracks), 2)
            self.assertEqual(tracker.update([(offset+2, 2.45, 1)], .9, (offset, 0)), [1])
            self.assertEqual(tracker.update([(offset+6, 2.45, 1)], 1., (offset, 0)), [2])
            tracker.update([], 4.)
            self.assertEqual(len(tracker.tracks), 0)
            self.assertEqual(tracker.predict(4., TIMES)[0].shape, (0, len(TIMES), 2))

    def test_rolling_memory_keeps_occluded_obstacles_then_expires(self):
        memory = SpatialMemory()
        self.votes[..., BLOCKED] = 1
        memory.observe(np.zeros(2), 0, 0., self.camera, self.votes)
        self.votes.fill(0)
        pos = np.array([.3, .6])
        walls, visits = memory.observe(pos, 180, 1., self.camera, self.votes)
        self.assertEqual(walls.max(), 1.)
        self.assertGreater(visits.max(), .9)
        walls, _ = memory.observe(pos, 0, 2., self.camera, self.votes)
        self.assertEqual(walls.max(), 1.)
        walls, visits = memory.observe(pos, 0, 14., self.camera, self.votes)
        self.assertFalse(walls.any())
        self.assertFalse(visits.any())

    def test_no_wrapping_at_memory_boundary(self):
        memory = SpatialMemory()
        self.votes[..., BLOCKED] = 1
        memory.observe(np.zeros(2), 0, 0., self.camera, self.votes)
        self.votes.fill(0)
        for angle in range(-180, 181, 15):
            walls, _ = memory.observe(np.array([30., -21.]), angle, 1., self.camera, self.votes)
            self.assertFalse(walls.any())

    def test_prediction_on_unseen_histories(self):
        results = evaluate(77003, 512)
        for _, stationary, _, learned, coverage in results[:2]:
            self.assertLess(learned, stationary)
            self.assertGreater(coverage, .65)

    def test_incoming_patrol_changes_learned_choice_without_a_veto(self):
        for side in (-1, 1):
            planner = Planner()
            for i in range(8):
                observed = [(side*(2.6-.2*i), 1.65, .86)]
                action, veto, scores = planner.decide(self.votes, self.camera, 0, 0, observed, i*.3)
            self.assertFalse(veto.any())
            self.assertEqual(action, scores.argmax())
            self.assertLess(side*YAW[action], 0)

    def test_revisits_affect_learned_scores_without_excluding_escape(self):
        planner = Planner()
        _, _, before = planner.decide(self.votes, self.camera, 0, 0, [], 0.)
        planner.memory.trail.append((.5, np.array([0., 1.4])))
        _, veto, after = planner.decide(self.votes, self.camera, 0, 0, [], 1.)
        self.assertFalse(veto.any())
        self.assertLess(after[0], before[0])

    def test_open_goal_and_emergency_mask(self):
        for heading in (-45, 45):
            action, veto, scores = Planner().decide(self.votes, self.camera, heading, 0, [], 0.)
            self.assertEqual(action, scores.argmax())
            self.assertTrue(WALK[action])
            self.assertGreater(heading*YAW[action], 0)
            self.assertFalse(veto.any())
        action, veto, _ = Planner().decide(self.votes, self.camera, 0, 0, [(0., .72, .95)], 0.)
        self.assertTrue(veto[WALK].all())
        self.assertFalse(WALK[action])

    def test_planner_tracks_in_fixed_axes_through_camera_rotation(self):
        planner = Planner()
        planner.decide(self.votes, self.camera, 0, 0, [(1., 2., 1.)], 0)
        planner.position += (.2, .3)
        planner.decide(self.votes, self.camera, -60, 60, [(.8, 1.7, 1.)], .3)
        self.assertEqual(planner.ids, [0])
        self.assertEqual(len(planner.tracker.tracks[0].samples), 2)
        np.testing.assert_allclose(rotate(rotate(PATHS, 60), -60), PATHS, atol=1e-6)

    def test_frame_pipeline_resets_on_capture_gap(self):
        game = FakeGame()
        navigator = LearnedNavigator(temporal=True)
        with patch("src.navigation.learned._ranks", return_value=[(1000, 360, 26, 220)]):
            navigator.step(game.frame(), 0, 10, False)
            self.assertTrue(navigator.patrols.tracks)
        with patch("src.navigation.learned._ranks", return_value=[]):
            navigator.step(game.frame(), .3, 15, True)
            self.assertTrue(navigator.patrols.tracks)
            moving, yaw = navigator.step(game.frame(), 5., 0, True)
            self.assertFalse(navigator.patrols.tracks)
            self.assertIn(yaw, YAW)
            self.assertIsInstance(moving, bool)
            np.testing.assert_array_equal(navigator.planner.position, [0., 0.])
