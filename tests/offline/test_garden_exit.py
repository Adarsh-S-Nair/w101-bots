"""Replay menu transitions without using the desktop, game or live input."""
import sys
import unittest
from unittest.mock import Mock, call, patch

import numpy as np

from src.launcher_activity import parse_event
from src import launcher_exit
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
        self.windows.GetCursorPos.return_value = (-1300, 200)
        self.windows.GetAncestor.return_value = self.windows.GetForegroundWindow.return_value = 10
        self.stub(patch.dict(sys.modules, pyautogui=self.gui, win32gui=self.windows))
        self.view = Mock(area=(-1600, 150, 1040, 240))
        self.stub(patch.object(leave, "View", return_value=self.view))
        self.move, self.wait = Mock(), Mock()
        self.stub(patch.object(leave, "guarded_cursor", return_value=((30, 20), self.move, self.wait)))
        self.menu = self.stub(patch.object(leave, "set_gardening"))
        self.menu_open = self.stub(patch.object(launcher_exit, "garden_menu_open", return_value=False))
        self.clock = self.stub(patch.object(launcher_exit, "time"))
        self.pid = self.stub(patch.object(launcher_exit.psutil, "pid_exists", return_value=False))
        self.frames = self.stub(patch.object(leave.ImageGrab, "grab"))
        options = screen(("quit", 180, 80), ("idle", 440, 80))
        selection = screen(("exit", 240, 179), ("play", 850, 179))
        self.options = np.repeat(options[:, :, None], 3, axis=2)
        self.selection = np.repeat(selection[:, :, None], 3, axis=2)
        self.client = Mock(pid=99)
        self.view.session = self.client
        self.view.move, self.view.wait = self.move, self.wait
        self.stub(patch.object(launcher_exit, "detect_game", return_value=self.client))
        self.stub(patch.object(launcher_exit, "_press"))
        self.stub(patch.object(launcher_exit, "_confirmed_balances", return_value=(Mock(), None)))
        self.stub(patch.object(launcher_exit, "BOOK", Mock(locate=Mock(return_value=None))))
        self.stub(patch.object(launcher_exit, "hud_energy", return_value=0))
        self.save = Mock()

    def run_exit(self):
        launcher_exit.save_and_exit(self.view, self.save, Mock())

    def test_esc_then_quit_then_exit_after_loading(self):
        self.clock.monotonic.return_value = 0
        self.frames.side_effect = [np.zeros_like(self.options)] + [self.options]*3 + [np.zeros_like(self.options)] + [self.selection]*3
        self.pid.side_effect = [True, False]
        leave.close_gardening_menu(self.client)
        self.menu.assert_called_once_with(self.view, False, wait=self.wait)
        self.run_exit()
        self.save.assert_called_once()
        self.menu_open.assert_called_once_with(self.client, self.view.area)
        self.assertEqual(self.gui.method_calls, [call.press("esc"), call.click(button="left", _pause=False),
                                                call.click(button="left", _pause=False)])
        self.assertEqual(self.move.call_args_list, [call((-1420, 230)), call((-1360, 329))])
        self.pid.assert_called_with(99)

    def test_unexpected_character_selection_leaves_client_open(self):
        self.clock.monotonic.return_value = 0
        self.frames.return_value = self.selection
        with self.assertRaisesRegex(RuntimeError, "character selection"):
            self.run_exit()
        self.gui.press.assert_not_called()
        self.gui.click.assert_not_called()
        self.pid.assert_not_called()

    def test_other_monitor_enters_at_verified_control_without_gliding_over_windows(self):
        self.clock.monotonic.return_value = 0
        self.windows.GetCursorPos.return_value = (0, -169)
        self.frames.return_value = self.options
        launcher_exit._click_control(self.view, "quit", 8)
        self.move.assert_called_once_with((-1420, 230), seconds=0)
        self.gui.click.assert_called_once_with(button="left", _pause=False)

    def test_changed_control_and_obscured_button_stop_before_click(self):
        self.clock.monotonic.return_value = 0
        self.frames.side_effect = [self.options]*3 + [self.selection]
        with self.assertRaisesRegex(RuntimeError, "changed"):
            self.run_exit()
        self.frames.side_effect = [self.options]*4
        self.windows.WindowFromPoint.return_value = 0
        with self.assertRaisesRegex(RuntimeError, "obscured"):
            self.run_exit()
        self.gui.click.assert_not_called()

    def test_no_exit_click_on_timeout_or_lost_focus(self):
        self.clock.monotonic.side_effect = [0, 1, 2, 3, 4, 50]
        self.frames.return_value = self.options
        with self.assertRaisesRegex(RuntimeError, "verify exit"):
            self.run_exit()
        self.gui.click.assert_called_once()
        self.clock.monotonic.side_effect = None
        self.clock.monotonic.return_value = 0
        self.view.check.side_effect = RuntimeError("lost focus")
        with self.assertRaisesRegex(RuntimeError, "lost focus"):
            self.run_exit()
        self.gui.click.assert_called_once()
        self.pid.assert_not_called()

    def test_warning_is_visible_without_exception_text(self):
        event = parse_event("Garden exit incomplete (RuntimeError): private details")
        self.assertEqual(event.level, "warning")
        self.assertNotIn("private", str(event))

    def test_reappearing_menu_blocks_escape_without_another_g(self):
        self.menu_open.return_value = True
        with self.assertRaisesRegex(RuntimeError, "still open"):
            self.run_exit()
        self.menu.assert_not_called()
        self.gui.press.assert_not_called()

    def test_close_toggles_only_once_and_waits_through_lag(self):
        with patch.object(targeting, "garden_menu_open", side_effect=[True, True, True, False, False]):
            targeting.set_gardening(self.view, False, wait=self.wait)
            targeting.set_gardening(self.view, False, wait=self.wait)
        self.gui.press.assert_called_once_with("g")
        self.assertEqual(self.wait.call_args_list, [call(0), call(.2), call(.2), call(.35)])

    def test_stuck_menu_and_interrupted_input_never_repeat_toggle(self):
        with patch.object(targeting, "garden_menu_open", return_value=True):
            with self.assertRaisesRegex(RuntimeError, "closed"):
                targeting.set_gardening(self.view, False, wait=self.wait)
            self.wait.side_effect = RuntimeError("interrupted")
            with self.assertRaisesRegex(RuntimeError, "interrupted"):
                targeting.set_gardening(self.view, False, wait=self.wait)
        self.gui.press.assert_called_once_with("g")

    def test_open_menu_is_reused_and_closed_menu_is_reopened_once(self):
        self.stub(patch.object(targeting, "time"))
        with patch.object(targeting, "garden_menu_open", side_effect=[True, False, True]):
            targeting.set_gardening(self.view, True)
            self.gui.press.assert_not_called()
            targeting.set_gardening(self.view, True)
            self.gui.press.assert_called_once_with("g")
