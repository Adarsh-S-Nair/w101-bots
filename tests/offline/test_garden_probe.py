"""Synthetic frames and worker events only. No game, desktop capture, or input."""

from contextlib import redirect_stdout
from datetime import datetime
import io
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

import cv2
import numpy as np

from tools.garden_probe import displacement, new_lines, trials, watch
from src.utils.garden_cursor import guarded_cursor, stroke_duration
from src.utils.garden_targeting import parked_cursor


class StrokeTests(unittest.TestCase):
    def setUp(self):
        self.now = 0.
        self.points = [(50, 200)]
        self.api, self.gui = Mock(), Mock()
        self.api.GetAsyncKeyState.return_value = 0
        self.api.SetCursorPos.side_effect = self.points.append
        self.gui.GetCursorPos.side_effect = lambda: self.points[-1]
        self.gui.GetAncestor.return_value = self.gui.GetForegroundWindow.return_value = 5
        self.plot = Mock(area=(0, 0, 2048, 800))
        modules = patch.dict("sys.modules", win32api=self.api, win32gui=self.gui, win32con=Mock())
        modules.start()
        self.addCleanup(modules.stop)
        timer = patch("src.utils.garden_cursor.time")
        clock = timer.start()
        self.addCleanup(timer.stop)
        clock.perf_counter.side_effect = lambda: self.now
        clock.sleep.side_effect = self.advance
        _, self.move, _ = guarded_cursor(self.plot)

    def advance(self, seconds):
        self.now += seconds

    def test_aim_log_verifies_requested_and_observed_endpoint(self):
        self.points[:] = [(105, 1282)]
        self.plot.area = (0, 0, 3440, 1440)
        _, move, _ = guarded_cursor(self.plot)
        with self.assertLogs("w101_bot", "INFO") as logged:
            move((1724, 533), targeting=True)
        self.assertIn("requested=(1724, 533) verified=(1724, 533)", logged.output[-1])
        self.assertIn(f"updates={len(self.points)-1}", logged.output[-1])
        self.api.mouse_event.assert_not_called()

    def test_smooth_curved_stroke_slows_to_exact_endpoint(self):
        self.move((1650, 200))
        self.assertAlmostEqual(self.now, stroke_duration(1600))
        self.assertLess(self.now, .56)
        self.assertGreater(len(self.points), 45)
        self.assertEqual(self.points[-1], (1650, 200))
        self.assertGreater(max(abs(y-200) for x, y in self.points), 20)
        speeds = np.diff([x for x, y in self.points])
        self.assertTrue(np.all(speeds >= 0))
        self.assertLess(max(speeds[0], speeds[-1]), speeds.max()/3)
        start = self.now
        self.move((1668, 200))
        self.assertLess(self.now-start, .15)
        self.assertEqual(self.points[-1], (1668, 200))

    def test_only_targeting_uses_moderate_speed_from_current_position(self):
        self.move((105, 750))
        start = self.now
        self.move((1724, 5), targeting=True)
        self.assertEqual(self.points[-1], (1724, 5))
        self.assertAlmostEqual(self.now - start, 1.27, delta=.01)
        start = self.now
        self.move((105, 750))
        self.assertLessEqual(self.now - start, .56)

    def test_guarded_path_stays_inside_and_stops_for_interference(self):
        self.points[:] = [(0, 0)]
        _, move, _ = guarded_cursor(self.plot)
        move((2047, 0), .18)
        self.assertTrue(all(0 <= x < 2048 and 0 <= y < 800 for x, y in self.points))
        self.assertAlmostEqual(self.now, .18)
        self.gui.WindowFromPoint.return_value = 0
        with self.assertRaisesRegex(RuntimeError, "leaves the game"):
            move((1000, 750))
        self.assertEqual(self.points[-1], (2047, 0))
        self.points.append((900, 601))
        with self.assertRaisesRegex(RuntimeError, "Mouse moved"):
            move((1000, 750))

    def test_fine_aim_moves_exactly_once_on_the_same_row(self):
        self.move((65, 200), .28, targeting=True)
        self.assertEqual(self.points, [(50, 200), (65, 200)])
        self.api.mouse_event.assert_not_called()

    def test_one_stale_position_read_does_not_repeat_the_move(self):
        def delayed_read():
            if len(self.points) == 2:
                self.gui.GetCursorPos.side_effect = lambda: self.points[-1]
                return self.points[0]
            return self.points[-1]
        self.gui.GetCursorPos.side_effect = delayed_read
        self.move((700, 500))
        self.assertEqual(self.points[-1], (700, 500))
        self.assertEqual(self.points.count(self.points[1]), 1)

    def test_stale_sample_after_successful_cursor_read(self):
        reads = 0

        def delayed_read():
            nonlocal reads
            if len(self.points) == 9:
                reads += 1
                if reads == 2:
                    return self.points[-2]
            return self.points[-1]

        self.gui.GetCursorPos.side_effect = delayed_read
        self.move((1700, 400))
        self.assertGreaterEqual(reads, 3)
        self.assertEqual(self.points[-1], (1700, 400))

    def test_park_recovers_only_once_from_a_dropped_move(self):
        def drop(point):
            if len(self.points) == 7:
                self.api.SetCursorPos.side_effect = self.points.append
            else:
                self.points.append(point)

        self.api.SetCursorPos.side_effect = drop
        park, _, _ = parked_cursor(self.plot)
        self.assertEqual(self.points[-1], park)
        self.api.SetCursorPos.side_effect = lambda point: None
        self.points.append((80, 180))
        self.api.SetCursorPos.reset_mock()
        with self.assertRaisesRegex(RuntimeError, "Mouse moved"):
            parked_cursor(self.plot)
        self.assertEqual(self.api.SetCursorPos.call_count, 2)
        self.api.mouse_event.assert_not_called()

    def test_transient_toolbar_offset_requires_exact_recovery(self):
        def delayed_read():
            x, y = self.points[-1]
            if len(self.points) == 2:
                self.gui.GetCursorPos.side_effect = lambda: self.points[-1]
                return x, y+2
            return x, y

        self.gui.GetCursorPos.side_effect = delayed_read
        self.move((490, 960))
        self.assertEqual(self.points[-1], (490, 960))
        self.points.append((490, 962))
        with self.assertRaisesRegex(RuntimeError, "Mouse moved"):
            self.move((475, 1139))
        self.assertEqual(self.points[-1], (490, 962))
        self.api.mouse_event.assert_not_called()

    def test_stuck_or_displaced_cursor_stops_after_first_move(self):
        for actual in [(50, 200), (812, 470)]:
            with self.subTest(actual=actual):
                self.points[:] = [(50, 200)]
                self.gui.GetCursorPos.side_effect = lambda: self.points[0] if len(self.points) == 1 else actual
                _, move, _ = guarded_cursor(self.plot)
                with self.assertRaisesRegex(RuntimeError, "Mouse moved"):
                    move((700, 500))
                self.assertEqual(len(self.points), 2)

    def test_stop_during_stroke_never_reaches_destination(self):
        self.api.GetAsyncKeyState.side_effect = lambda key: 0x8000 if self.now > .1 else 0
        with self.assertRaisesRegex(RuntimeError, "F8"):
            self.move((1570, 700))
        self.assertGreater(len(self.points), 2)
        self.assertNotEqual(self.points[-1], (1570, 700))


