"""Synthetic mounted-camera checks. No game window or saved user images."""

from contextlib import contextmanager
import unittest
from unittest.mock import Mock, call, patch

import cv2
import numpy as np

from src.navigation import garden
from src.navigation.garden import classify, compare, features, strips


class GardenStopTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        rng = np.random.default_rng(31)
        grain = rng.integers(0, 255, (360, 860), dtype=np.uint8)
        value = cv2.resize(grain, (3440, 1440))
        hsv = np.empty((1440, 3440, 3), np.uint8)
        hsv[:] = (16, 194, 150)
        hsv[:, :, 2] = np.clip(value, 45, 224)
        cls.frame = cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR)
        cls.ref = features(strips(cls.frame))

    def check_view(self, frame, expected):
        self.assertEqual(classify(compare(self.ref, strips(frame))), expected)

    def test_ignores_rampart_rider_plants_and_ui(self):
        frame = self.frame.copy()
        frame[:, 970:2470] = 0
        frame[:630] = 0
        frame[1060:] = 0
        self.check_view(frame, "aligned")

    def test_approach_and_overshoot(self):
        for scale, expected in ((-.04, "short"), (.04, "past"), (.003, "aligned")):
            with self.subTest(scale=scale):
                warp = np.float32([[1+scale, 0, -1720*scale], [0, 1+2*scale, -800*scale]])
                self.check_view(cv2.warpAffine(self.frame, warp, (3440, 1440)), expected)

    def test_sideways_error(self):
        self.check_view(np.roll(self.frame, 68, axis=1), "misaligned")

    def test_deck_contraction_with_small_camera_tilt(self):
        short = np.float32([[47, 5], [73, -3], [-32, 7], [-53, -1]])
        self.assertEqual(classify(short), "short")
        self.assertAlmostEqual(garden.deck_vertical(short)[1::2].mean(), -30, delta=1)
        centered = np.float32([[10, 18], [11, 28], [8, 19], [7, 29]])
        self.assertEqual(classify(centered), "aligned")
        for shift in ([30, 0], [0, 30]):
            self.assertEqual(classify(centered + shift), "misaligned")
        centered[0, 1] += 11
        self.assertEqual(classify(centered), "misaligned")

    def test_no_fix_on_hidden_or_unrelated_deck(self):
        for x in (260, 2470):
            blocked = self.frame.copy()
            blocked[:, x:x+710] = 0
            self.check_view(blocked, "unverified")
        self.check_view(np.flipud(self.frame), "unverified")
        self.check_view(np.zeros_like(self.frame), "unverified")

    def test_wrong_resolution(self):
        with self.assertRaises(ValueError):
            strips(self.frame[::2, ::2])


