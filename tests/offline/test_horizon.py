import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np

from src.navigation.camera import FloorCamera
from src.navigation.horizon import Horizon, MOVING, PATH, TURN, surfaces, weights
from src.navigation.learned import LearnedNavigator
from src.navigation.policy import WALK, YAW
from src.navigation.temporal import DT
from src.navigation.terrain import BLOCKED, STREET
from tools.evaluate_policy import run
from tools.train_horizon import evaluate, utility


class HorizonTests(unittest.TestCase):
    def setUp(self):
        self.votes = np.zeros((180, 430, 4), np.float32)
        self.camera = FloorCamera()

    def test_unseen_wall_base_is_not_mapped_as_blocked_ground(self):
        self.votes[50:100, 10:30, BLOCKED] = 1
        self.votes[100:, 10:20, STREET] = 1
        observed = surfaces(self.votes)
        self.assertEqual(observed[99, 15, BLOCKED], 1)
        self.assertEqual(observed[80, 15].sum(), 0)
        self.assertEqual(observed[:, 20:].sum(), 0)
        np.testing.assert_array_equal(observed[100:], self.votes[100:])
        self.assertEqual(self.votes[80, 15, BLOCKED], 1)

    def test_first_step_matches_evaluator(self):
        count = len(PATH)//len(YAW)
        angles = np.clip(YAW, -115*DT, 115*DT)
        np.testing.assert_array_equal(TURN[:, 0], angles.repeat(count))
        np.testing.assert_array_equal(MOVING[:, 0], WALK.repeat(count))
        mid = np.radians(angles/2)
        expected = DT*WALK[:, None]*np.stack((np.sin(mid), np.cos(mid)), axis=1)
        np.testing.assert_allclose(PATH[:, 0], expected.repeat(count, 0), atol=1e-6)

    def test_no_route_or_compass_preference(self):
        for yaw in (0, 90, 180, -90):
            action, veto, scores = Horizon().decide(self.votes, self.camera, 0., yaw, [], 0.)
            self.assertTrue(np.isfinite(scores).all())
            self.assertFalse(veto.any())
            self.assertTrue(WALK[action])
            self.assertEqual(YAW[action], 0.)

    def test_forecasts_change_rank_before_emergency_mask(self):
        action, veto, scores = Horizon().decide(
            self.votes, self.camera, 0., 0., [(0., 1.4, 1.)], 0.)
        self.assertFalse(veto.any())
        self.assertGreater(scores[action], scores[0])

    def test_checkpoint_validation(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/"candidate.npz"
            for invalid in (np.ones(7), np.ones(8)*np.nan, np.zeros(8)):
                np.savez(path, params=invalid)
                with self.assertRaises(ValueError):
                    weights(path)
        self.assertFalse(weights().flags.writeable)

    def test_offline_episodes_do_not_share_memory(self):
        trial = (185329, "gallery", .035, False)
        result = run(trial, horizon=weights())
        self.assertEqual(result, run(trial, horizon=weights()))

    def test_replay_mode_is_explicit(self):
        self.assertIsInstance(LearnedNavigator(horizon=True).planner, Horizon)
        with self.assertRaises(ValueError):
            LearnedNavigator(horizon=True, rollout=True)

    def test_training_uses_independent_worlds(self):
        with patch("tools.evaluate_policy.slalom", side_effect=AssertionError):
            for seed in (1092, 1093):
                self.assertTrue(np.isfinite(utility(evaluate((seed, weights())))))
