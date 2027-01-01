"""Exercise housing timing with a virtual clock and no desktop input."""
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, call, patch

from src.core.element import BoundingBox, DetectionMethod, ElementType, UIElement


class HousingTests(unittest.TestCase):
    def stub(self, patcher):
        self.addCleanup(patcher.stop)
        return patcher.start()

    def setUp(self):
        self.stub(patch.dict(sys.modules, {
            "pyautogui": Mock(),
            "config": SimpleNamespace(config=Mock()),
            "src.utils.logger": SimpleNamespace(logger=Mock()),
            "src.detection.ui_detector": SimpleNamespace(UIDetector=Mock()),
        }))
        import src.automation.housing_navigation as housing
        import src.core.automation_base as base
        self.gui = self.stub(patch.object(housing, "pyautogui"))
        self.observe = self.stub(patch.object(housing, "observe_window", return_value=("focused", None)))
        self.shop = self.stub(patch.object(housing, "dismiss_crown_shop", return_value=None))
        self.gui.position.return_value = (200, 200)
        self.click = self.stub(patch.object(base.mouse, "click"))
        self.move = self.stub(patch.object(housing.mouse, "move_to"))
        self.now = 0.
        clock = Mock()
        clock.time.side_effect = clock.monotonic.side_effect = lambda: self.now
        clock.sleep.side_effect = self.advance
        self.stub(patch.object(housing, "time", clock))
        self.stub(patch.object(base, "time", clock))
        self.detector = Mock()
        self.detector.is_element_present.return_value = True
        self.detector.find_element.side_effect = self.find
        self.nav = housing.HousingNavigationAutomation(self.detector)
        self.misses = {}
        self.scans = []

    def advance(self, seconds):
        self.now += seconds

    def find(self, criteria, silent):
        name = criteria.name
        self.scans.append(name)
        if self.misses.get(name, 0):
            self.misses[name] -= 1
            return None
        x = 100 if name == "house_start" else 300
        return UIElement(name, ElementType.BUTTON, DetectionMethod.TEMPLATE,
                         .95, BoundingBox(x, 10, 10, 10))

    def test_ready_prompts_only_pause_after_hud_for_teleport(self):
        self.assertTrue(self.nav.execute().success)
        self.assertEqual(self.scans, ["house_start", "outside_button", "spellbook"])
        self.assertEqual(self.gui.press.call_args_list, [call("h"), call("h")])
        self.assertEqual(self.click.call_args_list,
                         [call(105, 15, delay=.025, speed=3), call(305, 15, delay=.025, speed=3)])
        self.assertEqual(self.now, 1.5)

    def test_housing_buttons_use_right_hud_only_on_calibrated_desktop(self):
        frame = SimpleNamespace(area=(0, 0, 3440, 1440))
        self.observe.return_value = ("focused", frame)
        self.assertTrue(self.nav.execute().success)
        for scan in self.detector.find_element.call_args_list[:2]:
            self.assertEqual(scan.args[0].region, BoundingBox(2580, 360, 860, 1080))
        frame.area = (-3440, 0, 3440, 1440)
        self.assertIsNone(self.nav._button("outside_button", "outside.png").region)

    def test_delayed_prompt_and_hud_are_polled_without_click_replay(self):
        self.misses = {"house_start": 1, "outside_button": 6, "spellbook": 5}
        self.assertTrue(self.nav.execute().success)
        self.assertAlmostEqual(self.now, 7 * .06 + 5 * .12 + 1.5)
        self.assertEqual(self.click.call_count, 2)

    def test_late_prompt_wins_over_start_retry(self):
        self.misses = {"outside_button": 120}
        self.move.side_effect = lambda *_: self.misses.clear()
        self.assertTrue(self.nav.execute().success)
        self.move.assert_called_once()
        self.assertEqual(self.click.call_count, 2)

    def test_cooldown_retries_start_only_when_it_is_still_visible(self):
        self.misses = {"outside_button": 120}
        def on_click(x, y, delay, speed):
            if self.click.call_count == 2:
                self.misses.clear()
        self.click.side_effect = on_click
        self.assertTrue(self.nav.execute().success)
        self.assertEqual(self.click.call_args_list,
                         [call(105, 15, delay=.025, speed=3), call(105, 15, delay=.025, speed=3),
                          call(305, 15, delay=.025, speed=3)])
        self.assertGreaterEqual(self.now, 6.)

    def test_missing_hud_stops_navigation(self):
        self.misses = {"spellbook": 500}
        self.assertFalse(self.nav.execute().success)
        self.assertEqual(self.click.call_count, 2)

    def test_covered_book_requires_two_consecutive_gate_views_before_the_walk(self):
        self.misses = {"spellbook": 500}
        frame = Mock(window=1, area=(0, 0, 3440, 1440))
        self.observe.return_value = ("focused", frame)
        with patch.object(self.nav, "_farm_entrance", side_effect=[True, False, True, True]):
            self.assertTrue(self.nav.execute().success)
        self.assertEqual(self.scans.count("spellbook"), 4)
        self.assertAlmostEqual(self.now, 3 * .12 + 1.5)
        self.assertEqual(self.click.call_count, 2)

    def test_hidden_book_needs_both_farm_markers_and_current_client(self):
        import numpy as np
        from src.utils.garden_reentry import _icon
        hud = np.zeros((1440, 3440, 3), np.uint8)
        frame = Mock(window=1, area=(0, 0, 3440, 1440))
        frame.capture.side_effect = lambda rect: hud[rect[1]:rect[1]+rect[3], rect[0]:rect[0]+rect[2]]
        frame.current.return_value = True
        icon = _icon("place_object", 1)
        hud[1061:1061+len(icon), 3310:3310+icon.shape[1]] = icon
        hud[295:465, 2050:2120] = hud[430:510, 2200:2385] = (0, 0, 175)
        hud[350:410, 2260:2380] = (50, 50, 50)
        with patch("src.utils.energy_reader.energy_patch") as orbs:
            self.assertFalse(self.nav._farm_entrance(frame))
            hud[1185:1295, 1460:2030] = (135, 187, 225)
            self.assertTrue(self.nav._farm_entrance(frame))
            frame.current.return_value = False
            self.assertFalse(self.nav._farm_entrance(frame))
            frame.current.return_value = True
            orbs.return_value = None
            self.assertFalse(self.nav._farm_entrance(frame))

    def test_interrupted_click_is_never_replayed(self):
        self.click.side_effect = RuntimeError("Pointer moved unexpectedly")
        self.assertFalse(self.nav.execute().success)
        self.click.assert_called_once()
        self.assertEqual(self.scans, ["house_start"])

    def test_travel_from_elsewhere_waits_for_equipped_house_and_load(self):
        self.detector.is_element_present.side_effect = [False, False, True, True, False]
        self.misses = {"equip": 1, "spellbook": 1}
        self.assertTrue(self.nav.execute().success)
        self.gui.press.assert_called_once_with("b")
        self.assertEqual(self.scans, ["housing_nav", "castles", "red_barn_farm",
                                      "equip", "go_home", "spellbook", "spellbook"])
        self.assertEqual(self.click.call_count, 4)
        self.assertAlmostEqual(self.now, 3 * .12 + 1.5)

    def test_late_shop_swallows_backpack_key_then_reopens_once(self):
        self.shop.return_value = Mock()
        self.misses = {"housing_nav": 100}
        self.gui.press.side_effect = lambda key: self.misses.clear()
        self.assertTrue(self.nav.wait_and_click_housing_nav().success)
        self.gui.press.assert_called_once_with("b")
        self.shop.assert_called_once()
        self.click.assert_called_once()

    def test_backpack_already_under_shop_does_not_toggle_closed(self):
        self.shop.return_value = Mock()
        self.misses = {"housing_nav": 2}
        self.assertTrue(self.nav.wait_and_click_housing_nav().success)
        self.gui.press.assert_not_called()
        self.click.assert_called_once()

    def test_lost_focus_after_shop_does_not_reopen(self):
        self.shop.return_value = Mock(current=Mock(return_value=False))
        self.misses = {"housing_nav": 100}
        self.assertFalse(self.nav.wait_and_click_housing_nav().success)
        self.gui.press.assert_not_called()
        self.click.assert_not_called()

    def test_missing_housing_without_shop_never_replays_backpack_key(self):
        self.misses = {"housing_nav": 100}
        self.assertFalse(self.nav.wait_and_click_housing_nav(timeout=1).success)
        self.gui.press.assert_not_called()
        self.click.assert_not_called()
