"""Replay menu transitions without using the desktop, game or live input."""
import sys
import unittest
from unittest.mock import Mock, call, patch

import numpy as np

from src.launcher_activity import parse_event
from src.utils import garden_exit as leave
from src.utils import garden_targeting as targeting


def screen(*items, scale=1):
    image = np.zeros((240, 1040), np.uint8)
    for name, x, y in items:
        tile = leave.label(name, scale)
        h, w = tile.shape
        image[y-h//2:y-h//2+h, x-w//2:x-w//2+w] = tile
    return image


class ExitControlTests(unittest.TestCase):
    def test_each_screen_requires_its_own_pair_at_the_same_scale(self):
        for scale in (1, .75, .5):
            options = screen(("quit", 170, 81), ("idle", 170+round(260*scale), 81), scale=scale)
            characters = screen(("exit", 250, 178), ("play", 250+round(610*scale), 178), scale=scale)
            self.assertEqual(leave.control(options, "quit"), (170, 81))
            self.assertEqual(leave.control(characters, "exit"), (250, 178))
            self.assertIsNone(leave.control(options, "exit"))
            self.assertIsNone(leave.control(characters, "quit"))

    def test_missing_anchor_wrong_row_or_duplicate_stops(self):
        for extra in ([], [("play", 700, 190)],
                      [("play", 700, 80), ("exit", 310, 80)]):
            frame = screen(("exit", 110, 80), *extra)
            self.assertIsNone(leave.control(frame, "exit"))


class ExitFlowTests(unittest.TestCase):
    def stub(self, patcher):
        self.addCleanup(patcher.stop)
        return patcher.start()

    def setUp(self):
        self.gui, self.windows = Mock(), Mock()
        self.windows.GetAncestor.return_value = self.windows.GetForegroundWindow.return_value = 10
        self.stub(patch.dict(sys.modules, pyautogui=self.gui, win32gui=self.windows))
        self.view = Mock(area=(-1600, 150, 1040, 240))
        self.stub(patch.object(leave, "View", return_value=self.view))
        self.move, self.wait = Mock(), Mock()
        self.stub(patch.object(leave, "guarded_cursor", return_value=((30, 20), self.move, self.wait)))
        self.menu = self.stub(patch.object(leave, "set_gardening"))
        self.clock = self.stub(patch.object(leave, "time"))
        self.pid = self.stub(patch.object(leave.psutil, "pid_exists", return_value=False))
        self.frames = self.stub(patch.object(leave.ImageGrab, "grab"))
        options = screen(("quit", 180, 80), ("idle", 440, 80))
        selection = screen(("exit", 240, 179), ("play", 850, 179))
        self.options = np.repeat(options[:, :, None], 3, axis=2)
        self.selection = np.repeat(selection[:, :, None], 3, axis=2)
        self.client = Mock(pid=99)

    def test_esc_then_quit_then_exit_after_loading(self):
        self.clock.monotonic.return_value = 0
        self.frames.side_effect = [self.options]*3 + [np.zeros_like(self.options)] + [self.selection]*3
        self.pid.side_effect = [True, False]
        leave.exit_after_gardening(self.client)
        self.menu.assert_called_once_with(self.view, False)
        self.assertEqual(self.gui.method_calls, [call.press("esc"), call.click(button="left", _pause=False),
                                                call.click(button="left", _pause=False)])
        self.assertEqual(self.move.call_args_list, [call((-1420, 230)), call((-1360, 329))])
        self.pid.assert_called_with(99)

    def test_changed_control_and_obscured_button_stop_before_click(self):
        self.clock.monotonic.return_value = 0
        self.frames.side_effect = [self.options]*2 + [self.selection]
        with self.assertRaisesRegex(RuntimeError, "changed"):
            leave.exit_after_gardening(self.client)
        self.frames.side_effect = [self.options]*3
        self.windows.WindowFromPoint.return_value = 0
        with self.assertRaisesRegex(RuntimeError, "obscured"):
            leave.exit_after_gardening(self.client)
        self.gui.click.assert_not_called()

    def test_no_exit_click_on_timeout_or_lost_focus(self):
        self.clock.monotonic.side_effect = [0, 1, 2, 3, 4, 50]
        self.frames.return_value = self.options
        with self.assertRaisesRegex(RuntimeError, "verify exit"):
            leave.exit_after_gardening(self.client)
        self.gui.click.assert_called_once()
        self.clock.monotonic.side_effect = None
        self.clock.monotonic.return_value = 0
        self.view.check.side_effect = RuntimeError("lost focus")
        with self.assertRaisesRegex(RuntimeError, "lost focus"):
            leave.exit_after_gardening(self.client)
        self.gui.click.assert_called_once()
        self.pid.assert_not_called()

    def test_warning_is_visible_without_exception_text(self):
        event = parse_event("Garden exit incomplete (RuntimeError): private details")
        self.assertEqual(event.level, "warning")
        self.assertNotIn("private", str(event))

    def test_open_menu_is_reused_and_closed_menu_is_reopened_once(self):
        self.stub(patch.object(targeting, "time"))
        with patch.object(targeting, "garden_menu_open", side_effect=[True, False, True]):
            targeting.set_gardening(self.view, True)
            self.gui.press.assert_not_called()
            targeting.set_gardening(self.view, True)
            self.gui.press.assert_called_once_with("g")
