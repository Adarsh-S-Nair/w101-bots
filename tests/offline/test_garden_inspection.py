import unittest
from unittest.mock import Mock, patch

import cv2 as cv
import numpy as np

from src.automation.garden_inspection import _inspect, _read, seed_count
from src.garden_aim import bare_soil
from src.launcher_activity import parse_event
from src.utils.garden_spell_menu import SEEDS_TAB, control, icon


class GardenInspectionTests(unittest.TestCase):
    def setUp(self):
        self.frame = np.zeros((1440, 3440, 3), np.uint8)

    def place(self, name, x, y):
        ref = icon(name, 1)
        h, w = ref.shape
        self.frame[y:y+h, x:x+w] = ref[:, :, None]

    def test_visible_soil_and_matching_house_total_both_required(self):
        self.place("utility_gardening_menu", 699, 1108)
        bed = self.frame[120:1080, 573:-573]
        bed[:] = (35, 90, 170)
        cv.ellipse(bed, (1140, 440), (575, 185), 0, 0, 360, (55, 85, 110), -1)
        self.assertTrue(bare_soil(bed))
        with patch("src.automation.garden_inspection._text", return_value="155/250"):
            self.assertTrue(_read(self.frame, 155)[0])
            self.assertFalse(_read(self.frame, 154)[0])
            cv.circle(bed, (920, 425), 30, (0, 200, 0), -1)
            self.assertFalse(_read(self.frame, 155)[0])
        diagnostics = {}
        self.assertFalse(bare_soil(bed, diagnostics=diagnostics))
        self.assertGreater(diagnostics["largest_gap"], diagnostics["gap_limit"])
        self.assertFalse(bare_soil(np.zeros_like(bed)))

    def test_tab_requires_anchors_and_cannot_select_a_seed(self):
        self.place(SEEDS_TAB, 184, 1112)
        def bar():
            return cv.cvtColor(self.frame[960:], cv.COLOR_BGR2GRAY)
        self.assertIsNone(control(bar(), SEEDS_TAB))
        self.place("utility_gardening_menu", 699, 1108)
        self.assertEqual(control(bar(), SEEDS_TAB), (219, 182))
        with self.assertRaises(ValueError):
            control(bar(), "couch_potatoes_gardening_menu")

    @patch("src.automation.garden_inspection._text", return_value="68")
    def test_read_only_digits_under_the_potato_icon(self, ocr):
        self.place("couch_potatoes_gardening_menu", 60+119*3, 1237)
        for x in (110, 129):
            self.frame[1301:1324, x:x+16] = (0, 255, 255)
        self.assertIsNone(seed_count(self.frame))
        ocr.assert_not_called()
        self.frame[1296:1328, 437:508] = self.frame[1296:1328, 80:151]
        self.assertEqual(seed_count(self.frame), 68)
        ocr.return_value = "6"
        self.assertIsNone(seed_count(self.frame))

    @patch("src.automation.garden_inspection.seed_count")
    @patch("src.automation.garden_inspection._read")
    def test_wait_for_stable_data_and_click_only_the_tab_once(self, read, seeds):
        menu = Mock()
        good = (True, "155/250", 261)
        unsettled = (False, "155/250", 261)
        read.side_effect = [None, unsettled, unsettled] + [good] * 7
        seeds.side_effect = [None] * 5 + [68, None, 69, 69]
        self.assertEqual(_inspect(Mock(), menu, 155), (True, 69, 261))
        menu.select.assert_called_once_with(SEEDS_TAB)

    @patch("src.automation.garden_inspection.seed_count", return_value=69)
    @patch("src.automation.garden_inspection._read")
    def test_already_visible_stack_requires_no_click_even_while_soil_settles(self, read, seeds):
        menu = Mock()
        unclear = (False, "155/250", 261)
        good = (True, "155/250", 261)
        read.side_effect = [unclear, unclear, good, unclear, good, good]
        self.assertEqual(_inspect(Mock(), menu, 155), (True, 69, 261))
        self.assertEqual(read.call_count, 6)
        read.side_effect = None
        read.return_value = unclear
        self.assertEqual(_inspect(Mock(), menu, 155), (False, 69, 261))
        menu.select.assert_not_called()

    @patch("src.automation.garden_inspection.seed_count", return_value=None)
    @patch("src.automation.garden_inspection._read")
    def test_uncertain_readings_do_not_authorize_a_click_or_invent_a_count(self, read, seeds):
        for result in (None, (False, "156/250", 261)):
            menu = Mock()
            read.return_value = result
            self.assertFalse(_inspect(Mock(), menu, 155)[0])
            menu.select.assert_not_called()
        read.return_value = (True, "155/250", 261)
        seeds.return_value = None
        self.assertEqual(_inspect(Mock(), menu, 155), (True, None, 261))
        menu.select.assert_called_once_with(SEEDS_TAB)
        menu.reset_mock()
        seeds.side_effect = [None, None] + [69]*10
        read.side_effect = [read.return_value]*2 + [(False, "156/250", 261)]*10
        self.assertEqual(_inspect(Mock(), menu, 155), (False, 69, 261))
        menu.select.assert_called_once_with(SEEDS_TAB)

    def test_short_or_missing_values_are_warnings(self):
        for seeds, energy in [(68, 261), (None, 261), (69, None), (69, 137)]:
            event = parse_event(f"Garden inspection empty=True seeds={seeds} target=69 energy={energy} cost=138")
            self.assertEqual(event.level, "warning")
            self.assertIn("Planting is disabled", event.detail)
