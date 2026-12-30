import unittest
from unittest.mock import patch

import numpy as np

from src.navigation import passage, terrain
from src.navigation.ground import Crossing, GroundRoute, Scene, ground
from src.navigation.surface import Strip, surface
from src.utils import combat_reader as combat
from src.utils.quest_reader import Edge


class GroundTests(unittest.TestCase):
    def setUp(self):
        self.y, self.x = np.indices((182, 448))
        self.depth = self.y.astype(np.float32)*.025

    def test_reacquire_continuous_diagonal_lane_on_mottled_ground(self):
        votes = np.zeros((180, 430, 4), np.float32)
        y, x = np.indices(votes.shape[:2])
        votes[:, :, terrain.PATH] = abs(x-(188-2.8*(y-96))) < 43
        for sign in (1, -1):
            turn = passage._side_path(votes[:, ::sign])
            self.assertLess(sign*turn, -15)
        votes[108:111, :, :] = 0
        self.assertIsNone(passage._side_path(votes))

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

    def test_follow_separated_parallel_bank_but_never_a_post_or_pinched_lane(self):
        self.depth[:, 157:193] += 1.6
        for side in (-1, 1):
            scene = ground(self.depth[:, ::-side])
            self.assertEqual(scene.tight_side, side)
            self.assertFalse(scene.clearance)
        self.depth[110:127, 190:216] += 1.6
        self.assertFalse(ground(self.depth).tight_side)
        self.depth[:120, :] = self.y[:120]*.025
        self.assertFalse(ground(self.depth).tight_side)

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

    def test_diagonal_ledge_requires_both_ground_planes_and_higher_bank(self):
        from src.navigation.ground import shelf_side
        y, x = np.indices((182, 298))
        z = np.zeros_like(x, dtype=float)
        z[(x > 170+1.25*(y-110)) & (y >= 105)] = .23
        self.assertFalse(shelf_side(z))
        z[70:95, 189:234] = .55
        for sign in (1, -1):
            self.assertEqual(shelf_side(z[:, ::sign]), sign)
        z[105:160, 70:120] = .4
        self.assertFalse(shelf_side(z))

    def test_diagonal_return_requires_two_levels_matching_floor_and_far_bank(self):
        from src.navigation.surface import adjacent_band
        data = np.zeros((180, 800, 3), dtype=np.uint8)
        data[83:116, 438:491] = (131, 110, 150)
        z = np.zeros((182, 298))
        z[108:158, 173:212] = .15
        z[73:91, 179:241] = .46
        self.assertFalse(adjacent_band(data, z, 1))
        data[34:62, 335:367] = (131, 110, 150)
        for sign in (-1, 1):
            self.assertTrue(adjacent_band(data[:, ::sign], z[:, ::sign], sign))
        z[73:91] = 0
        self.assertFalse(adjacent_band(data, z, 1))
        z[:] = 0
        self.assertFalse(adjacent_band(data, z, 1))

    def test_ledge_step_rechecks_patrol_and_releases_forward(self):
        from tests.offline.test_questing import FakeGame
        from src.automation import questing_automation as quest
        game = FakeGame()
        def model(_):
            game.wait(.25)
            return Scene(clearance=True, shelf=1)
        route = GroundRoute(model)
        caption = quest.read.caption(game.frame())
        with patch.object(combat, "near_lane_rank", return_value=True):
            self.assertFalse(quest._step_to_bank(game, route, caption, 1))
            self.assertFalse(game.keys)
        with patch.object(combat, "near_lane_rank", side_effect=[False]*4+[True]):
            self.assertTrue(quest._step_to_bank(game, route, caption, 1))
            self.assertFalse(game.forward)
            self.assertEqual(game.keys, ["w"])
            self.assertEqual(route.side, 1)
            self.assertFalse(route.crossing.started)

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


