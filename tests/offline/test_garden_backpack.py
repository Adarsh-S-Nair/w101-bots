"""Synthetic Backpack and interrupted harvest checks. No live input."""
import unittest
from unittest.mock import Mock, patch

import numpy as np

from src.automation import garden_backpack as garden
from src.launcher_activity import parse_event
from src.utils import backpack
from src.utils.backpack import Backpack


def book(text):
    frame = np.zeros((1440, 3440, 3), np.uint8)
    refs = backpack._references()
    frame[165:204, 1615:1825] = (255-refs["title"])[:, :, None]
    frame[1165:1230, 1236:1298] = refs["bag"][:, :, None]
    frame[1166:1230, 1126:1186] = refs["quick"]
    x = 1444 - len(text)*15
    for i in range(len(text)):
        frame[1181:1219, x+i*30:x+i*30+28] = (0, 255, 255)
    return frame


class BackpackTests(unittest.TestCase):
    @patch.object(garden, "View")
    @patch.object(garden, "guarded_cursor")
    @patch.object(garden, "_reader")
    @patch.object(garden, "_toggle")
    def test_sale_resume_closes_only_confirmed_panels_once(self, toggle, reader, cursor, view):
        from src.automation.seed_sale import SaleResult
        sale = SaleResult(Backpack(187, 180), Backpack(111, 180), 69)
        self.assertFalse(garden.resume_after_sale(None, SaleResult(sale.before, Backpack(112, 180), 69)))
        view.assert_not_called()
        cursor.return_value = (None, None, Mock())
        frame = reader.return_value
        with patch.object(garden.qs, "screen", side_effect=lambda state: state), \
                patch.object(garden.qs, "sell_disabled", return_value=True) as disabled, \
                patch.object(garden.qs, "quick_bag", return_value=sale.after), \
                patch.object(garden, "read_backpack", return_value=sale.after) as read, \
                patch.object(garden.qs, "back_at_plot", return_value=True):
            frame.side_effect = ["seeds"]*3 + ["book"]*3 + [None, None]
            self.assertTrue(garden.resume_after_sale(None, sale))
            self.assertEqual([c.args[1] for c in toggle.call_args_list], ["esc", "b"])
            toggle.reset_mock()
            disabled.return_value = False
            read.return_value = sale.before
            frame.side_effect = ["seeds", "seeds", "book", "book", None]*3
            self.assertFalse(garden.resume_after_sale(None, sale))
            toggle.assert_not_called()

    @patch.object(backpack, "_text", return_value="187/180")
    def test_over_capacity_and_missing_digits(self, ocr):
        frame = book("187/180")
        bag = backpack.read_backpack(frame)
        self.assertEqual(bag, Backpack(187, 180))
        self.assertEqual(bag.shortfall(69), 76)
        self.assertEqual(bag.shortfall(1), 8)
        for bad in ("87/180", "187/18", "187-180", "187/000", "187/18O"):
            ocr.return_value = bad
            self.assertIsNone(backpack.read_backpack(frame))
        ocr.return_value = "187/180"
        frame[1181:1219, 1339:1367] = 0
        self.assertIsNone(backpack.read_backpack(frame))

    @patch.object(backpack, "_text", return_value="111/180")
    def test_requires_bag_and_backpack_heading(self, ocr):
        frame = book("111/180")
        self.assertEqual(backpack.read_backpack(frame).shortfall(69), 0)
        frame[1165:1230, 1236:1298] = 0
        self.assertIsNone(backpack.read_backpack(frame))
        frame = book("111/180")
        frame[165:204, 1615:1825] = 0
        self.assertIsNone(backpack.read_backpack(frame))
        self.assertIsNone(backpack.read_backpack(frame[::2, ::2]))
        ocr.assert_called_once()

    @patch.object(garden, "_toggle")
    @patch.object(garden, "travel_state", return_value="house")
    def test_two_fresh_readings_and_back_to_farm(self, travel, toggle):
        farm = np.zeros((1440, 3440, 3), np.uint8)
        for value, allowed in (("187/180", False), ("112/180", False), ("111/180", True)):
            page = book(value)
            frame = Mock(side_effect=[farm, page, page, page, page, farm, farm])
            with patch.object(backpack, "_text", side_effect=["110/180", value, value]):
                self.assertEqual(garden._check(frame, Mock(), Mock(), (0, 0), 69), allowed)
            self.assertEqual(toggle.call_count, 2)
            toggle.reset_mock()

    @patch.object(garden, "_toggle")
    @patch.object(garden, "travel_state", return_value="house")
    def test_no_blind_toggle_if_already_open_unreadable_or_not_closed(self, travel, toggle):
        farm = np.zeros((1440, 3440, 3), np.uint8)
        page = book("111/180")
        with self.assertRaisesRegex(RuntimeError, "farm"):
            garden._check(lambda: page, Mock(), Mock(), (0, 0), 69)
        toggle.assert_not_called()
        with self.assertRaisesRegex(RuntimeError, "item count"):
            garden._check(lambda: farm, Mock(), Mock(), (0, 0), 69)
        toggle.assert_called_once()
        toggle.reset_mock()
        with patch.object(backpack, "_text", return_value="111/180"):
            with self.assertRaisesRegex(RuntimeError, "closed"):
                garden._check(Mock(side_effect=[farm]+[page]*11), Mock(), Mock(), (0, 0), 69)
        self.assertEqual(toggle.call_count, 2)

    @patch.object(garden, "garden_menu_open", return_value=False)
    @patch.object(garden, "_check", return_value=False)
    def test_walk_check_never_stages_or_sells_when_short(self, check, menu):
        import sys
        view = Mock(area=(0, 0, 3440, 1440))
        with patch.dict(sys.modules, {"win32gui": Mock()}):
            self.assertFalse(garden.harvest_space(view, Mock(), Mock(), 69, check_only=True, sell=True))
        self.assertEqual(check.call_args.kwargs, {"preview": False, "sell": False})

    def test_report(self):
        low = parse_event("Garden backpack 187/180 required=69")
        self.assertEqual(low.code, "garden.space_low")
        self.assertIn("7 over", low.title)
        self.assertIn("76 items", low.detail)
        paused = parse_event("Error in gardening automation: Insufficient backpack space for Elder seeds. Harvest paused.")
        self.assertEqual(paused.code, "garden.elder_full")
        self.assertIn("Settings → Quick Sell", paused.detail)
        self.assertIn("69 free", parse_event("Garden backpack 111/180 required=69").title)
        self.assertIsNone(parse_event("Garden backpack 111/180 required=69 private"))