class GardenRideTests(unittest.TestCase):
    short = np.float32([[80, -24], [122, -58], [-65, -23], [-103, -56]])
    near = np.float32([[23, -5], [34, -13], [-8, -4], [-17, -11]])

    def setUp(self):
        self.game = Mock()
        self.now = 0
        self.game.clock.side_effect = lambda: self.now
        self.game.wait.side_effect = self.advance
        movement = patch.object(garden, "move")
        self.move = movement.start()
        self.addCleanup(movement.stop)

    def advance(self, seconds):
        self.now += seconds

    def test_entrance_must_stay_visible_after_loading(self):
        with patch.object(garden, "view"), patch.object(
            garden, "entrance", side_effect=[False, True, False] + [True]*10
        ):
            garden.depart(self.game)
        self.assertGreaterEqual(self.now, .48 + .55)
        self.move.assert_not_called()

    def test_deck_check_uses_alternate_controls_only_when_book_is_missing(self):
        frame = self.game.frame.return_value = np.zeros((1440, 3440, 3), np.uint8)
        with patch.object(garden, "travel_state", return_value="loading") as state, \
                patch.object(garden, "farm_controls", return_value=False) as controls:
            with self.assertRaises(garden.GardenRouteError):
                garden.view(self.game)
            controls.return_value = True
            self.assertIs(garden.view(self.game), frame)
            state.return_value = "ready"
            with self.assertRaises(garden.GardenRouteError):
                garden.view(self.game)

    def test_no_departure_from_unknown_spawn_or_without_calibration(self):
        with self.assertRaisesRegex(RuntimeError, "Calibrate"):
            garden.ride(self.game, None, Mock())
        with patch.object(garden, "view"), patch.object(garden, "entrance", return_value=False):
            with self.assertRaisesRegex(RuntimeError, "World Gate"):
                garden.depart(self.game)
        self.move.assert_not_called()

    def test_portal_requires_an_arch_and_rejects_two_pads(self):
        frame = np.zeros((1440, 3440, 3), np.uint8)
        frame[660:704, 1240:1430] = (255, 255, 0)
        self.assertIsNone(garden.portal(frame))
        frame[320:530, 1220:1450] = (255, 255, 0)
        target = garden.portal(frame)
        self.assertEqual(target.pad, 1335)
        self.assertAlmostEqual(target.center, target.pad, delta=2)
        frame[660:704, 1480:1600] = (255, 255, 0)
        self.assertIsNone(garden.portal(frame))

    def test_glowing_plants_do_not_widen_the_portal_during_the_ride(self):
        cyan = (255, 255, 0)
        frame = np.zeros((1440, 3440, 3), np.uint8)
        # Separate cyan glints across the plot at the left of the World Gate.
        for x in range(1150, 1420, 40):
            frame[494:500, x:x+10] = cyan
        self.assertIsNone(garden.portal(frame))
        # The mount hides most of the arch. Its lower edge is disconnected.
        frame[606:647, 1544:1586] = cyan
        frame[724:735, 1547:1566] = cyan
        target = garden.portal(frame)
        self.assertAlmostEqual(target.center, 1565, delta=2)
        self.assertAlmostEqual(target.width, 41, delta=2)

        # While approaching the turn, the plot slides left and the arch grows.
        frame[:] = 0
        for x in range(1070, 1260, 30):
            frame[460:470, x:x+12] = cyan
        frame[530:740, 1370:1380] = cyan
        frame[530:740, 1500:1510] = cyan
        corner = garden.portal(frame)
        self.assertAlmostEqual(corner.center, 1440, delta=2)
        self.assertAlmostEqual(corner.width, 140, delta=2)
        self.simulate([target, target, corner, self.close])
        self.assertEqual(self.keys, ["+w", "+a", "-a", "-w"])

    start = garden.Portal(1580, 40, None)
    corner = garden.Portal(1440, 145, None)
    close = garden.Portal(1730, 400, None)

    def simulate(self, observations, fallback=None, *, full_route=False):
        self.keys = []

        @contextmanager
        def press(key):
            self.keys.append("+"+key)
            try:
                yield
            finally:
                self.keys.append("-"+key)

        self.game.pressed.side_effect = press
        frames = iter(observations)

        def read(game):
            self.advance(.04)
            return next(frames, fallback)

        self.report = Mock()
        with patch.object(garden, "read_portal", side_effect=read):
            if full_route:
                with patch.object(garden, "depart"):
                    return garden.ride(self.game, object(), self.report)
            garden.ride_through_portal(self.game, self.report)

    def test_continuous_ride_steers_without_releasing_forward(self):
        self.simulate([self.start]*2 + [None]*3 + [self.corner, self.close])
        self.assertEqual(self.keys, ["+w", "+a", "-a", "-w"])
        self.move.assert_not_called()

    def test_fading_arch_releases_w_and_requires_deck_confirmation(self):
        fade = garden.Portal(1990, 108, None)
        self.simulate([self.start]*2 + [self.corner] + [self.close]*8 + [fade])
        self.assertEqual(self.keys, ["+w", "+a", "-a", "-w"])
        self.move.assert_not_called()
        with patch.object(garden, "depart"), patch.object(garden, "measure", side_effect=RuntimeError("No stable match")):
            with patch.object(garden, "read_portal", side_effect=[self.start]*2 + [
                    self.corner, self.close, garden.Portal(2190, 108, None)]):
                with self.assertRaisesRegex(RuntimeError, "stable match"):
                    garden.ride(self.game, object(), Mock())

    def test_no_forward_without_confirmed_portal(self):
        with self.assertRaisesRegex(RuntimeError, "confirm"):
            self.simulate([None, self.start, None])
        self.assertEqual(self.keys, [])
        self.assertLess(self.now, 3.1)

    def test_arch_occluded_for_eleven_samples_then_visible(self):
        self.simulate([None]*11 + [self.start]*2 + [self.corner, self.close])
        self.assertEqual(self.keys, ["+w", "+a", "-a", "-w"])

    def test_disjoint_or_out_of_lane_sightings_do_not_start_ride(self):
        other = garden.Portal(1510, 50, None)
        with self.assertRaisesRegex(garden.GardenRouteError, "blue portal"):
            self.simulate([self.start, None, self.start, other]*9, self.corner)
        self.assertEqual(self.keys, [])

    def test_blocked_portal_never_turns(self):
        with self.assertRaisesRegex(RuntimeError, "blocked"):
            self.simulate([], self.start)
        self.assertEqual(self.keys, ["+w", "-w"])

    def test_steering_can_correct_overturn_once(self):
        self.simulate([self.start]*2 + [self.corner] + [garden.Portal(1820, 260, None)]*9
                      + [self.close])
        self.assertEqual(self.keys, ["+w", "+a", "-a", "+d", "-d", "-w"])

    def test_lost_portal_during_turn_stops_without_advancing(self):
        with self.assertRaisesRegex(RuntimeError, "Lost sight"):
            self.simulate([self.start]*2 + [self.corner])
        self.assertEqual(self.keys, ["+w", "+a", "-a", "-w"])
        self.assertLess(self.now, .6)

    def test_portal_lost_after_turn_checks_deck_then_corrects_short_landing(self):
        from src.launcher_activity import parse_event
        frames = [self.start]*2 + [self.corner, garden.Portal(1730, 280, None)]
        def stopped_view(game):
            self.assertEqual(self.keys[-1], "-w")
            return np.zeros((1440, 3440, 3), np.uint8)
        with patch.object(garden, "view", side_effect=stopped_view), patch.object(
                garden, "compare", side_effect=[None, self.short, self.short, self.near, self.near]):
            result = self.simulate(frames, full_route=True)
        np.testing.assert_allclose(result, self.near)
        self.assertEqual(self.keys, ["+w", "+a", "-a", "-w"])
        self.move.assert_called_once_with(self.game, "w", .036)
        events = [parse_event(c.args[0]) for c in self.report.call_args_list]
        self.assertIn("garden.portal_faded", [e.code for e in events if e])

    def test_late_portal_loss_cannot_trigger_a_blind_step(self):
        frames = [self.start]*2 + [self.corner, garden.Portal(1750, 270, None)]
        with patch.object(garden, "view", return_value=np.zeros((1440,3440,3), np.uint8)), \
                patch.object(garden, "compare", side_effect=[self.short] + [None]*40):
            with self.assertRaisesRegex(garden.GardenRouteError, "stable match"):
                self.simulate(frames, full_route=True)
        self.assertEqual(self.keys, ["+w", "+a", "-a", "-w"])
        self.move.assert_not_called()

    def test_partial_arch_after_close_does_not_reset_arrival_or_steer(self):
        edge = garden.Portal(1900, 110, None)
        self.simulate([self.start]*2 + [self.corner] + [self.close]*7 + [edge])
        self.assertEqual(self.keys, ["+w", "+a", "-a", "-w"])
        self.assertLess(self.now, 1.0)
        self.move.assert_not_called()

    def test_slow_last_capture_still_checks_deck_after_close(self):
        frames = [self.start]*2 + [self.corner, self.close]
        def lag(seconds):
            self.advance(.45 if seconds == .012 and self.now > .4 else seconds)
        self.game.wait.side_effect = lag
        with patch.object(garden, "measure", return_value=self.near) as measure:
            self.simulate(frames, full_route=True)
        measure.assert_called_once()
        self.assertEqual(self.keys[-1], "-w")
        self.move.assert_not_called()

    def test_stop_during_turn_releases_both_keys(self):
        def interrupt(seconds):
            if self.keys[-1:] == ["+a"]:
                raise RuntimeError("Stopped")
            self.advance(seconds)

        self.game.wait.side_effect = interrupt
        with self.assertRaisesRegex(RuntimeError, "Stopped"):
            self.simulate([self.start]*2 + [self.corner])
        self.assertEqual(self.keys, ["+w", "+a", "-a", "-w"])

    def test_slow_teleport_can_take_more_than_eight_observations(self):
        with patch.object(garden, "view", return_value=np.zeros((1440, 3440, 3), np.uint8)), patch.object(
            garden, "compare", side_effect=[None]*14 + [self.near]*2
        ):
            garden.approach(self.game, object(), Mock())
        self.move.assert_not_called()

    def test_taps_shrink_and_stop_before_collision(self):
        with patch.object(garden, "measure", side_effect=[self.short, self.short*.4, self.near]):
            garden.approach(self.game, object(), Mock())
        self.assertEqual(self.move.call_args_list, [
            call(self.game, "w", .036), call(self.game, "w", .018)])

    def test_one_frame_overshoot_does_not_reverse_back_across_the_stop(self):
        short = np.float32([[38.5, -9.5], [58.6, -23.9], [-22.3, -8.3], [-38.1, -22.0]])
        near = np.float32([[-5.3, 3.2], [-10.8, 9.3], [21.7, 4.6], [32.6, 11.4]])
        with patch.object(garden, "measure", side_effect=[self.short, short, near]):
            self.assertIs(garden.approach(self.game, object(), Mock()), near)
        self.assertEqual(self.move.call_args_list, [
            call(self.game, "w", .036), call(self.game, "w", .018)])
        self.assertEqual(classify(near + [0, 6]), "past")
        self.assertEqual(classify(near + [15, 0]), "misaligned")

    def test_backs_up_after_overshoot(self):
        with patch.object(garden, "measure", side_effect=[-self.short, self.near]):
            garden.approach(self.game, object(), Mock())
        self.move.assert_called_once_with(self.game, "s", .036)

    def test_blocked_deck_stops_after_one_tap(self):
        with patch.object(garden, "measure", return_value=self.short):
            with self.assertRaisesRegex(RuntimeError, "blocked"):
                garden.approach(self.game, object(), Mock())
        self.move.assert_called_once()

    def test_lost_tracking_never_reuses_a_single_good_frame(self):
        frame = np.zeros((1440, 3440, 3), np.uint8)
        with patch.object(garden, "view", return_value=frame), patch.object(
            garden, "compare", side_effect=[self.short, None]*20
        ):
            with self.assertRaisesRegex(RuntimeError, "stable match"):
                garden.approach(self.game, object(), Mock())
        self.move.assert_not_called()

    def test_default_route_uses_configured_walk_without_portal_or_calibration(self):
        from src.automation.movement_automation import MovementAutomation
        movement = MovementAutomation(None, wait=Mock())
        with patch.object(movement, "press_key") as press, patch.object(
            garden, "_deck_reference", return_value=None
        ), patch.object(garden, "_farm_game") as game, patch.object(garden, "ride_from_entrance") as ride:
            self.assertTrue(movement.navigate_to_garden().success)
            self.assertEqual(press.call_args_list, [call("w", 1.53), call("a", .07), call("w", 1.2)])
            movement.wait.assert_any_call(2.3)
            movement.garden_config["go_to_garden"] = [{"key": "d", "duration": .4}]
            self.assertTrue(movement.navigate_to_garden().success)
            press.assert_called_with("d", .4)
            ride.assert_not_called()
            game.assert_not_called()

    def test_timed_walk_releases_forward_before_waiting_and_aligning(self):
        from src.automation import movement_automation as automation
        events = Mock()
        movement = automation.MovementAutomation(None, wait=events.wait)
        with patch.object(automation, "pyautogui", events), patch.object(
            garden, "_deck_reference", return_value=object()
        ), patch.object(garden, "_farm_game", return_value=self.game), patch.object(
            garden, "measure", side_effect=[self.short, self.near]
        ), patch.object(garden, "read_portal") as portal:
            events.attach_mock(self.move, "adjust")
            self.assertTrue(movement.navigate_to_garden().success)
            events.assert_has_calls([call.keyDown("w"), call.wait(1.2), call.keyUp("w"),
                                     call.wait(.1), call.wait(2.3), call.wait(.1),
                                     call.adjust(self.game, "w", .036)])
            portal.assert_not_called()

    def test_unverified_landing_never_repeats_the_walk_or_moves_blindly(self):
        from src.automation.movement_automation import MovementAutomation
        movement = MovementAutomation(None, wait=Mock())
        with patch.object(movement, "press_key") as press, patch.object(
            garden, "_deck_reference", return_value=object()
        ), patch.object(garden, "_farm_game", return_value=self.game), patch.object(
            garden, "measure", side_effect=garden.GardenRouteError("No stable match")
        ):
            self.assertFalse(movement.navigate_to_garden().success)
            self.assertEqual(press.call_count, 3)
            self.move.assert_not_called()

    def test_visual_route_never_falls_back_to_key_pattern(self):
        from src.automation.movement_automation import MovementAutomation
        movement = MovementAutomation(None, config={"garden_navigation": "visual"})
        with patch.object(movement, "execute_pattern") as pattern, patch.object(
            garden, "ride_from_entrance", side_effect=[None, RuntimeError("Lost deck")]
        ):
            self.assertTrue(movement.navigate_to_garden().success)
            self.assertFalse(movement.navigate_to_garden().success)
            pattern.assert_not_called()