class SurfaceTests(unittest.TestCase):
    def test_surface_uses_local_samples_and_requires_raised_boundary(self):
        import cv2
        f = np.random.default_rng(18).integers(0, 255, (1440, 3440, 3), dtype=np.uint8)
        relief = np.zeros((182, 298))
        for color in [(213, 143, 130), (92, 150, 87)]:
            cv2.fillConvexPoly(f, np.array([[1480, 520], [1700, 520], [1680, 1200], [1100, 1200]]), color)
            self.assertIsNone(surface(f, relief))
            raised = relief.copy()
            raised[:, :75] = 1
            self.assertEqual(surface(f, raised).side, -1)
            self.assertEqual(surface(f[:, ::-1], raised[:, ::-1]).side, 1)
            raised[:, :149] = .6
            self.assertIsNone(surface(f, raised))

    def test_obstructed_bank_allows_small_inspection_toward_goal(self):
        route = GroundRoute(lambda _: Scene(turn=-12))
        with patch.object(combat, "patrols", return_value=()):
            self.assertIsNone(route.steer(None, 0, -9))
            self.assertEqual(route.pivot, -12)
            self.assertIsNone(route.steer(None, .6, 2))
            self.assertEqual(route.pivot, 0)

    def test_occluded_label_ending_is_only_a_nearby_steering_hint(self):
        from src.utils import quest_reader as read
        with patch.object(read, "friendly_labels", return_value=[(278, None)]), \
                patch.object(read, "_read", return_value="shtchant"):
            objective = "talktocerennightchantinunicornway"
            self.assertFalse(read.visible_speaker(None, objective))
            self.assertTrue(read.visible_speaker(None, objective, nearby=True))
            self.assertFalse(read.visible_speaker(None, "talktooliviainunicornway", nearby=True))

    def test_visible_target_requires_clear_ground_and_brakes_for_any_rank(self):
        from tests.offline.test_questing import FakeGame
        from src.utils import quest_reader as read
        game = FakeGame()
        def model(_):
            game.wait(.2)
            return Scene(clearance=True)
        route = GroundRoute(model)
        with patch.object(read, "visible_speaker", return_value=True), \
                patch.object(read, "friendly_labels", side_effect=lambda _: iter([(5, None)])), \
                patch.object(combat, "any_rank", return_value=False):
            self.assertTrue(route.approach(game, game.frame(), "talktoceren", 5))
            self.assertGreaterEqual(game.clock(), 1.1)
            self.assertEqual(route.steer(game.frame(), game.clock(), 5), 5)
            with patch.object(combat, "any_rank", return_value=True):
                self.assertIsNone(route.steer(game.frame(), game.clock(), 5))
        self.assertFalse(game.keys)

    def test_oblique_join_needs_both_patches_and_a_bank(self):
        from src.navigation.surface import oblique_bank
        frame = np.zeros((1440, 3440, 3), np.uint8)
        frame[860:1080, 1340:1580] = (118, 84, 190)
        z = np.zeros((182, 298))
        z[80:110, 50:110] = .5
        self.assertFalse(oblique_bank(frame, z))
        frame[625:810, 1840:1980] = (118, 84, 190)
        self.assertFalse(oblique_bank(frame, z*0))
        frame[900:1060, 1890:1960] = (118, 84, 190)
        for sign in (-1, 1):
            self.assertEqual(oblique_bank(frame[:, ::sign], z[:, ::sign]), -sign)

    def test_join_waits_for_clear_frames_and_does_not_count_as_arrival(self):
        scene = Scene(clearance=True, join_side=-1)
        self.assertFalse(scene.at_side)
        route = GroundRoute(lambda _: scene)
        f = np.zeros((1440, 3440, 3), np.uint8)
        with patch.object(combat, "patrols", return_value=()), patch.object(combat, "any_rank", return_value=False):
            for now in (0, .4, .8):
                self.assertIsNone(route.steer(f, now, 32))
                self.assertFalse(route.inspect_side(32))
            self.assertEqual(route.steer(f, 1.2, 32), 0)
            self.assertEqual(route.crossing.approach, -1)

    def test_hidden_wall_side_requires_bank_and_clear_opposite_floor(self):
        import cv2
        f = np.random.default_rng(37).integers(0, 255, (1440, 3440, 3), dtype=np.uint8)
        cv2.fillConvexPoly(f, np.array([[1720, 520], [1830, 520], [2330, 1200], [1720, 1200]]),
                           (120, 185, 123))
        relief = np.zeros((182, 298))
        self.assertIsNone(surface(f, relief))
        relief[:, :112] = .75
        for sign in (1, -1):
            strip = surface(f[:, ::sign], relief[:, ::sign])
            self.assertTrue(strip.inside)
            self.assertEqual(strip.side, -sign)
            self.assertGreater(strip.offset*sign, 0)
        relief[:, 175:188] = .6
        self.assertIsNone(surface(f, relief))

    def test_detour_steers_on_path_and_stops_for_near_rank(self):
        scene = Scene(clearance=True, strip=Strip(-1, -140, -90, 20))
        route = GroundRoute(lambda _: scene)
        with patch.object(combat, "patrols", return_value=()):
            self.assertLess(route.steer(None, 0, 118), 0)
        with patch.object(combat, "patrols", return_value=[(-120, 38, 860)]):
            self.assertIsNone(route.steer(None, .4, 118))

    def test_strip_clearance_does_not_clear_an_open_crossing(self):
        path = Strip(-1, 104, -89, 26)
        scene = Scene(clearance=False, turn=19, strip=path, strip_clear=True)
        route = GroundRoute(lambda _: scene)
        with patch.object(combat, "patrols", return_value=()):
            self.assertIsNotNone(route.steer(None, 0, 9))
        self.assertIsNone(route.crossing.started)
        self.assertFalse(scene.clearance)
        self.assertFalse(scene.approach_side)

    def test_depth_only_narrow_lane_stops_for_close_patrol(self):
        edge = Edge(1, -129, True, False, True, 17)
        scene = Scene((edge,), False, turn=-12, strip_clear=True)
        route = GroundRoute(lambda _: scene)
        with patch.object(combat, "patrols", side_effect=[(), [(246, 42, 890)]]):
            self.assertIsNotNone(route.steer(None, 0, 24))
            self.assertTrue(route.probe)
            self.assertIsNone(route.steer(None, .3, 24))
        self.assertFalse(scene.at_side)
        self.assertFalse(scene.approach_side)

    def test_wrapping_boundary_allows_only_a_look_when_flank_is_blocked(self):
        scene = Scene(turn=-12, strip=Strip(1, -66, 169, 26))
        route = GroundRoute(lambda _: scene)
        with patch.object(combat, "patrols", return_value=[(710, 30, 670)]):
            self.assertIsNone(route.steer(None, 0, 34))
            self.assertGreater(route.pivot, 0)
            self.assertFalse(route.crossing.started)
            self.assertIsNone(route.steer(None, .5, 5))
            self.assertFalse(route.pivot)

    def test_blocking_wall_overrides_material_fit_at_corner(self):
        scene = Scene(turn=12, strip=Strip(-1, -540, -719, 26))
        route = GroundRoute(lambda _: scene)
        with patch.object(combat, "patrols", return_value=()):
            self.assertIsNone(route.steer(None, 0, 77))
            self.assertEqual(route.pivot, 12)

    def test_nearby_smooth_ground_only_chooses_a_stationary_look(self):
        frame = np.random.default_rng(2).integers(0, 255, (1440, 3440, 3), dtype=np.uint8)
        frame[:, 2750:] = 126
        for sign in (1, -1):
            route = GroundRoute(lambda _: Scene(clearance=True))
            with patch.object(combat, "patrols", return_value=[(28, 45, 880)]):
                for t in (0, .4):
                    self.assertIsNone(route.steer(frame[:, ::sign], t, -6))
                self.assertEqual(route.inspect_side(-6), sign*95)
                self.assertFalse(route.crossing.started)
                route.scanned = False
                route.open_views = 2
                self.assertAlmostEqual(route.inspect_side(-77*sign), 20.4*sign)

    def test_nearby_band_gets_a_smaller_look_than_distant_periphery(self):
        frame = np.random.default_rng(2).integers(0, 255, (1440, 3440, 3), dtype=np.uint8)
        frame[:, 2030:2490] = 117
        for sign in (1, -1):
            route = GroundRoute(lambda _: Scene(clearance=True))
            with patch.object(combat, "patrols", return_value=[(50, 30, 710)]):
                for t in (0, .4):
                    self.assertIsNone(route.steer(frame[:, ::sign], t, -19*sign))
                self.assertTrue(20 < sign*route.inspect_side(-19*sign) < 40)
                self.assertFalse(route.inspect_side(-19*sign))
                route.open_views = 2
                self.assertGreater(sign*route.inspect_side(-44*sign), 0)
                route.open_views = 2
                self.assertFalse(route.inspect_side(-55*sign))
                self.assertIsNone(route.crossing.started)

    def test_check_tangent_from_visible_floor_at_feet_and_measured_rotation(self):
        frame = np.random.default_rng(4).integers(0, 255, (1440, 3440, 3), dtype=np.uint8)
        frame[1020:1200, 2400:] = 190
        for sign in (-1, 1):
            route = GroundRoute(lambda _: Scene(clearance=True))
            with patch.object(combat, "patrols", return_value=[(80, 47, 1050)]):
                for t in (0, .5):
                    self.assertIsNone(route.steer(frame[:, ::sign], t, -4*sign))
                self.assertEqual(route.inspect_side(-4*sign), 95*sign)
                for t in (1, 1.5):
                    self.assertIsNone(route.steer(None, t, -70*sign))
                self.assertAlmostEqual(route.inspect_side(-70*sign), 32.5*sign)
                self.assertFalse(route.tangent)
                self.assertIsNone(route.crossing.started)

    def test_exhausted_inspection_checks_goal_once_without_permitting_forward(self):
        route = GroundRoute(lambda _: Scene(clearance=True))
        route.scanned = True
        route.side = 1
        with patch.object(combat, "patrols", return_value=[(50, 47, 1040)]):
            for t in (0, .5, 1):
                self.assertIsNone(route.steer(None, t, -77))
            self.assertAlmostEqual(route.inspect_side(-77), -77*1.32)
            self.assertFalse(route.crossing.started)
            for t in (2, 3, 4):
                self.assertIsNone(route.steer(None, t, -4))
            self.assertFalse(route.inspect_side(-4))

    def test_open_view_does_not_erase_tracked_side_or_overshoot_bearing(self):
        route = GroundRoute(lambda _: Scene(clearance=True))
        route.open_views = 2
        self.assertAlmostEqual(route.inspect_side(-35), -45.5)
        self.assertFalse(route.inspect_side(-35))
        route.open_views = 2
        route.scanned = False
        route.side = -1
        self.assertLess(route.inspect_side(25), 45)
        self.assertEqual(route.side, -1)

    def test_reorient_alongside_instead_of_toward_bank_after_rejoining(self):
        for side in (-1, 1):
            edge = Edge(side, 314*side, False, False, True, 510*side)
            route = GroundRoute(lambda _: Scene((edge,), True))
            route.side = side
            route.scanned = True
            with patch.object(combat, "patrols", return_value=()):
                self.assertIsNone(route.steer(None, 0, -96*side))
                self.assertLess(route.pivot*side, -40)
                self.assertIsNone(route.crossing.started)
                self.assertIsNone(route.steer(None, .6, -151*side, scene=Scene(clearance=True)))
                self.assertLess(route.pivot*side, 0)

    def test_recenter_when_bend_projects_straight_but_wizard_is_wide(self):
        route = GroundRoute(lambda _: Scene(clearance=True, strip=Strip(-1, -310, 0, 26)))
        with patch.object(combat, "patrols", return_value=()):
            self.assertLess(route.steer(None, 0, 12), -5)

    def test_look_only_when_path_projects_far_to_the_side(self):
        scene = Scene(clearance=True, strip=Strip(-1, -494, -672, 26))
        route = GroundRoute(lambda _: scene)
        with patch.object(combat, "patrols", return_value=()):
            self.assertIsNone(route.steer(None, 0, 61))
            self.assertLess(route.pivot, 0)


