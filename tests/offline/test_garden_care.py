"""Run the live care decisions with synthetic frames, fake input and no game."""
from dataclasses import replace
from itertools import count
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, call, patch

import cv2
import numpy as np

from src.automation import garden_care as care
from src.garden_aim import find_bed, measure_ring
from src.garden_status import PlantReading
from src.launcher_activity import parse_event
from src.utils.garden_signals import Signals


class LiveCareTests(unittest.TestCase):
    def setUp(self):
        clock = patch("src.utils.garden_targeting.perf_counter", side_effect=count(step=.6))
        clock.start()
        self.addCleanup(clock.stop)
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.local = Path(temp.name)
        folder = patch.object(care, "local_folder", return_value=self.local)
        folder.start()
        self.addCleanup(folder.stop)
        hsv = np.full((480, 960, 3), (15, 195, 140), np.uint8)
        cv2.ellipse(hsv, (475, 210), (240, 78), 0, 0, 360, (18, 130, 104), -1)
        self.plot = cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR)
        self.glow = self.plot.copy()
        cv2.ellipse(self.glow, (475, 219), (262, 92), 0, -15, 195, (255, 206, 154), 8)
        self.bed = find_bed(self.plot)
        self.ring = measure_ring(self.plot, self.glow, self.bed)
        self.view = Mock(bounds=(240, 60, 1200, 540))
        self.menu = Mock(reentered=False)
        self.now = 0
        self.menu.wait.side_effect = self.advance
        self.all_needs = PlantReading(1, "Mature", needs=("Water", "Music"), pests="Present")
        self.cursor = ((200, 530), Mock(), self.menu.wait)
        self.input = Mock()
        self.steps = [dict(category=category, spell=spell) for category, spell in
                      (("GROWING_SPELLS", "DOWNPOUR"), ("GROWING_SPELLS", "FLUTE_ENSEMBLE"),
                       ("PEST_SPELLS", "GUSTY_WINDS"))]
        for name, result in (("detect_game", None), ("View", self.view), ("parked_cursor", self.cursor),
                             ("hovered_plant", self.all_needs), ("time", None),
                             ("SpellMenu", self.menu), ("set_gardening", None)):
            stub = patch.object(care, name, return_value=result)
            setattr(self, name, stub.start())
            self.addCleanup(stub.stop)
        self.time.monotonic.side_effect = lambda: self.now
        inputs = patch.dict("sys.modules", pyautogui=self.input)
        inputs.start()
        self.addCleanup(inputs.stop)

    def test_interrupted_parking_reports_no_selection_and_stops(self):
        self.parked_cursor.side_effect = care.PointerInterrupted("Cursor changed")
        with self.assertRaisesRegex(RuntimeError, "before the needs scan") as stopped:
            care.tend(self.steps)
        self.hovered_plant.assert_not_called()
        self.SpellMenu.assert_not_called()
        self.input.click.assert_not_called()
        event = parse_event(f"Visual garden care stopped: {stopped.exception}")
        self.assertEqual(event.code, "garden.pointer")
        self.assertIn("No spells selected", event.detail)

    def advance(self, seconds):
        self.now += seconds

    def animation(self, plot):
        for i in range(16):
            frame = plot.copy()
            frame[190:230, 435:500] = 42 if i % 2 else 100
            yield frame

    def test_three_casts_relocate_after_each_turn_and_wait_for_lag(self):
        clicks, selections = [], []
        self.input.click.side_effect = lambda **kwargs: clicks.append(self.now)
        self.menu.select.side_effect = lambda spell: selections.append(self.now)
        positions = [np.roll(self.plot, x, axis=1) for x in (0, -120, 90)]
        frames = [self.plot]*3
        for i, plot in enumerate(positions):
            glow = np.roll(self.glow, (0, -120, 90)[i], axis=1)
            frames.extend([plot]*3 + [glow]*3 + list(self.animation(positions[min(i+1, 2)])))
        self.view.capture.side_effect = frames
        care.tend(self.steps)
        self.assertEqual(self.input.method_calls, [call.click(button="left", _pause=False)]*3)
        self.assertEqual(self.menu.select.call_args_list,
                         [call("downpour"), call("flute_ensemble"), call("gusty_winds")])
        self.assertEqual(self.menu.check_bed_pointer.call_count, 3)
        self.assertEqual(self.set_gardening.call_args_list, [call(self.view, True)]*3)
        for click, following in zip(clicks, selections[1:] + [self.now]):
            self.assertGreaterEqual(following - click, 10)
        self.assertEqual([c.args[0] for c in self.cursor[1].call_args_list if c.args[1] is None],
                         [(240+find_bed(p).center[0], 60+find_bed(p).center[1]) for p in positions])
        self.menu.cancel.assert_not_called()

    def test_retry_after_downpour_only_selects_music(self):
        self.hovered_plant.return_value = PlantReading(1, "Mature", needs=("Music",), pests="None currently")
        self.view.capture.side_effect = [self.plot]*6 + [self.glow]*3 + list(self.animation(self.plot))
        self.assertEqual(care.tend(self.steps), 1)
        self.menu.select.assert_called_once_with("flute_ensemble")
        self.input.click.assert_called_once()

    @patch("src.utils.garden_targeting.garden_menu_open", return_value=False)
    def test_clipped_flute_ring_gets_one_sweep_then_only_casts_if_verified(self, toolbar):
        clipped = self.plot.copy()
        cv2.ellipse(clipped, (10, 350), (305, 120), 0, 0, 360, (255, 206, 154), 8)
        self.assertIsNone(measure_ring(self.plot, clipped, self.bed))
        self.hovered_plant.return_value = PlantReading(1, "Mature", needs=("Music",), pests="None currently")
        move = self.cursor[1]
        for follows in (False, True):
            with self.subTest(follows=follows):
                self.menu.select.reset_mock()
                move.reset_mock()
                frames = [self.plot]*6 + [clipped]*3
                if follows:
                    self.view.capture.side_effect = frames + [self.glow]*3 + list(self.animation(self.plot))
                    self.assertEqual(care.tend(self.steps), 1)
                    self.input.click.assert_called_once_with(button="left", _pause=False)
                else:
                    self.view.capture.side_effect = frames + [clipped]*7
                    with self.assertRaisesRegex(RuntimeError, "verify Gardening"):
                        care.tend(self.steps)
                    self.input.click.assert_not_called()
                    toolbar.assert_called_once()
                self.menu.select.assert_called_once_with("flute_ensemble")
                approach, away, back = move.call_args_list[:3]
                self.assertTrue(all(s.kwargs["targeting"] for s in (approach, away, back)))
                self.assertNotEqual(away.args[0], approach.args[0])
                self.assertTrue((self.local / "probes" / "last-care" / "first-miss.png").exists())
                self.assertEqual(back.args[0], approach.args[0])
                self.assertEqual(move.call_count, 4 if follows else 3)

    @patch("src.utils.garden_targeting.garden_menu_open", return_value=True)
    @patch("src.utils.garden_targeting.set_gardening")
    @patch("src.utils.garden_targeting.reenter_farm")
    def test_reentry_retries_only_uncast_spell_after_successful_downpour(self, reenter, toggle, toolbar):
        self.hovered_plant.return_value = PlantReading(1, "Mature", needs=("Water", "Music"))
        clipped = self.plot.copy()
        cv2.ellipse(clipped, (10, 350), (305, 120), 0, 0, 360, (255, 206, 154), 8)
        stuck = [self.plot]*3 + [clipped]*10
        success = [self.plot]*3 + [self.glow]*3 + list(self.animation(self.plot))
        self.view.capture.side_effect = [self.plot]*3 + success + stuck*2 + success
        self.assertEqual(care.tend(self.steps), 2)
        self.assertEqual(self.menu.select.call_args_list, [call("downpour")]+[call("flute_ensemble")]*3)
        self.assertEqual(toggle.call_args_list, [call(self.view, False), call(self.view, True)]*2)
        reenter.assert_called_once()
        self.assertEqual(self.input.click.call_count, 2)
        self.assertEqual(self.menu.check_bed_pointer.call_count, 2)

    @patch("src.automation.garden_care.observe")
    def test_clear_samples_do_not_override_swarm_on_the_rest_of_the_bed(self, observe):
        observe.side_effect = [Signals(3, ((70, 20), (150, 60))), Signals(0, ()),
                               Signals(2, ((95, 70), (170, 30)))]
        self.hovered_plant.return_value = PlantReading(1, "Mature", needs=("Music",), pests="None currently")
        frames = [self.plot]*3
        for _ in range(2):
            frames.extend([self.plot]*3 + [self.glow]*3 + list(self.animation(self.plot)))
        self.view.capture.side_effect = frames
        self.assertEqual(care.tend(self.steps, indicator=False), 2)
        self.assertEqual(self.menu.select.call_args_list, [call("flute_ensemble"), call("gusty_winds")])
        self.assertEqual(self.input.click.call_count, 2)

    @patch("src.automation.garden_care.observe")
    def test_moving_view_discards_old_signals_and_relocates_before_hover(self, observe):
        shifted = np.roll(self.plot, 90, axis=1)
        self.view.capture.side_effect = [self.plot, self.plot, np.zeros_like(self.plot)] + [shifted]*3
        observe.side_effect = [Signals(3, ())]*2 + [Signals(0, ())]*3
        self.hovered_plant.return_value = PlantReading(1, "Mature", needs=("None currently",),
                                                      pests="None currently")
        self.assertEqual(care.tend(self.steps), 0)
        x, y = find_bed(shifted).center
        self.assertEqual(self.menu.move.call_args_list[0], call((240+x, 60+y), .35))
        self.menu.select.assert_not_called()
        self.input.click.assert_not_called()

    def test_unsteady_garden_stops_before_hover_or_spell_selection(self):
        self.view.capture.side_effect = [self.plot, np.zeros_like(self.plot)]*4
        with self.assertRaisesRegex(care.GardenObservationError, "Garden moved") as stopped:
            care.tend(self.steps)
        self.menu.move.assert_not_called()
        self.menu.select.assert_not_called()
        self.input.click.assert_not_called()
        self.assertEqual(parse_event(f"Visual garden care stopped: {stopped.exception}").code, "garden.unsteady")
        self.assertTrue((self.local / "probes" / "last-care" / "needs-changed.png").exists())

    def test_missing_bed_without_indicator_falls_through_to_status_scan(self):
        self.view.capture.return_value = np.zeros_like(self.plot)
        self.assertEqual(care.tend(self.steps, indicator=False), 0)
        self.menu.select.assert_not_called()
        self.input.click.assert_not_called()

    def test_needs_from_different_plants_respect_order_and_deduplicate(self):
        plan = care.care_plan(self.steps)
        readings = [PlantReading(1, needs=("None currently",), pests="Present"),
                    PlantReading(1, needs=("Water",)), None]
        self.assertEqual(care.needed_spells(plan + plan, readings), [plan[0], plan[2]])
        with self.assertRaisesRegex(RuntimeError, "Could not read"):
            care.needed_spells(plan, [None, replace(self.all_needs, source="image")])

    def test_unreadable_and_clear_plants_never_arm_any_spell(self):
        self.view.capture.return_value = self.plot
        self.hovered_plant.return_value = None
        with self.assertRaisesRegex(RuntimeError, "Could not read"):
            care.tend(self.steps)
        self.hovered_plant.return_value = PlantReading(1, needs=("None currently",), pests="None currently")
        self.assertEqual(care.tend(self.steps), 0)
        self.menu.select.assert_not_called()
        self.input.click.assert_not_called()

    def test_final_recheck_can_recover_without_reclicking_or_moving(self):
        self.view.capture.side_effect = [self.plot, self.glow, self.glow]
        care.cast_once(self.view, self.menu, self.plot, self.bed, self.ring, True)
        self.assertEqual(self.view.capture.call_count, 3)
        self.menu.move.assert_not_called()
        self.input.click.assert_called_once()

    def test_covered_but_shifting_ring_needs_two_consecutive_steady_samples(self):
        (x, y), axes, angle = self.ring.ellipse
        shifted = replace(self.ring, ellipse=((x, y+18), axes, angle))
        noisy = [shifted, self.ring]*4
        with patch.object(care, "measure_ring", side_effect=noisy+[shifted, shifted]):
            care.cast_once(self.view, self.menu, self.plot, self.bed, self.ring, True)
        self.assertEqual(self.view.capture.call_count, 10)
        self.menu.move.assert_not_called()
        self.menu.check_bed_pointer.assert_called_once_with(self.bed)
        self.input.click.assert_called_once()

    def test_extra_aim_checks_stop_on_lost_coverage_or_persistent_drift(self):
        (x, y), axes, angle = self.ring.ellipse
        shifted = replace(self.ring, ellipse=((x, y+18), axes, angle))
        for tail in ([None], [replace(self.ring, outside=True)], [shifted, self.ring]*6):
            with patch.object(care, "measure_ring", side_effect=[shifted, self.ring]*4 + tail):
                with self.assertRaisesRegex(RuntimeError, "changed"):
                    care.cast_once(self.view, self.menu, self.plot, self.bed, self.ring, True)
        self.input.click.assert_not_called()

    def test_slow_extra_frame_cannot_authorize_a_late_cast(self):
        (x, y), axes, angle = self.ring.ellipse
        shifted = replace(self.ring, ellipse=((x, y+18), axes, angle))
        self.time.monotonic.side_effect = [0, 3.1]
        with patch.object(care, "measure_ring", side_effect=[shifted, self.ring]*4+[self.ring]):
            with self.assertRaisesRegex(RuntimeError, "changed"):
                care.cast_once(self.view, self.menu, self.plot, self.bed, self.ring, True)
        self.input.click.assert_not_called()

    def test_delayed_recovery_requires_sustained_new_frames(self):
        self.view.capture.side_effect = [self.glow]*10 + [self.plot]*200 + list(self.animation(self.plot))
        care.wait_for_recovery(self.view, self.menu, self.plot, self.glow, spell="flute_ensemble")
        self.assertTrue(41 < self.now < 43)
        self.input.click.assert_not_called()
        self.menu.move.assert_not_called()

    def test_downpour_motion_and_a_brief_gap_cannot_pass_as_recovery(self):
        rain = self.plot.copy()
        rain[120:270, 300:640:20] = 230
        self.assertTrue(care.rain_visible(rain))
        self.assertFalse(care.rain_visible(self.plot))
        self.assertFalse(care.rain_visible(self.glow))
        # The circle has disappeared and frames are fresh throughout.
        dry = list(self.animation(self.plot))
        wet = list(self.animation(rain))
        self.view.capture.side_effect = wet + dry[:10] + wet[:4] + dry
        care.wait_for_recovery(self.view, self.menu, self.plot, self.glow, spell="downpour")
        self.assertEqual(self.view.capture.call_count, 46)
        self.assertGreater(self.now, 14)
        self.input.click.assert_not_called()
        self.menu.move.assert_not_called()

    def test_interrupt_during_animation_never_selects_next_spell(self):
        self.view.capture.side_effect = [self.plot]*6 + [self.glow]*3
        def stop_after_cast(seconds):
            if self.input.click.called:
                raise RuntimeError("F8")
            self.advance(seconds)
        self.menu.wait.side_effect = stop_after_cast
        with self.assertRaisesRegex(RuntimeError, "F8"):
            care.tend(self.steps)
        self.input.click.assert_called_once()
        self.menu.select.assert_called_once_with("downpour")

    def test_frozen_scene_and_low_frame_rate_timeout(self):
        self.view.capture.return_value = self.plot
        with self.assertRaisesRegex(RuntimeError, "recovery"):
            care.wait_for_recovery(self.view, self.menu, self.plot, self.glow, spell="gusty_winds", timeout=12)
        frames = self.animation(self.plot)
        def slow_capture():
            self.advance(.5)
            return next(frames)
        self.view.capture.side_effect = slow_capture
        with self.assertRaisesRegex(RuntimeError, "recovery"):
            care.wait_for_recovery(self.view, self.menu, self.plot, self.glow, spell="gusty_winds", timeout=12)
        self.input.click.assert_not_called()

    def test_lost_bed_or_invalid_plan_never_clicks(self):
        with self.assertRaises(RuntimeError):
            care.tend(self.steps + [dict(category="PEST_SPELLS", spell="PLANT_ALL")])
        self.detect_game.assert_not_called()
        self.view.capture.return_value = np.zeros_like(self.plot)
        with self.assertRaisesRegex(RuntimeError, "Stopped in place"):
            care.tend(self.steps)
        crop = self.local / "probes" / "last-care" / "missed-bed.png"
        np.testing.assert_array_equal(cv2.imread(str(crop)), self.view.capture.return_value)
        self.menu.select.assert_not_called()
        self.input.click.assert_not_called()

    def test_bad_coverage_unstable_or_changed_ring_stops_before_click(self):
        for ring, stable in ((None, True), (self.ring, False), (replace(self.ring, outside=True), True),
                             (replace(self.ring, right=-1), True), (replace(self.ring, left=-1), True)):
            with self.assertRaisesRegex(RuntimeError, "unverified"):
                care.cast_once(self.view, self.menu, self.plot, self.bed, ring, stable)
        self.view.capture.return_value = self.plot
        with self.assertRaisesRegex(RuntimeError, "changed"):
            care.cast_once(self.view, self.menu, self.plot, self.bed, self.ring, True)
        self.input.click.assert_not_called()

    def test_pointer_interference_aborts_at_last_check(self):
        self.view.capture.return_value = self.glow
        self.menu.check_bed_pointer.side_effect = RuntimeError("Mouse moved")
        with self.assertRaisesRegex(RuntimeError, "Mouse moved"):
            care.cast_once(self.view, self.menu, self.plot, self.bed, self.ring, True)
        self.input.click.assert_not_called()

    def test_lingering_ring_never_repeats_a_cast(self):
        self.view.capture.side_effect = [self.plot]*6 + [self.glow]*500
        with self.assertRaisesRegex(RuntimeError, "recovery"):
            care.tend(self.steps)
        self.input.click.assert_called_once()
        self.menu.select.assert_called_once_with("downpour")

    def test_activity_exposes_timing_and_safe_stop(self):
        event = parse_event("Visual garden care stopped: Wizard101 lost focus or the window changed.")
        self.assertEqual(event.code, "garden.focus")
        self.assertEqual(parse_event("Garden aim retry: preview=left target=(1,2)").code, "garden.aim_retry")
        event = parse_event("Visual garden care stopped: Garden aim unverified. Circle on the left. No cast issued.")
        self.assertEqual(event.code, "garden.aim_off_center")
        event = parse_event("Visual garden care stopped: Garden aim unverified. No cast issued.")
        self.assertEqual(event.code, "garden.aim_unverified")
        self.assertIn("No cast issued", event.title)
        self.assertIn("2.4s", parse_event("Garden responsive after 2.4s (15 fresh samples)").title)
        self.assertEqual(parse_event("Waiting for garden spell animation").code, "garden.animation")
        self.assertIn("Flute Ensemble", parse_event("Garden care plan: flute_ensemble").title)
        self.assertIn("fly swarm", parse_event("Visible garden signals: flute_ensemble,gusty_winds").title)
        event = parse_event("Visual garden care stopped: private details")
        self.assertEqual(event.level, "error")
        self.assertNotIn("private", str(event))
        event = parse_event("Visual garden care stopped: Couldn’t confirm one bed after five checks. "
                            "Stopped in place before selecting Downpour.")
        self.assertEqual(event.code, "garden.bed_missing")
        self.assertIn("before selecting Downpour", event.detail)
        event = parse_event("Visual garden care stopped: Lost sight of the full bed. "
                            "Stopped before selecting Flute Ensemble.")
        self.assertEqual(event.code, "garden.bed_missing")
        self.assertIn("before selecting Flute Ensemble", event.detail)
