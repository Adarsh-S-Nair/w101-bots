"""Replay the startup overlay without capturing a desktop or sending input."""
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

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
        self.start(patch.object(shop.time, "sleep"))
        self.click = self.start(patch.object(shop.mouse, "click", side_effect=lambda x, y, guard: guard()))
        self.scan = self.start(patch.object(shop, "shop_header", wraps=shop.shop_header))

    def start(self, stub):
        self.addCleanup(stub.stop)
        return stub.start()

    def test_late_overlay_uses_offset_and_waits_for_two_clear_frames(self):
        empty, opened = (False, None), (True, (2617, 42))
        self.scan.side_effect = [empty, empty, opened, opened, empty, opened, empty, empty]
        self.assertIs(shop.dismiss_crown_shop(Mock(), session=self.session, polls=6), self.frame)
        self.assertEqual(self.click.call_args.args, (-823, 62))
        self.click.assert_called_once()
        self.assertEqual(self.scan.call_count, 8)

    def test_missing_close_or_unreadable_frame_stops_without_input(self):
        self.scan.return_value = (True, None)
        with self.assertRaises(shop.ShopBlocked):
            shop.dismiss_crown_shop(Mock())
        self.frame.capture.return_value = None
        with self.assertRaises(shop.ShopBlocked):
            shop.dismiss_crown_shop(Mock())
        self.click.assert_not_called()

    def test_changed_button_or_window_prevents_mouse_down(self):
        sent = Mock()
        def move(x, y, guard):
            guard()
            sent()
        self.click.side_effect = move
        self.scan.side_effect = [(True, (2617, 42)), (True, (2629, 42))]
        with self.assertRaises(shop.ShopBlocked):
            shop.dismiss_crown_shop(Mock())
        self.observe.side_effect = [("focused", self.frame), ("background", None)]
        self.scan.side_effect = [(True, (2617, 42))]
        with self.assertRaises(shop.ShopBlocked):
            shop.dismiss_crown_shop(Mock())
        sent.assert_not_called()

    def test_stuck_shop_is_never_clicked_twice(self):
        self.scan.return_value = (True, (2617, 42))
        with self.assertRaisesRegex(shop.ShopBlocked, "still open"):
            shop.dismiss_crown_shop(Mock())
        self.click.assert_called_once()

    def test_no_shop_does_nothing(self):
        self.scan.return_value = (False, None)
        self.assertIsNone(shop.dismiss_crown_shop(Mock(), polls=6))
        self.assertEqual(self.scan.call_count, 6)
        self.click.assert_not_called()
