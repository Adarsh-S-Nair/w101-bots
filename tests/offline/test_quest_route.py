"""Synthetic route decisions and ranked label sequences, no game input."""
import unittest
from unittest.mock import patch

import cv2
import numpy as np

from src.automation import questing_automation as quest
from src.navigation.quest_route import Pursuit, Route
from src.utils import combat_reader as combat
from src.utils.quest_reader import Edge
from tests.offline.encounter_fixtures import SKELETAL_PIRATE
from tests.offline.test_questing import FakeGame


class TravelTests(unittest.TestCase):
    def test_hold_physical_side_through_bend_occlusion_and_reacquisition(self):
        route = Route()
        other = Edge(1, 200, paved=True)
        self.assertLess(route.choose([Edge(-1, -360, True, True), other], [], 0, 18), 0)
        self.assertEqual(route.choose([other], [], .15, 32), 0)
        self.assertIsNone(route.choose([other], [], .5, 32))
        self.assertGreater(route.choose([Edge(-1, 300, True, True), other], [], .6, -10), 0)
        self.assertEqual(route.side, -1)
        self.assertIsNone(route.choose([other], [(100, 30)], 3, 0))
        self.assertGreater(route.choose([other], [], 4, 0), 0)
        self.assertEqual(route.side, 1)

    def test_avoid_patrol_between_wizard_and_distant_edge(self):
        route = Route()
        self.assertIsNone(route.choose([Edge(1, 1100)], [(810, 28)], 0, -20))
        self.assertIsNone(route.choose([], [(15, 32)], .1, 0))
        self.assertIsNone(route.choose([Edge(1, 50, True, True)], [(0, 33)], .2, 0))
        self.assertIsNotNone(route.choose([Edge(1, 50, True, True)], [(0, 24)], .3, 0))

    def test_pivot_away_from_distant_patrol_only_then_recheck(self):
        # Unicorn Way entrance, looking past the barricades from the road.
        for sign in (1, -1):
            route = Route()
            edge = Edge(sign, sign*816, paved=True)
            patrols = [(-430*sign, 27), (-196*sign, 26)]
            self.assertIsNone(route.choose([edge], patrols, 0, 1))
            self.assertEqual(route.pivot, 24*sign)
            self.assertIsNone(route.choose([Edge(sign, 536*sign, paved=True)],
                              [(-162*sign, 26), (131*sign, 26)], .05, 11))
            self.assertGreater(sign*route.pivot, 0)
            for x, h in [(550, 26), (840, 27), (-200, 32)]:
                self.assertIsNone(route.choose([edge], patrols+[(x*sign, h)], .1, 1))
                self.assertEqual(route.pivot, 0)
            self.assertIsNotNone(route.choose([edge], [(-840*sign, 26)], .4, -24*sign))
            self.assertEqual(route.pivot, 0)

    def test_continue_onto_curb_after_turn_if_patrol_is_receding_to_other_side(self):
        edge = Edge(1, 384, paved=True)
        route = Route()
        self.assertGreater(route.choose([edge], [(-608, 28), (-245, 25)], 0, -7), 0)
        for crossing in [(-245, 30), (-50, 25), (180, 25)]:
            self.assertIsNone(route.choose([edge], [(-245, 25), crossing], .1, -7))
        self.assertIsNone(route.choose([Edge(1, 384)], [(-245, 25)], .2, -7))

    def test_pavement_alongside_wizard_can_bend_past_distant_patrol(self):
        frame = np.zeros((1440, 3440, 3), np.uint8)
        frame[720:1090, 1770:1860] = (45, 149, 200)
        frame[720:1090, 1860:2500] = (145, 185, 218)
        frame[720:1090, 2500:] = (65, 150, 100)
        edges = quest.read.road_edges(frame)
        self.assertTrue(edges[0].continuous)
        route = Route()
        self.assertGreater(route.choose(edges, [(499, 27), (95, 25)], .1, 40), 0)
        self.assertIsNone(route.choose(edges, [(120, 31)], .2, 40))
        frame[960:1090] = 0
        edges = quest.read.road_edges(frame)
        self.assertFalse(edges[0].continuous)
        self.assertIsNone(route.choose(edges, [(499, 27), (95, 25)], .3, 40))

    def test_fitted_curb_looks_through_bend_and_ignores_occlusion(self):
        frame = np.zeros((1440, 3440, 3), np.uint8)
        # The pavement beside us is to the right but heads left.
        for y in range(570, 1090):
            if 775 < y < 865:
                continue
            border = 1720 + y - 1010
            frame[y, border-70:border] = (45, 149, 200)
            frame[y, border:border+680] = (145, 185, 218)
        for sign in (1, -1):
            view = frame[:, ::sign]
            edges = quest.read.road_edges(view)
            self.assertEqual(len(edges), 1)
            self.assertGreater(edges[0].offset*sign, 0)
            self.assertLess(edges[0].lookahead*sign, -120)
            self.assertLess(Route().steer(view, 0, 0)*sign, 0)
        frame[800:] = 0
        self.assertEqual(list(quest.read._curbs(frame)), [])

    def test_joined_corner_can_turn_to_recheck_but_never_walk_through_patrol(self):
        frame = np.zeros((1440, 3440, 3), np.uint8)
        for gap in [0, 400]:
            for y in range(580, 1090):
                border = 1960 + (880-y if y < 880 else (y-880)//3 + gap)
                frame[y, border-70:border] = (45, 149, 200)
                frame[y, border:border+670] = (145, 185, 218)
            if gap:
                self.assertFalse(list(quest.read._curbs(frame)))
                continue
            edges = quest.read.road_edges(frame)
            self.assertIsNotNone(edges[0].lookahead)
            route = Route()
            self.assertIsNone(route.choose(edges, [(405, 33)], 0, 48))
            self.assertEqual(route.pivot, 24)
            self.assertIsNone(route.choose(edges, [(405, 33)], 0, -48))
            self.assertEqual(route.pivot, 0)
            frame[:] = 0

    def test_steering_rejects_one_outlier_and_limits_divergence(self):
        route = Route()
        lane = Edge(1, 10, True, True, True, -315)
        for now, edge in [(0, lane), (.08, lane), (.15, Edge(1, 420, lookahead=430))]:
            self.assertLess(route.choose([edge], [], now, 0), 0)
        self.assertGreaterEqual(route.choose([lane], [], .5, 41), -4)
        self.assertIsNone(route.choose([lane], [(0, 34)], .6, 0))

    def test_projected_depth_only_relaxes_distant_traffic_on_connected_paving(self):
        route = Route()
        edge = Edge(1, 400, False, True, True, 300)
        self.assertIsNotNone(route.choose([edge], [(230, 30, 685)], .05, 25))
        self.assertIsNone(route.choose([edge], [(230, 33, 720)], .1, 25))
        self.assertIsNone(route.choose([edge], [(230, 33, 800)], .2, 25))
        self.assertIsNone(route.choose([edge], [(230, 37, 700)], .3, 25))
        self.assertIsNone(route.choose([Edge(1, 400)], [(230, 33, 720)], .4, 25))
        self.assertIsNone(route.choose([], [(230, 33, 720)], .5, 25))

    def test_no_forward_or_repeated_pivot_if_view_never_clears(self):
        game = FakeGame()
        with patch.object(quest.read, "distance", return_value=154), \
                patch.object(quest.read, "heading", return_value=1), \
                patch.object(quest.read, "road_edges", return_value=[Edge(1, 816, paved=True)]), \
                patch.object(combat, "patrols", return_value=[(-196, 26)]), \
                self.assertRaisesRegex(RuntimeError, "patrol blocked"):
            quest._follow_objective(game, quest.read.caption(game.frame()), "talktoexample")
        self.assertEqual(game.keys, ["d"])

    def test_scan_from_edge_without_entering_spawn_when_target_missing(self):
        game = FakeGame()
        game.battle = type("Prepared", (), {"enemy": SKELETAL_PIRATE})()
        with patch.object(quest.read, "distance", return_value=9), \
                patch.object(quest.read, "heading", return_value=75), \
                self.assertRaisesRegex(RuntimeError, "patrol missing"):
            quest._follow_objective(game, quest.read.caption(game.frame()), "defeatpirates")
        self.assertEqual(game.keys, ["d"]*12)

    def test_turn_to_inspect_peripheral_group_near_marker_without_rushing_in(self):
        game = FakeGame()
        game.battle = type("Prepared", (), {"enemy": SKELETAL_PIRATE})()
        with patch.object(quest.read, "distance", return_value=32), \
                patch.object(quest.read, "heading", return_value=-39), \
                patch.object(combat, "patrols", return_value=[(-1017, 44, 913)]), \
                self.assertRaisesRegex(RuntimeError, "patrol blocked"):
            quest._follow_objective(game, quest.read.caption(game.frame()), "defeatpirates")
        self.assertEqual(game.keys, ["a"])

    def test_post_duel_turn_rechecks_before_forward_and_does_not_repeat(self):
        game = FakeGame()
        with patch.object(quest.read, "distance", return_value=133), \
                patch.object(quest.read, "heading", return_value=-62), \
                patch.object(combat, "patrols", return_value=[(-52, 29, 750)]), \
                self.assertRaisesRegex(RuntimeError, "patrol blocked"):
            quest._follow_objective(game, quest.read.caption(game.frame()), "talktoceren")
        self.assertEqual(game.keys, ["a"])

    def test_ordinary_travel_stops_before_pressing_forward_on_unsafe_route(self):
        game = FakeGame()
        with patch.object(quest.read, "distance", return_value=42), \
                patch.object(quest.read, "heading", return_value=0), \
                patch.object(Route, "steer", return_value=None), \
                self.assertRaisesRegex(RuntimeError, "patrol blocked"):
            quest._follow_objective(game, quest.read.caption(game.frame()), "talktoexample")
        self.assertFalse(game.keys)


class VisionTravelTests(unittest.TestCase):
    def test_turn_while_holding_forward_then_brake_for_patrol(self):
        from src.navigation.ground import GroundRoute, Scene
        from src.navigation.surface import Strip
        game = FakeGame()
        scene = Scene(clearance=True, strip=Strip(-1, -75, -280, 26))
        route = GroundRoute(lambda _: scene)
        with patch.object(combat, "patrols", side_effect=[(), [(0, 45, 800)]]):
            self.assertLess(route.steer(None, 0, -20), -10)
            self.assertFalse(route.pivot)
            quest._walk(game, quest.read.caption(game.frame()), 92, 3, route=route)
        self.assertEqual(game.keys, ["w", "a"])
        self.assertTrue(game.steering)
        self.assertFalse(game.forward)
        self.assertLess(game.clock(), .4)

    def test_normal_quest_uses_boundary_instead_of_turning_into_road(self):
        from src.navigation.ground import GroundRoute, Scene
        game = FakeGame()
        game.ground_model = lambda _: Scene((Edge(-1, 0, True, False, True, 0),), True)
        with patch.object(quest.read, "distance", side_effect=[130, 3, 3]), \
                patch.object(quest.read, "heading", return_value=79), \
                patch.object(quest.read, "road_edges", side_effect=AssertionError), \
                patch.object(quest, "_walk", return_value=None) as walk:
            self.assertEqual(quest._follow_objective(game, quest.read.caption(game.frame()),
                                                     "talktoceren"), "arrived")
        self.assertIsInstance(walk.call_args.kwargs["route"], GroundRoute)
        self.assertFalse(game.keys)

    def test_one_bad_distance_cannot_end_a_valid_detour(self):
        from src.navigation.ground import Scene
        from src.navigation.surface import Strip
        game = FakeGame()
        game.ground_model = lambda _: Scene(clearance=True, strip=Strip(1, 55, 107, 26))
        with patch.object(quest.read, "distance", side_effect=[176, 76, 174, 774, 172, 3, 3]), \
                patch.object(quest.read, "heading", return_value=0), \
                patch.object(quest, "_walk", return_value=None) as walk:
            self.assertEqual(quest._follow_objective(game, quest.read.caption(game.frame()),
                                                     "talktoceren"), "arrived")
        self.assertEqual([call.args[2] for call in walk.call_args_list], [176, 174, 172])

    def test_shade_requires_both_shoulders_and_rejects_a_break(self):
        from src.navigation.passage import _shadow_lane
        from src.navigation.terrain import PATH, STREET, BLOCKED
        base = np.zeros((180, 430, 4), np.float32)
        for x in (177, 231):
            base[80:140, x:x+22] = (.64, .06, .30, 0)
        lit = np.zeros_like(base)
        lit[80:140, 177:253, PATH] = 1
        adjusted, steer = _shadow_lane(base, lit)
        self.assertAlmostEqual(steer, 0)
        self.assertFalse(adjusted[:, 199:231].any())
        self.assertAlmostEqual(base[110, 180, PATH], .30)
        for barrier in (STREET, BLOCKED):
            blocked = base.copy()
            blocked[100:105, :199] = 0
            blocked[100:105, :199, barrier] = 1
            self.assertIsNone(_shadow_lane(blocked, lit)[1])
        lit[:, :199] = 0
        self.assertIsNone(_shadow_lane(base, lit)[1])

    def test_lane_rechecks_before_moving_and_brakes_for_patrol(self):
        from src.navigation import passage
        for danger, expected in (([False, True], []), ([False, False, True], ["w"])):
            game = FakeGame()
            with patch.object(passage, "_path_view", return_value=(None, 0)), \
                    patch.object(passage, "_near_patrol", side_effect=danger), \
                    patch.object(quest.read, "heading", return_value=0):
                self.assertTrue(passage.follow_path(game, quest.read.caption(game.frame()),
                                                    game.frame(), 158, 10, lane_only=True))
            self.assertEqual(game.keys, expected)
            self.assertFalse(game.forward)

    def test_normal_quest_aligns_with_attached_path_and_checks_again_before_walking(self):
        from src.navigation import passage
        from src.navigation.terrain import BLOCKED, PATH, STREET
        # A wall to the left, street to the right and the avatar covering
        # the middle of a path that bends ~18 degrees toward the objective.
        votes = np.zeros((180, 430, 4), np.float32)
        for y in range(50, 144):
            center = 218 + round((140-y)*.5)
            half = round(46*(y-40)/90)
            votes[y, :center-half, BLOCKED] = 1
            votes[y, center-half:center+half, PATH] = 1
            votes[y, center+half:, STREET] = 1
        votes[82:144, 199:231] = 0
        steer = passage.lane_steering(votes)
        self.assertGreater(steer, 15)
        self.assertTrue(passage._lane_turn(votes, 35, steer))
        self.assertTrue(passage._lane_turn(votes[:, ::-1], -35, -steer))
        self.assertFalse(passage._lane_turn(votes, -35, steer))
        self.assertFalse(passage._lane_turn(votes, -35, -steer))
        wall = votes.copy()
        wall[95:105, :] = np.eye(4)[BLOCKED]
        self.assertFalse(passage._lane_turn(wall, 35, steer))
        for after, expected in ((steer, ["d"]), (0, ["d", "w"])):
            game = FakeGame()
            with patch.object(passage, "_path_view", side_effect=[(votes, s) for s in (steer, steer, after, after)]), \
                    patch.object(quest.read, "heading", return_value=35), \
                    patch.object(passage.RollingRoute, "patrol_clear", side_effect=[True, False]):
                self.assertTrue(passage.follow_path(game, quest.read.caption(game.frame()),
                                                    game.frame(), 287, 10, lane_only=True))
            self.assertEqual(game.keys, expected)
            self.assertFalse(game.steering)
            self.assertFalse(game.forward)

        # The bend can also come into view mid-stride. Brake before
        # turning and honor a new patrol on the far side of the bend.
        game = FakeGame()
        views = [(votes, s) for s in (0, 0, steer, steer, 0)]
        with patch.object(passage, "_path_view", side_effect=views), \
                patch.object(quest.read, "heading", return_value=35), \
                patch.object(passage.RollingRoute, "observe", return_value=True), \
                patch.object(passage.RollingRoute, "choose", return_value=(None, None)), \
                patch.object(passage.RollingRoute, "patrol_clear", side_effect=[True, False]):
            passage.follow_path(game, quest.read.caption(game.frame()), game.frame(), 287, 10, lane_only=True)
        self.assertEqual(game.keys, ["w", "d"])
        self.assertFalse(game.steering)
        self.assertFalse(game.forward)

    def test_normal_quest_rechecks_once_from_rest_after_motion_loss(self):
        from src.navigation import passage
        votes = np.zeros((180, 430, 4), np.float32)
        for clear in (True, False):
            game = FakeGame()
            observations = []

            def observe(route, frame, votes, angle, now, walking, **kwargs):
                self.assertEqual(walking, game.forward)
                observations.append((walking, route.grid, route.patrols))
                return not walking

            with patch.object(passage, "_path_view", return_value=(votes, 0)), \
                    patch.object(quest.read, "heading", return_value=0), \
                    patch.object(passage.RollingRoute, "observe", observe), \
                    patch.object(passage.RollingRoute, "choose", return_value=(None, None)), \
                    patch.object(passage.RollingRoute, "patrol_clear", side_effect=[True, clear]):
                passage.follow_path(game, quest.read.caption(game.frame()), game.frame(), 287, 10, lane_only=True)
            self.assertEqual([o[0] for o in observations], [False, True, False] + ([True] if clear else []))
            self.assertIsNot(observations[0][1], observations[2][1])
            self.assertIs(observations[0][2], observations[2][2])
            self.assertEqual(game.keys, ["w", "w"] if clear else ["w"])
            self.assertFalse(game.forward)

    def test_narrow_lane_waits_for_tracked_patrol_before_starting(self):
        from src.navigation import passage
        game = FakeGame()
        votes = np.zeros((180, 430, 4), np.float32)
        moving = []

        def observe(frame):
            moving.append(game.forward)
            game.wait(.12)
            return votes, 0

        with patch.object(passage, "_path_view", side_effect=observe), \
                patch.object(passage, "_open_steer", return_value=None), \
                patch.object(passage, "_supported_lane", return_value=True), \
                patch.object(passage, "_near_patrol", side_effect=AssertionError), \
                patch.object(passage.RollingRoute, "observe", return_value=True), \
                patch.object(passage.RollingRoute, "choose", return_value=(None, None)), \
                patch.object(passage.RollingRoute, "patrol_clear", side_effect=[False, False, True, False]), \
                patch.object(quest.read, "heading", return_value=0):
            # Waiting for two blocked frames exceeds the short motion budget.
            passage.follow_path(game, quest.read.caption(game.frame()), game.frame(), 15, 10)
        self.assertEqual(moving, [False, False, False, False, True])
        self.assertEqual(game.keys, ["w"])
        self.assertFalse(game.forward)

    def test_slow_clear_recalculations_do_not_pulse_forward(self):
        from src.navigation import passage
        game = FakeGame()
        moving = []

        def calculate(frame):
            moving.append(game.forward)
            game.wait(.29)
            return None, 0

        with patch.object(passage, "_path_view", side_effect=calculate), \
                patch.object(passage, "_near_patrol", side_effect=[False]*4+[True]), \
                patch.object(quest.read, "heading", return_value=0):
            passage.follow_path(game, quest.read.caption(game.frame()), game.frame(), 158, 10)
        self.assertEqual(moving, [False, False, True, True, True, True])
        self.assertEqual(game.keys, ["w"])
        self.assertFalse(game.forward)

    def test_lost_lane_brakes_before_reacquiring_and_retries_are_bounded(self):
        from src.navigation import passage
        game = FakeGame()
        moving = []
        angles = iter([0, 0, None, 0, None, None])

        def observe(frame):
            moving.append(game.forward)
            return None, next(angles)

        with patch.object(passage, "_path_view", side_effect=observe), \
                patch.object(passage, "_near_patrol", return_value=False), \
                patch.object(quest.read, "heading", return_value=0):
            self.assertTrue(passage.follow_path(game, quest.read.caption(game.frame()),
                                                game.frame(), 158, 10, lane_only=True))
        self.assertEqual(moving, [False, False, True, False, True, False])
        self.assertEqual(game.keys, ["w", "w"])
        self.assertFalse(game.forward)

    def test_duel_exit_checks_geometry_before_any_movement(self):
        from src.navigation.ground import Scene
        game = FakeGame()
        game.ground_model = lambda _: Scene((Edge(-1, 0, True, False, True, 0),), True)
        with patch.object(quest.read, "travel_edge", side_effect=AssertionError):
            self.assertFalse(quest._return_to_side(game, game.frame()))
        self.assertFalse(game.keys)

    def test_exit_never_crosses_toward_visible_rank(self):
        from src.navigation.ground import Scene
        game = FakeGame()
        game.ground_model = lambda _: Scene((), True, True)
        with patch.object(combat, "any_rank", return_value=True), \
                self.assertRaisesRegex(RuntimeError, "exit unverified"):
            quest._return_to_side(game, game.frame())
        self.assertNotIn("w", game.keys)

    def test_short_return_rejects_a_different_side_after_releasing_forward(self):
        from src.navigation.ground import GroundRoute, Scene
        game = FakeGame()
        route = GroundRoute(lambda _: Scene((Edge(1, 0, True, False, True, 0),), True))
        route.crossing.approach = -1
        route.crossing.started = game.clock()
        with patch.object(combat, "any_rank", return_value=False), \
                self.assertRaisesRegex(RuntimeError, "route unverified"):
            quest._rejoin_side(game, route)
        self.assertEqual(game.keys, ["w"])
        self.assertFalse(game.forward)
        self.assertIsNone(route.crossing.started)
        self.assertLess(game.clock(), .5)

    def test_exit_checks_landing_and_releases_forward(self):
        from src.navigation.ground import Scene
        game = FakeGame()
        game.ground_model = lambda _: (Scene((), True, True) if not game.forward else
                                       Scene((Edge(-1, 0, True, False, True, 0),), True))
        with patch.object(combat, "any_rank", return_value=False):
            self.assertTrue(quest._return_to_side(game, game.frame()))
        self.assertEqual(game.keys, ["w"])
        self.assertFalse(game.forward)
        self.assertGreaterEqual(game.clock(), 1.1)


class SpeakerApproachTests(unittest.TestCase):
    def test_split_name_is_a_steering_hint_only(self):
        label = np.ones((24, 80), np.uint8)
        parts = [(-166, 466, label), (-7, 467, label)]
        objective = "talktocerennightchantinunicornway"
        with patch.object(quest.read, "_read", side_effect=["cerep", "chant"]):
            self.assertEqual(quest.read._split_speaker(parts, objective), -47)
        with patch.object(quest.read, "_read", side_effect=["cerep", "blade"]):
            self.assertIsNone(quest.read._split_speaker(parts, objective))
        self.assertIsNone(quest.read._split_speaker([parts[0], (-7, 490, label)], objective))
        with patch.object(quest.read, "_read", side_effect=["cerep", "chant"]*2):
            self.assertIsNone(quest.read._split_speaker(parts + [parts[1]], objective))

    def test_raised_digit_keeps_right_stroke_but_trims_robe_seam(self):
        frame = np.full((1440, 3440, 3), 190, np.uint8)
        ink = frame[955:988, 1665:1775]
        ink[5:26, 58:62] = 96
        ink[5:9, 48:60] = 96
        ink[26:, 59:61] = 130
        with patch.object(quest.read, "prompt_open", return_value=True), \
                patch.object(quest.read, "_read", return_value="5") as read:
            self.assertEqual(quest.read.raised_distance(frame), 5)
        self.assertEqual(read.call_args.args[0].shape, (21, 14))
        self.assertEqual(read.call_count, 2)

    def test_faded_raised_distance_ignores_thin_seam_but_not_second_digit(self):
        frame = np.full((1440, 3440, 3), 190, np.uint8)
        ink = frame[955:988, 1665:1775]
        ink[:, 55] = 142
        ink[6:26, 50:54] = 96
        ink[6:10, 50:60] = 96
        with patch.object(quest.read, "prompt_open", return_value=True), \
                patch.object(quest.read, "_read", side_effect=["6", "6", "6", "8"]):
            self.assertEqual(quest.read.raised_distance(frame), 6)
            self.assertIsNone(quest.read.raised_distance(frame))
            ink[6:26, 34:39] = 96
            self.assertIsNone(quest.read.raised_distance(frame))

    def test_occluded_target_can_only_turn_on_consistent_quest_arrow(self):
        from src.navigation import passage
        game = FakeGame()
        with patch.object(quest.read, "speaker_offset", return_value=None), \
                patch.object(quest.read, "other_talk_prompt", return_value="othernpc"), \
                patch.object(quest.read, "objective", return_value="talktotarget"), \
                patch.object(quest.read, "heading", side_effect=[-46, 25, -46, -46, -45, 25]), \
                patch.object(combat, "any_rank", return_value=False):
            self.assertFalse(passage.pass_speaker(game, game.frame(), "talktotarget", 15, 10))
            self.assertEqual(game.keys, [])
            self.assertFalse(passage.pass_speaker(game, game.frame(), "talktotarget", 15, 10))
            self.assertEqual(game.keys, ["a"])

    def test_close_speaker_waits_for_clearance_and_never_interacts(self):
        from src.navigation import passage, terrain
        from src.navigation.ground import Scene
        votes = np.zeros((180, 430, 4), np.float32)
        votes[102:134, 232:248, terrain.PATH] = 1
        game = FakeGame()
        with patch.object(passage, "segment", return_value=votes), \
                patch.object(quest.read, "speaker_offset", return_value=-59), \
                patch.object(quest.read, "other_talk_prompt", return_value="othernpc"), \
                patch.object(quest.read, "heading", return_value=None), \
                patch.object(quest.read, "prompt_open", return_value=True), \
                patch.object(combat, "any_rank", return_value=False) as rank:
            game.ground_model = lambda _: Scene()
            self.assertFalse(passage.pass_speaker(game, game.frame(), "talktotarget", 6, 10))
            self.assertEqual(game.keys, [])
            game.ground_model = lambda _: Scene(clearance=True)
            rank.return_value = True
            self.assertFalse(passage.pass_speaker(game, game.frame(), "talktotarget", 6, 10))
            self.assertEqual(game.keys, [])
            rank.return_value = False
            self.assertTrue(passage.pass_speaker(game, game.frame(), "talktotarget", 6, 10))
            self.assertEqual(game.keys, ["w"])
            self.assertFalse(game.forward)

    def test_peripheral_turn_requires_unique_full_name(self):
        label = np.zeros((30, 200), np.uint8)
        with patch.object(quest.read, "_friendly_regions", return_value=[(-1200, 500, label)]) as regions, \
                patch.object(quest.read, "_read", return_value="targetnpc"):
            self.assertEqual(quest.read.peripheral_speaker(None, "talktotargetnpcinarea"), -1100)
            self.assertIsNone(quest.read.peripheral_speaker(None, "talktotargetnpcsecond"))
            regions.return_value.append((-100, 500, label))
            self.assertIsNone(quest.read.peripheral_speaker(None, "talktotargetnpcinarea"))

    def test_verified_grass_approach_past_another_speaker_bridges_faded_arrow(self):
        from src.navigation import passage, terrain
        votes = np.zeros((180, 430, 4), np.float32)
        votes[:, :199, terrain.GRASS] = 1
        votes[102:126, 232:253, terrain.BLOCKED] = 1
        game = FakeGame()
        with patch.object(passage, "segment", return_value=votes), \
                patch.object(quest.read, "other_talk_prompt", return_value="othernpc"), \
                patch.object(quest.read, "speaker_offset", return_value=257) as target, \
                patch.object(quest.read, "heading", return_value=None) as heading, \
                patch.object(quest.read, "distance", return_value=None), \
                patch.object(quest.read, "raised_distance", return_value=None) as raised, \
                patch.object(quest.read, "caption", return_value="objective"), \
                patch.object(quest.read, "objective", return_value="talktotarget"), \
                patch.object(quest.read, "prompt_open", return_value=True), \
                patch.object(combat, "any_rank", return_value=False):
            def step():
                return passage.approach_marked_speaker(
                    game, game.frame(), "talktotarget", "othernpc", 5, 10, verge_offset=257)

            target.return_value = 150
            self.assertFalse(step())
            target.return_value = 257
            heading.return_value = 45
            self.assertFalse(step())
            heading.return_value = None
            raised.return_value = 9
            self.assertFalse(step())
            raised.return_value = None
            votes[96:130, 205:225, terrain.BLOCKED] = 1
            self.assertFalse(step())
            votes[96:130, 205:225, terrain.BLOCKED] = 0
            self.assertTrue(step())
            self.assertEqual(game.keys, ["w"])
            self.assertFalse(game.forward)

    def test_centered_badge_past_another_speaker_at_eight_units(self):
        from src.navigation import passage
        game = FakeGame()
        with patch.object(quest.read, "centered_quest_marker", return_value=True), \
                patch.object(quest.read, "other_talk_prompt", return_value="othernpc"), \
                patch.object(quest.read, "speaker_offset", return_value=None), \
                patch.object(quest.read, "heading", return_value=0), \
                patch.object(passage, "_approach_arrow", return_value=True), \
                patch.object(quest.read, "prompt_open", return_value=True), \
                patch.object(combat, "any_rank", return_value=False):
            self.assertTrue(passage.pass_speaker(game, game.frame(), "talktotarget", 8, 10))
        self.assertEqual(game.keys, ["w"])
        self.assertFalse(game.forward)

    def test_final_step_rechecks_marker_then_brakes_if_heading_changes(self):
        from src.navigation import passage
        game = FakeGame()
        with patch.object(quest.read, "centered_quest_marker", side_effect=[True, False]+[True]*4), \
                patch.object(quest.read, "other_talk_prompt", return_value="othernpc"), \
                patch.object(quest.read, "heading", side_effect=[0, 0, 0, 0, 20, 0, 0, 0, None]), \
                patch.object(passage, "_approach_arrow", return_value=True), \
                patch.object(quest.read, "prompt_open", return_value=True), \
                patch.object(combat, "any_rank", return_value=False):
            for expected in (False, False, True):
                self.assertEqual(passage.approach_marked_speaker(
                    game, game.frame(), "talktotarget", "othernpc", 5, 10), expected)
        self.assertEqual(game.keys, ["w"])
        self.assertFalse(game.forward)

    def test_new_speaker_on_open_scroll_brakes_before_or_during_last_step(self):
        from src.navigation import passage
        for before in (True, False):
            game = FakeGame()
            initial = game.frame()
            changed = initial.copy()
            changed[1145:1165, 1430:1550] = 255
            frames = [initial, changed] if before else [initial, initial, changed]
            with patch.object(game, "frame", side_effect=frames), \
                    patch.object(quest.read, "centered_quest_marker", return_value=True), \
                    patch.object(quest.read, "prompt_open", return_value=True), \
                    patch.object(quest.read, "other_talk_prompt", return_value="othernpc"), \
                    patch.object(quest.read, "heading", return_value=0), \
                    patch.object(passage, "_approach_arrow", return_value=True), \
                    patch.object(combat, "any_rank", return_value=False):
                moved = passage.approach_marked_speaker(
                    game, initial, "talktotarget", "othernpc", 5, 10)
            self.assertEqual(moved, not before)
            self.assertEqual(game.keys, [] if before else ["w"])
            self.assertFalse(game.forward)

    def test_final_approach_uses_trial_controls_and_releases_when_arrow_vanishes(self):
        from src.automation.quest_trials import Trial
        from src.navigation import passage
        game = FakeGame()
        trial = Trial(game, quest.read.caption(game.frame()))
        with patch.object(quest.read, "centered_quest_marker", return_value=True), \
                patch.object(quest.read, "heading", side_effect=[0, 1, 0, 0, None]), \
                patch.object(passage, "_approach_arrow", return_value=True), \
                patch.object(combat, "any_rank", return_value=False):
            self.assertTrue(passage.approach_marked_speaker(
                trial, game.frame(), "talktotarget", None, 3, 10))
        self.assertEqual(game.keys, ["w"])
        self.assertFalse(game.forward)
        self.assertAlmostEqual(trial.inputs[0][2]-trial.inputs[0][1], .05)

    def test_missed_distance_allows_only_a_stationary_look(self):
        from src.navigation import passage
        game = FakeGame()
        with patch.object(quest.read, "other_talk_prompt", return_value="othernpc"), \
                patch.object(quest.read, "speaker_offset", return_value=None), \
                patch.object(quest.read, "heading", return_value=None), \
                patch.object(quest.read, "objective", return_value="talktotarget"), \
                patch.object(quest.read, "peripheral_speaker", return_value=None), \
                patch.object(quest.read, "peripheral_marker", side_effect=[-980, 950, -980, -978]), \
                patch.object(combat, "any_rank", return_value=False):
            self.assertFalse(passage.pass_speaker(game, game.frame(), "talktotarget", None, 10))
            self.assertTrue(passage.pass_speaker(game, game.frame(), "talktotarget", None, 10))
        self.assertEqual(game.keys, ["a"])

    def test_marker_can_guide_last_step_but_never_confirms_arrival(self):
        frame = np.zeros((1440, 3440, 3), np.uint8)
        label = np.zeros((25, 250), np.uint8)
        with patch.object(quest.read, "_friendly_regions", return_value=[(-125, 500, label)]), \
                patch.object(quest.read, "_read", return_value="targetxyz"):
            self.assertFalse(quest.read.centered_quest_marker(frame, "talktotarget"))
            frame[412:486, 1680:1760] = [0, 0, 240]
            frame[426:470, 1690:1750] = [0, 220, 250]
            self.assertTrue(quest.read.centered_quest_marker(frame, "talktotarget"))
            self.assertFalse(quest.read.centered_quest_marker(frame, "talktoother"))
            self.assertIsNone(quest.read.talk_target(frame, "talktotarget"))

    def test_short_speaker_step_needs_near_clearance_and_inside_strip(self):
        from src.navigation import passage
        from src.navigation.ground import Scene, Strip
        with patch.object(passage, "_speaker_lane", return_value=True):
            for inside, clear, expected in [(False, True, False), (True, False, False), (True, True, True)]:
                scene = Scene(turn=19, strip=Strip(-1, 178, -22, 10, inside),
                              short_clear=clear, strip_clear=True)
                self.assertEqual(passage._straight_past_speaker(
                    None, None, lambda _: scene, True, short=True), expected)
                self.assertFalse(passage._straight_past_speaker(None, None, lambda _: scene, True))

    def test_hidden_label_requires_matching_arrow_paving_and_depth(self):
        from src.navigation import passage, terrain
        from src.navigation.ground import Scene
        votes = np.zeros((180, 430, 4), np.float32)
        votes[95:135, 231:248, terrain.PATH] = 1
        game = FakeGame()
        with patch.object(passage, "segment", return_value=votes), \
                patch.object(quest.read, "speaker_offset", return_value=None), \
                patch.object(quest.read, "other_talk_prompt", return_value="othernpc"), \
                patch.object(quest.read, "heading", return_value=-4), \
                patch.object(quest.read, "distance", return_value=15), \
                patch.object(quest.read, "objective", return_value="talktotarget"), \
                patch.object(quest.read, "prompt_open", return_value=True), \
                patch.object(combat, "any_rank", return_value=False):
            game.ground_model = lambda _: Scene()
            self.assertFalse(passage.pass_speaker(game, game.frame(), "talktotarget", 15, 10))
            game.ground_model = lambda _: Scene(clearance=True)
            self.assertFalse(passage.pass_speaker(game, game.frame(), "talktoother", 15, 10))
            self.assertFalse(passage.pass_speaker(game, game.frame(), "talktotarget", 8, 10))
            self.assertEqual(game.keys, [])
            self.assertTrue(passage.pass_speaker(game, game.frame(), "talktotarget", 15, 10))
            self.assertEqual(game.keys, ["w"])
            self.assertFalse(game.forward)

    def test_other_npc_occludes_one_shoulder_before_destination(self):
        from src.navigation import passage, terrain
        from src.navigation.ground import Scene
        votes = np.zeros((180, 430, 4), np.float32)
        votes[95:135, 231:248, terrain.PATH] = 1
        votes[95:118, 185:199, terrain.BLOCKED] = 1
        game = FakeGame()
        with patch.object(passage, "segment", return_value=votes), \
                patch.object(quest.read, "speaker_offset", return_value=-10), \
                patch.object(quest.read, "other_talk_prompt", return_value="othernpc"), \
                patch.object(quest.read, "heading", return_value=-19), \
                patch.object(quest.read, "prompt_open", return_value=True), \
                patch.object(combat, "any_rank", return_value=False):
            game.ground_model = lambda _: Scene()
            self.assertFalse(passage.pass_speaker(game, game.frame(), "talktotarget", 13, 10))
            game.ground_model = lambda _: Scene(clearance=True)
            self.assertTrue(passage.pass_speaker(game, game.frame(), "talktotarget", 13, 10))
            self.assertEqual(game.keys, ["w"])

    def test_straight_approach_needs_underfoot_path_and_depth_clearance(self):
        from src.navigation import passage, terrain
        from src.navigation.ground import Scene
        votes = np.zeros((180, 430, 4), np.float32)
        votes[86:138, 231:261, terrain.PATH] = 1
        votes[110:138, 182:199, terrain.PATH] = 1
        clear = lambda _: Scene((Edge(-1, -81, True, False, True, -71),), True)
        with patch.object(quest.read, "heading", return_value=-16):
            self.assertTrue(passage._straight_past_speaker(None, votes, clear))
            self.assertFalse(passage._straight_past_speaker(None, votes, lambda _: Scene()))
            votes[102:110, 231:261] = 0
            self.assertFalse(passage._straight_past_speaker(None, votes, clear))


class TrialTests(unittest.TestCase):
    def setUp(self):
        from src.navigation.ground import Scene
        self.scene = Scene((Edge(1, 0, True, False, True, 0),), True)
        model = patch("src.automation.quest_trials.load_model", return_value=lambda _: self.scene)
        model.start()
        self.addCleanup(model.stop)

    def test_only_final_quest_failure_requests_idle(self):
        for reason, expected in ((RuntimeError("Quest passage blocked"), 1),
                                 (RuntimeError("Quest tracker could not confirm the original objective"), 1),
                                 (RuntimeError("Release the keyboard and try again."), 0),
                                 (quest.InputStop("F8"), 0),
                                 (RuntimeError("Quest navigation test interrupted"), 0)):
            bot = quest.QuestingAutomation(None)
            bot.navigation_runs = 2
            with patch.object(quest, "QuestGame") as game, \
                    patch("src.automation.quest_trials.run_trials", side_effect=reason):
                self.assertFalse(bot.execute().success)
                self.assertEqual(game.return_value.idle_after_failure.call_count, expected)

    def test_only_idle_permits_passive_talk_hint(self):
        with patch.object(quest, "_world", return_value=True), \
                patch.object(combat, "choosing", return_value=False) as fight, \
                patch.object(quest.read, "dialogue_open", return_value=False), \
                patch.object(quest.read, "prompt_open", return_value=True), \
                patch.object(quest.read, "talk_hint", return_value=False) as hint, \
                patch.object(quest.pve_reader, "book_open", return_value=False), \
                patch.object(quest.pve_reader, "deck_open", return_value=False):
            self.assertFalse(quest._can_exit(None, allow_talk=True))
            hint.return_value = True
            self.assertFalse(quest._can_exit(None))
            self.assertTrue(quest._can_exit(None, allow_talk=True))
            fight.return_value = True
            self.assertFalse(quest._can_exit(None, allow_talk=True))

    def test_idle_requires_two_unobstructed_world_views_and_released_keys(self):
        from unittest.mock import Mock
        import sys
        game = Mock(_forward=False)
        keys = Mock()
        keys.GetAsyncKeyState.return_value = 0
        with patch("src.launcher_exit._press") as press, \
                patch.dict(sys.modules, {"win32api": keys}), \
                patch.object(quest, "_can_exit", side_effect=[True, False, True, True, True, True]):
            quest.QuestGame.idle_after_failure(game)
            press.assert_not_called()
            keys.GetAsyncKeyState.return_value = 0x8000
            quest.QuestGame.idle_after_failure(game)
            press.assert_not_called()
            keys.GetAsyncKeyState.return_value = 0
            quest.QuestGame.idle_after_failure(game)
            press.assert_called_once_with(game, "D", ctrl=True)

    def test_idle_accepts_passive_reagent_but_never_combat(self):
        import sys
        from unittest.mock import Mock
        game = Mock(_forward=False)
        keys = Mock()
        keys.GetAsyncKeyState.return_value = 0
        with patch("src.launcher_exit._press") as press, \
                patch.dict(sys.modules, {"win32api": keys}), \
                patch.object(quest, "_world", return_value=True), \
                patch.object(combat, "choosing", return_value=True) as fight, \
                patch.object(quest.read, "dialogue_open", return_value=False), \
                patch.object(quest.read, "prompt_open", return_value=True), \
                patch.object(quest.read, "talk_hint", return_value=False), \
                patch.object(quest.read, "chest_prompt", return_value=False), \
                patch.object(quest.pve_reader, "book_open", return_value=False), \
                patch.object(quest.pve_reader, "deck_open", return_value=False):
            quest.QuestGame.idle_after_failure(game)
            press.assert_not_called()
            fight.return_value = False
            quest.QuestGame.idle_after_failure(game)
            press.assert_called_once_with(game, "D", ctrl=True)

    def test_movement_only_and_stop_short(self):
        game = FakeGame()
        bot = quest.QuestingAutomation(None)
        bot.navigation_runs = 3
        with patch.object(quest, "QuestGame", return_value=game), \
                patch.object(quest.read, "objective", return_value="talktoceren"), \
                patch.object(quest.read, "distance", return_value=3), \
                patch.object(quest, "start_questing", side_effect=AssertionError):
            self.assertFalse(bot.execute().success)
        self.assertEqual(game.keys, [])
        self.assertEqual(game.allowed_keys, ("w", "a", "d"))

    def test_fight_and_prompt_stop_without_interaction(self):
        from src.automation.quest_trials import run_trials, Trial
        game = FakeGame()
        with patch.object(quest.read, "objective", return_value="defeatpirates"), \
                self.assertRaisesRegex(RuntimeError, "talk objective"):
            run_trials(game, 2)
        trial = Trial(game, quest.read.caption(game.frame()))
        with patch.object(quest.read, "prompt_open", return_value=True), \
                self.assertRaisesRegex(RuntimeError, "interrupted"):
            trial.frame()
        with self.assertRaisesRegex(RuntimeError, "interrupted"):
            trial.hold("x", .1)
        self.assertFalse(game.keys)

    def test_trial_rejects_the_recorded_exposed_crossing_before_moving(self):
        from src.automation.quest_trials import run_trials
        game = FakeGame()
        from src.navigation.ground import Scene
        self.scene = Scene((), True, True)
        patrols = [(-684, 29, 693), (-299, 26, 663), (706, 30, 774), (-153, 26, 748)]
        with patch.object(quest.read, "objective", return_value="talktoceren"),                 patch.object(quest.read, "distance", return_value=129),                 patch.object(quest.read, "heading", return_value=-24),                 patch.object(quest.read, "crossing", return_value=(72, 520)),                 patch.object(combat, "patrols", return_value=patrols):
            self.assertTrue(quest._exit_hazard(game.frame()))
            with self.assertRaisesRegex(RuntimeError, "route unverified"):
                run_trials(game, 2)
        self.assertFalse(game.keys)

    def test_inside_curb_does_not_authorize_crossing(self):
        frame = np.zeros((1440, 3440, 3), np.uint8)
        for x in range(250, 3150):
            y = 900 + (x-1720)//8
            frame[y-48:y, x] = (45, 149, 200)
            frame[y:y+130, x] = (145, 185, 218)
        for sign in (1, -1):
            view = frame[:, ::sign]
            self.assertLess(quest.read.inside_curb(view)*sign, 0)
            self.assertIsNone(quest.read.crossing(view))

    def test_recheck_occlusion_before_pre_turn_and_do_not_walk(self):
        from src.automation.quest_trials import run_trials
        from src.navigation.ground import Scene
        game = FakeGame()
        scenes = iter([Scene(), Scene((Edge(-1, 25, True, False, True, -283),), True)])
        with patch("src.automation.quest_trials.load_model", return_value=lambda _: next(scenes)), \
                patch.object(quest.read, "objective", return_value="talktoceren"), \
                patch.object(quest.read, "distance", return_value=136), \
                patch.object(quest.read, "caption", return_value=quest.read.caption(game.frame())), \
                patch.object(quest.read, "prompt_open", side_effect=lambda _: bool(game.keys)), \
                patch.object(quest.read, "talk_target", return_value="ceren"), \
                patch.object(quest.read, "heading", return_value=83):
            run_trials(game, 1)
        self.assertEqual(game.keys, ["a"])

    def test_no_blind_quarter_turn_on_unbounded_occupied_ground(self):
        from src.automation.quest_trials import run_trials
        from src.navigation.ground import Scene
        game = FakeGame()
        self.scene = Scene(clearance=True)
        with patch.object(quest.read, "objective", return_value="talktoceren"), \
                patch.object(quest.read, "heading", return_value=-4), \
                patch.object(quest.read, "distance", return_value=89), \
                patch.object(combat, "patrols", return_value=[(-323, 26, 646), (90, 25, 650)]), \
                self.assertRaisesRegex(RuntimeError, "no landing"):
            run_trials(game, 2)
        self.assertFalse(game.keys)

    def test_open_ground_with_patrol_inspects_side_once_without_forward(self):
        from src.automation.quest_trials import run_trials
        from src.navigation.ground import Scene
        game = FakeGame()
        self.scene = Scene((), True, False)
        with patch.object(quest.read, "objective", return_value="talktoceren"), \
                patch.object(quest.read, "heading", return_value=27), \
                patch.object(quest.read, "distance", return_value=132), \
                patch.object(combat, "patrols", return_value=[(590, 28, 646)]), \
                self.assertRaisesRegex(RuntimeError, "route unverified"):
            run_trials(game, 2)
        self.assertEqual(game.keys, ["d"])
        self.assertFalse(game.forward)

    def test_behind_marker_turns_at_rest_and_rechecks_without_walking(self):
        from src.automation.quest_trials import run_trials
        for heading, key in [(119, "d"), (-119, "a")]:
            game = FakeGame()
            with patch.object(quest.read, "objective", return_value="talktoceren"), \
                    patch.object(quest.read, "distance", return_value=132), \
                    patch.object(quest.read, "caption", return_value=quest.read.caption(game.frame())), \
                    patch.object(quest.read, "prompt_open", side_effect=lambda _: bool(game.keys)), \
                    patch.object(quest.read, "talk_target", return_value="ceren"), \
                    patch.object(quest.read, "heading", return_value=heading):
                run_trials(game, 1)
            self.assertEqual(game.keys, [key])
            self.assertFalse(game.forward)

    def test_stall_is_failure_even_after_forward_motion(self):
        from src.automation.quest_trials import run_trials
        game = FakeGame()
        with patch.object(quest.read, "objective", return_value="talktoceren"), \
                patch.object(quest.read, "road_edges", side_effect=AssertionError), \
                patch.object(quest.read, "distance", return_value=32), \
                self.assertRaisesRegex(RuntimeError, "stalled"):
            run_trials(game, 3)
        self.assertFalse(game.forward)
        self.assertTrue(game.keys)

    def test_close_marker_is_inspected_before_a_broad_edge_search(self):
        from src.automation.quest_trials import run_trials
        game = FakeGame()
        with patch.object(quest.read, "objective", return_value="talktoceren"), \
                patch.object(quest.read, "heading", return_value=-52), \
                patch.object(quest.read, "distance", return_value=9), \
                patch.object(quest.read, "caption", return_value=quest.read.caption(game.frame())), \
                patch.object(quest.read, "prompt_open", side_effect=lambda _: bool(game.keys)), \
                patch.object(quest.read, "talk_target", side_effect=["ceren", None]), \
                self.assertRaisesRegex(RuntimeError, "talk unverified"):
            run_trials(game, 1)
        self.assertEqual(game.keys, ["a"])

    def test_one_route_continues_until_stable_arrival(self):
        from src.automation.quest_trials import run_trials
        game = FakeGame()
        readings = iter([3, 114, 85, 51, 23])
        with patch.object(quest.read, "objective", return_value="talktoceren"), \
                patch.object(quest.read, "distance", side_effect=lambda _: next(readings)), \
                patch.object(quest.read, "caption", return_value=quest.read.caption(game.frame())), \
                patch.object(quest, "_walk") as walk, \
                patch.object(quest.read, "prompt_open", side_effect=lambda _: walk.call_count == 4), \
                patch.object(quest.read, "talk_target", return_value="ceren") as prompt, \
                patch.object(quest, "_talk", side_effect=AssertionError):
            run_trials(game, 1)
        self.assertEqual([c.args[2] for c in walk.call_args_list], [114, 85, 51, 23])
        self.assertEqual(prompt.call_count, 2)
        self.assertTrue(all(c.kwargs["stand_off"] == 3 for c in walk.call_args_list))
        self.assertIs(walk.call_args_list[0].kwargs["route"], walk.call_args.kwargs["route"])


class RetreatTests(unittest.TestCase):
    def test_input_stop_identifies_control_and_launcher_event(self):
        from src.launcher_activity import parse_event
        with patch.object(quest, "QuestGame", side_effect=quest.InputStop("Left mouse button")):
            result = quest.QuestingAutomation(None).execute()
        self.assertIn("Left mouse button", result.message)
        self.assertEqual(parse_event(result.message).code, "quest.input")

    def test_far_curb_prompts_turn_without_claiming_walkable_path(self):
        frame = np.zeros((1440, 3440, 3), np.uint8)
        frame[580:1090, 2610:2690] = (45, 149, 200)
        frame[580:1090, 2690:] = (145, 185, 218)
        for sign in (1, -1):
            view = frame[:, ::sign]
            self.assertGreater(quest.read.flank(view)*sign, 1000)
            self.assertFalse(any(e.continuous for e in quest.read.road_edges(view)))

    def test_head_on_curb_requires_pale_paving_above_gold(self):
        frame = np.zeros((1440, 3440, 3), np.uint8)
        frame[520:550, 1820:2860] = (45, 149, 200)
        self.assertIsNone(quest.read.crossing(frame))
        frame[450:520, 1820:2860] = (145, 185, 218)
        for sign in (1, -1):
            aim, depth = quest.read.crossing(frame[:, ::sign])
            self.assertGreater(aim*sign, 200)
            self.assertAlmostEqual(depth, 520, delta=8)
        self.assertFalse(quest.read.paving_at_feet(frame))
        frame[940:1110, 1450:2000] = (145, 185, 218)
        self.assertTrue(quest.read.paving_at_feet(frame))

    def test_look_again_when_duel_circle_hides_curb_and_verify_landing(self):
        game = FakeGame()
        game.battle = True
        with patch.object(quest.read, "travel_edge", return_value=None),                 patch.object(quest.read, "crossing", side_effect=[None, (900, 560), (20, 630), (20, 970)]),                 patch.object(quest.read, "paving_at_feet", side_effect=[True, True]):
            self.assertTrue(quest._return_to_side(game, game.frame()))
        self.assertEqual(game.keys, ["d", "d", "w"])
        self.assertFalse(game.forward)

    def test_turn_alone_never_confirms_pale_cobblestones_as_landing(self):
        game = FakeGame()
        with patch.object(quest.read, "travel_edge", return_value=None),                 patch.object(quest.read, "crossing", return_value=None),                 patch.object(quest.read, "paving_at_feet", return_value=True),                 self.assertRaisesRegex(RuntimeError, "exit unverified"):
            quest._return_to_side(game, game.frame())
        self.assertNotIn("w", game.keys)

    def test_retreat_releases_forward_when_another_mob_crosses(self):
        game = FakeGame()
        with patch.object(combat, "patrols", side_effect=[(), (), ((90, 41, 900),)]):
            quest._toward_curb(game, game.frame(), (250, 560), 2)
        self.assertEqual(game.keys, ["w"])
        self.assertFalse(game.forward)
        self.assertLess(game.clock(), .2)


class TargetTests(unittest.TestCase):
    @staticmethod
    def scene(x, other=None):
        frame = np.zeros((1440, 3440, 3), np.uint8)
        for left, y, name in ((x, 350, "SKELETAL PIRATE"), (other, 210, "LOST SOUL")):
            if left is None:
                continue
            cv2.putText(frame, name, (left, y), 0, 1, (0, 165, 255), 2)
            cv2.putText(frame, "RANK 1", (left+40, y+25), 0, .7, (0, 165, 255), 2)
        return frame

    def test_gold_roof_trim_and_open_intersections(self):
        frame = self.scene(None)
        frame[100:132, 1550:1790:4] = (45, 180, 255)
        frame[109:112, 1550:1790] = (45, 180, 255)
        frame[146:160, 1570:1750] = (45, 180, 255)
        self.assertEqual(combat.patrols(frame), ())
        route = Route(side=-1, last_seen=0)
        self.assertEqual(route.choose([], [], .5, -8), -8)
        self.assertIsNone(route.choose([], [(50, 30)], .5, -8))

    def test_sparse_gold_scenery_does_not_create_a_patrol(self):
        frame = self.scene(None)
        frame[248:290:2, 1620:1810:14] = (0, 180, 255)
        frame[300:322:2, 1620:1810:14] = (0, 180, 255)
        self.assertEqual(combat.patrols(frame), ())

    def test_crossing_non_target_blocks_even_outside_center_cone(self):
        tracker = combat.StreetTracker(SKELETAL_PIRATE)
        with patch.object(combat, "_text", return_value="SKELETAL PIRATE"):
            x = tracker.locate(self.scene(2390))
            self.assertIsNotNone(x)
            self.assertAlmostEqual(tracker.confirm(self.scene(2410), x), x+20, delta=2)
            self.assertIsNone(tracker.confirm(self.scene(2410, 2150), x))
            self.assertIsNone(tracker.confirm(self.scene(None, 2380), x))
            self.assertIsNone(tracker.confirm(self.scene(1690), x))

    def test_merged_distant_ranks_only_permit_a_bounded_viewing_approach(self):
        frame = self.scene(None)
        for x in (1630, 1790, 1950):
            cv2.putText(frame, "SKELETAL PIRATE", (x, 345), 0, 1, (0, 165, 255), 2)
            cv2.putText(frame, "RANK 1", (x+80, 370), 0, .7, (0, 165, 255), 2)
        self.assertTrue(combat.distant_group(frame))
        route = Route()
        self.assertIsNone(route.steer(frame, 0, 10))
        self.assertEqual(route.steer(frame, .1, 10, hunt_distance=30), 0)
        self.assertIsNone(route.steer(frame, .2, 10, hunt_distance=21))
        self.assertIsNone(route.steer(frame, .3, 25, hunt_distance=30))
        cv2.putText(frame, "LOST SOUL", (1700, 520), 0, 1.4, (0, 255, 255), 2)
        cv2.putText(frame, "RANK 1", (1750, 550), 0, .7, (0, 255, 255), 2)
        self.assertFalse(combat.distant_group(frame))
        self.assertIsNone(route.steer(frame, .4, 10, hunt_distance=30))

    def test_no_movement_on_lost_second_read(self):
        game = FakeGame()
        tracker = combat.StreetTracker(SKELETAL_PIRATE)
        with patch.object(combat, "_text", return_value="SKELETAL PIRATE"):
            x = tracker.locate(self.scene(1600))
            quest._approach_mob(game, quest.read.caption(game.frame()), x, 5, 0, tracker)
        self.assertFalse(game.keys)

    def test_lead_resets_after_turn_and_stale_sample(self):
        track = Pursuit(1550, 0)
        track.update(1620, .1)
        self.assertGreater(track.lead, 0)
        self.assertEqual(track.correction(1720, .1), 0)
        track.turned = .2
        track.update(1950, .3)
        self.assertEqual(track.lead, 0)
        self.assertEqual(track.correction(1720, .31), 0)
        self.assertGreater(track.correction(1720, .4), 0)
        track.update(1800, 1.1)
        self.assertEqual(track.lead, 0)
