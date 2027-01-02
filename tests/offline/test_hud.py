import math
from pathlib import Path
import tempfile
import unittest
from unittest.mock import MagicMock, patch

import numpy as np

from src.automation import quest_trials as trials
from src.navigation.camera import FloorCamera
from src.navigation.hud import BASE, HudPlanner, HudPose, UNITS, weights
from src.navigation.learned import LearnedNavigator
from src.navigation.policy import YAW
from src.navigation.terrain import PATH, STREET
from tests.offline.test_questing import FakeGame
from tools.evaluate_policy import HudSensor, run
from tools.train_horizon import evaluate
from tools.train_sidewalks import episode, utility


class HudTests(unittest.TestCase):
    def test_ocr_corrects_range_at_exposure_and_expires(self):
        pose = HudPose()
        pose.update(0., 0., 0., None)
        pose.update(.3, 0., .3, (0., 70))
        self.assertAlmostEqual(pose.distance, 70/UNITS-.3)
        pose.update(.9, 0., .6, None)
        pose.update(1.2, 0., .3, (.9, 64))
        self.assertAlmostEqual(pose.rate, 6/UNITS/.9)
        before = pose.distance
        for t, sample in [(1.3, (.9, 68)), (1.4, (1.2, 644)), (2.95, (1.3, 67))]:
            pose.update(t, 0., 0., sample)
            self.assertAlmostEqual(pose.distance, before)
        self.assertEqual(pose.rate, 0.)

    def test_parallax_during_straight_travel_does_not_rotate_camera(self):
        pose = HudPose()
        pose.update(0., 90., 0., (0., 35))
        start = pose.yaw
        angle = 90+math.degrees(math.atan2(.3, 35/UNITS))
        pose.update(.3, angle, .3, None)
        self.assertAlmostEqual(pose.yaw, start, places=3)
        pose.update(.6, angle-31, 0., None)
        self.assertAlmostEqual(pose.yaw, start+31, places=3)

    def test_distance_changes_progress_sign(self):
        pose = HudPose()
        pose.update(0., 0., 0., (0., 80))
        pose.update(1., 0., 0., (1., 84))
        self.assertLess(pose.rate, 0)
        pose.update(2., 0., 0., (2., 77))
        self.assertGreater(pose.rate, 0)

    def test_progress_and_distance_reach_action_values(self):
        votes = np.zeros((180, 430, 4), np.float32)
        scores = []
        for first in (65, 75):
            planner = HudPlanner()
            planner.observe(votes, FloorCamera(), 0., [], 0., 0, 0., (0., first))
            _, _, values = planner.observe(votes, FloorCamera(), 0., [], 1., 0, 0., (1., 70))
            scores.append(values-values[0])
        self.assertFalse(np.allclose(*scores))

    def test_camera_observations_keep_same_track_after_turn(self):
        planner = HudPlanner()
        votes = np.zeros((180, 430, 4), np.float32)
        for i, (angle, x, y) in enumerate([(0., 0., 2.), (-90., -2., 0.)]):
            action, veto, scores = planner.observe(votes, FloorCamera(), angle, [(x, y, 1.)],
                                                    i*.3, 0, 0., None)
            self.assertEqual(planner.ids, [0])
            self.assertFalse(veto.any())
            self.assertEqual(action, scores.argmax())

    def test_near_contact_still_uses_learned_scores(self):
        planner = HudPlanner()
        votes = np.zeros((180, 430, 4), np.float32)
        action, veto, scores = planner.observe(votes, FloorCamera(), 0., [(0., -.5, 1.)],
                                               0., 0, 0., None)
        self.assertFalse(veto.any())
        self.assertEqual(action, scores.argmax())

    def test_sensor_quantizes_and_delays_distance(self):
        sensor = HudSensor(13)
        angle, step, reading = sensor.sample(0., 21.2, 6., False, 0.)
        self.assertEqual((angle, step, reading), (21, 0., None))
        angle, step, reading = sensor.sample(.3, 42., 9., True, 0.)
        self.assertEqual(reading, (0., round(6.*UNITS*sensor.scale)))
        self.assertGreater(step, 0.)
        self.assertIsNone(sensor.sample(.6, 0., 9., False, 0.)[-1])

    def test_sensor_is_only_source_of_pose(self):
        observations = []

        def record(planner, votes, camera, angle, contacts, now, previous, travel, reading):
            observations.append((angle, planner.position.copy(), contacts))
            if len(observations) == 3:
                raise RuntimeError("captured")
            return 0, None, None

        with patch.object(HudSensor, "sample", return_value=(17., 0., None)), \
                patch.object(HudPlanner, "observe", record), \
                patch("tools.evaluate_policy.sense", return_value=(None, [(4., 1., 1.)])) as sense, \
                self.assertRaisesRegex(RuntimeError, "captured"):
            run((91083, "crossings", .03, False), hud=weights())
        for angle, position, contacts in observations:
            self.assertEqual(angle, 17.)
            np.testing.assert_array_equal(position, [0., 0.])
            self.assertEqual(contacts, [(4., 1., 1.)])
        self.assertTrue(all(call.args[1] == 0 for call in sense.call_args_list))

    def test_one_sample_per_completed_job(self):
        game = FakeGame()
        trial = trials.Trial(game, trials.read.caption(game.frame()))
        job = MagicMock()
        job.done.return_value = True
        job.result.return_value = 100
        initial = game.clock()
        with patch.object(trials, "ThreadPoolExecutor") as pool, \
                patch.object(trial, "frame", return_value=game.frame()), \
                patch.object(trials.read, "heading", return_value=0), \
                patch.object(LearnedNavigator, "step",
                             side_effect=[(True, 0), (True, 0), RuntimeError("done")]) as step, \
                self.assertRaisesRegex(RuntimeError, "done"):
            pool.return_value.__enter__.return_value.submit.return_value = job
            trials._follow_learned(trial, "target")
        self.assertEqual([c.kwargs["reading"] for c in step.call_args_list], [None, (initial, 100), None])
        self.assertFalse(game.forward)

    def test_training_does_not_call_test_layouts(self):
        with patch("tools.evaluate_policy.generate", side_effect=AssertionError), \
                patch("tools.evaluate_policy.slalom", side_effect=AssertionError), \
                patch("tools.evaluate_policy.gallery", side_effect=AssertionError):
            for seed in (2012, 2013):
                self.assertEqual(evaluate((seed, weights())), evaluate((seed, weights())))

    def test_terrain_preference_follows_the_observed_side(self):
        # Identical free space and objective. Mirror only the surface classes.
        votes = np.zeros((180, 430, 4), np.float32)
        votes[:, :215, PATH] = 1.
        votes[:, 215:, STREET] = 1.
        for side in (-1, 1):
            view = votes if side == -1 else votes[:, ::-1]
            planner = HudPlanner()
            action, _, scores = planner.observe(view, FloorCamera(), 0., [], 0., 0, 0., None)
            self.assertGreater(scores[1 if side < 0 else 2], scores[2 if side < 0 else 1])
            self.assertGreaterEqual(YAW[action]*side, 0)
            self.assertEqual(action, scores.argmax())

    def test_previous_model_remains_available(self):
        self.assertIsNone(HudPlanner(weights(BASE)).memory.floor)
        self.assertIsNotNone(HudPlanner().memory.floor)
        self.assertFalse(np.shares_memory(weights(BASE), weights()))

    def test_surface_memory_reprojects_and_expires(self):
        votes = np.zeros((180, 430, 4), np.float32)
        votes[:, :, STREET] = 1.
        planner = HudPlanner()
        memory = planner.memory
        memory.update(np.zeros(2), 0., 0., FloorCamera(), votes)
        y, x = np.argwhere(memory.floor[..., 0] > 0)[-1]
        memory.update(np.array([.2, 0]), 0., .3, FloorCamera(), votes*0)
        self.assertEqual(memory.floor[y, x-2, 0], 1.)
        memory.update(np.array([12., 0]), 0., .6, FloorCamera(), votes*0)
        self.assertFalse(np.isfinite(memory.seen).any())

    def test_side_training_is_reproducible_and_independent(self):
        with patch("tools.train_sidewalks.generate", side_effect=AssertionError):
            for seed in (380, 381):
                job = (seed, weights(), None)
                self.assertEqual(episode(job), episode(job))
        success = ("arrived", 50, 5, 40, 2, 1, 3)
        self.assertGreater(utility(success), utility(("arrived", 50, 45, 0, 10, 6, 3)))
        self.assertGreater(utility(success), utility(("encounter", 10, 0, 10, 0, 0, 0)))

    def test_checkpoint_validation(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/"invalid.npz"
            for invalid in (np.ones(11), np.zeros(12), np.full(12, np.nan)):
                np.savez(path, params=invalid)
                with self.assertRaises(ValueError):
                    weights(path)
        self.assertFalse(weights().flags.writeable)
        with self.assertRaises(ValueError):
            LearnedNavigator(hud=True, rollout=True)
