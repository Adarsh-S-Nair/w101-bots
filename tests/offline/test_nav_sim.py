import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import numpy as np

from src.navigation.local_map import CENTER, LocalMap
from src.navigation.terrain import GRASS, STREET
from tools.nav_sim import camera, replay, trial
from tools.nav_sim.world import Box, Patrol, World, generate


class NavigationSimulatorTests(unittest.TestCase):
    def test_streets_have_separate_loops_with_clear_edges_and_optional_islands(self):
        from tools.nav_sim.streets import street
        from src.navigation.terrain import PATH
        greens = set()
        for family in ("boulevard", "dogleg", "switchback", "terraces", "gardens", "mews"):
            for seed in range(10):
                world = street(seed, family)
                greens.add(bool(world.greens))
                self.assertEqual(world.floor(*world.start), PATH)
                self.assertEqual(world.floor(*world.goal), PATH)
                self.assertEqual(len({mob.route for mob in world.patrols}), len(world.spine)-1)
                for mob in world.patrols:
                    ring = np.asarray(mob.route)
                    angles = np.arange(32)*np.pi/16
                    offsets = np.column_stack((np.cos(angles), np.sin(angles)))*mob.radius
                    sweep = ring[:, None, :]+offsets
                    np.testing.assert_array_equal(world.floor(sweep[..., 0], sweep[..., 1]), STREET)
                    np.testing.assert_allclose(mob.at(0), mob.at(mob.distances[-1]/mob.speed), atol=1e-8)
        self.assertEqual(greens, {True, False})

    def test_same_street_with_and_without_visible_edges(self):
        from tools.nav_sim.live import floor_variation
        from tools.nav_sim.streets import street
        from src.navigation.terrain import PATH
        for family in ("dogleg", "switchback", "terraces", "gardens", "mews"):
            a, b = street(324, family), street(324, family+"-bare")
            self.assertEqual((a.start, a.goal, a.boxes, a.patrols), (b.start, b.goal, b.boxes, b.patrols))
            ids = camera.render(a, a.start, a.yaw, 0.)
            self.assertIn(PATH, ids)
            floor_variation(ids, True, False)
            self.assertNotIn(PATH, ids)
            self.assertNotIn(STREET, ids)
            self.assertEqual(b.floor(*b.start), PATH)

    def test_long_streets_start_next_to_a_patrol_and_clear_of_solids(self):
        from tools.nav_sim.streets import ADVANCED, street
        for family in ADVANCED:
            for seed in range(16):
                world = street(seed, family)
                self.assertGreaterEqual(len(world.spine), 5)
                for point in (world.start, world.goal):
                    self.assertFalse(any(b.intersects(point, point) for b in world.boxes))
                mob = world.patrols[0]
                gap = np.linalg.norm(np.subtract(mob.at(0), world.start))-mob.radius
                self.assertGreater(gap, 0.)
                self.assertLess(gap, 3.)

    def test_faded_final_observations_and_duplicated_contacts(self):
        from tools.nav_sim.live import faded_tracker, uncertain_contacts
        for raised in (False, True):
            for angle in (-128, -31, 0, 28, 96):
                self.assertAlmostEqual(faded_tracker(angle, 4, 1.4, raised), angle, delta=5.)
        rng = np.random.default_rng(53)
        self.assertEqual(uncertain_contacts([], rng), [])
        contacts = uncertain_contacts([(1., 2., .8)]*100, rng)
        self.assertGreater(len(contacts), 100)
        self.assertTrue(all(r == .8 for _, _, r in contacts))

    def test_patrol_routes_stay_on_cobbles_and_clear_scenery(self):
        for seed in range(16):
            world = generate(seed)
            self.assertIsNotNone(world.district)
            for mob in world.patrols:
                points = np.asarray(mob.route)
                np.testing.assert_array_equal(world.floor(*points.T), STREET)
                period = mob.distances[-1]/mob.speed
                np.testing.assert_allclose(mob.at(0), mob.at(period), atol=1e-9)
                for a, b in zip(mob.route, mob.route[1:]+mob.route[:1]):
                    self.assertFalse(any(box.intersects(a, b) for box in world.boxes))
            first, second = world.patrols[:2]
            self.assertAlmostEqual(first.distances[-1]/first.speed, second.distances[-1]/second.speed)

    def test_sweep_checks_waypoint_and_loop_seam(self):
        patrol = Patrol(0, 0, 1, -1e-20, .05, ((0, 0), (1, 0), (1, 1), (0, 1)))
        self.assertEqual(patrol.at(0), (0., 0.))
        for time, point in ((.9, (1, 0)), (3.9, (0, 0))):
            self.assertAlmostEqual(patrol.clearance(point, point, time, .2), -.05)

    def test_original_crossings_available_for_comparison(self):
        self.assertIsNone(generate(1008, "crossings").district)
        self.assertEqual(trial.run(1008, layout="crossings").seconds, 18.3)

    def test_swept_encounter_between_frames(self):
        p = Patrol(0, 2, 1, 2, .2)
        self.assertAlmostEqual(p.clearance((-.5, 0), (1.5, 0), 0, 1), -.2)
        # Patrol leaves and returns to x=1.5 but touches the wizard at x=2.
        self.assertAlmostEqual(p.clearance((2, 0), (2, 0), 1.5, 1), -.2)
        self.assertAlmostEqual(p.clearance((2, 1), (2, 1), 1.5, 1), .8)

    def test_footprint_and_thin_obstruction(self):
        wall = Box(0, 0, .01, 1, 2)
        self.assertTrue(wall.intersects((-.2, 1.1), (.2, 1.1)))
        self.assertFalse(wall.intersects((-.2, 1.2), (.2, 1.2)))

    def test_camera_occlusion_and_projection(self):
        patrol = Patrol(2, 3, .5, 4, .8)

        def observe(boxes=(), yaw=0):
            world = World((0, 0), (0, 5), ((2, .8),), boxes, (patrol,), yaw, 5, 1)
            ids = camera.render(world, world.start, yaw, 0)
            return camera.sense(ids, yaw, np.random.default_rng(1), 0)

        for angle in (0, -20):
            votes, seen = observe(yaw=angle)
            self.assertEqual(len(seen), 1)
            np.testing.assert_allclose(seen[0][:2], (1., 2.), atol=.16)
            grid = LocalMap()
            grid.integrate(votes, -angle, 0)
            self.assertGreater(grid.votes[CENTER+20, CENTER-15, STREET], .6)
            self.assertGreater(grid.votes[CENTER+3, CENTER-7, GRASS], .6)
        _, seen = observe((Box(.25, .4, 1, 1, 1.4),))
        self.assertFalse(seen)

    def test_memory_translates_without_wrapping(self):
        for dx, dy in ((3, -1), (-2, 2), (0, -3), (-3, 0)):
            grid = LocalMap()
            grid.samples[:] = 1
            grid.votes[CENTER, CENTER, GRASS] = 1
            trial.translate(grid, dx, dy)
            self.assertEqual(grid.votes[CENTER-dy, CENTER-dx, GRASS], 1)
            self.assertEqual(grid.samples.sum(), (len(grid.samples)-abs(dx))*
                             (len(grid.samples)-abs(dy)))

    def test_reproducible_and_bounded(self):
        self.assertEqual(generate(1), generate(1))
        self.assertNotEqual(generate(1), generate(2))
        self.assertEqual(trial.run(2), trial.run(2))
        self.assertEqual(trial.run(2).outcome, "arrived")
        self.assertEqual(trial.run(2, ticks=1).outcome, "timeout")
        blind = trial.run(2, noise=1, ticks=10)
        self.assertEqual(blind.distance, 0)

    def test_live_replay_includes_both_surfaces_and_final_time(self):
        from src.navigation.hud import LIVE, weights
        with TemporaryDirectory() as directory:
            path = Path(directory)/"street.html"
            replay.write_street(path, 147810000, "dogleg", weights(LIVE))
            data, _ = json.JSONDecoder().raw_decode(path.read_text(encoding="utf8").split("const data=", 1)[1])
        from src.navigation.hud import model_id
        self.assertEqual(data["model"], model_id(weights(LIVE)))
        self.assertEqual(set(data["modes"]), {"dogleg", "dogleg-bare"})
        self.assertEqual(len(data["world"]["loops"]), 2)
        for run in data["modes"].values():
            self.assertAlmostEqual(run["frames"][-1]["time"], run["result"]["seconds"], delta=.051)
            self.assertEqual(run["frames"][-1]["keys"], "Finished")
            first = run["frames"][0]
            self.assertIsNotNone(first["heading"])
            self.assertTrue(first["terrain"])
            self.assertIsInstance(first["contacts"], list)
            self.assertLessEqual(run["result"]["forward"], 100.)

    def test_replay_preserves_result_and_final_pose(self):
        with TemporaryDirectory() as directory:
            path = Path(directory)/"replay.html"
            replay.write(path, 2, ["memory"], .035)
            html = path.read_text(encoding="utf8")
            data, _ = json.JSONDecoder().raw_decode(html.split("const data=", 1)[1])
            self.assertIn("ground", data)
            self.assertTrue(data["world"]["patrols"][0]["route"])
            run = data["modes"]["memory"]
            self.assertEqual(run["result"], vars(trial.run(2)))
            self.assertAlmostEqual((len(run["frames"])-1)*trial.DT, run["result"]["seconds"])
            self.assertLess(np.linalg.norm(np.subtract(run["frames"][-1]["pos"],
                                                       data["world"]["goal"])), trial.ARRIVAL)
