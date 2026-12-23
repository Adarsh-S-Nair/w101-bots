"""No live desktop access. Exercise the aim test on a synthetic bed and spell ring."""
import ast
import inspect
from itertools import count
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

import cv2
import numpy as np

from src.garden_aim import _fit_front_rim, _rim_edge, find_bed, measure_ring, preview_side
from tools import garden_aim
from src.utils.garden_cursor import guarded_cursor
from src.utils.garden_targeting import aim_ring, sample, settled_bed


class AimTests(unittest.TestCase):
    def setUp(self):
        hsv = np.full((480, 960, 3), (15, 195, 140), np.uint8)
        cv2.ellipse(hsv, (475, 210), (240, 78), 0, 0, 360, (18, 130, 104), -1)
        self.before = cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR)
        self.bed = find_bed(self.before)

    def glow(self, offset=0, full=True):
        frame = self.before.copy()
        cv2.ellipse(frame, (475+offset, 219), (262, 92), 0, -15, 345 if full else 195,
                    (255, 206, 154), 8)
        return frame

    def test_tracks_bed_independent_of_fixed_cast_coordinate(self):
        for shift in (-150, 120):
            bed = find_bed(np.roll(self.before, shift, axis=1))
            self.assertAlmostEqual(bed.center[0], 475+shift, delta=3)
        self.assertIsNone(find_bed(self.before[:, 340:]))
        self.assertIsNone(find_bed(np.zeros_like(self.before)))

    def test_diagnostic_distinguishes_clipped_glow_from_missing_or_centered_preview(self):
        for offset, side in ((-460, "left"), (460, "right")):
            clipped = self.glow(offset)
            self.assertEqual(preview_side(self.before, clipped, self.bed), side)
            self.assertIsNone(measure_ring(self.before, clipped, self.bed))
        self.assertIsNone(preview_side(self.before, self.glow(), self.bed))
        self.assertIsNone(preview_side(self.before, self.before, self.bed))

    def test_mirrored_plot_and_two_candidates(self):
        mirrored = cv2.flip(self.before, 1)
        bed = find_bed(mirrored)
        self.assertAlmostEqual(bed.center[0], self.before.shape[1]-1-self.bed.center[0], delta=2)
        self.assertIsNone(find_bed(np.hstack([self.before, mirrored])))

    def covered_plot(self):
        # Blue couches and orange heads obscure the center. Only disjoint
        # patches of soil remain exposed on the sides and front of the bed.
        hsv = np.full((480, 960, 3), (15, 195, 140), np.uint8)
        for left, right, top, bottom in ((245, 320, 220, 252), (295, 375, 245, 270),
                                         (630, 705, 220, 252), (580, 645, 245, 270)):
            hsv[top:bottom, left:right] = (18, 130, 104)
        hsv[74:138, 230:721] = (5, 208, 150)
        hsv[138:213, 230:721] = (110, 140, 120)
        hsv[210:256, 390:561] = (110, 140, 120)
        return cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR)

    def test_mature_bed_tracks_both_soil_edges_under_couches(self):
        plot = self.covered_plot()
        for shift in (-130, 0, 130):
            for scale in (1, .75, .5):
                test = cv2.resize(np.roll(plot, shift, axis=1), None, fx=scale, fy=scale)
                bed = find_bed(test)
                self.assertTrue(bed.estimated)
                self.assertAlmostEqual(bed.center[0], (475+shift)*scale, delta=3)
                self.assertAlmostEqual(bed.center[1], 192*scale, delta=4)
                self.assertAlmostEqual(bed.width, 475*scale, delta=6)
        self.assertFalse(self.bed.estimated)

    def test_glow_hides_most_heads_on_one_side_but_both_rims_are_visible(self):
        plot = self.covered_plot()
        expected = find_bed(plot)
        obscured = plot.copy()
        obscured[74:138, 230:475] = (20, 245, 255)
        obscured[90:130, 345:395] = plot[90:130, 345:395]
        for flip in (False, True):
            frame = cv2.flip(obscured, 1) if flip else obscured
            bed = find_bed(frame)
            self.assertTrue(bed.estimated)
            self.assertAlmostEqual(bed.center[1], expected.center[1], delta=3)
            self.assertAlmostEqual(bed.width, expected.width, delta=3)
        obscured[90:130, 345:395] = (20, 245, 255)
        self.assertIsNone(find_bed(obscured))
        # Scattered sparks with similar coverage cannot stand in for a head.
        obscured[74:138:3, 230:475:3] = plot[100, 470]
        self.assertIsNone(find_bed(obscured))

    def test_obscured_strip_above_left_rim_keeps_the_outer_couches(self):
        plot = self.covered_plot()
        for flip in (False, True):
            noisy = plot.copy()
            noisy[74:213, 320:382] = (30, 30, 30)
            if flip:
                noisy = cv2.flip(noisy, 1)
            bed = find_bed(noisy)
            self.assertIsNotNone(bed)
            self.assertAlmostEqual(bed.width, find_bed(plot).width, delta=3)

    def test_tv_gap_cannot_hide_a_missing_rim(self):
        frame = self.covered_plot()
        original = find_bed(frame)
        frame[74:213, 350:432] = (30, 30, 30)
        bed = find_bed(frame)
        self.assertEqual(bed.center, original.center)
        self.assertEqual(bed.width, original.width)
        frame[220:276, 230:385] = 0
        self.assertIsNone(find_bed(frame))

    def test_short_canopy_requires_two_supported_front_curves(self):
        frame = self.covered_plot()
        frame[74:128] = frame[0]
        info = {}
        self.assertIsNone(find_bed(frame, diagnostics=info))
        self.assertGreaterEqual(info["canopy_aspect"], 3.1)
        self.assertLess(info["canopy_aspect"], 3.35)
        self.assertIsNone(info["front_rim_shift"])

    def test_sparse_heads_after_turn_require_supported_front_rim(self):
        frame = self.covered_plot()
        color = frame[100, 340].copy()
        frame[74:138, 230:475] = (20, 245, 255)
        frame[90:130, 345:371] = color
        for direction in (1, -1):
            view = frame[:, ::direction].copy()
            with patch("src.garden_aim._fit_front_rim", return_value=None) as fit:
                self.assertIsNone(find_bed(view))
                fit.assert_called_once()
            with patch("src.garden_aim._fit_front_rim", return_value=(0, 0)):
                self.assertIsNotNone(find_bed(view))

    def test_obscured_front_window_requires_an_independent_soil_fit(self):
        hsv = np.full((480, 960, 3), (15, 195, 140), np.uint8)
        cv2.ellipse(hsv, (475, 193), (235, 76), 0, 0, 360, (18, 130, 104), -1)
        hsv[74:138, 230:721] = (5, 208, 150)
        hsv[138:213, 230:721] = (110, 140, 120)
        hsv[210:256, 390:561] = (110, 140, 120)
        frame = cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR)
        reference = find_bed(frame)
        frame[215:283, 330:412] = 0
        info = {}
        bed = find_bed(frame, diagnostics=info)
        self.assertEqual(info["front_windows"], 1)
        self.assertEqual(bed.center[0], reference.center[0])
        self.assertAlmostEqual(bed.center[1], reference.center[1], delta=2)
        frame[215:283, 316:424] = 0
        self.assertIsNone(find_bed(frame, diagnostics=info))
        self.assertIsNone(info["front_rim_shift"])

    def projected_rim(self, spread, offset):
        # Known center behind an occluding wizard and a skewed initial estimate.
        radius, depth = round(.51*spread), round(.16*spread)
        cx, bottom = spread, round(.65*spread)
        soil = np.zeros((spread, spread*2), np.uint8)
        center = (cx+round(offset*spread), bottom-depth+round(.02*spread))
        cv2.ellipse(soil, center, (radius, depth), 0, 0, 360, 1, -1)
        deck = soil == 0
        deck[:, cx-spread//6:cx+spread//5] = False
        return soil, deck, round(.02*spread), cx, bottom, spread, radius, depth

    def test_front_fit_follows_soil_in_both_directions_at_different_scales(self):
        for spread in (240, 450, 960):
            for offset in (-.025, 0, .025):
                with self.subTest(spread=spread, offset=offset):
                    dx, dy = _fit_front_rim(*self.projected_rim(spread, offset))
                    self.assertAlmostEqual(dx/spread, offset, delta=.01)
                    self.assertAlmostEqual(dy/spread, .02, delta=.005)
                    if not offset:
                        self.assertEqual(dx, 0)

    def test_front_fit_requires_two_curved_soil_edges_against_deck(self):
        soil, deck, *geometry = self.projected_rim(450, .025)
        for side in (slice(None, 450), slice(450, None)):
            obscured = deck.copy()
            obscured[:, side] = False
            self.assertIsNone(_fit_front_rim(soil, obscured, *geometry))
        flat = np.zeros_like(soil)
        flat[:290] = 1
        self.assertIsNone(_fit_front_rim(flat, flat == 0, *geometry))
        info = {}
        self.assertIsNotNone(find_bed(self.covered_plot(), diagnostics=info))
        self.assertIsNone(info["front_rim_shift"])

    def banner_plot(self, x):
        plot = self.covered_plot()
        plot[:74] = (35, 35, 35)
        hsv = cv2.cvtColor(plot, cv2.COLOR_BGR2HSV)
        # The purple panel joins the heads when the plant mask is blurred.
        hsv[16:57, x:x+206] = (122, 141, 148)
        hsv[16:19, x:x+206] = hsv[54:57, x:x+206] = (19, 140, 178)
        hsv[27:45, x+30:x+175] = (90, 98, 239)
        return plot, cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR)

    def test_banner_does_not_shift_mature_bed_or_change_source_frame(self):
        for x in (265, 368, 486):
            clean, banner = self.banner_plot(x)
            for scale in (1, .75, .5):
                with self.subTest(x=x, scale=scale):
                    reference, frame = [cv2.resize(image, None, fx=scale, fy=scale,
                                                   interpolation=cv2.INTER_AREA)
                                        for image in (clean, banner)]
                    original = frame.copy()
                    info = {}
                    bed = find_bed(frame, diagnostics=info)
                    self.assertEqual(info["hud_banners"], 1)
                    self.assertTrue(bed.estimated)
                    expected = find_bed(reference)
                    self.assertEqual(bed.center, expected.center)
                    np.testing.assert_array_equal(bed.outline, expected.outline)
                    np.testing.assert_array_equal(frame, original)

    def test_banner_cannot_hide_clipped_bed_or_missing_rim(self):
        _, frame = self.banner_plot(368)
        clipped = frame.copy()
        clipped[:90, 230:350] = clipped[:90, 590:710] = frame[100, 480]
        info = {}
        self.assertIsNone(find_bed(clipped, diagnostics=info))
        self.assertEqual(info["hud_banners"], 1)
        frame[220:276, 230:385] = 0
        self.assertIsNone(find_bed(frame))

    def test_turn_can_extend_either_gold_border_into_the_scenery(self):
        clean, frame = self.banner_plot(368)
        for y in (16, 54):
            noisy = frame.copy()
            noisy[y:y+3, 574:616] = frame[y, 400]
            for flip in (False, True):
                shifted = np.roll(noisy, 60, axis=1)
                expected = np.roll(clean, 60, axis=1)
                if flip:
                    shifted, expected = cv2.flip(shifted, 1), cv2.flip(expected, 1)
                info = {}
                bed = find_bed(shifted, diagnostics=info)
                self.assertEqual(info["hud_banners"], 1)
                self.assertEqual(bed.center, find_bed(expected).center)

    def test_turn_exposes_a_brown_prop_beyond_the_overhanging_couches(self):
        plot = self.covered_plot()
        turned = plot.copy()
        turned[74:213, 721:756] = plot[74:213, 715:716]
        # This isolated object is large enough to pass the minimum area
        # and depth checks. The wider patch under the couches is the rim.
        turned[214:236, 742:758] = plot[231, 260]
        for flip in (False, True):
            clean, noisy = [cv2.flip(frame, 1) if flip else frame for frame in (plot, turned)]
            expected, measured = find_bed(clean), find_bed(noisy)
            self.assertEqual(measured.center, expected.center)
            self.assertEqual(measured.width, expected.width)

    def test_turn_raises_one_end_of_a_continuous_soil_patch(self):
        # The failed turn left 19 rows of soil visible at the outer edge
        # below the old cutoff, with the rest just above it.
        rim = np.zeros((182, 280), dtype=bool)
        rim[:23+19, 45:120] = True
        rim[23:120, 90:150] = True
        rim[:23, :36] = True
        self.assertIsNone(_rim_edge(rim[23:], -1, 23))
        self.assertEqual(_rim_edge(rim, -1, 23, top_margin=23), 45)
        self.assertEqual(_rim_edge(np.fliplr(rim), 1, 23, top_margin=23), 234)
        rim[23:] = False
        self.assertIsNone(_rim_edge(rim, -1, 23, top_margin=23))

    def test_one_pixel_outside_the_rim_cannot_move_the_edge(self):
        rim = np.zeros((181, 280), dtype=bool)
        rim[77:145, :113] = True
        rim[0, 229] = True
        self.assertEqual(_rim_edge(rim, 1, 23), 112)
        self.assertEqual(_rim_edge(np.fliplr(rim), -1, 23), 167)
        # Even a lot of disconnected fragments cannot replace a missing rim.
        rim[:] = False
        rim[::3, :60] = True
        self.assertIsNone(_rim_edge(rim, 1, 23))
        self.assertIsNone(_rim_edge(rim, -1, 23))

    def test_bed_stays_stable_when_a_sliver_enters_the_rim_search_band(self):
        _, plot = self.banner_plot(368)
        noisy = plot.copy()
        noisy[169:190, 760:779] = plot[231, 260]
        for flip in (False, True):
            before, after = [cv2.flip(frame, 1) if flip else frame for frame in (plot, noisy)]
            original = find_bed(before)
            view = Mock()
            view.capture.return_value = after
            _, verified = settled_bed(view, Mock(), "Downpour", before, original, None, send=Mock())
            view.capture.assert_called_once()
            self.assertEqual(original.center, verified.center)
            np.testing.assert_array_equal(original.outline, verified.outline)
        # A small fragment by itself is insufficient for a positive detection.
        noisy[220:276, 570:721] = 0
        self.assertIsNone(find_bed(noisy))

    def test_unframed_blue_patch_is_not_discarded_as_a_banner(self):
        _, frame = self.banner_plot(368)
        frame[54:57, 368:574] = (35, 35, 35)
        info = {}
        self.assertIsNone(find_bed(frame, diagnostics=info))
        self.assertEqual(info["hud_banners"], 0)

    def test_mature_bed_ignores_narrow_overhead_effect_but_rejects_a_cut_off_row(self):
        plot = self.covered_plot()
        original = find_bed(plot)
        orange = plot[100, 470]
        for top in (15, 29, 43):
            effect = plot.copy()
            effect[top:90, 460:490] = orange
            info = {}
            bed = find_bed(effect, diagnostics=info)
            self.assertGreater(info["trimmed_top"], 0)
            self.assertEqual(bed.center, original.center)
            self.assertEqual((bed.width, bed.height), (original.width, original.height))
        plot[:90, 230:721] = orange
        self.assertIsNone(find_bed(plot))

    def test_mature_bed_rejects_missing_edges_missing_plants_and_ambiguity(self):
        plot = self.covered_plot()
        for cut in (plot[:, 265:], plot[:, :680], np.hstack([plot, plot])):
            self.assertIsNone(find_bed(cut))
        for rows, cols in ((slice(220, 276), slice(230, 385)),
                           (slice(220, 276), slice(560, 720)),
                           (slice(74, 138), slice(None)),
                           (slice(138, 213), slice(None)),
                           (slice(None), slice(0, 230))):
            missing = plot.copy()
            missing[rows, cols] = 0
            self.assertIsNone(find_bed(missing))

    def test_fence_touching_soil_after_turn_preserves_center_in_both_directions(self):
        frame = self.before.copy()
        frame[255:, 400:412] = frame[210, 475]
        frame[356:, 360:665] = frame[210, 475]
        for shift in (-120, 120):
            info = {}
            bed = find_bed(np.roll(frame, shift, axis=1), diagnostics=info)
            self.assertEqual(info["fence_separated"], 1)
            self.assertEqual(bed.center, (self.bed.center[0]+shift, self.bed.center[1]))
            self.assertEqual(bed.width, self.bed.width)
        self.assertIsNone(find_bed(np.hstack([frame, self.before])))
        # A broad connection or a genuinely truncated bed is still unsafe.
        frame[255:, 336:476] = frame[210, 475]
        self.assertIsNone(find_bed(frame))
        self.assertIsNone(find_bed(self.before[:250]))

    def test_wider_fence_join_after_two_turns_scales_with_bed(self):
        # This connection survives the original single fixed-size opening.
        frame = self.before.copy()
        frame[255:, 390:422] = frame[210, 475]
        frame[356:, 360:665] = frame[210, 475]
        for scale in (1, .75, .5):
            for direction in (-1, 1):
                view = np.roll(frame, direction*135, axis=1)
                view = cv2.resize(view, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
                info = {}
                bed = find_bed(view, diagnostics=info)
                self.assertEqual(info["fence_separated"], 1)
                self.assertAlmostEqual(bed.center[0], (self.bed.center[0]+direction*135)*scale, delta=3)
                self.assertAlmostEqual(bed.center[1], self.bed.center[1]*scale, delta=3)

    def test_remote_blue_flash_does_not_pull_the_ring_off_the_plot(self):
        preview = self.glow(full=False)
        expected = measure_ring(self.before, preview, self.bed)
        preview[:38, 880:913] = (255, 206, 154)
        self.assertEqual(measure_ring(self.before, preview, self.bed), expected)
        no_ring = self.before.copy()
        no_ring[:38, 880:913] = (255, 206, 154)
        self.assertIsNone(measure_ring(self.before, no_ring, self.bed))

    def test_coverage_and_missing_rear_arc(self):
        full = measure_ring(self.before, self.glow(), self.bed)
        self.assertTrue(full.rear_visible)
        self.assertGreater(min(full.left, full.right), 10)
        half = measure_ring(self.before, self.glow(full=False), self.bed)
        self.assertFalse(half.rear_visible)
        self.assertLess(measure_ring(self.before, self.glow(50), self.bed).left, 0)
        self.assertIsNone(measure_ring(self.before, self.before, self.bed))
        with TemporaryDirectory() as temp:
            report = garden_aim.save_result(Path(temp), self.before, self.glow(full=False),
                                            self.bed, half, True)
            self.assertIn("hidden", report["title"])
            self.assertIsNone(report["far_margin_px"])
            self.assertIn("Far edge unverified", report["metrics"])
            self.assertTrue((Path(temp) / "preview.png").is_file())

    def test_visible_far_edge_can_fall_short_even_when_both_sides_fit(self):
        with TemporaryDirectory() as temp:
            for dy in (-8, 8):
                frame = np.roll(self.glow(), dy, axis=0)
                ring = measure_ring(self.before, frame, self.bed)
                self.assertGreater(min(ring.left, ring.right), 0)
                report = garden_aim.save_result(Path(temp), self.before, frame, self.bed, ring, True)
                if dy > 0:
                    self.assertLess(report["far_margin_px"], 0)
                    self.assertIn("fall short", report["title"])
                else:
                    self.assertGreater(report["far_margin_px"], 0)

    def test_hidden_middle_of_back_arc_is_not_drawn_or_reported_as_covered(self):
        frame = self.glow()
        frame[:180, 410:540] = self.before[:180, 410:540]
        ring = measure_ring(self.before, frame, self.bed)
        self.assertTrue(ring.rear_visible)
        with TemporaryDirectory() as temp:
            report = garden_aim.save_result(Path(temp), self.before, frame, self.bed, ring, True)
            self.assertIsNone(report["far_margin_px"])
            plot = cv2.imread(str(Path(temp) / "plot.png"))
            result = cv2.imread(str(Path(temp) / "preview.png"))
            np.testing.assert_array_equal(plot[:180, 425:525], result[:180, 425:525])

    @patch("tools.garden_aim.send")
    @patch("tools.garden_aim.guarded_cursor")
    def test_stable_miss_gets_one_correction_then_restores_mouse(self, cursor, send):
        view = Mock(bounds=(100, 80, 1060, 560))
        view.capture.side_effect = [self.before, self.glow(45), self.glow(45),
                                     self.glow(), self.glow()]
        move = Mock()
        cursor.return_value = (500, 650), move, Mock()
        _, ring, stable = garden_aim.preview(view, self.before, self.bed)
        self.assertTrue(stable)
        self.assertLess(abs(ring.offset), 3)
        self.assertEqual(move.call_count, 3)
        first, second, last = [item.args[0] for item in move.call_args_list]
        self.assertEqual(first, (100+self.bed.center[0], 80+self.bed.center[1]))
        self.assertAlmostEqual(first[0]-second[0], 45, delta=3)
        self.assertEqual(last, (500, 650))

    @patch("tools.garden_aim.guarded_cursor")
    def test_camera_change_stops_before_moving(self, cursor):
        view = Mock()
        view.capture.return_value = np.zeros_like(self.before)
        move = Mock()
        cursor.return_value = (0, 0), move, Mock()
        with self.assertRaises(RuntimeError):
            garden_aim.preview(view, self.before, self.bed)
        move.assert_not_called()

    @patch("tools.garden_aim.send")
    @patch("tools.garden_aim.guarded_cursor")
    def test_fast_and_original_wait_for_a_delayed_ring(self, cursor, send):
        for fast, duration in ((True, None), (False, 5)):
            view = Mock(bounds=(0, 0, 960, 480))
            view.capture.side_effect = [self.before, self.before, self.glow(50),
                                        self.glow(), self.glow()]
            move, wait = Mock(), Mock()
            cursor.return_value = (200, 400), move, wait
            image, ring, stable = garden_aim.preview(view, self.before, self.bed, fast=fast)
            self.assertTrue(stable)
            self.assertEqual(view.capture.call_count, 5)
            self.assertEqual(move.call_args_list[0].args, (self.bed.center, duration))
            self.assertEqual(move.call_args_list[0].kwargs.get("targeting", False), fast)
            self.assertTrue(all(c.args == (0,) for c in wait.call_args_list))
            self.assertEqual(move.call_count, 2)
            with TemporaryDirectory() as temp:
                result = garden_aim.save_result(Path(temp), self.before, image, self.bed, ring,
                                                stable, fast=fast, elapsed=3.14)
                self.assertEqual(result["speed"], "Fast" if fast else "Original")
                self.assertIn("3.1 s", result["metrics"])

    @patch("src.utils.garden_targeting.sample")
    def test_small_offset_only_needs_correction_if_coverage_is_tight(self, sample_ring):
        view = Mock(bounds=(0, 0, 2294, 960))
        view.capture.return_value = self.before
        bed = Mock(center=(1157, 417), width=1148)
        for margin, outside, moves in ((11, False, 1), (1, False, 2), (11, True, 2)):
            ring = Mock(offset=-15, outside=outside, left=margin, right=41)
            sample_ring.return_value = self.before, ring, True
            move = Mock()
            aim_ring(view, self.before, bed, ((0, 0), move, Mock()), fast=True, send=Mock())
            self.assertEqual(move.call_count, moves)
            if moves == 2:
                move.assert_called_with((1172, 417), .28, targeting=True)

    @patch("tools.garden_aim.send")
    def test_fast_correction_waits_for_ring_to_leave_original_position(self, send):
        view = Mock(bounds=(0, 0, 960, 480))
        view.capture.side_effect = [self.before] + [self.glow(48)]*4 + [self.glow()]*2
        move, wait = Mock(), Mock()
        _, ring, stable = garden_aim.preview(
            view, self.before, self.bed, fast=True, cycle_cursor=((0, 0), move, wait))
        self.assertTrue(stable)
        self.assertLess(abs(ring.offset), 3)
        self.assertEqual(view.capture.call_count, 7)
        self.assertEqual(move.call_count, 2)
        self.assertEqual(move.call_args.args[1], .28)
        self.assertTrue(all(c.args == (0,) for c in wait.call_args_list))

    @patch("src.utils.garden_targeting.perf_counter", side_effect=count(step=.25))
    def test_frozen_ring_after_correction_is_unverified(self, clock):
        view = Mock()
        view.capture.return_value = self.glow(48)
        previous = measure_ring(self.before, view.capture.return_value, self.bed)
        _, _, stable = sample(view, self.before, self.bed, Mock(), fast=True, previous=previous)
        self.assertFalse(stable)
        self.assertEqual(view.capture.call_count, 20)

    def test_diagnostic_paths_have_no_click_or_keyboard_output(self):
        for obj in (garden_aim, guarded_cursor, aim_ring):
            methods = {node.attr for node in ast.walk(ast.parse(inspect.getsource(obj)))
                       if isinstance(node, ast.Attribute)}
            self.assertFalse(methods & {"click", "mouseDown", "mouseUp", "mouse_event",
                                       "press", "SendInput", "keybd_event", "PostMessage"})
