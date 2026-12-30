import unittest
from unittest.mock import patch

import numpy as np

from src.navigation.ground import Crossing, GroundRoute, Scene, ground
from src.utils import combat_reader as combat
from src.utils.quest_reader import Edge


class GroundTests(unittest.TestCase):
    def setUp(self):
        self.y, self.x = np.indices((182, 448))
        self.depth = self.y.astype(np.float32)*.025

    def test_side_from_geometry_in_either_direction(self):
        self.depth[self.x < 180-.8*(self.y-100)] += 1.5
        for side in (-1, 1):
            scene = ground(self.depth[:, ::-side])
            self.assertTrue(scene.clearance)
            edge, = scene.edges
            self.assertEqual(edge.side, side)
            self.assertTrue(edge.underfoot)
            self.assertFalse(edge.paved)

    def test_tighter_view_tracks_same_side_with_marker_across_the_street(self):
        self.depth[self.x < 180-.8*(self.y-100)] += 1.5
        scene = ground(self.depth[:, 75:-75])
        self.assertEqual(scene.edges, ground(self.depth).edges)
        route = GroundRoute(lambda _: scene)
        with patch.object(combat, "patrols", return_value=()):
            self.assertLess(abs(route.steer(None, 0, 86)), 10)
            self.assertIsNone(route.steer(None, .2, 115))

    def test_no_confidence_from_empty_plane_or_bad_depth(self):
        self.assertEqual(ground(self.depth), Scene((), True, False))
        for bad in (np.zeros_like(self.depth), self.depth[:100], self.depth*np.nan):
            self.assertEqual(ground(bad), Scene())

    def test_wall_occluding_a_shoulder_allows_a_look_only(self):
        self.depth[:, :197] += 1.6
        scene = ground(self.depth)
        self.assertFalse(scene.clearance)
        route = GroundRoute(lambda _: scene)
        with patch.object(combat, "patrols", return_value=()):
            self.assertIsNone(route.steer(None, 0, 106))
            self.assertGreater(route.pivot, 0)
            self.assertIsNone(route.steer(None, .4, -106))
            self.assertEqual(route.pivot, 0)

    def test_tight_receding_bank_is_never_a_crossing(self):
        self.depth[self.x < 191+.18*(self.y-100)] += 1.6
        scene = ground(self.depth)
        self.assertFalse(scene.clearance)
        self.assertEqual(scene.tight_side, -1)
        route = GroundRoute(lambda _: scene)
        with patch.object(combat, "patrols", return_value=()), \
                patch.object(combat, "any_rank", side_effect=[False, True]):
            self.assertEqual(route.steer(None, 0, 80), 0)
            self.assertIsNone(route.steer(None, .2, 80))
            self.assertIsNone(route.crossing.started)

    def test_obstacle_on_one_side_blocks_corridor(self):
        self.depth[78:99] += 1.2
        self.assertEqual(ground(self.depth), Scene((), True, True))
        self.depth[110:140, 171:194] += 2
        self.assertFalse(ground(self.depth).clearance)

    def test_connected_boundary_survives_a_recess_near_the_camera(self):
        self.depth[:, :150] += 1.5
        self.depth[125:, :120] -= 1.5
        scene = ground(self.depth)
        self.assertTrue(scene.at_side)
        self.assertEqual(scene.edges[0].side, -1)

    def test_partial_far_boundary_is_not_a_destination(self):
        self.depth[78:99, :224] += 1.2
        self.assertFalse(ground(self.depth).landing)

    def test_peripheral_rank_blocks_crossing(self):
        frame = np.zeros((1440, 3440, 3), np.uint8)
        for x in range(80, 190, 20):
            frame[400:430, x:x+9] = (0, 255, 255)
            frame[440:452, x:x+7] = (0, 255, 255)
        self.assertEqual(combat.patrols(frame), ())
        self.assertTrue(combat.any_rank(frame))


