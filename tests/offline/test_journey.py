"""Offline action features, physics, camera and held-out evaluation boundaries."""
from dataclasses import replace
from pathlib import Path
import json
from types import SimpleNamespace
import tempfile
import unittest
from unittest.mock import Mock, patch

import numpy as np

from src.navigation import exposure, hud, patrol_body
from src.navigation.horizon import LIVE_YAW
from tools import train_journey as train
from tools.nav_sim.camera import render
from tools.nav_sim.live import Result, slide
from tools.nav_sim.streets import street
from tools.nav_sim.world import Box, World


class JourneyTests(unittest.TestCase):
    def test_replay_mines_only_fresh_solvable_training_failures_once(self):
        pool = Mock()
        success = Result("arrived", 10., 0., 0., 0, 0., 0., 1., 0.)
        def fake(fn, jobs, **kwargs):
            rows = [success]*len(jobs)
            if jobs[0][0] == 42:
                rows[0] = replace(success, outcome="encounter")
                rows[9:18] = [rows[0]]*9
            return rows
        pool.map.side_effect = fake
        with tempfile.TemporaryDirectory() as tmp, patch("builtins.print"):
            train.fit(pool, hud.weights(hud.LIVE), 42, 3, 4, Path(tmp)/"candidate.npz", mine=True)
        groups = [{j[0] for j in call.args[1]} for call in pool.map.call_args_list]
        self.assertEqual(groups[1], {42, 46, 47, 48, 49})
        self.assertEqual(groups[2], {50, 51, 52, 53})

    def test_threshold_is_strict_and_applies_to_every_family(self):
        self.assertFalse(train.clears({}, 20))
        self.assertFalse(train.clears({"a": 20, "b": 18}, 20))
        self.assertTrue(train.clears({"a": 19, "b": 20}, 20))

    def test_candidate_uses_zoom_forest_without_affecting_launcher(self):
        from src.navigation.learned import LearnedNavigator
        base = hud.weights(hud.LIVE)[:hud.DRIVE_SIZE]
        with tempfile.TemporaryDirectory() as folder, patch.object(hud, "LIVE", Path(folder)/"test.npz"):
            train.save(hud.LIVE, base)
            old = LearnedNavigator(hud=True)
            train.save(hud.LIVE, np.r_[base, np.ones(4, np.float32)])
            new = LearnedNavigator(hud=True)
        self.assertFalse(old.multiscale)
        self.assertTrue(new.multiscale)
        self.assertIsNot(old.detector, new.detector)
        self.assertTrue(new.detector.isTrained())

    def test_study_separates_screen_and_confirmation_and_preserves_live(self):
        pool = Mock()
        success = Result("arrived", 10., 0., 0., 0, 0., 0., 1., 0.)
        pool.map.side_effect = lambda fn, jobs, **kw: [success]*len(jobs)
        with tempfile.TemporaryDirectory() as tmp, patch("builtins.print"):
            folder = Path(tmp)/"experiment"
            args = SimpleNamespace(study=folder, seed=120, runs=12, rounds=1, check_runs=20,
                                   cycles=2, mine=False, validation_recordings=None)
            base = hud.weights(hud.LIVE)
            train.study(pool, base, args)
            report = json.loads((folder/"results.json").read_text())
            self.assertTrue(report["passed"])
            self.assertEqual(set(report["arrivals"]), set(train.LAYOUTS))
            self.assertFalse((folder/"cycle-2.npz").exists())
            np.testing.assert_array_equal(hud.weights(folder/"best.npz"), base)
            for call in pool.map.call_args_list[:-len(train.LAYOUTS)]:
                for seed, layout, _ in call.args[1]:
                    self.assertLess(seed, report["seed"])
                    self.assertNotIn(layout, train.TEST)

    def test_progress_counts_motion_relative_to_arrow_including_w(self):
        history = hud.JourneyHistory()
        pose = hud.HudPose()
        ahead = history.update(0., pose, np.zeros(2), 0., 0., 0.)
        pose.heading = 180.
        away = history.update(1., pose, np.zeros(2), 0., 0., 0.)
        self.assertLess(ahead[0, 1], 0.)
        self.assertGreater(away[0, 1], 0.)
        self.assertGreater(away[0, 2], ahead[0, 2])

    def test_exposure_uses_tracks_without_needing_a_map(self):
        from src.navigation.camera import FloorCamera
        from tools.train_clearance import fit
        base = hud.weights(hud.LIVE)[:hud.DRIVE_SIZE]
        model = np.r_[base, np.ones(4, np.float32)]
        planner = hud.HudPlanner(model)
        self.assertIsNone(exposure.features(planner, 0.))
        votes = np.zeros((180, 430, 4), np.float32)
        args = (votes, FloorCamera(), 0., [(0., 1.7, .9)], 0., 0., 0., None)
        scores = planner.observe(*args)[2]
        rows = exposure.features(planner, 0.)
        self.assertEqual(rows.shape, (len(LIVE_YAW), exposure.INPUTS))
        params = fit(rows, np.arange(len(rows)) % 2, 75, epochs=1, network=exposure)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/"net.npz"
            train.save(path, np.r_[model, np.float32(2.), params])
            net = hud.HudPlanner(hud.weights(path))
            self.assertEqual(len(net.exposure), exposure.SIZE+1)
            scored = net.observe(*args)[2]
            expected = scores-2*exposure.forward(rows, params)[1]
            np.testing.assert_allclose(scored, expected, rtol=1.e-5)

    def test_winding_cost_rejects_repeated_loops_and_expires(self):
        history = hud.JourneyHistory()
        pose = hud.HudPose()
        for i in range(11):
            xy = np.array([np.sin(i*np.pi/5), np.cos(i*np.pi/5)])
            loop = history.update(i*.4, pose, xy, 34., .63, 0.)
        self.assertGreater(loop[LIVE_YAW.argmax(), 0], 0.)
        self.assertLess(loop[LIVE_YAW.argmin(), 0], 0.)
        fresh = history.update(15., pose, xy, 0., 0., 0.)
        np.testing.assert_array_equal(fresh[:, 0], 0.)

    def test_training_uses_disjoint_families_and_freezes_network(self):
        for label in train.TRAIN+train.HAZARDS+train.ROBUST:
            self.assertNotIn(label.removeprefix("varied-"), train.TEST)
        base = hud.weights(hud.LIVE)[:hud.DRIVE_SIZE]
        pool = Mock()
        success = Result("arrived", 10., 0., 0., 0, 0., 0., 1., 0.)
        for change in (dict(regression=2.), dict(loops=1.), dict(bumps=1),
                       dict(stops=3), dict(outcome="encounter")):
            self.assertLess(train.reward(replace(success, **change)), train.reward(success))
        pool.map.return_value = [success]*18
        with tempfile.TemporaryDirectory() as tmp, patch("builtins.print"):
            output = Path(tmp)/"model.npz"
            train.fit(pool, base, 12, 1, 2, output, hazards=True)
            params = hud.weights(output)
        self.assertEqual(params.size, hud.JOURNEY_SIZE)
        np.testing.assert_array_equal(params[34:hud.CLEARANCE_SIZE], base[34:hud.CLEARANCE_SIZE])
        self.assertEqual(len(hud.HudPlanner(params).journey), 4)
        self.assertFalse(hud.HudPlanner(base).journey.size)

    def test_solid_wall_slide_preserves_time_and_normal_clearance(self):
        wall = Box(1., -2., 2., 2., 1.)
        pos = (0., 0.)
        parts = slide([wall], pos, (1.3, 1.5))
        self.assertAlmostEqual(sum(dt for _, dt in parts), 1.)
        for end, dt in parts:
            self.assertFalse(wall.intersects(pos, end))
            self.assertGreater(dt, 0.)
            pos = end
        self.assertAlmostEqual(pos[0], .88, places=3)
        self.assertAlmostEqual(pos[1], 1.5)
        self.assertEqual(slide([wall], pos, (0., 1.)), [((0., 1.), 1.)])

    def test_chase_camera_clips_behind_wizard_only(self):
        base = World((0.,0.), (0.,4.), (), (), (), 0., 5., 1.)
        rear = Box(-2., -1.2, 2., -.3, 1.)
        front = Box(-2., .4, 2., .7, 1.)
        def view(boxes):
            return render(replace(base, boxes=boxes), base.start, 0., 0., clip_walls=True)
        np.testing.assert_array_equal(view((rear,)), view(()))
        self.assertFalse(np.array_equal(view((front,)), view(())))

    def test_twins_share_dense_patrol_geometry(self):
        marked = street(395, "terraces", crowded=True)
        bare = street(395, "terraces-bare", crowded=True)
        self.assertEqual(marked.patrols, bare.patrols)
        self.assertEqual(marked.start, bare.start)
        self.assertGreaterEqual(len(marked.patrols), 4*(len(marked.spine)-1))

    def test_zoom_votes_project_to_original_pixel_offsets(self):
        forest = Mock()
        y = patrol_body.OFFSETS
        votes = np.concatenate([np.abs(y-196*s)<14 for s in (1., .92, 1.08)])
        forest.getVotes.return_value = np.vstack(([0, 1], np.column_stack((~votes, votes))))
        bottom, confidence = patrol_body.body_edge(np.zeros((520,240,3), np.uint8), forest, multiscale=True)
        self.assertLessEqual(abs(bottom-196), 8)
        self.assertGreater(confidence, .8)