class SurveyTests(unittest.TestCase):
    def test_intersection_replay_rejects_the_return_sweep_until_moving(self):
        route = GroundRoute(lambda _: Scene(clearance=True))
        for side in (-1, 1):
            # Observed turns from the 89-unit intersection.
            self.assertTrue(route.survey.allow(-4*side, 95*side, open_ground=True))
            self.assertTrue(route.survey.allow(-77*side, 23*side, open_ground=True))
            self.assertFalse(route.survey.allow(-100*side, -72*side, open_ground=True))
            self.assertFalse(route.survey.allow(-77*side, -95*side))
            route.moved()

    def test_repeated_and_wrapped_bearings(self):
        from src.navigation.ground import StationarySurvey
        survey = StationarySurvey()
        self.assertTrue(survey.allow(-179, -20))
        self.assertFalse(survey.allow(179, 22))
        self.assertFalse(survey.allow(-164, 19))

    def test_failure_reasons_reach_launcher(self):
        from src.launcher_activity import parse_event
        event = parse_event("Custom module QuestingAutomation failed: Quest adjacent path unverified")
        self.assertEqual((event.level, event.code), ("error", "quest.adjacent_path"))
        for suffix, code in [("no landing", "no_landing"), ("patrol", "crossing_blocked"),
                             ("repeat", "repeat")]:
            event = parse_event("Custom module QuestingAutomation failed: Quest route unverified - " + suffix)
            self.assertEqual((event.level, event.code), ("error", "quest." + code))