class CrossingTests(unittest.TestCase):
    def setUp(self):
        self.gate = Crossing()
        self.view = np.zeros((56, 320), np.uint8)

    def check(self, t, occupied=False, heading=0, scene=Scene((), True, True)):
        return self.gate.check(scene, heading, occupied, t, self.view)

    def arm(self):
        for t in (0, .4, .8):
            self.assertFalse(self.check(t))
        self.assertTrue(self.check(1.2))

    def test_requires_time_and_samples_and_expires(self):
        self.arm()
        self.assertTrue(self.check(1.9))
        self.assertFalse(self.check(2.5))
        self.assertFalse(self.check(2.6))

    def test_hazards_cancel_even_after_commit(self):
        for hazard in (dict(occupied=True), dict(heading=20), dict(scene=Scene()),
                       dict(scene=Scene((), True, False))):
            self.arm()
            self.assertFalse(self.check(1.3, **hazard))
            self.assertIsNone(self.gate.since)

    def test_motion_and_stale_view_reset_observation(self):
        self.assertFalse(self.check(0))
        self.view[5:22, 5:35] = 100
        self.assertFalse(self.check(.5))
        self.assertEqual(self.gate.count, 0)
        self.assertFalse(self.check(.6))
        self.assertFalse(self.check(1.6))
        self.assertEqual(self.gate.count, 0)

    def test_route_can_never_follow_a_distant_side_across_open_ground(self):
        far = Edge(-1, -470, False, False, True, -340)
        route = GroundRoute(lambda _: Scene((far,), True, False))
        with patch.object(combat, "patrols", return_value=()):
            self.assertIsNone(route.steer(None, 0, 0))

    def test_reacquire_from_rest_without_stepping_toward_distant_edge(self):
        edge = Edge(-1, -380, False, False, True, -486)
        route = GroundRoute(lambda _: Scene((edge,), True))
        with patch.object(combat, "patrols", return_value=()):
            self.assertIsNone(route.steer(None, 0, 95))
            self.assertEqual(route.pivot, -22)
        with patch.object(combat, "patrols", return_value=[(637, 29, 693), (-726, 29, 664)]):
            self.assertIsNone(route.steer(None, .1, 95))
            self.assertEqual(route.pivot, -22)
        with patch.object(combat, "patrols", return_value=[(-120, 25, 620)]):
            self.assertIsNone(route.steer(None, .2, 95))
            self.assertEqual(route.pivot, 0)

    def test_repeated_wall_bearing_allows_only_a_look_past_distant_rank(self):
        edge = Edge(1, 250, False, False, True, 431)
        route = GroundRoute(lambda _: Scene((edge,), True))
        with patch.object(combat, "patrols", return_value=[(115, 28, 686)]):
            self.assertIsNone(route.steer(None, 0, -48))
            self.assertEqual(route.pivot, 0)
            self.assertIsNone(route.steer(None, .45, -48))
            self.assertGreater(route.pivot, 0)
            self.assertIsNone(route.steer(None, 2, -48))
            self.assertEqual(route.pivot, 0)

    def test_short_recovery_needs_a_consistent_side_and_clear_view(self):
        left = Scene((Edge(-1, -350, False, False, True, -165),), True)
        right = Scene((Edge(1, 350, False, False, True, 165),), True)
        self.assertFalse(self.check(0, heading=131, scene=left))
        self.assertFalse(self.check(.4, heading=131, scene=right))
        self.assertEqual(self.gate.count, 0)
        self.assertFalse(self.check(.8, occupied=True, heading=131, scene=left))
        self.assertEqual(self.gate.count, 0)
        for t in (1., 1.4, 1.8):
            self.assertFalse(self.check(t, heading=131, scene=left))
        self.assertTrue(self.check(2.2, heading=131, scene=left))
        self.assertEqual(self.gate.approach, -1)

    def test_recheck_periphery_during_crossing(self):
        route = GroundRoute(lambda _: Scene((), True, True))
        frame = np.zeros((1440, 3440, 3), np.uint8)
        with patch.object(combat, "patrols", return_value=()), \
                patch.object(combat, "any_rank", side_effect=[False]*4 + [True]):
            for t in (0, .4, .8):
                self.assertIsNone(route.steer(frame, t, 0))
                self.assertTrue(route.observing)
            self.assertEqual(route.steer(frame, 1.2, 0), 0)
            self.assertIsNone(route.steer(frame, 1.4, 0))
            self.assertFalse(route.observing)
