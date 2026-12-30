"""Wizard creation tests. No game, desktop input or account required."""
import unittest
from unittest.mock import Mock, patch

import numpy as np

from src.automation import wizard_creation as wc

DRAFT = dict(school="Ice", style="A", preset=0, parts=["Adam", "Ice", "Blade"], submit=False)


class CreationTests(unittest.TestCase):
    def setUp(self):
        self.game = Mock()
        self.frame = np.zeros((1440, 3440, 3), np.uint8)
        self.game.frame.return_value = self.frame
        self.request = wc.CreationRequest.parse(DRAFT)

    def test_rejects_malformed_requests(self):
        self.assertEqual(self.request.parts, ("ADAM", "ICE", "BLADE"))
        self.assertFalse(self.request.submit)
        for invalid in (None, {}, dict(DRAFT, submit=1), dict(DRAFT, submit="false"),
                        dict(DRAFT, style="C"), dict(DRAFT, school="Shadow"), dict(DRAFT, parts=["Adam"]),
                        dict(DRAFT, parts=["Adam", "", "Blade"]), dict(DRAFT, preset=True),
                        dict(DRAFT, preset=-1), dict(DRAFT, expires=900)):
            self.assertIsNone(wc.CreationRequest.parse(invalid))

    def test_catalog_is_ordered_and_scoped_to_style_and_column(self):
        for key, options in wc.OPTIONS.items():
            self.assertEqual(options, tuple(sorted(set(options))))
            self.assertEqual(len(options), 250 if key in ("A", "B") else 249)
        for parts in (["Abigail", "Ice", "Blade"], ["Adam", "Blade", "Ice"],
                      ["Adam", "Ice", "Nonexistent"]):
            self.assertIsNone(wc.CreationRequest.parse(dict(DRAFT, parts=parts)))
        self.assertIsNotNone(wc.CreationRequest.parse(dict(DRAFT, style="B", parts=["Abigail", "Ice", "Blade"])))
        self.assertIsNotNone(wc.CreationRequest.parse(dict(DRAFT, parts=[])))

    def test_navigation_wraps_and_corrects_one_bad_row(self):
        options = wc.OPTIONS["A"]
        self.assertEqual(wc._distance([*options[-5:-1], "OCR"], options, "ADAM"), 4)
        self.assertEqual(wc._distance(options[:5], options, options[-1]), -3)
        self.assertEqual(wc._distance(options[:5], options, "ADAM"), -1)

    def test_shortest_route_for_every_pair_in_each_wheel(self):
        for wheel in wc.WHEELS.values():
            size = len(wheel)
            for current in range(size):
                for target in range(size):
                    move = wc._shortest_move(current, target, size)
                    self.assertEqual((current + move) % size, target)
                    self.assertLessEqual(2 * abs(move), size)

    def test_suffix_wraps_through_blank_and_rechecks_progress(self):
        wheel = wc.WHEELS["suffix"]

        def page(center):
            return [wheel[(center + i) % len(wheel)] for i in range(-2, 3)]

        start = wheel.index("SPADE")
        self.assertEqual(wc._distance(page(start), wheel, "BLADE"), 73)
        self.assertEqual(wc._distance(page(1), wheel, wheel[-1]), -2)
        self.assertEqual(wc._distance(page(0), wheel, wheel[1]), 1)
        # One missed click in the first batch. Recompute the remaining route.
        pages = [page(start + offset) for offset in (0, 14, 29, 44, 59, 73)]
        with patch.object(wc, "_picker", return_value=True), patch.object(wc, "_visible", side_effect=pages):
            wc._choose_part(self.game, 2, "BLADE", "A")
            self.assertEqual(self.game.click.call_count, 74)
            self.assertTrue(all(c.args[:2] == (2103, 754) for c in self.game.click.call_args_list))

    def test_shorter_up_route_clicks_top_arrow_only(self):
        wheel = wc.WHEELS["prefix"]
        pages = [wheel[1:6], wheel[-3:] + wheel[:2]]
        with patch.object(wc, "_picker", return_value=True), patch.object(wc, "_visible", side_effect=pages):
            wc._choose_part(self.game, 1, wheel[-1], "B")
            self.assertEqual(self.game.click.call_count, 4)
            self.assertTrue(all(c.args[:2] == (1733, 213) for c in self.game.click.call_args_list))

    def test_unknown_position_sends_no_clicks(self):
        with patch.object(wc, "_picker", return_value=True), patch.object(wc, "_visible", return_value=[""]*5), \
                patch.object(wc, "_text", return_value=""):
            with self.assertRaises(RuntimeError):
                wc._choose_part(self.game, 0, "ADAM", "A")
        self.game.click.assert_not_called()

    def test_resume_only_adjusts_names_and_never_submits(self):
        session = Mock(kind="client")
        with patch.object(wc, "CreationGame", return_value=self.game), \
                patch.object(wc, "_english", return_value=True), \
                patch.object(wc, "_identity", return_value=self.request.parts), \
                patch.object(wc, "_choose_part") as choose:
            result = wc.create_wizard(self.request, session, lambda: False, Mock())
            self.assertIn("Name only", result)
            self.assertEqual(choose.call_count, 3)
            with self.assertRaises(RuntimeError):
                wc.create_wizard(wc.CreationRequest.parse(dict(DRAFT, submit=True)), session, lambda: False, Mock())
        self.game.click.assert_not_called()

    def test_preview_never_clicks_done(self):
        with patch.object(wc, "_identity", return_value=self.request.parts):
            self.assertIn("Adam IceBlade", wc._finish(self.game, self.request))
        self.game.click.assert_not_called()

    def test_wrong_name_or_banner_prevents_submission(self):
        request = wc.CreationRequest.parse(dict(DRAFT, submit=True))
        for banner in ("ADAM ICEBLADE", "ADAM FIREBLADE"):
            with patch.object(wc, "_english", return_value=True), \
                    patch.object(wc, "_text", side_effect=["ADAM", "FIRE", "BLADE", banner]):
                with self.assertRaises(RuntimeError):
                    wc._finish(self.game, request)
        self.game.click.assert_not_called()

    def test_commit_once_after_rechecking_all_pickers_and_banner(self):
        request = wc.CreationRequest.parse(dict(DRAFT, submit=True))
        with patch.object(wc, "_identity", return_value=request.parts), \
                patch.object(wc, "_picker", return_value=True):
            wc._finish(self.game, request)
            self.game.click.assert_called_once()
            x, y, guard = self.game.click.call_args.args
            self.assertEqual((2240, 1397), (x, y))
            self.assertTrue(guard(self.frame))
            for x, y in [(1700, 50)] + [(x, 487) for x in wc.COLUMNS]:
                changed = self.frame.copy()
                changed[y, x] = (0, 255, 255)
                self.assertFalse(guard(changed))

    def test_unexpected_start_or_resolution_never_sends_input(self):
        session = Mock(kind="client")
        with patch.object(wc, "CreationGame", return_value=self.game):
            for frame in (self.frame, self.frame[:720]):
                self.game.frame.return_value = frame
                with self.assertRaises(RuntimeError):
                    wc.create_wizard(self.request, session, lambda: False, Mock())
        self.game.click.assert_not_called()
        self.game.space.assert_not_called()

    def test_stop_before_activation(self):
        session = Mock(kind="client")
        with self.assertRaises(RuntimeError):
            wc.create_wizard(self.request, session, lambda: True, Mock())
        session.activate.assert_not_called()

    def test_space_ends_at_first_choice(self):
        with patch.object(wc, "_dialogue", return_value=True):
            wc._advance(self.game, Mock(side_effect=[False, False, True]), "quiz", intro=True)
        self.assertEqual(self.game.space.call_count, 2)
        self.game.click.assert_not_called()

    def test_unavailable_preset_stops_before_next(self):
        request = wc.CreationRequest.parse(dict(DRAFT, preset=77))
        with patch.object(wc, "_appearance", return_value=True), patch.object(wc, "_preset", side_effect=[1,2,1]):
            with self.assertRaises(RuntimeError):
                wc._customize(self.game, request)
        self.assertNotIn(3308, [c.args[0] for c in self.game.click.call_args_list])