class GardenProbeTests(unittest.TestCase):
    def setUp(self):
        self.view = np.random.default_rng(11).integers(0, 256, (512, 512), dtype=np.uint8)

    def test_measures_shift_despite_animation_over_center(self):
        moved = np.roll(self.view, (-27, 44), axis=(0, 1))
        moved[160:340, 160:340] = 255
        dx, dy = displacement(self.view, moved)
        self.assertAlmostEqual(dx, 44, delta=1)
        self.assertAlmostEqual(dy, -27, delta=1)
        stationary = self.view.copy()
        stationary[:40] = 0
        self.assertEqual(displacement(self.view, stationary), (0, 0))

    def test_rejects_frozen_blank_and_localized_matches(self):
        blank = np.zeros_like(self.view)
        self.assertIsNone(displacement(blank, blank))
        self.assertIsNone(displacement(self.view, self.view.copy()))
        blank[:120, :120] = self.view[:120, :120]
        self.assertIsNone(displacement(blank, np.roll(blank, 8, axis=0)))
        self.assertIsNone(displacement(self.view, self.view[:400]))

    def test_no_click_trials_compare_same_point_with_same_delays(self):
        clock = 0
        cursor = origin = (320, 1100)
        center = (1750, 530)
        frames = []

        def sleep(delay):
            nonlocal clock
            clock += delay

        def move(point, seconds):
            nonlocal cursor
            cursor = point
            sleep(seconds)

        def capture():
            frames.append((cursor, round(clock, 2)))
            return np.zeros((400, 400, 3), dtype=np.uint8)

        sheet = trials(move, capture, origin, center, sleep, lambda: clock)
        self.assertEqual(sheet.shape, (1080, 1440, 3))
        self.assertEqual(cursor, origin)
        self.assertEqual(frames, [(center, round(t + delay, 2))
                                  for t in (5, 11, 17.24) for delay in (0, .5, 1.5, 3)])

    def test_observer_pairs_real_cast_events_and_measures_reset(self):
        lines = []
        for spell in ("DOWNPOUR", "FLUTE_ENSEMBLE"):
            lines.extend([f"Selecting spell '{spell}' with pagination if needed...",
                          "Moving mouse naturally to spell casting position at (1750, 530)",
                          "Casting spell with left click...", "Finished post-cast wait"])
        lines.append("Updating plant status at end of gardening run...")
        plot = Mock()
        frame = cv2.cvtColor(self.view, cv2.COLOR_GRAY2RGB)
        plot.frame.side_effect = [frame, np.roll(frame, 17, axis=1), frame, frame]
        output = io.StringIO()
        with redirect_stdout(output):
            watch(("INFO gardening_automation:415 " + line for line in lines), lambda: plot)
        self.assertEqual(plot.frame.call_count, 4)
        self.assertIn("DOWNPOUR post-cast shift", output.getvalue())
        self.assertIn("FLUTE_ENSEMBLE after reset", output.getvalue())
        self.assertIn("FLUTE_ENSEMBLE post-cast shift", output.getvalue())

    def test_observer_ignores_unpaired_events_and_non_gardening_messages(self):
        factory = Mock()
        watch(["INFO gardening_automation:427 Finished post-cast wait",
               "INFO something_else:415 Moving mouse naturally to spell casting position",
               "INFO gardening_automation:87 Updating plant status at end"], factory)
        factory.assert_not_called()

    def test_observer_ignores_old_log_and_waits_for_complete_messages(self):
        with tempfile.TemporaryDirectory() as temp, redirect_stdout(io.StringIO()):
            folder = Path(temp)
            path = folder / datetime.now().strftime("w101_bot_%Y%m%d.log")
            path.write_bytes(b"old\n")

            def write_part(_):
                with path.open("ab") as stream:
                    stream.write(next(parts))

            parts = iter([b"new", b" event\r\n"])
            with patch("tools.garden_probe.time.sleep", side_effect=write_part):
                lines = new_lines(folder)
                self.assertEqual(next(lines).strip(), "new event")
                lines.close()
