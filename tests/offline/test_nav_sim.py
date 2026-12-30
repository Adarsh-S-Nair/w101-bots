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

    def test_replay_preserves_result_and_final_pose(self):
        with TemporaryDirectory() as directory:
            path = Path(directory)/"replay.html"
            replay.write(path, 2, ["memory"], .035)
            html = path.read_text(encoding="utf8")
            data, _ = json.JSONDecoder().raw_decode(html.split("const data=", 1)[1])
            run = data["modes"]["memory"]
            self.assertEqual(run["result"], vars(trial.run(2)))
            self.assertAlmostEqual((len(run["frames"])-1)*trial.DT, run["result"]["seconds"])
            self.assertLess(np.linalg.norm(np.subtract(run["frames"][-1]["pos"],
                                                       data["world"]["goal"])), trial.ARRIVAL)
