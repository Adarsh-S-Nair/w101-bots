import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np

from src.navigation.camera import FloorCamera
from src.navigation.learned import LearnedNavigator
from src.navigation.rollout import (BearingHistory, RolloutPlanner, WALK, YAW,
                                    rotate, weights)
from tests.offline.test_questing import FakeGame
from tools.evaluate_policy import run
from tools.train_detours import checkpoint, corridor


class RolloutTests(unittest.TestCase):
    def setUp(self):
        self.camera = FloorCamera()
        self.votes = np.zeros((180, 430, 4), np.float32)

    def test_bearing_triangulation_is_relative(self):
        for offset in (np.array([0., 0.]), np.array([-450., 300.])):
            tracker = BearingHistory()
            tracker.estimate(offset, np.pi/4)
            estimate = tracker.estimate(offset+[2., 0.], 0.)
            self.assertAlmostEqual(estimate, 2., places=2)

    def test_risk_calibration(self):
        wall, patrol, reward = weights()
        for costs in (wall, patrol):
            self.assertTrue((costs >= 0).all())
            self.assertTrue((np.diff(costs, axis=-1) <= 0).all())
        self.assertGreater(wall[0], wall[-1])
        self.assertGreater(patrol[1, 20], patrol[1, 80])
        self.assertTrue(np.isfinite(reward).all())

    def test_reject_nonfinite_model(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/"corrupt.npz"
            wall, patrol, reward = weights()
            np.savez(path, wall=wall, patrol=patrol, reward=reward*np.nan)
            with self.assertRaises(ValueError):
                weights(path)

    def test_camera_frame_invariance_and_unobstructed_goal(self):
        with np.errstate(over="raise", invalid="raise"):
            for angle in (0, 90, -90, 180):
                action, veto, scores = RolloutPlanner().decide(
                    self.votes, self.camera, 0, angle, [], 0.)
                self.assertFalse(veto.any())
                self.assertTrue(WALK[action])
                self.assertEqual(YAW[action], 0)
                self.assertEqual(scores.argmax(), action)

    def test_mirrored_crossing_affects_scores_before_veto(self):
        for side in [-1, 1]:
            for yaw in (0, 90):
                planner = RolloutPlanner()
                for i in range(8):
                    x, y = rotate(np.array([side*(2.6-.2*i), 1.65]), yaw)
                    action, veto, scores = planner.decide(
                        self.votes, self.camera, 0, yaw, [(x, y, .86)], i*.3)
                self.assertEqual(planner.ids, [0])
                self.assertFalse(veto.any())
                self.assertEqual(action, scores.argmax())
                self.assertLess(side*YAW[action], 0)

    def test_emergency_mask_is_separate_from_scoring(self):
        planner = RolloutPlanner()
        planner.reward = np.zeros_like(planner.reward)
        action, veto, scores = planner.decide(self.votes, self.camera, 0, 0, [(0., .55, 1.)], 0.)
        self.assertTrue(veto[WALK].all())
        self.assertEqual(scores.max(), scores.min())
        self.assertFalse(WALK[action])

    def test_missing_detection_survives_turn_but_expires(self):
        planner = RolloutPlanner()
        planner.decide(self.votes, self.camera, 0, 0, [(0., 2., .85)], 0.)
        planner.decide(self.votes, self.camera, -130, 130, [], 2.7)
        self.assertEqual(len(planner.tracker.tracks), 1)
        planner.decide(self.votes, self.camera, -130, 130, [], 4.)
        self.assertFalse(planner.tracker.tracks)

    def test_camera_discontinuity_clears_memory_and_keeps_model(self):
        game = FakeGame()
        navigator = LearnedNavigator(rollout=True)
        with patch("src.navigation.learned._ranks", return_value=[]):
            navigator.step(game.frame(), 0., 0., False)
            navigator.step(game.frame(), 5., 0., True)
        self.assertIsInstance(navigator.planner, RolloutPlanner)
        self.assertEqual(len(navigator.planner.bearings.samples), 1)

    def test_camera_episode_repeats_without_shared_state(self):
        trial = (11793, "crossings", .04, False)
        self.assertEqual(run(trial, rollout=True), run(trial, rollout=True))

    def test_checkpoint_isolation_and_training_world_reproducibility(self):
        wall, patrol, reward = weights()
        candidate = checkpoint(np.r_[reward, 1.3, .8])
        self.assertFalse(np.shares_memory(candidate[0], wall))
        self.assertFalse(np.shares_memory(candidate[1], patrol))
        self.assertEqual(corridor(418), corridor(418))
        self.assertNotEqual(corridor(418), corridor(419))
        outcome, *_ = run((418, None, .035, False), rollout=True,
                          world=corridor(418), checkpoint=candidate)
        self.assertIn(outcome, ("encounter", "collision", "arrived", "timeout"))

    def test_id_matching_uses_separate_near_term_model(self):
        tracker = RolloutPlanner().tracker
        tracker.update([(1., 2., .86)], 0.)
        baseline = tracker.predict(.3, np.zeros(1), association=True)
        with patch.object(tracker, "projection", tuple(np.zeros_like(w) for w in tracker.projection)):
            matching = tracker.predict(.3, np.zeros(1), association=True)
            for a, b in zip(matching, baseline):
                np.testing.assert_array_equal(a, b)
            self.assertEqual(tracker.update([(1., 2., .86)], .3), [0])
