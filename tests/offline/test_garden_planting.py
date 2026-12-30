import unittest
from unittest.mock import Mock, call, patch

import cv2 as cv
import numpy as np

from src.automation import garden_inspection as inspection
from src.automation import garden_planting as planting
from src.launcher_activity import parse_event


class SingleSeedTests(unittest.TestCase):
    @patch.object(inspection, "set_gardening")
    @patch.object(inspection, "seed_count")
    @patch.object(inspection, "house_items")
    @patch.object(inspection, "open_plot")
    def test_recovery_counts_must_agree_with_recovered_seeds_twice(self, opened, items, seeds, close):
        menu = Mock()
        opened.return_value = Mock(), menu, 69
        items.return_value = "208/250"
        seeds.side_effect = [None, None, 15, 16, 16]
        self.assertEqual(inspection.remaining_elders(None, 155), 53)
        self.assertEqual(seeds.call_count, 5)
        menu.select.assert_called_once_with(inspection.SEEDS_TAB)
        close.assert_called_once_with(menu.view, False, wait=menu.wait)
        seeds.side_effect = None
        seeds.return_value = 15
        with self.assertRaisesRegex(RuntimeError, "Cannot verify"):
            inspection.remaining_elders(None, 155)
        items.return_value, seeds.return_value = "155/250", 69
        self.assertEqual(inspection.remaining_elders(None, 155), 0)
        items.return_value, seeds.return_value = "224/250", None
        self.assertIsNone(inspection.remaining_elders(None, 155))

    def setUp(self):
        self.frame = np.zeros((1440, 3440, 3), np.uint8)
        plot = self.frame[120:1080, 573:-573]
        plot[:] = (35, 90, 170)
        cv.ellipse(plot, (1140, 440), (575, 185), 0, 0, 360, (55, 85, 110), -1)
        self.menu = Mock(park=(-2950, 960))
        self.menu.view.area = (-3440, 0, 3440, 1440)
        self.menu.view.bounds = (-2867, 120, -573, 1080)
        self.capture = Mock(return_value=self.frame)
        self.slot = (461, 1280)
        for name, value in (("_read", (True, "155/250", 261)), ("seed_stack", (self.slot, 69)),
                            ("house_items", "156/250"), ("seed_count", 68), ("_click", None)):
            mock = patch.object(planting, name, return_value=value)
            setattr(self, name, mock.start())
            self.addCleanup(mock.stop)

    def run_once(self):
        return planting.plant_center(self.capture, self.menu, 155, 69, 261)

    def test_live_slot_and_center_with_delayed_and_inconsistent_counts(self):
        self.house_items.side_effect = ["155/250", "156/250", None, "156/250", "156/250"]
        self.seed_count.side_effect = [69, 68, None, 68, 68]
        self.assertTrue(self.run_once())
        self.assertEqual(self.seed_count.call_count, 5)
        self.assertEqual(self._click.call_count, 2)
        self.assertEqual(self._click.call_args_list[0], call(self.menu, (-2979, 1280)))
        x, y = self._click.call_args_list[1].args[1]
        self.assertAlmostEqual(x, -2867 + 1140, delta=3)
        self.assertAlmostEqual(y, 120 + 440 - 26, delta=4)
        self.menu.select.assert_not_called()

    def test_stale_or_wrong_counters_never_trigger_another_click(self):
        for items, count in (("155/250", 69), ("155/250", 68), ("156/250", 67), ("156/251", 68)):
            self._click.reset_mock()
            self.house_items.return_value = items
            self.seed_count.return_value = count
            self.assertFalse(self.run_once())
            self.assertEqual(self._click.call_count, 2)

    def test_changed_stack_or_full_house_does_not_select(self):
        for mismatch in (None, (self.slot, 68), ((104, 1280), 69)):
            self.seed_stack.side_effect = [(self.slot, 69), mismatch]
            self.assertFalse(self.run_once())
        self.seed_stack.side_effect = None
        self._read.return_value = (True, "155/155", 261)
        self.assertFalse(self.run_once())
        self._click.assert_not_called()

    def test_temporary_obstruction_waits_for_two_clean_frames_without_reselecting(self):
        obstructed = np.zeros_like(self.frame)
        self.capture.side_effect = [self.frame, self.frame, obstructed, self.frame, obstructed,
                                    self.frame, self.frame, self.frame, self.frame]
        self.assertTrue(self.run_once())
        self.assertEqual(self.capture.call_count, 9)
        self.assertEqual(self._click.call_count, 2)
        self.assertEqual(self.menu.move.call_count, 3)  # Slot, center, park.

    @patch.object(planting, "capture_failure")
    def test_bed_moved_after_selection_no_soil_click(self, save):
        shifted = np.roll(self.frame, 30, axis=1)
        self.capture.side_effect = [self.frame, self.frame] + [shifted]*8
        self.assertFalse(self.run_once())
        self._click.assert_called_once_with(self.menu, (-2979, 1280))
        save.assert_called_once_with(planting.local_folder().parent, "gardening", "garden.first_seed_aim",
                                     session=self.menu.view.session)

    @patch.object(planting, "capture_failure")
    def test_repeated_bad_frames_never_count_as_a_stable_target(self, save):
        self.capture.side_effect = [self.frame, self.frame] + [self.frame, np.zeros_like(self.frame)]*4
        self.assertFalse(self.run_once())
        self.assertEqual(self._click.call_count, 1)
        save.assert_called_once()

    def test_manual_inspection_only_or_unverified_inputs_never_plant(self):
        with patch.object(inspection, "View", return_value=self.menu.view), \
                patch.object(inspection, "SpellMenu", return_value=self.menu), \
                patch.object(inspection, "GameFrame") as game, \
                patch.object(inspection, "Energy") as energy, \
                patch.object(inspection, "travel_state", return_value="house"), \
                patch.object(inspection, "parked_cursor"), patch.object(inspection, "set_gardening"), \
                patch.object(inspection, "_inspect") as check, patch("win32gui.GetForegroundWindow"), \
                patch.object(planting, "plant_center") as plant:
            game.return_value.capture.return_value = self.frame
            energy.load.return_value.plants = 69
            for check.return_value in ((False, 69, 261), (True, None, 261), (True, 68, 261),
                                       (True, 69, None), (True, 69, 137)):
                self.assertFalse(inspection.inspect_plot(None, 155, plant_one=True))
            check.return_value = (True, 69, 261)
            self.assertFalse(inspection.inspect_plot(None, 155))
            plant.assert_not_called()
            inspection.inspect_plot(None, 155, plant_one=True)
            plant.assert_called_once()
            plant.reset_mock()
            with patch.object(inspection, "house_items") as items:
                for count, items.return_value in ((70, "155/250"), (69, "155/200"), (69, None)):
                    check.return_value = (True, count, 261)
                    self.assertFalse(inspection.inspect_plot(None, 155, plant_one=True, full_cycle=True))
                plant.assert_not_called()
                items.return_value = "155/250"
                inspection.inspect_plot(None, 155, plant_one=True, full_cycle=True)
                plant.assert_called_once()

    def test_skipped_precheck_and_changed_aim_are_warnings(self):
        for line in ("First seed check empty=False seeds=69 target=69 energy=261 cost=138",
                     "First seed aim changed", "First seed controls changed"):
            event = parse_event(line)
            self.assertEqual((event.code, event.level), ("garden.first_seed", "warning"))
