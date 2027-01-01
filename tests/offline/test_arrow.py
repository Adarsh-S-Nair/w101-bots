import unittest
from unittest.mock import patch

import numpy as np

from src.automation import questing_automation as quest
from src.navigation import patrol_body, steering
from src.navigation.arrow import ArrowRoute, path_heading, patrol_zone
from src.navigation.camera import FloorCamera, vanishing_horizon
from src.navigation.local_map import FOCAL, PATROL_RADIUS, Track
from src.navigation.patrol_projection import compact_body, moving_contact
from src.navigation.terrain import STREET, BLOCKED, PATH
from tests.offline.test_questing import FakeGame


class ArrowTests(unittest.TestCase):
    def setUp(self):
        self.votes = np.zeros((180, 430, 4), np.float32)
        self.votes[:, :, STREET] = 1
        self.route = ArrowRoute()
        self.route.patrols.update([], 0.)

    def test_preflight_requires_two_matching_headers_without_combat_stats(self):
        from src.automation import quest_entry
        from src.wizard_profiles import Wizard
        game = FakeGame()
        game.report_book = None
        adam = Wizard("Adam Iceblade", "Ice", 3)
        for second in (None, Wizard("Adam Raven", "Fire", 3), Wizard("Adam Iceblade", "Ice", 4), adam):
            with patch.object(quest_entry, "realm_open", return_value=False), \
                    patch.object(quest_entry.pve_reader, "book_open", return_value=True), \
                    patch.object(quest_entry.pve_reader, "character", side_effect=AssertionError), \
                    patch.object(quest_entry.pve_reader, "character_identity", side_effect=[adam, second]):
                if second is adam:
                    quest_entry.start(game, adam, False)
                    self.assertEqual(game.keys, ["c"])
                else:
                    with self.assertRaisesRegex(RuntimeError, "identity"):
                        quest_entry.start(game, adam, False)
                    self.assertFalse(game.keys)

    def test_open_street_follows_arrow_with_no_lane(self):
        for goal in (-26, 0, 21):
            self.assertAlmostEqual(self.route.choose_turn(self.votes, goal, 0), goal, delta=2)
        self.votes[:, :, BLOCKED] = 1
        self.votes[:, :, STREET] = 0
        self.assertIsNone(self.route.choose_turn(self.votes, 0, 0))

    def test_curb_needs_paving_and_street_and_guides_either_side(self):
        from src.navigation.arrow import find_curb
        frame = np.zeros((1440, 3440, 3), np.uint8)
        camera = FloorCamera()
        for y in range(680, 1180):
            x = int(1720 + .34*FOCAL*(y-camera.horizon)/(camera.feet-camera.horizon))
            frame[y, x-30:x+30] = (10, 170, 220)
        self.assertIsNone(find_curb(frame, self.votes, camera))
        self.votes[:, :234] = (0, 0, 1, 0)
        for direction in (1, -1):
            curb = find_curb(frame[:, ::direction], self.votes[:, ::direction], camera)
            self.assertEqual(curb.side, direction)
            self.assertAlmostEqual(curb.turn, 0, delta=4)
            route = ArrowRoute()
            route.curb = curb
            turn = route.choose_turn(self.votes[:, ::direction], 83*direction, 1.)
            self.assertLessEqual(abs(turn), 8)
            route.patrols.update([(0, .8, 1.03)], 2.)
            self.assertIsNone(route.choose_turn(self.votes[:, ::direction], 0, 2.))

    def test_oblique_sidewalk_turns_away_from_traffic_on_either_side(self):
        from src.navigation.arrow import sidewalk_tangent
        camera = self.route.camera
        for y in range(60, 150):
            depth = (camera.feet-camera.horizon)/(8*y-camera.horizon)
            lateral = (np.arange(430)*8-1720)*depth/FOCAL
            self.votes[y, abs(lateral+.85*(depth-1)/camera.cosine+.22) < .3] = (0, 0, 1, 0)
            self.votes[y, 199:231] = 0
        for sign in (-1, 1):
            votes = self.votes[:, ::sign]
            self.assertAlmostEqual(sidewalk_tangent(votes, camera), -40*sign, delta=6)
            route = ArrowRoute()
            route.surveyed = True
            route.patrols.update([(0, 2., 1.)], 1.)
            self.assertIsNone(route.choose_turn(votes, sign*46, 1.))
            self.assertTrue(route.sidewalk_pivot)
            self.assertLess(sign*route.pivot, -30)
        self.votes[108:] = (0, 1, 0, 0)
        self.assertIsNone(sidewalk_tangent(self.votes, camera))

    def test_survey_checks_both_flanks_before_fresh_forward_view(self):
        for side in (1, -1):
            game = FakeGame()
            route = ArrowRoute()
            with patch("src.navigation.terrain.segment", return_value=self.votes), \
                    patch.object(quest.read, "heading", side_effect=[48*side, -48*side, -48*side, 0, 0]), \
                    patch.object(route, "survey_view") as observe:
                quest._survey_patrols(game, route, game.frame(), 48*side, 10)
            self.assertEqual(game.keys, ["d", "a"] if side == 1 else ["a", "d"])
            self.assertEqual([call.args[1] for call in observe.call_args_list],
                             [48*side, 48*side, -48*side, -48*side])
            self.assertTrue(route.surveyed)
            self.assertFalse(game.forward)

    def test_survey_preserves_sidewalk_heading_and_refuses_missing_arrow(self):
        self.votes[:, 231:249] = (0, 0, 1, 0)
        game = FakeGame()
        with patch("src.navigation.terrain.segment", return_value=self.votes), \
                patch.object(quest.read, "heading", side_effect=[105, 105, 9, 9, 57, 57]), \
                patch.object(self.route, "survey_view"):
            quest._survey_patrols(game, self.route, game.frame(), 57, 10)
        self.assertEqual(game.keys, ["a", "d", "a"])
        game = FakeGame()
        with patch("src.navigation.terrain.segment", return_value=self.votes), \
                patch.object(quest.read, "heading", return_value=None), \
                self.assertRaisesRegex(RuntimeError, "lost the marker"):
            quest._survey_patrols(game, ArrowRoute(), game.frame(), 57, 10)
        self.assertEqual(game.keys, ["a"])

    def test_delayed_camera_does_not_trigger_an_extra_turn(self):
        game = FakeGame()
        with patch("src.navigation.terrain.segment", return_value=self.votes), \
                patch.object(quest.read, "heading", side_effect=[48, -22, -48, -48, -21, 0, 0]), \
                patch.object(self.route, "survey_view"):
            quest._survey_patrols(game, self.route, game.frame(), 48, 10)
        self.assertEqual(game.keys, ["d", "a"])

    def test_patrol_scan_discards_drifting_views_before_tracking(self):
        game = FakeGame()
        # First reading is within tolerance, but the camera is still turning.
        readings = [41, 53, 47, -32, -46, -48, -7, 3, 1]
        with patch("src.navigation.terrain.segment", return_value=self.votes), \
                patch.object(quest.read, "heading", side_effect=readings), \
                patch.object(self.route, "survey_view") as observe:
            quest._survey_patrols(game, self.route, game.frame(), 5, 10)
        self.assertEqual(game.keys, ["a", "d", "a"])
        self.assertEqual([call.args[1] for call in observe.call_args_list], [53, 47, -46, -48])
        self.assertTrue(self.route.surveyed)

    def test_continuous_scan_drift_stops_without_walking(self):
        game = FakeGame()
        with patch("src.navigation.terrain.segment", return_value=self.votes), \
                patch.object(quest.read, "heading", side_effect=[35, 45, 55, 45, 55, 45, 55]), \
                patch.object(self.route, "survey_view", side_effect=AssertionError), \
                self.assertRaisesRegex(RuntimeError, "stable view"):
            quest._survey_patrols(game, self.route, game.frame(), 0, 10)
        self.assertEqual(game.keys, ["a"])
        self.assertFalse(self.route.surveyed)

    def test_confirmed_flank_survives_opposite_look_without_refreshing_its_age(self):
        route = self.route
        tracks = route.patrols
        tracks.update([(1.2, 1., 1.)], .2)
        def observe(frame, now, heading, moving):
            tracks.update([(1.1, 1., 1.), (-2., 3., 1.)], now)
            return []

        with patch.object(route, "observe", side_effect=observe):
            route.survey_view(FakeGame().frame(), -48, .4, confirmed=True)
        tracks.update([], 1.8)
        self.assertEqual(len(tracks.tracks), 1)
        self.assertEqual(tracks.tracks[0].last, .4)
        self.assertLess(route._clearance(0, 1., 1.8), 0)
        tracks.update([], 3.5)
        self.assertFalse(tracks.tracks)

    def test_single_clear_frames_from_fairy_pull_do_not_start_walking(self):
        self.route.patrols.tracks = [Track(0., 3., 0.)]
        for at, heading, turn in ((3.81, 5, 12), (4.12, 4, None), (5.38, -16, 12),
                                  (5.67, -20, None), (6.39, -31, -16)):
            self.assertFalse(self.route.confirm_start(heading, turn, at))
        # A different passing side needs its own confirmation.
        self.assertFalse(self.route.confirm_start(-31, 16, 6.7))
        self.assertTrue(self.route.confirm_start(-30, 12, 7.))
        self.assertFalse(self.route.confirm_start(-30, 12, 7.1))
        self.assertFalse(self.route.confirm_start(-30, 12, 8.))
        self.route.patrols.tracks = []
        self.assertTrue(self.route.confirm_start(0, 0, 10.))

    def test_reviewed_fairy_bend_stays_on_either_sidewalk(self):
        # At 292 units the marker pointed 72 degrees across the street.
        # An obscured lane left only one shoulder of paving visible.
        for side in (1, -1):
            route = ArrowRoute()
            votes = self.votes.copy()
            votes[:, 231:249] = (0, 0, 1, 0)
            votes = votes[:, ::side]
            route.patrols.update([(1.8*side, 3.4, 1.03)], 0.)
            with patch("src.navigation.arrow.path_heading", return_value=None):
                turn = route.choose_turn(votes, -72*side, 0.)
            self.assertIsNotNone(turn)
            self.assertLessEqual(abs(turn), 8)

    def test_surveyed_bend_survives_offscreen_patrol_and_wide_marker(self):
        self.votes[:, 231:249] = (0, 0, 1, 0)
        for side in (1, -1):
            route = ArrowRoute()
            route.surveyed = True
            route.sidewalk_until = 10.
            with patch("src.navigation.arrow.path_heading", return_value=None):
                turn = route.choose_turn(self.votes[:, ::side], 111*side, 3., moving=True)
                self.assertLessEqual(abs(turn), 8)
                self.assertGreaterEqual(route.heading_limit, 128)
            with patch("src.navigation.arrow.path_heading", return_value=16*side):
                turn = route.choose_turn(self.votes[:, ::side], 128*side, 3.3, moving=True)
                self.assertAlmostEqual(turn, 16*side, delta=8)
                route.choose_turn(self.votes[:, ::side], 30, 11.)
                self.assertEqual(route.heading_limit, 90)

    def test_face_visible_sidewalk_before_wide_arrow_turn(self):
        frame = FakeGame().frame()
        with patch.object(quest.combat, "any_rank", return_value=True), \
                patch("src.navigation.arrow.segment", return_value=self.votes), \
                patch("src.navigation.arrow.path_heading", return_value=-37):
            self.assertEqual(self.route.face_route(frame, -106, 0.), -37)
            self.assertEqual(self.route.face_route(frame, 106, 0.), 106)
            self.route.approaching = True
            self.assertEqual(self.route.face_route(frame, -106, 0.), -106)

    def test_sidewalk_bending_away_from_goal_needs_a_reverse_look(self):
        frame = FakeGame().frame()
        self.votes[:, 231:249] = (0, 0, 1, 0)
        with patch.object(quest.combat, "any_rank", return_value=True), \
                patch("src.navigation.arrow.segment", return_value=self.votes), \
                patch("src.navigation.arrow.path_heading", return_value=-8):
            self.assertEqual(self.route.face_route(frame, -106, 0., losing_ground=True), 172)
            self.assertEqual(self.route.face_route(frame, -111, 0.), 172)

    def test_flank_does_not_force_brake_while_running_away_on_paving(self):
        self.votes[:, 231:249] = (0, 0, 1, 0)
        self.route.patrols.tracks = [Track(-1.39, -.16, 0., count=4)]
        turn = self.route.choose_turn(self.votes, 0, 0., moving=True)
        self.assertIsNotNone(turn)
        self.assertGreaterEqual(turn, 0)
        self.route.patrols.tracks = [Track(0., 1.39, 0., count=4)]
        self.assertIsNone(self.route.choose_turn(self.votes, 0, 0., moving=True))

    def test_forest_prefers_passing_behind_moving_patrol(self):
        for direction in (1, -1):
            tracks = [Track(-direction*1.8, 2.7, 0., vx=direction*.8, count=4)]
            turns = self.route.turns
            scores = steering.rank(self.votes, self.route.camera, 0, turns, tracks, 0, None)
            self.assertGreater(direction*turns[scores.argmax()], 8)
            self.assertGreater(scores.max(), scores[turns == 0].item()+.2)

    def test_learned_preference_cannot_allow_collision(self):
        self.route.patrols.tracks = [Track(1.30, .99, 0., count=5)]
        with patch.object(steering, "rank", side_effect=lambda v, c, h, t, *_: (t > 0).astype(float)):
            self.assertLess(self.route.choose_turn(self.votes, 0, 0., moving=True), -8)
        self.route.patrols.tracks = [Track(0, .7, 0., count=5)]
        self.assertIsNone(self.route.choose_turn(self.votes, 0, 0., moving=True))

    def test_wall_pivot_uses_paving_at_feet_only_at_rest(self):
        self.votes[106:128] = (1, 0, 0, 0)
        self.votes[141:150] = (0, 0, 1, 0)
        for goal in (-57, 57):
            self.assertIsNone(self.route.choose_turn(self.votes, goal, 0., moving=True))
            self.assertFalse(self.route.pivot)
            self.assertIsNone(self.route.choose_turn(self.votes, goal, 0.))
            self.assertEqual(self.route.pivot, np.sign(goal)*95)

    def test_patrol_body_requires_matching_name_and_evidence_of_overlap(self):
        frame = np.zeros((1440, 3440, 3), np.uint8)
        self.assertIsNone(patrol_body.contact(frame, 1720, 300, 25))
        with patch.object(patrol_body, "locate", return_value=("fairy", 200, .8)):
            name = frame[300:348, 1600:1840]
            name[:, :, 2] = 255
            self.assertIsNone(patrol_body.contact(frame, 1720, 300, 48))
            name[:] = 0
            name[:24, 10:36, 2] = name[:24, 40:72, 2] = 255
            name[24:, 186:218, 2] = name[:, 104:139, 2] = 255
            self.assertEqual(patrol_body.contact(frame, 1720, 300, 48), (536, 560))
            name[:] = (0, 150, 255)
            self.assertIsNone(patrol_body.contact(frame, 1720, 300, 28))

    def test_facade_requires_stationary_look_at_visible_flank(self):
        for side in (1, -1):
            v = self.votes[:, ::side].copy()
            v[:125, :267] = [1, 0, 0, 0]
            v = v[:, ::side]
            self.assertIsNone(self.route.choose_turn(v, side*32, 0, moving=True))
            self.assertFalse(self.route.pivot)
            self.assertIsNone(self.route.choose_turn(v, side*32, 0))
            self.assertGreaterEqual(side*self.route.pivot, 50)
            self.route.approaching = True
            self.assertIsNone(self.route.choose_turn(v, side*32, 0))
            self.assertFalse(self.route.pivot)
            self.route.approaching = False

    def test_only_open_flank_can_be_opposite_the_arrow(self):
        for side in (1, -1):
            v = self.votes.copy()
            v[:125, :267] = [1, 0, 0, 0]
            v[:, :216] = [1, 0, 0, 0]
            heading = -17*side
            self.assertIsNone(self.route.choose_turn(v[:, ::side], heading, 0))
            self.assertGreater(side*self.route.pivot, 45)
            self.assertLess(abs(heading-self.route.pivot), self.route.heading_limit)

    def test_delayed_prompt_after_arrow_fades_requires_two_reads_and_no_input(self):
        from src.automation.quest_trials import run_trials
        game = FakeGame()
        caption = quest.read.caption(game.frame())
        with patch.object(quest.read, "objective", return_value="talktoceren"), \
                patch.object(quest.read, "caption", return_value=caption), \
                patch.object(quest.read, "distance", return_value=None), \
                patch.object(quest.read, "prompt_open", side_effect=lambda _: game.now > 1.3), \
                patch.object(quest.read, "talk_target", return_value="ceren") as prompt:
            run_trials(game, 1)
        self.assertEqual(prompt.call_count, 2)
        self.assertFalse(game.keys)

    def test_travel_releases_forward_then_requires_matching_world_views(self):
        from src.automation.quest_trials import Trial, _ZoneChange
        game = FakeGame()
        world = game.frame()
        trial = Trial(game, quest.read.caption(world))
        trial.current = world
        with patch.object(game, "frame", return_value=np.zeros_like(world)), \
                self.assertRaises(_ZoneChange), trial.pressed("w"):
            trial.frame()
        self.assertFalse(game.forward)
        with patch.object(quest.read, "heading", return_value=10), \
                patch.object(quest.read, "distance", return_value=100):
            trial.wait_for_world()
        self.assertGreaterEqual(game.now, .4)
        self.assertIsNone(trial.current)
        with patch.object(quest.combat, "choosing", return_value=True), \
                self.assertRaisesRegex(RuntimeError, "interrupted"):
            trial.wait_for_world()
        self.assertEqual(game.keys, ["w"])

    def test_missing_gate_arrow_needs_recent_approach_and_unique_opening(self):
        from src.automation.quest_trials import Trial
        game = FakeGame()
        world = game.frame()
        trial = Trial(game, quest.read.caption(world))
        world[380:560] = 120
        world[380:560, 1810:2390] = 20
        world[1206:1239, 1665:1775] = 160
        self.assertFalse(trial.enter_gate(world, None))
        trial.progress(110)
        world[380:560, 1040:1540] = 20
        self.assertFalse(trial.enter_gate(world, None))
        world[380:560, 1040:1540] = 120
        self.assertTrue(trial.enter_gate(world, None))
        self.assertEqual(game.keys, ["d"])

    def test_gate_requires_alignment_and_clear_approach_and_stops_on_loading(self):
        from src.automation.quest_trials import Trial, _ZoneChange
        game = FakeGame()
        world = game.frame()
        trial = Trial(game, quest.read.caption(world))
        trial.current = world
        world[1206:1239, 1665:1775] = 160
        self.assertFalse(trial.enter_gate(world, 40))
        self.assertTrue(trial.enter_gate(world, -27))
        self.assertEqual(game.keys, ["a"])
        with patch.object(quest.combat, "any_rank", return_value=True):
            self.assertFalse(trial.enter_gate(world, 0))
        with patch.object(game, "frame", return_value=np.zeros_like(world)), self.assertRaises(_ZoneChange):
            trial.enter_gate(world, 0)
        self.assertFalse(game.forward)
        self.assertEqual(game.keys, ["a", "w"])

    def test_vertical_edges_recover_running_and_standing_pitch(self):
        self.assertIsNone(vanishing_horizon(None))
        for horizon in (210., 380.):
            vp = 720 + FOCAL**2/(720-horizon)
            lines = [(x, 100, x+(1720-x)*300/(vp-100), 400)
                     for x in range(300, 3200, 175)]
            lines.extend([(140, 100, 270, 115), (2250, 400, 2251, 650)])
            self.assertAlmostEqual(vanishing_horizon(np.array(lines)), horizon)

    def test_horizon_tracks_release_without_turning_a_distant_rank_into_a_charge(self):
        frame = FakeGame().frame()
        estimate = self.route.estimator.estimate
        with patch("src.navigation.camera.vanishing_horizon",
                   side_effect=[212., 212., 277., 312., 338., 338.]):
            views = [estimate(frame, i*.3, moving=i == 0) for i in range(6)]
        self.assertGreater(views[3].horizon, 300)
        self.assertGreater(views[4].horizon, 325)
        _, _, row, _ = patrol_zone(1486, 297, 29, 270, camera=views[5])
        settled = FloorCamera(338, 1084)
        self.assertAlmostEqual(views[5].ground(1486, row)[1],
                               settled.ground(1486, row)[1], delta=.1)

    def test_follow_connected_path_through_pitch_gap_then_return_to_arrow(self):
        edge = self.votes.copy()
        edge[:, 166:207] = (0, 0, 1, 0)
        edge[:, 207:223] = 0
        route = self.route
        self.assertLess(path_heading(edge, route.camera), -12)
        self.assertLess(route.choose_turn(edge, 0, 0), -8)
        self.assertLess(route.choose_turn(self.votes, 0, .3), -8)
        route.patrols.update([], .9)
        self.assertEqual(route.choose_turn(self.votes, 0, .9), 0)
        route.approaching = True
        self.assertEqual(route.choose_turn(edge, 0, 1.), 0)

    def test_detached_and_short_patches_do_not_redirect_quest(self):
        self.votes[:, 100:166] = (0, 0, 1, 0)
        self.votes[104:120, 170:210] = (0, 0, 1, 0)
        self.assertIsNone(path_heading(self.votes, self.route.camera))

    def test_avatar_hiding_one_edge_does_not_pull_steering_toward_wall(self):
        camera = self.route.camera
        for y in range(60, 150):
            depth = (camera.feet-camera.horizon)/(8*y-camera.horizon)
            lateral = (np.arange(430)*8-1720)*depth/FOCAL
            self.votes[y, abs(lateral+.14*(depth-1)) < .32] = (0, 0, 1, 0)
            self.votes[y, 199:231] = 0
            if y < 100:
                self.votes[y, 205:240] = 0
        self.assertAlmostEqual(path_heading(self.votes, camera), -8, delta=2)
        self.assertEqual(self.route.choose_turn(self.votes, 0, 0), 0)

    def test_blocked_far_stride_does_not_force_turn_into_plaza(self):
        self.votes[:, 166:207] = (0, 0, 1, 0)
        self.votes[:, 207:223] = 0
        route = self.route
        route.patrols.tracks = [Track(-.4, 2.5, 0., count=5)]
        turn = route.choose_turn(self.votes, -7, 0.)
        self.assertTrue(turn is None or turn <= 0)
        self.assertLessEqual(route.pivot, 0)
        # A close contact must still allow an emergency exit to the right.
        route.patrols.tracks = [Track(-1.30, .99, 0., count=5)]
        self.assertGreater(route.choose_turn(self.votes, 0, 0., moving=True), 8)

    def test_wisp_hides_path_but_pivot_must_not_enter_occupied_street(self):
        for sign in (1, -1):
            route = ArrowRoute()
            route.camera = FloorCamera(252, 1041)
            votes = self.votes.copy()
            votes[:, :245] = (0, 0, 1, 0)
            votes[:, 199:231] = 0
            votes = votes[:, ::sign]
            route.patrols.update([(sign*1.7, .62, 1.03)], .2)
            with patch("src.navigation.arrow.path_heading", return_value=None):
                turn = route.choose_turn(votes, sign*11, .2)
            self.assertLessEqual(sign*(turn or 0), 20)
            self.assertLessEqual(sign*route.pivot, 20)
            # Force the old detour. The edge is now behind the camera's
            # shoulder. Don't run across the road even if a label drops.
            route.start_detour(sign*65, .3)
            route.patrols.update([], 1.1)
            self.assertIsNone(route.choose_turn(self.votes, sign*-66, 1.1))
            self.assertEqual(route.detour, 0.)
            self.assertLess(sign*route.pivot, 0)
            route.patrols.update([], 2.1)
            self.assertEqual(route.choose_turn(self.votes, 0, 2.1), 0)

    def test_body_fragment_is_not_a_second_fairy_and_hidden_label_has_no_ring(self):
        frame = FakeGame().frame()
        outline = [[2972, 473], [3040, 473], [3040, 570], [2972, 570]]
        ranks = [(3013, 474, 20, 63), (3061, 352, 37, 256), (1664, 219, 24, 181)]
        def figure(frame, x, y, glyph, estimate):
            return (3006, 580, outline) if x == 3061 else (x, estimate, [])

        with patch("src.navigation.arrow._ranks", return_value=ranks), \
                patch("src.navigation.arrow.figure", side_effect=figure), \
                patch("src.navigation.arrow.compact_body", return_value=None), \
                patch.object(self.route.estimator, "estimate", return_value=FloorCamera(252, 1041)):
            zones = self.route.observe(frame, .1, 11, False)
        self.assertEqual([pt[0] for pt in zones], [1664, 3006])
        self.assertEqual(self.route.visible, [1])
        self.assertEqual(len(self.route.patrols.tracks), 2)

    def test_pirate_closing_during_left_turn(self):
        # Measurements from consecutive views before an unwanted pull.
        # The left steering command in the original run closed the gap.
        game = FakeGame()
        camera = FloorCamera(210, 1020)
        for i, (goal, x, y, h) in enumerate(((-46, 1292, 294, 28),
                                             (-36, 1419, 336, 27),
                                             (-25, 1557, 375, 26))):
            label = np.ones((h, 250), np.uint8)
            with patch.object(self.route.estimator, "estimate", return_value=camera), \
                    patch.object(quest.combat, "patrol_labels", return_value=[(x, y, label)]), \
                    patch("src.navigation.arrow.segment", return_value=self.votes):
                turn = self.route.steer(game.frame(), i*.2, goal, moving=i>0)
            if i == 0:
                self.assertTrue(turn is None or turn > 0, turn)
            else:
                self.assertIsNone(turn)

    def test_short_probe_cannot_assume_pirate_will_keep_retreating(self):
        self.route.patrols.tracks.append(Track(0., 2.2, 0., vy=1., count=6))
        self.assertLess(self.route._clearance(0, .65, 0.), 0)
        self.assertGreater(self.route._clearance(60, .65, 0.), 0)

    def test_high_fairy_labels_leave_sidewalk_open_but_close_feet_override(self):
        camera = self.route.camera = FloorCamera(336, 1083)
        for x, y, h in [(1704, 289, 27), (1351, 296, 25)]:
            _, _, row, radius = patrol_zone(x, y, h, 181, camera=camera)
            self.route.patrols.tracks.append(Track(*camera.ground(x, row), 0, radius=radius))
        self.assertEqual(self.route.choose_turn(self.votes, 0, 0), 0)
        self.assertEqual(patrol_zone(1704, 289, 27, 181, 650, camera)[2], 650)
        self.assertGreaterEqual(patrol_zone(1704, 383, 27, 181, camera=camera)[2], 579)

    def test_pivot_checks_for_wall_beyond_short_probe(self):
        self.route.patrols.tracks = [Track(.6, 1.65, 0., count=5)]
        with patch("src.navigation.arrow.free_rays",
                   side_effect=lambda _, turns, reach, camera: np.full(len(turns), reach < 1.)):
            self.assertIsNone(self.route.choose_turn(self.votes, 0, 0))
            self.assertFalse(self.route.pivot)

    def test_small_body_corrects_peripheral_rank_but_near_contacts_win(self):
        camera = FloorCamera(187, 1020)
        # A high, stretched rank above a small moving figure at the right edge.
        frame = np.full((720, 3440, 3), 155, np.uint8)
        frame[328:366, 3104:3134] = (84, 10, 110)
        x, bottom, outline = compact_body(frame, 3119, 200, 40)
        self.assertAlmostEqual(x, 3119, delta=3)
        self.assertTrue(outline)
        self.assertAlmostEqual(bottom, 366, delta=3)
        args = (3119, 200, 40, 364)
        _, anchor, row, radius = patrol_zone(*args, camera=camera, body_bottom=bottom)
        self.assertTrue(380 < anchor < 410)
        self.assertTrue(anchor < row < 440)
        self.assertEqual(radius, PATROL_RADIUS)
        self.assertGreaterEqual(patrol_zone(*args, 625, camera, body_bottom=bottom)[2], 625)
        self.assertEqual(patrol_zone(*args, camera=camera)[2], 659)
        # The same small colored area could be the top of a much taller mob.
        frame[395:450, 3104:3134] = (84, 10, 110)
        self.assertIsNone(compact_body(frame, 3119, 200, 40))

    def test_low_rank_cannot_be_downweighted_by_a_small_color_patch(self):
        camera = FloorCamera(325, 1078)
        args = (1764, 382, 26, 200)
        self.assertEqual(patrol_zone(*args, camera=camera, body_bottom=480),
                         patrol_zone(*args, camera=camera))

    def test_separate_pirates_dont_each_inherit_the_whole_groups_width(self):
        label = np.ones((30, 584), np.uint8)
        frame = FakeGame().frame()
        # Two subtitles at slightly different heights in a merged name.
        frame[419:434, 2850:2910] = (0, 190, 255)
        frame[430:447, 2580:2650] = (0, 190, 255)
        with patch.object(quest.combat, "_ranked", return_value=[(2739, 392, label)]):
            zones = self.route.observe(frame, 0., 0., False)
        self.assertEqual(len(zones), 2)
        self.assertLess(zones[0][0], 2650)
        self.assertGreater(zones[1][0], 2800)
        self.assertEqual([z[3] for z in zones], [PATROL_RADIUS]*2)

    def test_distant_motion_above_wall_wins_over_oversized_name(self):
        mask = np.zeros((300, 860), np.uint8)
        mask[101:114, 355:363] = 1
        self.assertEqual(moving_contact(mask, 1438, 331, 27), 456)
        camera = FloorCamera(317, 1074)
        _, anchor, row, _ = patrol_zone(1438, 331, 27, 220, camera=camera,
                                        ground_contact=456)
        self.assertEqual(anchor, 456)
        self.assertTrue(480 <= row < 500)
        self.assertGreater(camera.ground(1438, row)[1], 3.)
        # More motion lower down could be the same figure's legs.
        mask[136:145, 355:363] = 1
        self.assertIsNone(moving_contact(mask, 1438, 331, 27))

    def test_range_evidence_never_overrides_low_closing_rank(self):
        camera = FloorCamera(210, 1020)
        args = (1292, 294, 28, 258)
        self.assertEqual(patrol_zone(*args, camera=camera, ground_contact=450),
                         patrol_zone(*args, camera=camera))

    def test_merged_rank_at_horizon_does_not_look_like_a_charge(self):
        camera = FloorCamera(318, 1073)
        before = patrol_zone(1170, 331, 30, 165, camera=camera)
        after = patrol_zone(1170, 327, 34, 165, camera=camera)
        self.assertLess(after[2]-before[2], 35)
        self.assertGreater(camera.ground(1170, after[2])[1], 2.)
        measured = patrol_zone(1170, 327, 34, 165, 710, camera)
        self.assertGreaterEqual(measured[2], 710)

    def test_faded_subtitle_edges_split_only_around_confirmed_ink(self):
        frame = FakeGame().frame()
        frame[430:447, 2580:2650] = (0, 190, 255)
        frame[420:438, 2850:2920] = (86, 145, 205)
        label = np.ones((29, 598), np.uint8)
        centers = quest.combat._rank_centers
        self.assertEqual(len(centers(frame, 2746, 392, label)), 1)
        frame[422:436, 2880:2915] = (0, 190, 255)
        self.assertEqual(len(centers(frame, 2746, 392, label)), 2)

    def test_intercept_deflects_and_close_contact_brakes(self):
        track = Track(.65, 2.35, 0, vx=-.25, count=6)
        self.route.patrols.tracks.append(track)
        self.assertLess(self.route.choose_turn(self.votes, 0, 0), -8)
        track.y = .75
        self.assertIsNone(self.route.choose_turn(self.votes, 0, 0))
        self.route.patrols.update([], .9)
        self.assertEqual(self.route.choose_turn(self.votes, 0, .9), 0)

    def test_incoming_patrol_can_reach_the_next_stopping_point(self):
        track = Track(2.1, 2.8, 0., vx=-.75, count=5)
        self.route.patrols.tracks = [track]
        with patch.object(self.route, "forecast", 0.):
            self.assertEqual(self.route.choose_turn(self.votes, 0, 0), 0)
        self.assertLess(self.route.choose_turn(self.votes, 0, 0), -8)
        track.vx = .75
        self.assertEqual(self.route.choose_turn(self.votes, 0, 0), 0)

    def test_waiting_inside_predicted_sweep_does_not_forbid_escape(self):
        track = Track(1.7, -.25, 0., vx=-.9, count=5)
        self.route.patrols.tracks = [track]
        self.assertLess(self.route.choose_turn(self.votes, 0, 0), 0)

    def test_forecast_remains_matched_when_observation_order_changes(self):
        p = self.route.patrols
        first = p.update([(-2, 3, 1.), (2, 3, 1.)], .3)
        second = p.update([(2, 2.8, 1.), (-2, 3.1, 1.)], .6)
        self.assertIs(first[1], second[0])
        self.assertLess(second[0].vy, 0)
        self.assertGreater(second[1].vy, 0)

    def test_turn_with_forward_held_can_clear_a_blocked_straight_stride(self):
        for side in (-1, 1):
            self.route.patrols.tracks = [Track(1.30*side, .99, 0., count=5)]
            self.assertLess(self.route._clearance(0, .45, 0), 0)
            turn = self.route.choose_turn(self.votes, 0, 0, moving=True)
            self.assertLess(turn*side, -8)
            self.assertFalse(self.route.pivot)

    def test_pivot_requires_stopped_wizard_and_an_open_side(self):
        self.route.patrols.tracks = [Track(.6, 1.65, 0., count=5)]
        self.assertIsNone(self.route.choose_turn(self.votes, 0, 0, moving=True))
        self.assertFalse(self.route.pivot)
        self.assertIsNone(self.route.choose_turn(self.votes, 0, 0))
        self.assertLess(self.route.pivot, 0)
        self.votes[:, :, BLOCKED] = 1
        self.votes[:, :, STREET] = 0
        self.assertIsNone(self.route.choose_turn(self.votes, 0, 0))
        self.assertFalse(self.route.pivot)

    def test_fairy_detour_survives_turn_out_of_view_but_expires(self):
        route = self.route
        route.start_detour(27, 0.)
        route.patrols.update([], .3)
        self.assertGreater(route.choose_turn(self.votes, -31, .3), 25)
        route.patrols.update([], .8)
        self.assertLessEqual(abs(route.choose_turn(self.votes, -83, .8, moving=True)), 12)
        self.assertGreater(route.heading_limit, 98)
        route.update_detour(1., 1.4)
        self.assertEqual(route.heading_limit, 90)
        route.start_detour(-38, 1.)
        route.patrols.update([], 5.)
        self.assertEqual(route.choose_turn(self.votes, 0, 5.), 0)

    def test_detour_cannot_continue_into_another_patrol(self):
        self.route.start_detour(27, 0.)
        self.route.patrols.update([(1.5, .35, PATROL_RADIUS)], .3)
        self.assertIsNone(self.route.choose_turn(self.votes, -75, .3, moving=True))

    def test_fairy_dodge_keeps_forward_down_past_perpendicular(self):
        game = FakeGame()
        game.progress = lambda distance: None
        route = self.route
        route.start_detour(27, 0.)
        with patch("src.navigation.arrow.segment", return_value=self.votes), \
                patch.object(quest.combat, "patrol_labels", return_value=[]), \
                patch.object(quest.read, "heading", side_effect=lambda _: -98 if game.now < .5 else -75), \
                patch.object(quest.read, "distance", return_value=263):
            route.bend = route.steer(game.frame(), 0, -83, moving=False)
            quest._walk(game, quest.read.caption(game.frame()), 263, 1.6, route=route, stand_off=3)
        self.assertEqual(game.keys.count("w"), 1)
        self.assertGreaterEqual(game.now, 1.6)
        self.assertFalse(game.forward)

    def test_pivot_does_not_repeat_or_walk_on_old_frame(self):
        game = FakeGame()
        game.ground_model = object.__new__(quest.DepthModel)
        game.progress = lambda distance: None
        caption = quest.read.caption(game.frame())

        def blocked(route, *args, **kwargs):
            route.pivot = -48 if not game.keys else 48

        with patch.object(ArrowRoute, "steer", blocked), \
                patch.object(quest, "_walk", side_effect=AssertionError), \
                patch.object(quest.read, "caption", return_value=caption), \
                patch.object(quest.read, "heading", return_value=0), \
                patch.object(quest.read, "distance", side_effect=lambda _: 215 if game.keys else 217), \
                patch.object(quest.read, "prompt_open", return_value=False), \
                self.assertRaises(RuntimeError):
            quest._follow_route(game, caption, "talktocereninunicornway", 3, 1.)
        self.assertEqual(game.keys, ["a"])
        self.assertGreaterEqual(game.now, 1.)

    def test_measured_curb_can_turn_while_running_but_not_cut_corner(self):
        from src.navigation.arrow import Curb
        for side in (-1, 1):
            route = ArrowRoute()
            route.curb = Curb(11*side, .655*side, side)
            self.assertIsNone(route.choose_turn(self.votes, 2*side, 1.))
            self.assertTrue(route.sidewalk_pivot)
            turn = route.choose_turn(self.votes, 2*side, 2., moving=True)
            self.assertGreater(turn*side, 12)
            route.patrols.update([(0, 1.0, 1.03)], 3.)
            self.assertIsNone(route.choose_turn(self.votes, 2*side, 3., moving=True))

    def test_flat_distance_permits_one_curb_correction_only_after_walking(self):
        from src.navigation.arrow import Curb
        from tests.offline.test_questing import hud
        game = FakeGame()
        game.ground_model = object.__new__(quest.DepthModel)
        game.progress = lambda distance: None
        game.stall_limit = 3
        hud(game.world, 0, 292)
        caption = quest.read.caption(game.frame())
        observed = []

        def steer(route, *args, **kwargs):
            observed.append(len(game.keys))
            if len(game.keys) == 1:
                return 0.
            route.curb = Curb(45, .34, 1)
            route.sidewalk_pivot = True
            route.pivot = 45.

        def walk(*args, **kwargs):
            with game.pressed("w"):
                game.wait(.4)

        with patch.object(ArrowRoute, "steer", steer), patch.object(quest, "_walk", walk), \
                patch.object(quest.read, "distance", return_value=292) as distance, \
                patch.object(quest.read, "heading", return_value=0), \
                patch.object(quest.read, "prompt_open", return_value=False), \
                self.assertRaises(quest.RouteLost):
            quest._follow_route(game, caption, "talktocereninunicornway", 3, 12.)
        self.assertEqual(game.keys, ["d", "w", "d"])
        self.assertGreaterEqual(distance.call_count, 4)
        self.assertLess(distance.call_count, len(observed))
        self.assertLess(game.clock(), 7.)

    def test_blocked_sidewalk_look_requires_end_and_visible_landing(self):
        from src.navigation.arrow import Curb
        from src.navigation.terrain import GRASS
        route = self.route
        route.surveyed = True
        route.patrols.tracks = [Track(0., 2., 0.)]
        for side in (-1, 1):
            route.curb = Curb(0., side*.34, side)
            votes = self.votes.copy()
            with patch("src.navigation.arrow.segment", return_value=votes[:, ::-side]):
                self.assertIsNone(route.blocked_look(None, 0))
                votes[62:72, 82:124] = np.eye(4)[GRASS]
                yaw, crossing = route.blocked_look(None, 0)
                self.assertTrue(crossing)
                self.assertTrue(45 < yaw*side < 52)
                self.assertFalse(route.detour)
                votes[79:94, 170:200] = np.eye(4)[PATH]
                self.assertIsNone(route.blocked_look(None, 0))
                votes[110:133, 230:260] = np.eye(4)[BLOCKED]
                votes[110:133, 141:171] = np.eye(4)[PATH]
                self.assertEqual(route.blocked_look(None, 0), (side*28., False))

    def test_grass_crossing_rechecks_patrols_without_following_departure_curb(self):
        from src.navigation.arrow import Curb
        route = self.route
        route.curb = Curb(35., -.10, -1)
        route.inspect_crossing(-50., 0.)
        with patch.object(route, "_edge", return_value=45.) as edge:
            self.assertEqual(route.choose_turn(self.votes, 50., 6.), 0.)
            route.patrols.tracks = [Track(0., 0., 6.2)]
            self.assertIsNone(route.choose_turn(self.votes, 50., 6.2))
            edge.assert_not_called()
            route.update_detour(6.5, 1.4)
            self.assertFalse(route.crossing)
            self.assertFalse(route.detour)

    def test_grass_island_can_look_around_the_other_side_of_a_wall(self):
        from src.navigation.terrain import GRASS
        self.route.surveyed = True
        self.route.patrols.tracks = [Track(1., 1., 0.)]
        self.votes[86:106, 135:185] = np.eye(4)[BLOCKED]
        with patch("src.navigation.arrow.segment", return_value=self.votes):
            self.assertIsNone(self.route.blocked_look(None, 7))
            self.votes[117:141] = np.eye(4)[GRASS]
            self.assertEqual(self.route.blocked_look(None, 7), (-101., True))

    def test_chest_prompt_requires_title_action_and_key(self):
        frame = FakeGame().frame()
        quest.read._prompt_text.cache_clear()
        self.addCleanup(quest.read._prompt_text.cache_clear)
        with patch.object(quest.read, "prompt_open", return_value=True), \
                patch.object(quest.read, "_read", side_effect=["woodenchest", "toopen", "x", "totalk"]):
            self.assertTrue(quest.read.chest_prompt(frame))
            self.assertTrue(quest.read.chest_prompt(frame))
            frame[1211:1266, 1825:2003] ^= 255
            self.assertFalse(quest.read.chest_prompt(frame))

    def test_chest_scroll_keeps_movement_guarded_until_talk_target(self):
        game = FakeGame()
        game.ground_model = object.__new__(quest.DepthModel)
        game.progress = lambda distance: None
        game.stall_limit = 2
        caption = quest.read.caption(game.frame())
        with patch.object(quest, "_walk") as walk, \
                patch.object(ArrowRoute, "steer", return_value=0.) as steer, \
                patch.object(quest.read, "heading", return_value=10), \
                patch.object(quest.read, "distance", return_value=203), \
                patch.object(quest.read, "caption", return_value=caption), \
                patch.object(quest.read, "prompt_open", return_value=True), \
                patch.object(quest.read, "chest_prompt", side_effect=lambda _: not walk.called), \
                patch.object(quest.read, "talk_target", return_value="ceren"), \
                patch.object(quest, "_talk", side_effect=AssertionError):
            result = quest._follow_route(game, caption, "talktocereninunicornway", 3, 12.)
        self.assertEqual(result, "arrived")
        self.assertTrue(walk.call_args.kwargs["leaving_prompt"])
        self.assertTrue(steer.call_args.kwargs["confirm"])

    def test_return_leg_recovers_before_matching_best_distance(self):
        game = FakeGame()
        game.ground_model = object.__new__(quest.DepthModel)
        game.progress = lambda distance: None
        game.stall_limit = 2
        caption = quest.read.caption(game.frame())
        readings = iter([293, 301, 297, 294, 294, 294])
        with patch.object(quest, "_walk") as walk, \
                patch.object(ArrowRoute, "steer", return_value=0.), \
                patch.object(quest.read, "heading", return_value=0), \
                patch.object(quest.read, "distance", side_effect=readings), \
                patch.object(quest.read, "prompt_open", return_value=False), \
                self.assertRaisesRegex(RuntimeError, "Quest stalled"):
            quest._follow_route(game, caption, "talktocereninunicornway", 3, 12.)
        self.assertEqual([call.args[2] for call in walk.call_args_list], [293, 301, 297, 294, 294])

    def test_distance_comparison_rejects_changed_or_faded_digits(self):
        from tests.offline.test_questing import hud
        world = FakeGame().world
        label = quest.read.distance_ink(hud(world, 0, 296))
        self.assertTrue(label)
        world[1206:1239, 1665:1670] = (80, 177, 219)
        self.assertEqual(label, quest.read.distance_ink(world))
        self.assertNotEqual(label, quest.read.distance_ink(hud(world, 0, 298)))
        world[1206:1239] //= 2
        self.assertIsNone(quest.read.distance_ink(world))

    def test_camera_settling_does_not_become_measured_patrol_feet(self):
        frame = FakeGame().frame()
        label = np.ones((27, 259), np.uint8)
        motion = self.route.patrols.motion
        with patch.object(self.route.estimator, "estimate", return_value=FloorCamera()), \
                patch.object(quest.combat, "patrol_labels", return_value=[(1162, 358, label)]), \
                patch.object(motion, "update", side_effect=[np.ones((300, 860)), None, None, None]), \
                patch.object(motion, "feet", side_effect=lambda mask, *args: 828 if mask is not None else None):
            first = self.route.observe(frame, 0, 0, False)[0]
            self.assertLess(first[1], 600)
            with patch.object(motion, "feet", return_value=624):
                self.route.observe(frame, .2, 0, False)
            self.assertEqual(self.route.observe(frame, .4, 0, False)[0][1], 624)
            self.assertEqual(self.route.observe(frame, .6, 25, False)[0], first)

    def test_zones_keep_off_center_contact_and_group_clearance(self):
        self.assertEqual(patrol_zone(10, 420, 25, 230, 593), (10, 593, 595, PATROL_RADIUS))
        self.assertGreater(patrol_zone(10, 420, 25, 530, 593)[3], PATROL_RADIUS)
        # A high peripheral label in the pirate replay stays on the
        # distant road, while the planner retains the nearer safety bound.
        _, anchor, row, _ = patrol_zone(264, 185, 39, 195)
        self.assertTrue(335 <= anchor <= 410)
        self.assertEqual(row, 721)

    def test_first_pulse_cannot_cut_across_unsafe_inner_bearing(self):
        # Only the intermediate 12 degree bearing is blocked. A check
        # limited to straight ahead and the final 60 degrees would pass.
        import math
        def margin(patrols, target, now):
            bearing = 60 + math.degrees(math.atan2(*target))
            return -1 if abs(bearing-12) < 1 else 1
        with patch("src.navigation.arrow._entry_margin", side_effect=margin):
            turn = self.route.choose_turn(self.votes, 60, 0.)
        self.assertLessEqual(self.route.pulse(turn)*150, 8)

    def test_wide_turns_recheck_the_view_without_releasing_forward(self):
        game = FakeGame()
        game.progress = lambda distance: None
        route = self.route
        with patch("src.navigation.arrow.segment", return_value=self.votes), \
                patch.object(quest.combat, "patrol_labels", return_value=[]), \
                patch.object(quest.read, "heading", side_effect=lambda _: 80 if game.now < .45 else -54), \
                patch.object(quest.read, "distance", return_value=130):
            route.bend = route.steer(game.frame(), 0, 80, moving=False)
            quest._walk(game, quest.read.caption(game.frame()), 130, 1., route=route, stand_off=3)
        self.assertEqual(game.keys.count("w"), 1)
        self.assertGreaterEqual(game.steering.count("d"), 2)
        self.assertIn("a", game.steering)
        self.assertGreaterEqual(game.now, 1.)
        self.assertFalse(game.forward)

    def test_arrow_keeps_control_until_verified_prompt(self):
        game = FakeGame()
        game.ground_model = object.__new__(quest.DepthModel)
        game.progress = lambda distance: None
        game.stall_limit = 2
        caption = quest.read.caption(game.frame())
        with patch.object(quest, "_walk") as walk, \
                patch.object(quest, "navigate_passage", side_effect=AssertionError), \
                patch.object(quest, "_talk", side_effect=AssertionError), \
                patch.object(quest.read, "caption", return_value=caption), \
                patch.object(quest.read, "heading", return_value=6), \
                patch.object(quest.read, "distance", return_value=8), \
                patch.object(quest.read, "prompt_open", side_effect=lambda _: walk.called), \
                patch.object(quest.read, "talk_target", return_value="ceren") as speaker, \
                patch.object(quest.combat, "patrol_labels", return_value=[]), \
                patch("src.navigation.arrow.segment", return_value=self.votes):
            result = quest._follow_route(game, caption, "talktocereninunicornway", 3, 10)
        self.assertEqual(result, "arrived")
        self.assertIsInstance(walk.call_args.kwargs["route"], ArrowRoute)
        self.assertEqual(speaker.call_count, 2)

    def test_original_walker_holds_forward_through_arrow_changes(self):
        game = FakeGame()
        game.progress = lambda distance: None
        route = self.route
        with patch('src.navigation.arrow.segment', return_value=self.votes), \
                patch.object(quest.combat, "patrol_labels", return_value=[]), \
                patch.object(quest.read, "heading", side_effect=lambda _: 24 if game.now < .27 else -16), \
                patch.object(quest.read, "distance", return_value=130):
            route.steer(game.frame(), 0, 0, moving=False)
            quest._walk(game, quest.read.caption(game.frame()), 130, .8, route=route, stand_off=3)
        self.assertEqual(game.keys.count("w"), 1)
        self.assertIn("d", game.steering)
        self.assertIn("a", game.steering)
        self.assertFalse(game.forward)
