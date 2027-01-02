import json
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile
import zlib

import numpy as np

from src.automation import quest_trials
from src.navigation import hud, nameplates
from src.navigation.horizon import BACK, BACK_SECONDS, BACK_SPEED, DURATION, LIVE_PATH
from src.navigation.hud import LIVE, HudPlanner, closing_risk, progress_features, weights
from src.navigation.learned import LearnedNavigator
from src.navigation.terrain import BLOCKED, GRASS, PATH, STREET
from tools.nav_sim.live import Result, curb_trial, episode, floor_variation, frontage, promenade
from tools.nav_sim.recorded import apply_textures, textures
from tools.replay_policy import compare, stop_report, verify
from tools.train_live import (boundary_utility, continuity_utility, decisive_utility, drive_clip, drive_loss,
                              drive_utility, pace_utility, progress_loss,
                              progress_utility, replay_motion, side_utility, steady_utility, train, utility)
from tests.offline.test_questing import FakeGame


class NavigationTests(unittest.TestCase):
    def test_new_run_reloads_replaced_live_model_without_changing_active_policy(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(hud, "LIVE", Path(folder)/"live.npz"):
            params = weights(LIVE).copy()
            np.savez(hud.LIVE, params=params)
            first = LearnedNavigator(hud=True)
            params[4] *= 1.25
            np.savez(hud.LIVE, params=params)
            second = LearnedNavigator(hud=True)
            self.assertNotEqual(first.model_id, second.model_id)
            self.assertEqual(second.model_id, hud.model_id(params))
            self.assertNotEqual(first.planner.params[4], second.planner.params[4])

    def test_live_contact_model_recognizes_occluded_wall_on_unmarked_ground(self):
        from src.navigation.camera import FloorCamera
        from src.navigation import clearance
        from src.navigation.horizon import LIVE_WALK
        from tools.nav_sim.camera import render, sense
        from tools.nav_sim.world import Box, World

        model = weights(LIVE)
        self.assertEqual(len(model), hud.DRIVE_SIZE)
        wall = Box(-3., .18, 3., .5, .41)
        for boxes, blocked in [((wall,), True), ((), False)]:
            world = World((0., 0.), (2., 0.), (), boxes, (), 0., 4., 1.)
            votes, _ = sense(render(world, world.start, 0., 0.), 0., np.random.default_rng(0), 0.)
            votes[:, 199:231] = 0.
            risk = clearance.risk(votes, FloorCamera(), 0., False, model[34:hud.CLEARANCE_SIZE])
            np.testing.assert_array_equal(risk[~LIVE_WALK], 0.)
            self.assertEqual(bool(risk[0] > .5), blocked)

    def test_contact_cost_fit_preserves_signed_network_and_prior_controller(self):
        base = weights(LIVE)[:hud.CLEARANCE_SIZE]
        pool = unittest.mock.Mock()
        pool.map.return_value = [Result("arrived", 9., 0., 0., 0, 0., 0., 1., 0.)]*64
        with tempfile.TemporaryDirectory() as folder, patch("builtins.print"):
            output = Path(folder)/"contact.npz"
            train(pool, base[:33], 379, 8, 1, output, contact=base[34:])
            model = weights(output)
        np.testing.assert_array_equal(model[:33], base[:33])
        np.testing.assert_array_equal(model[34:], base[34:])
        self.assertTrue((model[34:] < 0.).any())
        layouts = {job[1] for job in pool.map.call_args.args[1]}
        self.assertIn("varied-facing", layouts)
        self.assertFalse({"wall", "flush"} & layouts)

    def test_legacy_contact_defaults_and_invalid_continuity_checkpoint(self):
        model = weights(LIVE)
        legacy = HudPlanner(model[:hud.CLEARANCE_SIZE])
        self.assertEqual((legacy.stop_cost, legacy.contact_power), (0., 2.))
        with tempfile.TemporaryDirectory() as folder:
            output = Path(folder)/"invalid.npz"
            for index in (-2, -1):
                invalid = model.copy()
                invalid[index] = 0.
                np.savez(output, params=invalid)
                with self.assertRaises(ValueError):
                    weights(output)

    def test_transition_cost_only_charges_when_releasing_forward(self):
        from src.navigation.horizon import LIVE_WALK
        from src.navigation.camera import FloorCamera
        model = weights(LIVE)
        votes = np.zeros((180, 430, 4), np.float32)
        for moving in (False, True):
            def scores(params):
                planner = HudPlanner(params)
                planner.running = moving
                return planner.observe(votes, FloorCamera(), 0., [], 0., 0., 0., None)[2]
            free = model.copy()
            free[hud.CLEARANCE_SIZE] = 0.
            diff = scores(free)-scores(model)
            np.testing.assert_allclose(diff, moving*model[hud.CLEARANCE_SIZE]*(~LIVE_WALK), atol=1e-5)

    def test_continuity_fit_charges_stops_and_keeps_perception_fixed(self):
        model = weights(LIVE)
        success = Result("arrived", 10., 0., 0., 0, 0., 0., 1., 0.)
        for change in (dict(stops=3), dict(stationary=1.), dict(outcome="encounter")):
            self.assertLess(continuity_utility(replace(success, **change)), continuity_utility(success))
        pool = unittest.mock.Mock()
        pool.map.return_value = [success]*64
        with tempfile.TemporaryDirectory() as folder, patch("builtins.print"):
            output = Path(folder)/"continuous.npz"
            train(pool, model[:hud.CLEARANCE_SIZE], 67, 8, 1, output, continuity=True)
            new = weights(output)
        self.assertEqual(new.size, hud.CONTINUITY_SIZE)
        self.assertTrue((new[-2:] > 0.).all())
        np.testing.assert_array_equal(new[:-2], model[:hud.CLEARANCE_SIZE])

    def test_repeated_pivots_and_alternating_turns_cost_more(self):
        history = hud.MotionHistory()
        once = history.update(False, 34.5, 0.)
        repeated = history.update(False, -34.5, 0.)
        self.assertGreater(repeated[10, 0], once[10, 0])
        self.assertGreater(repeated[10, 1], once[10, 1])
        self.assertGreater(repeated[2, 2], repeated[1, 2])
        self.assertLess(repeated[0, 3], repeated[9, 3])
        success = Result("arrived", 10., 0., 0., 0, 0., 0., 1., 0.)
        for change in (dict(stops=1), dict(stationary=1.), dict(switches=2), dict(outcome="collision")):
            self.assertLess(drive_utility(replace(success, **change)), drive_utility(success))

    def test_drive_screen_matches_direct_scoring_and_keeps_planner_fixed(self):
        model = weights(LIVE)
        clip = (np.zeros((2, 13), np.float32), np.zeros((2, 13, 4), np.float32),
                np.zeros((2, 13), np.float32))
        scores, features, loss = clip
        features[:, 0, 0] = 1.
        scores[:, 0] = .5
        loss[:, 0] = 1.
        np.testing.assert_allclose(drive_loss(clip, np.array([[.1]*4, [.9]*4])), [1., .375])
        success = Result("arrived", 10., 0., 0., 0, 0., 0., 1., 0.)
        pool = unittest.mock.Mock()
        pool.map.side_effect = [[clip], [success]*64]
        with tempfile.TemporaryDirectory() as folder, patch("builtins.print"):
            output = Path(folder)/"drive.npz"
            train(pool, model[:hud.CONTINUITY_SIZE], 37, 8, 1, output, drive=True, recordings=["clip"])
            new = weights(output)
        np.testing.assert_array_equal(new[:-4], model[:-4])
        layouts = {job[1] for job in pool.map.call_args.args[1]}
        self.assertIn("varied-boulevard", layouts)
        self.assertIn("varied-mews", layouts)
        self.assertFalse({"switchback", "dogleg", "gardens", "terraces"} &
                         {name.removeprefix("varied-") for name in layouts})

    def test_edge_evidence_is_geometric_and_ignores_unknown_ground(self):
        from src.navigation.horizon import boundary_cost, surfaces
        votes = np.zeros((40, 40, 4), np.float32)
        votes[:, :, GRASS] = 1.
        votes[18:20, :16] = votes[:20, 24:] = [1., 0., 0., 0.]
        support = surfaces(votes, 4.)
        self.assertLess(support[19, 8, BLOCKED], .5)
        self.assertGreater(support[19, 32, BLOCKED], .5)
        self.assertEqual(surfaces(votes)[19, 8, BLOCKED], 1.)
        with np.errstate(over="raise"):
            cost = boundary_cost(np.array([.6, 2., .6, np.finfo(np.float32).max], np.float32),
                                 np.array([True, True, False, True]), 2.)
        self.assertLess(cost[0], cost[1])
        np.testing.assert_array_equal(cost[2:], [0., 0.])

    def test_unmarked_floor_preserves_real_obstacles_and_patrol_occlusion(self):
        ids = np.array([[BLOCKED, STREET, PATH, GRASS, 4, 5, 6, 7]], np.uint8)
        floor_variation(ids, True, False)
        np.testing.assert_array_equal(ids, [[BLOCKED, GRASS, GRASS, GRASS, 4, 5, 6, 7]])

    def test_boundary_training_keeps_contact_costs_and_reserves_evaluation_maps(self):
        base = weights(LIVE)[:29]
        success = Result("arrived", 9., 0., 0., 0, 0., 0., 1., 0.)
        for change in (dict(street=1.), dict(entries=1), dict(exposure=.6), dict(outcome="encounter")):
            self.assertLess(boundary_utility(replace(success, **change)), boundary_utility(success))
        self.assertEqual(boundary_utility(replace(success, sidewalk=9.)), boundary_utility(success))
        pool = unittest.mock.Mock()
        pool.map.return_value = [success]*56
        with tempfile.TemporaryDirectory() as folder, patch("builtins.print"):
            output = Path(folder)/"metrics.npz"
            train(pool, base, 123, 7, 1, output, boundary=True)
            params = weights(output)
        self.assertEqual(params.shape, (32,))
        self.assertEqual(params[13], 1.)
        np.testing.assert_array_equal(params[:4], base[:4])
        layouts = {job[1] for job in pool.map.call_args.args[1]}
        self.assertIn("varied-flank", layouts)
        self.assertFalse({"pack", "intercept", "unmarked", "parallel", "rear"} & layouts)

    def test_passing_training_keeps_path_neutral_and_uses_fresh_crossings(self):
        params = weights(LIVE)[:32]
        pool = unittest.mock.Mock()
        pool.map.return_value = [Result("arrived", 8., 0., 0., 0, 0., 0., 1., 0.)]*64
        with tempfile.TemporaryDirectory() as folder, patch("builtins.print"):
            output = Path(folder)/"passing.npz"
            for seed in (200, 300):
                train(pool, params, seed, 8, 1, output, passing=True)
                params = weights(output)
                self.assertEqual(params.shape, (33,))
                self.assertEqual(params[13], 1.)
                jobs = pool.map.call_args.args[1]
                self.assertEqual([s for s, _, _ in jobs], list(range(seed, seed+8))*8)
                layouts = {job[1] for job in jobs}
                self.assertIn("varied-sweep", layouts)
                self.assertFalse({"pack", "intercept", "unmarked", "parallel", "rear"} & layouts)

    def test_continued_velocity_penalizes_intercept_but_not_parallel_motion(self):
        base = np.r_[weights(LIVE)[:29], 3., 2., .8]
        def forward_score(params, start, end):
            planner = HudPlanner(params)
            planner.tracker.tracks = [unittest.mock.Mock(radius=1.)]
            scores = np.zeros(BACK+1, np.float32)

            def predict(now, times):
                points = np.tile(np.array(start, np.float32), (1, len(times), 1))
                if planner.passing is not None:
                    points[:, -1] = end
                return points, None

            with patch.object(planner.tracker, "predict", side_effect=predict), \
                    patch.object(planner, "decide", return_value=(0, None, scores)):
                return planner.observe(None, None, 0., [], 0., 0., 0., None)[2][0]

        passed = np.r_[base, 5.]
        for start, end, crossing in [((1.3, 0.), (1.3, 1.68), False),
                                     ((1.3, 1.68), (0., 1.68), True)]:
            difference = forward_score(base, start, end)-forward_score(passed, start, end)
            if crossing:
                self.assertGreater(difference, 4.)
            else:
                self.assertAlmostEqual(difference, 0.)

    def test_closing_risk_checks_entire_sweep_and_tracks_behind(self):
        # Equal endpoint ranges can hide a crossing. A lateral pass at fixed
        # separation, or moving away, should add no closing cost.
        side = np.array([[[1., 0.], [1., 0.], [1., -1.], [-1., 0.]]])
        rear = np.array([[[0., -1.], [0., -.25], [0., -1.5], [0., -1.]]])
        parallel, escape, crossing = closing_risk(side, np.ones(1))
        self.assertEqual((parallel, escape), (0., 0.))
        self.assertGreater(crossing, .6)
        merged = closing_risk(np.concatenate((side, rear)), np.ones(2))
        self.assertGreater(merged[0], .5)
        np.testing.assert_allclose(merged[1:], [0., crossing])

    def test_decisive_planner_penalizes_forward_motion_away_from_goal(self):
        params = np.r_[weights(LIVE)[:23], .1, 1., .3, .05, 2., 1.]
        scores = np.full(BACK+1, -5., np.float32)
        scores[0], scores[9] = .5, 0.

        def action(heading):
            planner = HudPlanner(params)
            with patch.object(planner, "decide", return_value=(0, np.zeros_like(scores, bool), scores)):
                return planner.observe(None, None, heading, [], 0., 0., 0., None)[0]

        self.assertEqual(action(0.), 0)
        self.assertEqual(action(180.), 9)

    def test_unseen_pursuit_affects_actions_until_track_expires(self):
        from src.navigation.camera import FloorCamera
        planner = HudPlanner(np.r_[weights(LIVE)[:27], 6., .4])
        clear = np.zeros((180, 430, 4), np.float32)
        camera = FloorCamera()
        planner.observe(clear, camera, 0., [(0., 1.6, 1.)], 0., 0., 0., None)
        # Turn around, no new detections. The remembered patrol is behind.
        with patch("src.navigation.hud.closing_risk", wraps=closing_risk) as risk:
            planner.observe(clear, camera, 180., [], .4, 0., 0., None)
            relative = risk.call_args.args[0]
            self.assertGreater(relative[0, 0, 1], 0.)
            self.assertGreater(np.linalg.norm(relative[0, 1]), np.linalg.norm(relative[0, BACK+1]))
            risk.reset_mock()
            planner.observe(clear, camera, 180., [], 4., 0., 0., None)
            risk.assert_not_called()

    def test_progress_refit_retains_new_clearance_features(self):
        base = np.r_[weights(LIVE)[:27], 6., .4]
        pool = unittest.mock.Mock()
        pool.map.side_effect = [[], [Result("arrived", 10., 0., 5., 0, 0., 0., 1., 0.)]*32]
        with tempfile.TemporaryDirectory() as folder, patch("builtins.print"):
            output = Path(folder)/"progress.npz"
            train(pool, base, 700, 4, 1, output, progress=True, recordings=["clip"])
            model = weights(output)
        frozen = pool.map.call_args_list[0].args[1][0][1]
        np.testing.assert_array_equal(frozen[23:27], np.zeros(4))
        np.testing.assert_array_equal(model[27:], base[27:])
        np.testing.assert_array_equal(frozen[27:], base[27:])

    def test_decisive_fit_preserves_wall_and_contact_costs(self):
        base = weights(LIVE)[:27]
        success = Result("arrived", 10., 0., 5., 0, 0., 0., 1., 0.)
        for change in (dict(backsteps=1), dict(away=.5), dict(stationary=.5),
                       dict(switches=1), dict(outcome="encounter")):
            self.assertGreater(decisive_utility(success), decisive_utility(replace(success, **change)))
        pool = unittest.mock.Mock()
        pool.map.return_value = [success]*32
        with tempfile.TemporaryDirectory() as folder, patch("builtins.print"):
            output = Path(folder)/"decisive.npz"
            train(pool, base, 600, 4, 1, output, decisive=True)
            model = weights(output)
        self.assertEqual(model.shape, (29,))
        np.testing.assert_array_equal(model[:4], base[:4])
        np.testing.assert_array_equal(model[10:14], base[10:14])
        self.assertFalse({"parallel", "rear"} & {j[1] for j in pool.map.call_args.args[1]})

    def test_curb_benchmarks_separate_parallel_passing_from_pursuit(self):
        for seed in range(20):
            world = curb_trial(seed, rear=False)
            patrol, = world.patrols
            self.assertGreater(patrol.clearance(world.start, world.goal, 0., 10.), 0.)
            world = curb_trial(seed, rear=True)
            patrol, = world.patrols
            self.assertLess(patrol.at(0.)[1], world.start[1])
            self.assertLess(patrol.clearance(world.start, world.start, 0., 10.), 0.)

    def test_reverse_history_uses_signed_motion_and_allows_emergency_escape(self):
        planner = HudPlanner(np.r_[weights(LIVE)[:23], .1, .7, .3, .1])
        scores = np.full(BACK+1, -5., np.float32)
        scores[0], scores[BACK] = 0., .6

        def observe(now, travel):
            return planner.observe(None, None, 0., [], now, 0., travel, None)[0]

        with patch.object(planner, "decide", return_value=(BACK, np.zeros_like(scores, bool), scores)):
            self.assertEqual(observe(0., 0.), BACK)
            self.assertEqual(observe(.3, 0.), BACK)
            self.assertEqual(observe(.6, -.1), 0)
            self.assertEqual(observe(6., .1), BACK)
            scores[BACK] = 50.
            self.assertEqual(observe(6.3, -.1), BACK)
        self.assertLess(progress_features(0., 0.)[0, 3], progress_features(180., 0.)[0, 3])

    def test_progress_fit_preserves_base_and_prices_reverse_above_forward(self):
        base = weights(LIVE)[:23]
        success = Result("arrived", 10., 0., 5., 0, 0., 0., 1., 0.)
        self.assertGreater(progress_utility(success), progress_utility(replace(success, backsteps=3)))
        self.assertGreater(progress_utility(success), progress_utility(replace(success, away=1.)))
        pool = unittest.mock.Mock()
        pool.map.side_effect = [[], [success]*32]
        with tempfile.TemporaryDirectory() as folder, patch("builtins.print"):
            output = Path(folder)/"progress.npz"
            train(pool, base, 600, 4, 1, output, progress=True)
            model = weights(output)
        np.testing.assert_array_equal(model[:23], base)
        self.assertEqual(model.shape, (27,))
        self.assertTrue((model[23:] > 0).all())
        scores = np.zeros((1, BACK+1), np.float32)
        scores[0, BACK] = .01
        features = progress_features(0., 2.)[None]
        self.assertEqual(progress_loss((scores, features, scores), model), 0.)

    def test_parallel_perception_uses_same_frame_and_propagates_failures(self):
        frame = np.zeros((1440, 3440, 3), np.uint8)
        frame.flags.writeable = False
        records = []
        with ThreadPoolExecutor(max_workers=2) as pool:
            for worker in (None, pool):
                navigator = LearnedNavigator(hud=True)
                navigator.record_step = lambda votes, row: records.append((votes, row))
                navigator.step(frame, 0., 25., False, vision_pool=worker)
            np.testing.assert_array_equal(records[0][0], records[1][0])
            self.assertEqual(records[0][1], records[1][1])
            with patch("src.navigation.learned.segment", side_effect=RuntimeError("terrain lost")), \
                    self.assertRaisesRegex(RuntimeError, "terrain lost"):
                navigator.step(frame, .3, 18., True, vision_pool=pool)
            self.assertEqual(len(records), 2)

    def test_run_fraction(self):
        trial = quest_trials.Trial(FakeGame(), "")
        trial.inputs = [("a", 0, .5), ("w", .1, .25), ("w", 1., 2.)]
        trial.walk_start = 2.8
        self.assertAlmostEqual(trial.walking_time(.2, 3.), 1.25)
        self.assertAlmostEqual(trial.walking_time(1.9, 2.1), .1)
        self.assertEqual(trial.walking_time(None, 3.), 0.)

    def test_retreat_is_bounded_and_only_in_learned_trials(self):
        trial = quest_trials.Trial(FakeGame(), "")
        with self.assertRaises(RuntimeError):
            trial.hold("s", BACK_SECONDS)
        trial.learned = True
        with trial.pressed("w"), self.assertRaises(RuntimeError):
            trial.hold("s", BACK_SECONDS)
        with self.assertRaises(RuntimeError):
            trial.hold("s", 1.)
        with self.assertRaises(RuntimeError):
            trial.hold("x", BACK_SECONDS)
        start = trial.clock()
        trial.hold("s", BACK_SECONDS)
        self.assertAlmostEqual(trial.walking_time(start, trial.clock()), -BACK_SPEED*BACK_SECONDS)

    def test_new_policy_uses_actual_pulse_limits(self):
        self.assertAlmostEqual(float(DURATION.min()), .24)
        self.assertAlmostEqual(float(DURATION.max()), .48)
        self.assertAlmostEqual(float(LIVE_PATH[0, 0, 1]), .24*1.4)

    def test_policy_backstep_releases_w_before_s(self):
        game = FakeGame()
        trial = quest_trials.Trial(game, quest_trials.read.caption(game.frame()))
        trial.learned = True
        trial.stall_limit = 1
        scores = np.zeros(BACK+1)
        veto = np.zeros(BACK+1, bool)
        choices = [(0, veto, scores), (BACK, veto, scores), RuntimeError("done")]
        with patch.object(quest_trials.read, "heading", return_value=0), \
                patch.object(quest_trials.read, "distance", return_value=None), \
                patch("src.navigation.learned.segment", return_value=np.zeros((180, 430, 4), np.float32)), \
                patch("src.navigation.hud.HudPlanner.observe", side_effect=choices), \
                self.assertRaisesRegex(RuntimeError, "done"):
            quest_trials._follow_learned(trial, "talktotarget")
        self.assertEqual(game.keys, ["w", "s"])
        self.assertFalse(game.forward)

    def test_archive_round_trip_and_corruption(self):
        trial = quest_trials.Trial(FakeGame(), "")
        trial.samples = [(0., None, 0, b"masked thumbnail not used")]
        trial.index = 0
        navigator = LearnedNavigator(hud=True)
        navigator.record_step = trial.record_step
        navigator.walk_seconds = .23
        frame = np.zeros((1440, 3440, 3), np.uint8)
        votes = np.zeros((180, 430, 4), np.float32)
        votes[50:120, :, 1] = .622328
        votes[100:104, :140, 0] = .914
        with patch("src.navigation.learned.segment", return_value=votes), \
                patch("src.navigation.learned._ranks", return_value=[(756, 381, 29, 211)]):
            for i, stamp in enumerate((10., 10.34, 10.83, 16.)):
                navigator.step(frame, stamp, .371+11*i, bool(i), previous_turn=-12,
                               reading=(stamp-.25, 200-i))
        self.assertEqual([s["reset"] for s, _ in trial.observations], [True, False, False, True])
        for sample, _ in trial.observations:
            self.assertEqual(sample["params"] is not None, sample["reset"])
        with tempfile.TemporaryDirectory() as folder, patch.object(quest_trials, "data_folder",
                                                                  return_value=Path(folder)):
            trial.review(False)
            path = Path(folder)/"navigation"/"interrupted.zip"
            self.assertEqual(verify(path), 4)
            live = weights(LIVE)
            scores, features, _ = drive_clip((path, live[:-4]))
            np.testing.assert_allclose(scores-features @ live[-4:],
                                       [s["scores"] for s, _ in trial.observations], atol=1e-5)
            report = stop_report(path, live, (0., 1.))
            self.assertEqual(report["samples"], 4)
            self.assertLessEqual(report["releases_at_1"], report["releases_at_0"])
            summary = compare(path, weights(LIVE))
            self.assertEqual(summary["changed_from_recording"], 0)
            self.assertEqual(summary["observations"], 4)
            self.assertAlmostEqual(summary["recorded_seconds"], .83)
            # The live model may use paving on these frames. The measured
            # sensitivity must match a replay with equal street/path weights.
            neutral = weights(LIVE).copy()
            neutral[12:14] = neutral[12:14].mean()
            ablated = compare(path, neutral)
            self.assertEqual(summary["affected_by_terrain_preference"], ablated["changed_from_recording"])
            self.assertEqual(ablated["affected_by_terrain_preference"], 0)
            trial.observations[1][0]["scores"][0] += 10.
            trial.review(False)
            with self.assertRaisesRegex(ValueError, "observation 1"):
                verify(path)
            with ZipFile(path, "w") as archive:
                archive.writestr("run.json", json.dumps(dict(views=[])))
            with self.assertRaisesRegex(ValueError, "approximate"):
                verify(path)

    def test_fusion_respects_existing_and_overlapping_contacts(self):
        peaks = [(1., 500, 404, 27), (.98, 490, 360, 28), (.87, 890, 300, 27)]
        existing = [(506, 401, 28, 211)]
        with patch.object(nameplates, "proposals", return_value=peaks):
            ranks = list(nameplates.augment(np.zeros((2, 2, 3)), existing))
        self.assertEqual(ranks, existing+[(490, 360, 28, 196)])

    def test_training_uses_separate_world_families(self):
        with patch("tools.nav_sim.live.generate", side_effect=AssertionError), \
                patch("tools.nav_sim.live.slalom", side_effect=AssertionError), \
                patch("tools.nav_sim.live.gallery", side_effect=AssertionError):
            for i in (10, 11, 12):
                job = i, "training", weights(LIVE)
                row = episode(job)
                self.assertEqual(episode(job), row)
                self.assertTrue(np.isfinite(utility(row)))

    def test_connected_sidewalk_benchmark(self):
        for seed in range(25):
            world = promenade(seed)
            x, y = np.linspace(world.start, world.goal, 101).T
            edge = world.district.center(y)+x
            self.assertTrue((world.floor(edge, y) == PATH).all())
            self.assertIn(STREET, world.floor(x, y))
        row = episode((21, "promenade", weights(LIVE)))
        self.assertLessEqual(row.paved_distance, row.travel)
        self.assertLessEqual(row.street+row.sidewalk, row.elapsed+1e-6)

    def test_reward_for_sidewalk_distance_not_waiting(self):
        success = Result("arrived", 10., 0., 5., 0, 0., 0., 1., 0., 0, 5., 10.)
        self.assertGreater(side_utility(success), side_utility(replace(success, paved_distance=0.)))
        self.assertGreater(side_utility(success), side_utility(replace(success, entries=2)))
        self.assertAlmostEqual(side_utility(success), side_utility(replace(success, sidewalk=8.)))
        self.assertGreater(side_utility(success), side_utility(replace(success, outcome="encounter")))

    def test_recorded_noise_uses_only_votes_and_preserves_sensor_mask(self):
        votes = np.zeros((180, 430, 4), "<f4")
        votes[50:150, :, PATH] = .8
        votes[50:150, :, STREET] = .2
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/"trial.zip"
            with ZipFile(path, "w") as archive:
                archive.writestr("run.json", json.dumps({"policy": [{"votes": "frame"}]}))
                archive.writestr("frame", zlib.compress(votes.tobytes()))
            bank = textures([path], 10)
        self.assertTrue((bank[STREET, :, :, STREET] == 1.).all())
        sensor = np.zeros_like(votes)
        sensor[50:150, :, PATH] = 1.
        sensor[80:144, 199:231] = 0.
        missing = sensor.sum(-1) == 0
        apply_textures(sensor, bank, np.random.default_rng(13))
        self.assertTrue((sensor[missing] == 0).all())
        self.assertTrue((sensor[..., STREET] == np.float32(.2)).any())
        self.assertTrue((sensor[..., PATH] == 1.).any())

    def test_pace_training_penalizes_stops_and_freezes_perception_and_safety_weights(self):
        success = Result("arrived", 10., 0., 5., 0, 0., 0., 1., 0.)
        for change in (dict(backsteps=2), dict(stationary=1.), dict(elapsed=11.),
                       dict(outcome="encounter"), dict(outcome="collision")):
            self.assertGreater(pace_utility(success), pace_utility(replace(success, **change)))
        base = weights(LIVE)
        pool = unittest.mock.Mock()
        pool.map.return_value = [success]*32
        with tempfile.TemporaryDirectory() as folder, patch("builtins.print"):
            output = Path(folder)/"pace.npz"
            train(pool, base, 600, 4, 2, output, pace=True)
            model = weights(output)
        self.assertEqual(np.flatnonzero(model != base).tolist(), [4, 5, 6, 14, 17])

    def test_steady_training_pairs_replays_and_keeps_safety_costs(self):
        base = weights(LIVE)
        success = Result("arrived", 10., 0., 5., 0, 0., 0., 1., 0.)
        self.assertGreater(steady_utility(success), steady_utility(replace(success, switches=4)))
        self.assertGreater(steady_utility(success), steady_utility(replace(success, outcome="encounter")))
        pool = unittest.mock.Mock()
        pool.map.side_effect = [[success]*32, [1., 2.]*8]
        with tempfile.TemporaryDirectory() as folder, patch("builtins.print"):
            output = Path(folder)/"steady.npz"
            train(pool, base, 600, 4, 1, output, steady=True, recordings=["a", "b"])
            model = weights(output)
        self.assertEqual(np.flatnonzero(model != base).tolist(), [4, 5, 6, 8, 9, 14, 16, 17])
        fn, jobs = pool.map.call_args.args
        self.assertIs(fn, replay_motion)
        self.assertEqual([path for path, _ in jobs], ["a", "b"]*8)

    def test_replay_motion_penalizes_turn_reversals_and_backsteps(self):
        def measure(action, count=1):
            samples = [(i, {"previous": 12}, action, None, None) for i in range(count)]
            with patch("tools.replay_policy.policy_steps", return_value=samples):
                return replay_motion(("clip", weights(LIVE)))

        self.assertLess(measure(0), measure(BACK))
        self.assertLess(measure(2), measure(1))
        self.assertEqual(measure(1), measure(1, 3))

    def test_replay_counts_turn_changes_across_straight_steps_but_not_resets(self):
        def steps(*args):
            for i, action in enumerate((1, 0, 2, BACK, 1)):
                sample = dict(action=action, previous=0, reset=i in (0, 4), now=i, travel=0)
                yield i, sample, action, None, planner

        planner = unittest.mock.Mock()
        planner.memory.seen = np.full((200, 200), -100.)
        with patch("tools.replay_policy.policy_steps", side_effect=steps):
            result = compare("clip", weights(LIVE))
        self.assertEqual(result["turn_switches"], 1)
        self.assertEqual(result["straight_forward_choices"], 1)
        self.assertEqual(result["retreat_choices"], 1)

    def test_joint_training_pairs_new_streets_and_freezes_unrelated_weights(self):
        base = weights(LIVE)
        pool = unittest.mock.Mock()
        pool.map.return_value = [Result("arrived", 1., 0., 0., 0, 0., 0., 1., 0.)]*32
        with tempfile.TemporaryDirectory() as folder, patch("builtins.print"):
            output = Path(folder)/"joint.npz"
            train(pool, base, 600, 4, 2, output, joint=True)
            model = weights(output)
        self.assertEqual(set(np.flatnonzero(model != base)), {0, 2, 12, 13})
        for k, call in enumerate(pool.map.call_args_list):
            jobs = call.args[1]
            self.assertEqual([s for s, _, _ in jobs], list(range(600+4*k, 604+4*k))*8)
            self.assertEqual({layout for _, layout, _ in jobs}, {"avenue", "training", "frontage"})

    def test_frontage_has_clear_endpoints(self):
        for seed in range(100):
            world = frontage(seed)
            for pos in (world.start, world.goal):
                self.assertFalse(any(b.intersects(pos, pos) for b in world.boxes))

    def test_side_training_freezes_nonterrain_weights_and_pairs_scenarios(self):
        base = weights(LIVE)
        pool = unittest.mock.Mock()
        pool.map.return_value = [Result("arrived", 1., 0., 0., 0, 0., 0., 1., 0.)]*16
        with tempfile.TemporaryDirectory() as folder, patch("builtins.print"):
            output = Path(folder)/"learned.npz"
            train(pool, base, 300, 2, 2, output, sides=True)
            model = weights(output)
            mask = np.ones_like(base, bool)
            mask[12:14] = False
            np.testing.assert_array_equal(model[mask], base[mask])
        for k, call in enumerate(pool.map.call_args_list):
            jobs = call.args[1]
            self.assertEqual([s for s, _, _ in jobs], [300+2*k, 301+2*k]*8)
            self.assertEqual({layout for _, layout, _ in jobs}, {"avenue"})
