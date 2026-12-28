"""Replay the startup overlay without capturing a desktop or sending input."""
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, call, patch

import numpy as np

from src.utils import crown_shop as shop
from src.utils.game_session import GameSession


def header(scale=1, *, title=True, close=True):
    pixels = np.zeros((int(144*scale), int(3440*scale), 3), np.uint8)
    for name, x, y, present in (("crown_shop", 852, 14, title), ("close_crown_shop", 2587, 15, close)):
        if present:
            icon = shop._icon(name, scale)
            left, top = round(x*scale), round(y*scale)
            pixels[top:top+icon.shape[0], left:left+icon.shape[1]] = icon
    return pixels


class CrownShopTests(unittest.TestCase):
    def test_header_on_calibrated_and_scaled_views(self):
        self.assertEqual(shop.shop_header(header()), (True, (2617, 42)))
        self.assertEqual(shop.shop_header(header(.75)), (True, (1963, 31)))
        self.assertEqual(shop.shop_header(header(title=False)), (False, None))
        self.assertEqual(shop.shop_header(header(close=False)), (True, None))

    def setUp(self):
        self.session = GameSession("client", 42)
        self.frame = SimpleNamespace(window=100, session=self.session, width=3440, height=1440,
                                     area=(-3440, 20, 3440, 1440), current=Mock(return_value=True),
                                     capture=Mock())
        self.observe = self.start(patch.object(shop, "observe_window", return_value=("focused", self.frame)))
        self.api, self.win, self.gui = Mock(), Mock(), Mock()
        self.win.WindowFromPoint.return_value = self.frame.window
        self.api.GetSystemMetrics.return_value = 0
        flags = SimpleNamespace(MOUSEEVENTF_LEFTDOWN=2, MOUSEEVENTF_LEFTUP=4, SM_SWAPBUTTON=23)
        self.start(patch.dict("sys.modules", win32api=self.api, win32gui=self.win,
                              win32con=flags, pyautogui=self.gui))
        self.sleep = self.start(patch.object(shop.time, "sleep"))
        self.move = self.start(patch.object(shop.mouse, "move_to"))
        self.options = self.start(patch.object(shop, "_options_visible", return_value=False))
        self.scan = self.start(patch.object(shop, "shop_header", wraps=shop.shop_header))

    def start(self, stub):
        self.addCleanup(stub.stop)
        return stub.start()

    def test_late_overlay_uses_offset_and_waits_for_two_clear_frames(self):
        empty, opened = (False, None), (True, (2617, 42))
        self.scan.side_effect = [empty, empty, opened, opened, empty, opened, empty, empty]
        self.assertIs(shop.dismiss_crown_shop(Mock(), session=self.session, polls=6), self.frame)
        self.move.assert_called_once_with(-823, 62)
        self.win.WindowFromPoint.assert_called_once_with((-823, 62))
        self.assertEqual(self.api.mouse_event.call_args_list, [call(2, 0, 0), call(4, 0, 0)])
        self.gui.press.assert_not_called()
        self.assertEqual(self.scan.call_count, 8)

    def test_missing_close_or_unreadable_frame_stops_without_input(self):
        self.scan.return_value = (True, None)
        with self.assertRaises(shop.ShopBlocked):
            shop.dismiss_crown_shop(Mock())
        self.frame.capture.return_value = None
        with self.assertRaises(shop.ShopBlocked):
            shop.dismiss_crown_shop(Mock())
        self.move.assert_not_called()
        self.api.mouse_event.assert_not_called()

    def test_changed_button_or_window_prevents_mouse_down(self):
        self.scan.side_effect = [(True, (2617, 42))] + [(True, (2629, 42))]*6
        with self.assertRaises(shop.ShopBlocked):
            shop.dismiss_crown_shop(Mock())
        self.observe.side_effect = [("focused", self.frame), ("background", None)]
        self.scan.side_effect = [(True, (2617, 42))]
        with self.assertRaises(shop.ShopBlocked):
            shop.dismiss_crown_shop(Mock())
        self.api.mouse_event.assert_not_called()
        self.gui.press.assert_not_called()

    def test_hover_animation_recovers_before_one_click(self):
        opened = (True, (2617, 42))
        self.scan.side_effect = [opened, (True, None), (True, (2629, 42)), opened,
                                 (False, None), (False, None)]
        self.assertIs(shop.dismiss_crown_shop(Mock()), self.frame)
        self.move.assert_called_once_with(-823, 62)
        self.assertEqual(self.api.mouse_event.call_args_list, [call(2, 0, 0), call(4, 0, 0)])
        self.gui.press.assert_not_called()

    def test_hover_hides_x_until_pointer_leaves_header_button(self):
        opened, hovered, closed = header(), header(close=False), header(title=False, close=False)
        def capture(_):
            if self.gui.press.called:
                return closed
            return hovered if self.move.call_count == 1 else opened
        self.frame.capture.side_effect = capture
        self.assertIs(shop.dismiss_crown_shop(Mock(), session=self.session), self.frame)
        self.assertEqual(self.move.call_args_list, [call(-823, 62), call(-923, 62)])
        self.api.mouse_event.assert_not_called()
        self.gui.press.assert_called_once_with("esc")

    def test_hover_shift_uses_escape_only_after_original_x_returns(self):
        opened = (True, (2617, 42))
        self.scan.side_effect = [opened] + [(True, (2629, 42))]*5 + [opened] + [(False, None)]*2
        self.assertIs(shop.dismiss_crown_shop(Mock()), self.frame)
        self.api.mouse_event.assert_not_called()
        self.gui.press.assert_called_once_with("esc")

    def test_off_hover_recovery_requires_original_close_button(self):
        for final in [(True, None), (False, None), (True, (2629, 42))]:
            with self.subTest(final=final):
                self.scan.side_effect = [(True, (2617, 42))] + [(True, None)]*5 + [final]
                with self.assertRaisesRegex(shop.ShopBlocked, "button changed"):
                    shop.dismiss_crown_shop(Mock())
                self.api.mouse_event.assert_not_called()
                self.gui.press.assert_not_called()

    def test_focus_loss_during_hover_retry_blocks_input(self):
        self.scan.side_effect = [(True, (2617, 42)), (True, None), (True, (2617, 42))]
        self.frame.current.side_effect = [True, False]
        with self.assertRaisesRegex(shop.ShopBlocked, "window unavailable"):
            shop.dismiss_crown_shop(Mock())
        self.api.mouse_event.assert_not_called()
        self.gui.press.assert_not_called()

    def test_covered_button_blocks_input(self):
        self.scan.return_value = (True, (2617, 42))
        self.win.WindowFromPoint.return_value = 101
        with self.assertRaises(shop.ShopBlocked):
            shop.dismiss_crown_shop(Mock())
        self.api.mouse_event.assert_not_called()
        self.gui.press.assert_not_called()

    def test_interruption_during_hold_always_releases(self):
        self.scan.return_value = (True, (2617, 42))
        events = []
        self.api.mouse_event.side_effect = lambda flag, *_: events.append(flag)
        def interrupt(delay):
            if events:
                events.append(delay)
                raise RuntimeError("stopped")
        self.sleep.side_effect = interrupt
        with self.assertRaisesRegex(RuntimeError, "stopped"):
            shop.dismiss_crown_shop(Mock())
        self.assertEqual(events, [2, .09, 4])
        self.gui.press.assert_not_called()

    def test_missed_click_uses_escape_once_unless_options_confirmed(self):
        for options, presses in [([False], 1), ([True, True, False], 2)]:
            with self.subTest(presses=presses):
                self.api.mouse_event.reset_mock()
                self.gui.reset_mock()
                self.options.side_effect = options
                self.scan.side_effect = lambda _: ((False, None) if self.gui.press.called
                                                   else (True, (2617, 42)))
                self.assertIs(shop.dismiss_crown_shop(Mock()), self.frame)
                self.assertEqual(self.api.mouse_event.call_args_list, [call(2, 0, 0), call(4, 0, 0)])
                self.assertEqual(self.gui.method_calls, [call.press("esc")] * presses)

    def test_changed_target_during_wait_blocks_escape(self):
        self.scan.side_effect = [(True, (2617, 42))]*2 + [(True, None)]*16
        with self.assertRaisesRegex(shop.ShopBlocked, "button changed"):
            shop.dismiss_crown_shop(Mock())
        self.gui.press.assert_not_called()

    def test_unstable_options_blocks_second_escape(self):
        self.scan.side_effect = lambda _: ((False, None) if self.gui.press.called
                                           else (True, (2617, 42)))
        self.options.side_effect = [True, False]
        with self.assertRaisesRegex(shop.ShopBlocked, "screen changed"):
            shop.dismiss_crown_shop(Mock())
        self.gui.press.assert_called_once_with("esc")

    def test_stuck_shop_is_never_clicked_twice(self):
        self.scan.return_value = (True, (2617, 42))
        with self.assertRaisesRegex(shop.ShopBlocked, "still open"):
            shop.dismiss_crown_shop(Mock())
        self.assertEqual(self.api.mouse_event.call_args_list, [call(2, 0, 0), call(4, 0, 0)])
        self.gui.press.assert_called_once_with("esc")

    def test_no_shop_does_nothing(self):
        self.scan.return_value = (False, None)
        self.assertIsNone(shop.dismiss_crown_shop(Mock(), polls=6))
        self.assertEqual(self.scan.call_count, 6)
        self.move.assert_not_called()
        self.gui.press.assert_not_called()