class BendTests(unittest.TestCase):
    def setUp(self):
        self.votes = np.zeros((180, 430, 4), np.float32)
        self.votes[100:141, 130:165, terrain.STREET] = 1
        self.votes[101:141, 231:252, terrain.PATH] = 1
        self.votes[80:103, 175:199, terrain.PATH] = 1
        self.votes[100:112, 181:199, terrain.PATH] = 1

    def test_only_follow_curves_with_depth_clearance_toward_goal(self):
        for side in (1, -1):
            votes = self.votes[:, ::side]
            self.assertEqual(terrain.path_shoulder(votes), side)
            with patch.object(passage, "segment", return_value=votes):
                clear = lambda _: Scene(clearance=True)
                self.assertTrue(passage.on_bend(None, -78*side, clear))
                self.assertFalse(passage.on_bend(None, 78*side, clear))
                self.assertFalse(passage.on_bend(None, -78*side, lambda _: Scene()))
                self.assertFalse(passage.on_bend(None, -78*side, lambda _: Scene(clearance=True, turn=1)))

    def test_inspect_continuous_flank_between_wall_and_road(self):
        votes = np.zeros_like(self.votes)
        votes[104:124, 295:350, terrain.STREET] = 1
        votes[106:122, 176:198, terrain.BLOCKED] = 1
        votes[106:130, 231:253, terrain.PATH] = 1
        for direction in (-1, 1):
            self.assertEqual(passage._flank(votes[:, ::direction]), direction)
        votes[114:122, 231:253] = 0
        self.assertFalse(passage._flank(votes))

    def test_diagonal_flank_must_reach_the_near_ground(self):
        votes = np.zeros_like(self.votes)
        votes[93:109, 68:140, terrain.STREET] = 1
        votes[99:109, 240:282, terrain.STREET] = 1
        for y in range(96, 139):
            votes[y, max(245, 335-3*(y-96)):400, terrain.PATH] = 1
        for side in (1, -1):
            self.assertEqual(passage._flank(votes[:, ::side]), side)
        votes[115:119] = 0
        self.assertFalse(passage._flank(votes))
        votes[115:119, 368:374, terrain.PATH] = 1
        self.assertFalse(passage._flank(votes))

    def test_short_wall_lane_requires_both_feet_and_visible_flanks(self):
        votes = np.zeros_like(self.votes)
        votes[106:126, 249:280, terrain.BLOCKED] = 1
        votes[104:128, 95:150, terrain.STREET] = 1
        for x in (193, 231):
            votes[112:137, x:x+6, terrain.PATH] = 1
        for side in (1, -1):
            self.assertTrue(passage._short_lane(votes[:, ::side], side))
        votes[122:127, 193:199] = 0
        self.assertFalse(passage._short_lane(votes, 1))

    def test_gap_to_distant_lane_does_not_count_as_underfoot(self):
        self.votes[110:116, 231:252] = 0
        self.votes[110:116, 231:252, terrain.STREET] = 1
        self.assertFalse(terrain.path_shoulder(self.votes))
        self.assertFalse(passage._bend(self.votes, -78, -9))

    def test_centered_lane_steers_around_lateral_goal_only_with_both_shoulders(self):
        v = self.votes
        v[95:140, 90:157, terrain.STREET] = 1
        v[100:140, 260:310, terrain.BLOCKED] = 1
        v[110:140, 187:199, terrain.PATH] = 1
        for side in (1, -1):
            b = v[:, ::side]
            self.assertTrue(passage._bend(b, -96*side, -9*side))
            self.assertFalse(passage._bend(b, 96*side, -9*side))
            self.assertFalse(passage._bend(b, -125*side, -9*side))
        v[118:126, 187:199] = 0
        self.assertFalse(passage._bend(v, -96, -9))

    def test_turn_back_checks_partial_rotation_before_correcting(self):
        from tests.offline.test_questing import FakeGame
        game = FakeGame()
        with patch.object(passage, "segment", return_value=self.votes), \
                patch.object(passage, "_frame", return_value=game.frame()), \
                patch.object(passage.read, "heading", side_effect=[131, -21]), \
                patch.object(game, "hold") as turn:
            self.assertTrue(passage.face_start(game, None, 131, game.frame()))
            self.assertEqual([call.args[0] for call in turn.call_args_list], ["d", "d"])
            self.assertTrue(all(0 < call.args[1] <= 1.05 for call in turn.call_args_list))

    def test_zoom_requires_two_sleeves_and_checks_beyond_them(self):
        v = self.votes
        v[95:118, 184:246, terrain.BLOCKED] = 1
        frame = np.zeros((1440, 3440, 3), np.uint8)
        frame[720:1000, 1520:1920] = (80, 130, 65)
        self.assertTrue(terrain._wide_shoulders(frame, v))
        frame[720:1000, 1850:1920] = 0
        self.assertFalse(terrain._wide_shoulders(frame, v))
        v[95:118, 184:246] = 0
        self.assertFalse(passage._obstructed(v))
        v[95:118, 246:260, terrain.BLOCKED] = 1
        self.assertTrue(passage._obstructed(v))

    def test_goal_cannot_pull_a_lane_out_into_a_populated_street(self):
        v = np.zeros_like(self.votes)
        v[70:150, 25:405, terrain.STREET] = 1
        clear = lambda _: Scene(clearance=True)
        self.assertIsNone(passage._open_steer(None, v, 0, 21, clear, boxes={}))
        self.assertIsNone(passage._open_steer(None, v, 0, None, clear,
                                               boxes={2083: (396, 199, 29, False)}))

    def test_inside_verge_only_permits_a_look(self):
        from tests.offline.test_questing import FakeGame
        votes = np.zeros_like(self.votes)
        votes[106:136, 232:255, terrain.BLOCKED] = 1
        votes[106:136, 182:199, terrain.PATH] = 1
        for side in (1, -1):
            game = FakeGame()
            with patch.object(passage, "segment", return_value=votes[:, ::side]), \
                    patch.object(passage.read, "heading", return_value=side*28), \
                    patch.object(passage, "_frame", return_value=game.frame()), \
                    patch.object(passage, "_near_patrol", return_value=False):
                self.assertTrue(passage.around_corner(game, None, game.frame(), 118,
                                lambda _: Scene(turn=-side*12), 10))
                self.assertEqual(game.keys, ["a" if side == 1 else "d"])
        votes[118:124, 182:199] = 0
        self.assertFalse(passage._inside_verge(votes, 1))

    def test_paving_fallback_needs_two_shoulders_and_clear_depth(self):
        votes = np.zeros_like(self.votes)
        votes[70:150, 160:270, terrain.PATH] = 1
        def steer(clear):
            return passage._open_steer(None, votes, 0, None, lambda _: Scene(clearance=clear), boxes={})
        self.assertEqual(steer(True), 0)
        self.assertIsNone(steer(False))
        votes[102:110, 232:244] = 0
        self.assertIsNone(steer(True))

    def test_turn_damping_never_steers_against_current_observation(self):
        self.assertEqual(passage._correction(-10, 8, 18), 0)
        self.assertLess(passage._correction(-10, 0, -10), -3)
        self.assertEqual(passage._correction(1, 9, 18), 0)
        self.assertLess(passage._correction(-20, 8, 18), -3)

    def test_approach_alongside_wall_needs_unbroken_grass(self):
        votes = np.zeros_like(self.votes)
        votes[94:134, 174:199, terrain.GRASS] = 1
        votes[102:118, 232:253, terrain.BLOCKED] = 1
        self.assertFalse(passage._speaker_verge(votes))
        votes[124:134, 232:253, terrain.GRASS] = 1
        self.assertTrue(passage._speaker_verge(votes))
        self.assertTrue(passage._speaker_verge(votes[:, ::-1]))
        votes[110:118, 174:199, terrain.GRASS] = 0
        self.assertFalse(passage._speaker_verge(votes))

    def test_lateral_landing_needs_connected_path_towards_arrow_and_wall(self):
        votes = np.zeros_like(self.votes)
        votes[97:116, 175:253, terrain.BLOCKED] = 1
        votes[130:144, 231:350, terrain.PATH] = 1
        votes[116:129, 284:350, terrain.PATH] = 1
        self.assertTrue(passage._side_landing(votes, 80))
        self.assertTrue(passage._side_landing(votes[:, ::-1], -80))
        self.assertFalse(passage._side_landing(votes, -80))
        self.assertFalse(passage._side_landing(votes, 0))
        votes[130:144, 265:285] = 0
        self.assertFalse(passage._side_landing(votes, 80))

    def test_offset_trunk_detour_requires_grass_on_the_open_side(self):
        votes = np.zeros_like(self.votes)
        votes[90:140, 140:250, terrain.GRASS] = 1
        votes[95:127, 243:263] = [1, 0, 0, 0]
        self.assertEqual(passage._grass_detour(votes), -1)
        self.assertEqual(passage._grass_detour(votes[:, ::-1]), 1)
        votes[110:120, 145:198] = [0, 1, 0, 0]
        self.assertEqual(passage._grass_detour(votes), 0)

    def test_grass_flank_keeps_goal_side_obstacle_out_of_forward_strip(self):
        votes = np.zeros_like(self.votes)
        votes[90:142, 174:250, terrain.GRASS] = 1
        votes[95:128, 258:282, terrain.BLOCKED] = 1
        self.assertTrue(passage._grass_flank(votes, 27))
        self.assertTrue(passage._grass_flank(votes[:, ::-1], -27))
        self.assertFalse(passage._grass_flank(votes, -27))
        self.assertFalse(passage._grass_flank(votes, 52))
        votes[110:116, 232:250] = 0
        self.assertFalse(passage._grass_flank(votes, 27))

    def test_continuous_path_along_wall_after_a_turn(self):
        votes = np.zeros_like(self.votes)
        votes[96:132, 180:199, terrain.BLOCKED] = 1
        votes[93:140, 231:310, terrain.PATH] = 1
        self.assertTrue(passage._wall_lane(votes))
        self.assertTrue(passage._corner_path(votes))
        votes[117:123, 231:251] = 0
        self.assertFalse(passage._wall_lane(votes))
        votes[117:123, 231:251, terrain.STREET] = 1
        self.assertFalse(passage._wall_lane(votes))

    def test_trailing_post_needs_both_feet_and_clear_lane_ahead(self):
        votes = np.zeros_like(self.votes)
        votes[99:131, 231:248, terrain.PATH] = 1
        votes[131:139, 231:240, terrain.PATH] = 1
        votes[112:137, 193:199, terrain.PATH] = 1
        votes[106:126, 249:280, terrain.BLOCKED] = 1
        votes[104:128, 95:150, terrain.STREET] = 1
        with patch.object(passage, "path_shoulder", return_value=1), patch.object(
                passage, "_band_center", side_effect=[-4, 3, 9]*3):
            self.assertAlmostEqual(passage._near_lane(votes), 3.6)
            votes[116:125, 193:199] = 0
            self.assertIsNone(passage._near_lane(votes))
            votes[116:125, 193:199, terrain.PATH] = 1
            votes[103:110, 231:248] = 0
            self.assertIsNone(passage._near_lane(votes))

    def test_mixed_grass_street_seam_is_exposed_and_never_bridges_a_wall(self):
        from src.navigation.local_map import LocalMap, CENTER
        grid = LocalMap()
        y, x = CENTER+4, CENTER
        grid.samples[:] = 1
        grid.votes[:] = np.eye(4)[terrain.STREET]
        grid.votes[y, x] = [.46, .12, .16, .26]
        self.assertFalse(grid.layers()[0][y, x])
        grid.votes[y-1, x] = np.eye(4)[terrain.GRASS]
        walk, width, _ = grid.layers()
        self.assertTrue(walk[y, x])
        self.assertEqual(width[y, x], 0)
        grid.votes[y, x] = [.60, .12, .08, .20]
        self.assertFalse(grid.layers()[0][y, x])
        grid.votes[y, x] = [.46, .12, .16, .26]
        grid.votes[y, x-1] = np.eye(4)[terrain.BLOCKED]
        self.assertFalse(grid.layers()[0][y, x])

    def test_landing_adjustment_requires_nearby_clear_ray(self):
        from src.navigation.local_map import LocalMap, X, Y, Plan
        grid = LocalMap()
        grid.samples[:] = 1
        grid.votes[:] = np.eye(4)[terrain.STREET]
        grid.votes[Y < .4] = np.eye(4)[terrain.GRASS]
        target = (-.62, 2.85)
        fresh = Plan(((.3, 3.1),), 2.5)
        adjust = passage._landing_adjustment
        self.assertIsNone(adjust(grid, target, fresh, 0))
        grid.votes[(abs(X) < .65) & (abs(Y-3.1) < .24)] = np.eye(4)[terrain.PATH]
        self.assertIsNone(grid.aligned_landing(target, 0))
        self.assertAlmostEqual(adjust(grid, target, fresh, 0), 5.53, places=1)
        self.assertIsNone(adjust(grid, target, fresh, 25))
        self.assertIsNone(adjust(grid, (-1., 2.8), fresh, 0))
        point = grid.aligned_landing(fresh.end, 0)
        self.assertTrue(grid.clear_segment(point))
        self.assertEqual(point[0], 0)
        grid.votes[abs(Y-1.5) < .12] = np.eye(4)[terrain.BLOCKED]
        self.assertIsNone(adjust(grid, target, fresh, 0))
        self.assertIsNone(grid.aligned_landing(fresh.end, 0))

    def test_search_beyond_current_bank_needs_separate_clear_landing(self):
        from src.navigation.local_map import LocalMap, X, Y
        grid = LocalMap()
        grid.samples[:] = 1
        def fill(where, material):
            grid.votes[where] = np.eye(4)[material]
        fill(Y <= .5, terrain.PATH)
        fill(Y > .5, terrain.STREET)
        self.assertIsNone(grid.crossing(7, onto_grass=True))
        fill((Y > 1.5) & (Y < 2.6) & (abs(X) < 1), terrain.GRASS)
        self.assertLess(grid.plan(7, survey=True).exposure, .3)
        result = grid.crossing(7, onto_grass=True)
        self.assertTrue(grid.clear_segment(result.end))
        self.assertGreater(result.end[1], 1.5)
        fill((Y > .8) & (Y < 1.3), terrain.BLOCKED)
        self.assertIsNone(grid.crossing(7, onto_grass=True))

    def test_distant_lane_rank_requires_repeated_recent_contacts(self):
        from src.navigation.local_map import MotionFloor
        motion = MotionFloor()
        def row(stamp, x=1720, h=26):
            return motion.lane_row(None, x, 343, h, 160, stamp, stamp > .5)
        with patch.object(motion, "feet", return_value=531):
            self.assertIsNone(row(.1))
            self.assertIsNone(row(.3))
            self.assertEqual(row(.5), 531)
        self.assertEqual(row(.65), 531)
        self.assertIsNone(row(.69, h=30))
        self.assertIsNone(row(.75, x=2120))
        self.assertIsNone(row(1.2))

    def test_short_center_needs_connected_inside_and_both_feet(self):
        votes = np.zeros_like(self.votes)
        votes[98:138, 179:199, terrain.PATH] = .9
        votes[118:138, 231:251, terrain.PATH] = .8
        with patch.object(passage, "_band_center", side_effect=[4, -13, -10, -10, -18]*3):
            self.assertEqual(passage._near_center(votes), -5)
            votes[99:105, 179:199, terrain.PATH] = 0.
            self.assertIsNone(passage._near_center(votes))
            votes[99:105, 179:199, terrain.PATH] = .9
            votes[122:128, 231:251, terrain.PATH] = 0.
            self.assertIsNone(passage._near_center(votes))

    def test_oblique_look_only_along_attached_shoulder(self):
        votes = np.zeros_like(self.votes)
        votes[104:131, 130:165, terrain.STREET] = 1.
        votes[96:140, 231:285, terrain.PATH] = 1.
        with patch.object(passage, "_band_center", side_effect=[38, 40]*3):
            self.assertEqual(passage._oblique_shoulder(votes), 1)
            self.assertEqual(passage._oblique_shoulder(votes[:, ::-1]), -1)
            votes[110:118, 231:245, terrain.PATH] = 0.
            self.assertEqual(passage._oblique_shoulder(votes), 0)

    def test_wall_lane_steering_uses_only_matching_depth(self):
        votes = np.zeros_like(self.votes)
        votes[96:132, 180:199, terrain.BLOCKED] = 1
        votes[111:135, 231:251, terrain.PATH] = 1
        def steer(side):
            edge = Edge(side, 70, underfoot=True, continuous=True, lookahead=56)
            return passage._edge_steer(None, votes, lambda _: Scene((edge,), True))
        self.assertIsNone(steer(1))
        self.assertAlmostEqual(steer(-1), 2.8)
        votes[117:123, :, terrain.PATH] = 0
        self.assertIsNone(steer(-1))

    def test_depth_lane_needs_live_inner_paving_and_matching_continuous_edge(self):
        votes = np.zeros_like(self.votes)
        votes[106:136, 181:199, terrain.PATH] = .9
        votes[120:138, 232:250, terrain.PATH] = .5
        def supported(side=1, continuous=True, clearance=True):
            edge = Edge(side, -94, underfoot=True, continuous=continuous, lookahead=26)
            return passage._depth_lane(None, votes, 5, lambda _: Scene((edge,), clearance))
        self.assertTrue(supported())
        self.assertFalse(supported(-1))
        self.assertFalse(supported(continuous=False))
        self.assertFalse(supported(clearance=False))
        votes[112:118, :, terrain.PATH] = 0
        self.assertFalse(supported())

    def test_wall_seam_requires_two_continuous_shoulders_and_alignment(self):
        votes = np.zeros_like(self.votes)
        votes[98:138, 179:199, terrain.PATH] = .85
        votes[98:138, 231:251, terrain.PATH] = .52
        self.assertTrue(passage._supported_lane(votes, -2))
        self.assertFalse(passage._supported_lane(votes, 12))
        votes[110:122, 231:251, terrain.PATH] = .20
        self.assertFalse(passage._supported_lane(votes, -2))

    def test_low_rank_needs_three_distant_measurements_clear_of_avatar(self):
        from src.navigation.local_map import MotionFloor
        motion = MotionFloor()
        def row(stamp, x=1910, h=25):
            return motion.lane_row(None, x, 420, h, 234, stamp, False)
        with patch.object(motion, "feet", return_value=559):
            for stamp in (.1, .3):
                self.assertIsNone(row(stamp))
            self.assertEqual(row(.5), 559)
        self.assertIsNone(row(.6, h=28))
        self.assertIsNone(row(.6, x=1720))
        with patch.object(motion, "feet", return_value=620):
            self.assertIsNone(row(.7))

    def test_obscured_horizon_still_requires_paving_on_one_side_and_both_feet(self):
        votes = np.zeros_like(self.votes)
        votes[94:138, 182:199, terrain.PATH] = 1
        votes[94:114, 232:251, terrain.BLOCKED] = 1
        votes[120:138, 232:251, terrain.PATH] = 1
        with patch.object(passage, "_band_center", side_effect=[-4, -15, None]*3):
            self.assertLess(passage.lane_steering(votes), 0)
            votes[120:138, 232:251] = 0
            self.assertIsNone(passage.lane_steering(votes))

    def test_pitch_change_preserves_only_recent_matched_contacts(self):
        from src.navigation.local_map import MotionFloor
        motion = MotionFloor()
        motion.offsets = [(at, 1160, 320, 26, 6.3) for at in (.2, .4, .6)]
        def row(x=1150, h=26, now=.8):
            return motion.ground_row(None, x, 245, h, now, walking=True)
        self.assertAlmostEqual(row(), 496.8)
        self.assertEqual(row(x=1800), 245+11.5*26)
        self.assertEqual(row(h=34), 245+11.5*34)
        self.assertEqual(row(now=2.), 245+11.5*26)
        self.assertEqual(motion.ground_row(None, 1150, 245, 26, .8), 245+11.5*26)

    def test_patrol_buffer_applies_to_lanes_and_crossings(self):
        from src.navigation.local_map import Patrols, Track
        patrols = Patrols()
        patrols.tracks = [Track(.82, 1., 1.)]
        patrols.last = 1.
        self.assertLess(passage._free(patrols, (0., 0.), (0., 2.), 1.), 0)
        label = np.zeros((31, 180), np.uint8)
        with patch.object(combat, "patrol_labels", return_value=[(2450, 300, label)]):
            self.assertTrue(passage._near_patrol(np.zeros((1440, 3440, 3), np.uint8)))

    def test_entry_needs_room_for_camera_shift_before_first_step(self):
        from src.navigation.local_map import Patrols
        patrols = Patrols()
        target = (0., 2.12)
        for offset, clear in ((.72, False), (1.2, True)):
            for now in (0., .15, .30):
                patrols.update([(offset, 0., .58)], now)
            self.assertGreater(passage._free(patrols, (0., 0.), target, now), 0)
            self.assertEqual(passage._entry_margin(patrols, target, now) > 0, clear)
        self.assertLess(passage._entry_margin(patrols, target, now+1), 0)

    def test_sleeve_overlap_requires_bilateral_colour_and_scene_contrast(self):
        votes = np.zeros_like(self.votes)
        votes[100:115, 194:199, terrain.BLOCKED] = .7
        image = np.full((1440, 3440, 3), 210, np.uint8)
        self.assertFalse(terrain._sleeve_overlap(image, votes))
        image[816:912, 1576:1720] = (30, 80, 45)
        self.assertFalse(terrain._sleeve_overlap(image, votes))
        image[816:912, 1720:1864] = (30, 80, 45)
        self.assertTrue(terrain._sleeve_overlap(image, votes))
        votes[:] = 0
        self.assertFalse(terrain._sleeve_overlap(image, votes))

    def test_only_same_readonly_capture_reuses_classification(self):
        frame = np.zeros((1440, 3440, 3), np.uint8)
        frame.flags.writeable = False
        with patch.object(terrain, "forest") as forest:
            forest.return_value.getVotes.return_value = np.tile(np.arange(4), (50*215+1, 1))
            votes = terrain.segment(frame)
            self.assertFalse(votes.flags.writeable)
            self.assertIs(votes, terrain.segment(frame))
            other = frame.copy()
            terrain.segment(other)
            terrain.segment(other)
            other.flags.writeable = False
            self.assertIsNot(votes, terrain.segment(other))
            self.assertEqual(forest.call_count, 4)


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
