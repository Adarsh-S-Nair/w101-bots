"""Simulated desktop only. Test the same path used by non-garden workers."""
import unittest
from unittest.mock import Mock, patch

from src.utils import mouse


class MouseTests(unittest.TestCase):
    def setUp(self):
        self.now = 0.
        self.points = [(40, 180)]
        self.gui = Mock()
        self.gui.position.side_effect = lambda: self.points[-1]
        self.gui.moveTo.side_effect = lambda x, y, **kw: self.points.append((x, y))
        self.api, self.win = Mock(), Mock()
        self.api.GetAsyncKeyState.return_value = 0
        self.api.GetSystemMetrics.side_effect = [0, 0, 2000, 1000]
        self.win.GetForegroundWindow.return_value = 7
        for stub in (patch.dict("sys.modules", win32api=self.api, win32con=Mock(), win32gui=self.win),
                     patch.object(mouse, "sys", Mock(platform="win32", version_info=(3, 11))),
                     patch.object(mouse, "time")):
            stub.start()
            self.addCleanup(stub.stop)
        mouse.time.perf_counter.side_effect = lambda: self.now
        mouse.time.sleep.side_effect = self.advance

    def advance(self, seconds):
        self.now += seconds

    def test_curve_then_verified_single_click(self):
        guard = Mock(side_effect=lambda: self.assertEqual(self.points[-1], (1640, 180)))
        mouse.click(1640, 180, gui=self.gui, guard=guard)
        guard.assert_called_once()
        self.assertGreater(len(self.points), 45)
        self.assertAlmostEqual(self.now, mouse.stroke_duration(1600)+.035)
        self.assertLess(self.now, .30)
        self.assertGreater(max(abs(y-180) for _, y in self.points), 70)
        self.assertTrue(all(c.kwargs == {"_pause": False} for c in self.gui.moveTo.call_args_list))
        self.gui.click.assert_called_once_with(1640, 180)

    def test_fast_quiz_click_halves_glide_and_skips_backend_pause(self):
        guard = Mock(side_effect=lambda: self.assertEqual(self.points[-1], (1640, 180)))
        mouse.click(1640, 180, gui=self.gui, guard=guard, speed=2, delay=0, pause_after=False)
        guard.assert_called_once()
        self.assertAlmostEqual(self.now, mouse.stroke_duration(1600) / 2)
        self.assertGreater(len(self.points), 20)
        self.assertGreater(max(abs(y-180) for _, y in self.points), 20)
        self.gui.click.assert_called_once_with(1640, 180, _pause=False)

    def test_fast_quiz_click_still_requires_successful_guard(self):
        with self.assertRaisesRegex(RuntimeError, "changed"):
            mouse.click(120, 140, gui=self.gui, guard=Mock(side_effect=RuntimeError("changed")),
                        speed=2, delay=0, pause_after=False)
        self.gui.click.assert_not_called()

    def test_variable_bends_keep_the_same_destination(self):
        paths = []
        for direction in (-1, 1):
            points = []
            with patch.object(mouse.random, "choice", return_value=direction):
                mouse.glide((10, 200), (850, 200), (0, 0, 1000, 400), points.append,
                            self.advance, clock=lambda: self.now)
            paths.append(points)
        self.assertLess(min(y for _, y in paths[0]), 165)
        self.assertGreater(max(y for _, y in paths[1]), 235)
        self.assertEqual(paths[0][-1], paths[1][-1])

    def test_edge_stroke_curves_inward_and_keeps_exact_destination(self):
        points = []
        with patch.object(mouse.random, "choice", return_value=-1):
            mouse.glide((10, 0), (950, 0), (0, 0, 960, 160), points.append,
                        self.advance, clock=lambda: self.now)
        self.assertTrue(all(0 <= x < 960 and 0 <= y < 160 for x, y in points))
        self.assertGreater(max(y for _, y in points), 40)
        self.assertEqual(points[-1], (950, 0))
        self.assertEqual(mouse.stroke_duration(4000), .30)

    def test_focus_change_during_approach_cancels_click(self):
        self.win.GetForegroundWindow.side_effect = lambda: 7 if self.now < .1 else 8
        with self.assertRaisesRegex(RuntimeError, "Window changed"):
            mouse.click(1400, 600, gui=self.gui)
        self.assertNotEqual(self.points[-1], (1400, 600))
        self.gui.click.assert_not_called()

    def test_stale_position_after_move_is_rechecked_without_resending(self):
        def position():
            if len(self.points) == 2:
                self.gui.position.side_effect = lambda: self.points[-1]
                return self.points[0]
            return self.points[-1]

        self.gui.position.side_effect = position
        mouse.click(120, 140, gui=self.gui)
        self.assertNotEqual(self.points[1], self.points[2])
        self.gui.click.assert_called_once_with(120, 140)

    def test_stalled_move_or_unexpected_position_never_clicks(self):
        self.api.GetSystemMetrics.side_effect = [0, 0, 2000, 1000] * 2
        for position in ((40, 180), (919, 919)):
            with self.subTest(position=position):
                self.points[:] = [(40, 180)]
                self.gui.moveTo.side_effect = lambda *a, **kw: self.points.append(position)
                with self.assertRaisesRegex(RuntimeError, "Pointer moved"):
                    mouse.click(120, 140, gui=self.gui)
                self.assertEqual(len(self.points), 2)
                self.gui.click.assert_not_called()

    def test_pointer_interference_during_click_delay_cancels_click(self):
        with self.assertRaisesRegex(RuntimeError, "Pointer moved"):
            mouse.click(120, 140, gui=self.gui, guard=lambda: self.points.append((99, 99)))
        self.gui.click.assert_not_called()

    def test_text_selection_at_current_point_does_not_nudge_cursor(self):
        mouse.click(40, 180, triple=True, gui=self.gui)
        self.gui.moveTo.assert_not_called()
        self.gui.tripleClick.assert_called_once_with()
        self.gui.click.assert_not_called()
