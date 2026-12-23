import unittest
from unittest.mock import Mock, call, patch

import cv2 as cv
import numpy as np

from src.automation import garden_plant_all as planting
from src.garden_status import PlantReading
from src.launcher_activity import parse_event
from src.utils.garden_spell_menu import PLANT_ALL, SEEDS_TAB, UTILITY_TAB, control, icon


QUESTION = "PLANT ALL - COUCH POTATOES\r\nAre you sure you want to plant 68 seeds?"


class PlantAllTests(unittest.TestCase):
    def setUp(self):
        self.frame = np.zeros((1440, 3440, 3), np.uint8)
        self.menu = Mock()
        self.menu.view.area = (-3440, 25, 3440, 1440)

    def bed(self):
        view = self.frame[120:1080, 573:-573]
        view[:] = (35, 90, 170)
        cv.ellipse(view, (1067, 424), (575, 185), 0, 0, 360, (55, 85, 110), -1)

    def bulb(self, x):
        cv.ellipse(self.frame, (x, 540), (23, 20), 0, 0, 360, (0, 140, 60), -1)

    def test_find_single_bulb_on_bed_only(self):
        self.bulb(1720)
        self.assertIsNone(planting.sprout(self.frame))
        self.bed()
        self.assertIsNone(planting.sprout(self.frame))
        self.bulb(1720)
        self.assertEqual(planting.sprout(self.frame), (1720, 540))
        self.bulb(1590)
        self.assertIsNone(planting.sprout(self.frame))

    def test_plant_all_requires_opt_in_and_tabs_and_spell_row(self):
        bar = np.zeros((480, 3440), np.uint8)

        def place(name, x, y):
            art = icon(name, 1)
            h, w = art.shape
            bar[y:y+h, x:x+w] = art

        place(PLANT_ALL, 288, 10)
        place(UTILITY_TAB, 699, 148)
        place(SEEDS_TAB, 184, 152)
        self.assertEqual(control(bar, UTILITY_TAB, planting=True), (733, 182))
        self.assertIsNone(control(bar, PLANT_ALL, planting=True))
        place(PLANT_ALL, 288, 266)
        with self.assertRaises(ValueError):
            control(bar, PLANT_ALL)
        self.assertEqual(control(bar, PLANT_ALL, planting=True), (341, 319))
        bar[148:222, 699:770] = 0
        self.assertIsNone(control(bar, PLANT_ALL, planting=True))

    def test_planting_quantity_must_be_explicit(self):
        self.assertTrue(planting.matches_question(QUESTION, 68))
        self.assertTrue(planting.matches_question(QUESTION.replace(" - ", "–"), 68))
        self.assertFalse(planting.matches_question(QUESTION, 67))
        for text in (QUESTION.replace("COUCH POTATOES", "KING PARSLEY"), QUESTION.replace("68", "168"),
                     QUESTION.replace("plant 68", "sell 68"), QUESTION + " for 136 Crowns?",
                     "Are you sure you want to plant 68 seeds?", "Plant 68 seeds?",
                     "Plant 68 seeds for 138 energy?", "Plant 68 seeds for 136 Crowns?",
                     "Plant 68 Evil Magma Peas?", "Plant seeds for 68 energy?",
                     "Plant 68 seeds of King Parsley?", "Cannot plant 68 seeds.",
                     "Plant 68 seeds for ??? energy?"):
            self.assertFalse(planting.matches_question(text, 68), text)

    @patch.object(planting, "open_plot")
    @patch.object(planting, "_number")
    @patch.object(planting, "house_items")
    @patch.object(planting, "seed_count")
    def test_bad_preflight_never_arms_spell(self, seeds, items, energy, opened):
        opened.return_value = Mock(return_value=self.frame), self.menu, 69
        for state in [(69, "156/250", 259), (68, "155/250", 259), (68, "156/223", 200),
                      (68, "156/250", 135), (None, None, None), (68, "224/250", 200)]:
            seeds.return_value, items.return_value, energy.return_value = state
            self.assertFalse(planting.plant_remaining(None, 155))
        self.menu.select.assert_not_called()

    @patch.object(planting, "_number", return_value=259)
    @patch.object(planting, "house_items", return_value="156/250")
    @patch.object(planting, "seed_count", side_effect=[None, None, None, 68, 69, 68, 68])
    def test_slow_seeds_tab_is_clicked_once(self, seeds, items, energy):
        self.assertEqual(planting._preflight(Mock(return_value=self.frame), self.menu, 155, 68), "156/250")
        self.menu.select.assert_called_once_with(SEEDS_TAB)
        self.assertEqual(seeds.call_count, 7)

    @patch.object(planting, "read_plant", return_value=None)
    def test_no_tooltip_no_cast(self, read):
        self.bed()
        self.bulb(1720)
        self.assertIsNone(planting._target(Mock(return_value=self.frame), self.menu, "156/250", 68))
        self.menu.select.assert_called_once_with(UTILITY_TAB)

    @patch.object(planting, "_click")
    @patch.object(planting, "read_plant", return_value=Mock(stage="Seedling", condition=None))
    @patch.object(planting, "_number", return_value=259)
    @patch.object(planting, "house_items", return_value="156/250")
    def test_focus_loss_after_arming_never_clicks(self, items, energy, read, click):
        self.bed()
        self.bulb(1720)
        capture = Mock(side_effect=[self.frame] * 3 + [RuntimeError("lost focus")])
        with self.assertRaisesRegex(RuntimeError, "lost focus"):
            planting._target(capture, self.menu, "156/250", 68)
        self.assertEqual(self.menu.select.call_args_list, [call(UTILITY_TAB), call(PLANT_ALL)])
        click.assert_not_called()

    @patch.object(planting, "_click")
    @patch.object(planting, "locate", return_value=(432, 206))
    @patch.object(planting, "_text", return_value=QUESTION)
    def test_prompt_changes_or_disappears(self, ocr, locate, click):
        fresh = self.frame.copy()
        fresh[707, 1580] = 255
        self.assertFalse(planting._confirm(Mock(side_effect=[self.frame, fresh]), self.menu, 68))
        self.menu.move.assert_called_once_with((-1708, 881), .25)
        locate.return_value = (432, 230)  # Crowns confirmation
        self.assertFalse(planting._confirm(Mock(return_value=self.frame), self.menu, 68))
        self.assertEqual(self.menu.move.call_count, 1)
        locate.return_value = None
        self.assertFalse(planting._confirm(Mock(return_value=self.frame), self.menu, 68))
        click.assert_not_called()

    @patch.object(planting, "_click")
    @patch.object(planting, "open_plot")
    @patch.object(planting, "read_plant", return_value=Mock(stage="Seedling", condition=None))
    @patch.object(planting, "_number", return_value=259)
    @patch.object(planting, "seed_count", return_value=68)
    @patch.object(planting, "house_items")
    @patch.object(planting, "locate", return_value=(432, 206))
    @patch.object(planting, "_text", side_effect=[QUESTION, "YES"])
    def test_one_cast_one_yes_then_wait_through_lag(self, ocr, locate, items, seeds, energy, read, opened, click):
        self.bed()
        self.bulb(1720)
        self.frame[838:875, 1636:1828] = (10, 20, 150)
        opened.return_value = Mock(return_value=self.frame), self.menu, 69
        items.side_effect = ["156/250"] * 15 + ["224/250", "220/250", "224/250", "224/250"]
        planted = planting.plant_remaining(None, 155)
        self.assertEqual(planted.first, (-1720, 565))
        opened.assert_called_once_with(None, 155, planting=True)
        self.assertEqual(items.call_count, 19)
        self.assertEqual(self.menu.select.call_args_list, [call(UTILITY_TAB), call(PLANT_ALL)])
        self.assertEqual(click.call_args_list, [call(self.menu, (-1720, 565)), call(self.menu, (-1708, 881))])

    @patch.object(planting, "_click")
    @patch.object(planting, "read_plant")
    def test_scan_waits_for_new_sprouts_and_reads_real_zero_without_clicks(self, read, click):
        self.bed()
        self.bulb(1720)
        first_only = self.frame.copy()
        self.bulb(1590)
        self.bulb(1860)
        cv.line(self.frame, (1590, 540), (1720, 540), (0, 140, 60), 4)
        capture = Mock(side_effect=[first_only] + [self.frame] * 4)
        planted = planting.PlantedBed(capture, self.menu, (-1720, 565))
        full = PlantReading(3, "Seedling", progress=0, likes=("This house",))
        read.side_effect = [PlantReading(1, "Seedling"), PlantReading(2, "Mature", progress=59), full]
        self.assertEqual(planted.read_seedling(Mock()), full)
        self.assertEqual(planted.attempts, 2)
        self.assertEqual(self.menu.move.call_args_list[1::2], [call((-1850, 565), .08), call((-1580, 565), .08)])
        click.assert_not_called()
        self.menu.select.assert_not_called()

    @patch.object(planting, "read_plant")
    def test_no_stage_assumed_and_no_progress_invented(self, read):
        self.bed()
        self.bulb(1720)
        planted = planting.PlantedBed(Mock(return_value=self.frame), self.menu, (-1720, 565))
        self.assertIsNone(planted.read_seedling(Mock()))
        read.assert_not_called()
        self.bulb(1590)
        read.return_value = PlantReading(1, "Young", progress=6)
        self.assertIsNone(planted.read_seedling(Mock()))
        read.return_value = PlantReading(2, "Seedling")
        self.assertEqual(planted.read_seedling(Mock()), read.return_value)

    @patch.object(planting, "house_items", return_value="223/250")
    def test_partial_result_never_retries(self, items):
        self.assertFalse(planting._verify(Mock(return_value=self.frame), self.menu, "156/250", 68))
        self.menu.select.assert_not_called()
        self.menu.move.assert_not_called()

    def test_widget_reports_specific_reason_or_verified_count(self):
        for line in ("Plant All check stopped items=156/250 seeds=None energy=259 expected=156 remaining=68 cost=136",
                     "Plant All stopped question", "Plant All stopped tooltip",
                     "Plant All unconfirmed items=223/250 expected=224/250"):
            event = parse_event(line)
            self.assertEqual((event.level, event.code), ("warning", "garden.plant_all"))
            self.assertTrue(event.detail)
        event = parse_event("Plant All verified items=224/250 planted=68")
        self.assertEqual((event.level, event.code), ("success", "garden.plant_all"))
        self.assertIn("224/250", event.detail)
