"""Replay three selections, cancellations and interruption using virtual input only."""
import json
from itertools import count
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, call, patch

import cv2
import numpy as np

from src.garden_aim import find_bed, measure_ring, partial_preview
from src.utils.garden_cursor import InputStop
from src.utils.garden_targeting import cleared
from src.utils.garden_spell_menu import NEXT, SpellMenu, control, icon
from tools.garden_cycle import care_steps, rehearse


class CycleTests(unittest.TestCase):
    def setUp(self):
        # Drive the lag timeout deterministically for the recorded miss sequences.
        clock = patch("src.utils.garden_targeting.perf_counter", side_effect=count(step=.6))
        clock.start()
        self.addCleanup(clock.stop)
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        hsv = np.full((480, 960, 3), (15, 195, 140), np.uint8)
        cv2.ellipse(hsv, (475, 210), (240, 78), 0, 0, 360, (18, 130, 104), -1)
        self.bed = cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR)
        self.ring = self.bed.copy()
        cv2.ellipse(self.ring, (475, 219), (262, 92), 0, -15, 195, (255, 206, 154), 8)
        self.view = Mock(area=(0, 0, 1440, 720), bounds=(240, 60, 1200, 540))
        self.cursor = ((230, 600), Mock(), Mock())
        self.menu = Mock(reentered=False)
        self.plan = care_steps()
        for name in ("turn", "inspect_plant", "set_gardening"):
            operation = patch("tools.garden_cycle." + name)
            setattr(self, name, operation.start())
            self.addCleanup(operation.stop)
        self.turn.side_effect = [dict(key="A", ms=10), dict(key="D", ms=11)]
        self.inspect_plant.return_value = {"stage": "Young"}
        for module in ("tools.garden_cycle", "tools.garden_aim"):
            silence = patch(module + ".send")
            silence.start()
            self.addCleanup(silence.stop)

    def test_configuration_controls_order_but_cannot_request_planting(self):
        config = self.folder / "config"
        config.mkdir()
        db = config / "plant_database.yaml"
        steps = [{"category": "PEST_SPELLS", "spell": "GUSTY_WINDS"},
                 {"category": "GROWING_SPELLS", "spell": "DOWNPOUR"}]
        data = {"plants": {"couch_potatoes": {"needs_handling": {"steps": steps}}}}
        with patch("tools.garden_cycle.ROOT", self.folder):
            db.write_text(json.dumps(data))
            self.assertEqual(care_steps(), [("pest_spells", "gusty_winds"), ("growing_spells", "downpour")])
            steps[0]["spell"] = "PLANT_ALL"
            db.write_text(json.dumps(data))
            with self.assertRaisesRegex(RuntimeError, "Unsupported care plan"):
                care_steps()

    def test_mock_turn_keeps_open_gardening_menu_in_place(self):
        from tools.garden_route import turn
        keyboard = Mock()
        with patch.dict("sys.modules", pyautogui=keyboard), \
                patch("src.utils.garden_targeting.garden_menu_open", return_value=True), \
                patch("tools.garden_route.send"):
            turn(self.view, self.menu.wait)
        keyboard.press.assert_not_called()
        keyboard.keyDown.assert_called_once()
        self.assertEqual(keyboard.keyDown.call_args, keyboard.keyUp.call_args)

    def test_rehearsal_saves_each_spell_and_waits_for_clearance(self):
        frames = [self.bed]*3 + [self.ring]*3 + [self.bed]*2
        self.view.capture.side_effect = [np.roll(frame, dx, axis=1)
                                         for dx in (0, 22, -3) for frame in frames]
        result = rehearse(self.view, self.menu, self.cursor, self.folder, self.plan, True)
        self.assertTrue(result["complete"])
        self.assertEqual([r["spell"] for r in result["reports"]],
                         ["Downpour", "Flute Ensemble", "Gusty Winds"])
        self.assertEqual(self.menu.cancel.call_count, 3)
        self.assertEqual(self.turn.call_count, 2)
        self.assertNotIn("turn", result["reports"][0])
        self.assertEqual(result["reports"][1]["turn"], dict(key="A", ms=10, dx=22, dy=0))
        self.assertEqual(result["reports"][2]["turn"], dict(key="D", ms=11, dx=-25, dy=0))
        self.assertEqual(result["plant"]["stage"], "Young")
        self.set_gardening.assert_called_once_with(self.view, False)
        self.assertEqual([c.args for c in self.menu.open_page.call_args_list], self.plan)
        self.assertEqual(self.menu.select.call_args_list, [call(spell) for _, spell in self.plan])
        self.assertEqual(self.view.capture.call_count, 24)
        for i in range(3):
            self.assertTrue((self.folder / str(i) / "preview.png").is_file())

    def partial(self):
        # Couches obscure the center and most of the right edge.
        partial = self.ring.copy()
        partial[:, 380:590] = self.bed[:, 380:590]
        partial[:, 640:] = self.bed[:, 640:]
        return partial

    def test_partial_downpour_can_be_canceled_without_claiming_coverage(self):
        partial = self.partial()
        bed = find_bed(self.bed)
        self.assertTrue(partial_preview(self.bed, partial, bed))
        self.assertIsNone(measure_ring(self.bed, partial, bed))
        # Three initial misses and seven after the sweep. Require two
        # consecutive clear frames, even if the first clear frame flickers.
        first = [self.bed]*3 + [partial]*10 + [self.bed, partial, self.bed, self.bed]
        next_spell = [self.bed]*3 + [self.ring]*3 + [self.bed]*2
        self.view.capture.side_effect = first + next_spell*2
        result = rehearse(self.view, self.menu, self.cursor, self.folder, self.plan, True)
        self.assertEqual(self.view.capture.call_count, len(first)+2*len(next_spell))
        self.assertTrue(result["complete"])
        report = result["reports"][0]
        self.assertTrue(report["canceled"])
        self.assertFalse(report["measured"])
        self.assertEqual(report["title"], "Circle partly visible")
        self.assertIn("Coverage unknown", report["metrics"])
        self.assertEqual(self.menu.cancel.call_count, 3)
        self.assertEqual(self.turn.call_count, 2)

    def test_partial_cancellation_rejects_shifted_lingering_and_absent_previews(self):
        bed = find_bed(self.bed)
        partial = self.partial()
        for frame in (partial, np.roll(partial, 140, axis=0), np.zeros_like(self.bed)):
            self.view.capture.return_value = frame
            self.assertFalse(cleared(self.view, self.menu, self.bed, partial, None, bed))
        self.view.capture.return_value = self.bed
        for frame in (self.bed, partial.copy()):
            frame = frame.copy()
            frame[:, 470:] = self.bed[:, 470:]
            self.assertFalse(cleared(self.view, self.menu, self.bed, frame, None, bed))

    def test_moving_blue_couch_does_not_count_as_a_lingering_arc(self):
        bed = find_bed(self.bed)
        bed.estimated = True
        # The exposed upholstery is wider than the minimum arc and much
        # bluer than the original warm background, as in the Flute replay.
        clear = self.bed.copy()
        clear[140:178, 380:470] = (150, 105, 72)
        ring = measure_ring(self.bed, self.ring, bed)
        self.view.capture.side_effect = [clear, clear]
        self.assertTrue(cleared(self.view, self.menu, self.bed, self.ring, ring, bed))
        self.assertEqual(self.view.capture.call_count, 2)
        shifted = clear.copy()
        cv2.ellipse(shifted, (315, 355), (262, 92), 0, 0, 180, (255, 206, 154), 8)
        self.view.capture.side_effect = None
        self.view.capture.return_value = shifted
        self.assertFalse(cleared(self.view, self.menu, self.bed, self.ring, ring, bed))

    def test_lingering_ring_prevents_next_selection(self):
        self.view.capture.side_effect = [self.bed]*3 + [self.ring]*12
        with self.assertRaisesRegex(RuntimeError, "No further clicks"):
            rehearse(self.view, self.menu, self.cursor, self.folder, self.plan, True)
        self.menu.select.assert_called_once_with("downpour")
        self.turn.assert_not_called()
        self.inspect_plant.assert_not_called()
        result = json.loads((self.folder / "cycle.json").read_text())
        self.assertFalse(result["complete"])
        self.assertFalse(result["reports"][0]["canceled"])
        self.assertTrue((self.folder / "after-cancel.png").is_file())

    def stuck_frames(self):
        # The large left arc and smaller bottom-right fragment in the failed mock
        # defeat a simple ratio of blue pixels on opposite sides.
        clipped = self.bed.copy()
        cv2.ellipse(clipped, (10, 350), (305, 120), 0, 0, 360, (255, 206, 154), 8)
        cv2.ellipse(clipped, (620, 461), (25, 18), 0, 0, 360, (255, 206, 154), -1)
        return [self.bed]*3 + [clipped]*10

    @patch("src.utils.garden_targeting.garden_menu_open", return_value=True)
    @patch("src.utils.garden_targeting.set_gardening")
    @patch("src.utils.garden_targeting.reenter_farm")
    def test_mock_recovers_on_menu_reset_without_leaving(self, reenter, toggle, toolbar):
        success = [self.bed]*3 + [self.ring]*3 + [self.bed]*2
        self.view.capture.side_effect = self.stuck_frames() + success
        result = rehearse(self.view, self.menu, self.cursor, self.folder, self.plan[:1], True)
        self.assertTrue(result["complete"])
        self.assertEqual(toggle.call_args_list, [call(self.view, False), call(self.view, True)])
        self.assertEqual(self.menu.select.call_args_list, [call("downpour")]*2)
        self.menu.cancel.assert_called_once()
        reenter.assert_not_called()

    @patch("src.utils.garden_targeting.garden_menu_open", return_value=True)
    @patch("src.utils.garden_targeting.set_gardening")
    @patch("src.utils.garden_targeting.reenter_farm")
    def test_persistent_stuck_preview_stops_after_one_trip(self, reenter, toggle, toolbar):
        self.view.capture.side_effect = self.stuck_frames()*3
        with self.assertRaisesRegex(RuntimeError, "circle still stuck"):
            rehearse(self.view, self.menu, self.cursor, self.folder, self.plan, True)
        reenter.assert_called_once()
        self.assertEqual(self.menu.select.call_args_list, [call("downpour")]*3)
        self.menu.cancel.assert_not_called()
        self.turn.assert_not_called()
        self.assertEqual(toggle.call_args, call(self.view, False))

    @patch("src.utils.garden_targeting.garden_menu_open", return_value=True)
    @patch("src.utils.garden_targeting.set_gardening")
    @patch("src.utils.garden_targeting.reenter_farm")
    def test_second_spell_cannot_start_another_round_trip(self, reenter, toggle, toolbar):
        self.menu.reentered = True
        self.view.capture.side_effect = self.stuck_frames()*2
        with self.assertRaisesRegex(RuntimeError, "circle still stuck"):
            rehearse(self.view, self.menu, self.cursor, self.folder, self.plan[1:], True)
        self.assertEqual(self.menu.select.call_args_list, [call("flute_ensemble")]*2)
        reenter.assert_not_called()
        self.menu.cancel.assert_not_called()

    @patch("tools.garden_cycle.send")
    def test_missing_bed_after_turn_stops_before_another_selection(self, send):
        self.view.capture.side_effect = [self.bed, self.bed, self.bed, self.ring, self.ring,
                                         self.bed, self.bed] + [np.zeros_like(self.bed)] * 5
        with self.assertRaisesRegex(RuntimeError, "Stopped in place before selecting Flute Ensemble"):
            rehearse(self.view, self.menu, self.cursor, self.folder, self.plan, True)
        failed = cv2.imread(str(self.folder / "missed-bed.png"))
        np.testing.assert_array_equal(failed, np.zeros_like(self.bed))
        self.menu.open_page.assert_called_once_with(*self.plan[0])
        self.menu.select.assert_called_once_with("downpour")
        self.turn.assert_called_once()

    def test_page_navigation_waits_for_new_center_before_arming_flute(self):
        shifted = np.roll(self.bed, (45, 90), axis=(0, 1))
        ring = np.roll(self.ring, (45, 90), axis=(0, 1))
        self.view.capture.side_effect = [self.bed] + [shifted]*3 + [ring]*2 + [shifted]*2
        result = rehearse(self.view, self.menu, self.cursor, self.folder, self.plan[1:2], True)
        self.menu.select.assert_called_once_with("flute_ensemble")
        self.assertTrue(result["complete"])
        x, y = result["reports"][0]["center"]
        self.assertAlmostEqual(x, 565, delta=3)
        self.assertAlmostEqual(y, 244, delta=3)
        self.cursor[1].assert_called_once_with((240+x, 60+y), None, targeting=True)

    def test_unsettled_bed_stops_before_spell_selection(self):
        self.view.capture.side_effect = [self.bed, np.roll(self.bed, 90, axis=1)]*3
        with self.assertRaisesRegex(RuntimeError, "before selecting Flute Ensemble"):
            rehearse(self.view, self.menu, self.cursor, self.folder, self.plan[1:2], True)
        self.menu.select.assert_not_called()
        self.cursor[1].assert_not_called()

    def test_changed_view_after_selection_saves_comparison_and_stops(self):
        changed = np.zeros_like(self.bed)
        self.view.capture.side_effect = [self.bed, self.bed, changed]
        with self.assertRaisesRegex(RuntimeError, "Flute Ensemble.*Press G"):
            rehearse(self.view, self.menu, self.cursor, self.folder, self.plan[1:2], True)
        self.menu.select.assert_called_once_with("flute_ensemble")
        self.cursor[1].assert_not_called()
        self.menu.cancel.assert_not_called()
        for name, expected in (("before-selection", self.bed), ("changed-view", changed)):
            np.testing.assert_array_equal(cv2.imread(str(self.folder / (name + ".png"))), expected)

    def test_requires_two_anchors_and_one_unique_menu_item(self):
        frame = np.zeros((480, 1500), np.uint8)
        def place(name, x, y):
            t = icon(name, 1)
            h, w = t.shape
            frame[y:y+h, x:x+w] = t
            return (x+w//2, y+h//2)
        point = place("downpour", 885, 270)
        self.assertIsNone(control(frame, "downpour"))
        place("seeds_gardening_menu", 184, 152)
        place("utility_gardening_menu", 699, 148)
        self.assertEqual(control(frame, "downpour"), point)
        place("downpour", 1070, 270)
        self.assertIsNone(control(frame, "downpour"))
        with self.assertRaises(ValueError):
            control(frame, "plant_all")

    def test_pagination_is_bounded(self):
        menu = SpellMenu(self.view, self.cursor)
        menu.find = lambda name: (10, 580) if name == NEXT else None
        menu.select = Mock()
        with self.assertRaises(RuntimeError):
            menu.open_page("growing_spells", "flute_ensemble")
        self.assertEqual(menu.select.call_count, 4)

    def test_visible_spell_needs_no_tab_or_page_click(self):
        menu = SpellMenu(self.view, self.cursor)
        menu.find = Mock(return_value=(810, 640))
        menu.select = Mock()
        menu.open_page("growing_spells", "flute_ensemble")
        menu.find.assert_called_once_with("flute_ensemble")
        menu.select.assert_not_called()

    def test_spellbook_selects_flute_on_page_two_and_switches_to_pests(self):
        menu = SpellMenu(self.view, self.cursor)
        pages = {"growing_spells": {"downpour", NEXT}, NEXT: {"flute_ensemble"},
                 "pest_spells": {"gusty_winds"}}
        page = "growing_spells"
        selected = []

        def select(name):
            nonlocal page
            if name in pages:
                page = name
            selected.append(name)

        menu.find = lambda name: (700, 610) if name in pages[page] else None
        menu.select = select
        for category, spell in self.plan:
            menu.open_page(category, spell)
            self.assertNotIn(spell, selected)
            menu.select(spell)
        self.assertEqual(selected, ["downpour", NEXT,
                                    "flute_ensemble", "pest_spells", "gusty_winds"])

    def test_slow_redraw_after_page_turn_does_not_repeat_click(self):
        menu = SpellMenu(self.view, self.cursor)
        menu.select = Mock()
        # Missing Flute, visible Downpour and arrow, then two loading frames.
        menu.find = Mock(side_effect=[None, (580, 1281), (1246, 1391), None, None, (105, 1282)])
        menu.open_page("growing_spells", "flute_ensemble")
        menu.select.assert_called_once_with(NEXT)
        self.assertFalse(menu.targeting)

    def test_obscured_toolbar_stops_before_moving(self):
        menu = SpellMenu(self.view, self.cursor)
        with patch.dict("sys.modules", win32gui=Mock(), win32api=Mock(), win32con=Mock()), \
                patch("src.utils.garden_spell_menu.GameFrame") as observer:
            observer.return_value.capture.return_value = None
            with self.assertRaisesRegex(RuntimeError, "obscured"):
                menu.select("downpour")
        self.cursor[1].assert_not_called()

    def test_hover_can_hide_the_icon_but_never_bypasses_two_menu_checks(self):
        pointer = [(50, 555)]
        frame = np.zeros((480, 1500), np.uint8)
        for name, x, y in (("seeds_gardening_menu", 184, 152),
                           ("utility_gardening_menu", 699, 148), ("downpour", 885, 270)):
            tile = icon(name, 1)
            h, w = tile.shape
            frame[y:y+h, x:x+w] = tile
        self.view.area = (0, 0, 1500, 1440)
        self.view.bounds = (250, 120, 1250, 1080)
        target = (885+w//2, 960+270+h//2)
        def capture(rect):
            self.assertEqual(rect, (0, 960, 1500, 480))
            return cv2.cvtColor(frame, cv2.COLOR_GRAY2RGB)
        def move(point, seconds):
            pointer[0] = point
            frame[270:270+h, 885:885+w] = 0
        menu = SpellMenu(self.view, (pointer[0], move, Mock()))
        api, gui = Mock(), Mock()
        api.GetSystemMetrics.return_value = 0
        gui.GetCursorPos.side_effect = lambda: pointer[0]
        gui.GetAncestor.return_value = gui.GetForegroundWindow.return_value = 4
        with patch.dict("sys.modules", win32api=api, win32gui=gui, win32con=Mock()), \
                patch("src.utils.garden_spell_menu.GameFrame") as observer:
            observer.return_value.capture.side_effect = capture
            menu.select("downpour")
            self.assertEqual(pointer[0], target)
            self.assertIsNone(control(frame, "downpour"))
            self.assertEqual(observer.call_count, 2)
            self.assertEqual(observer.return_value.capture.call_count, 2)
            self.assertEqual(api.mouse_event.call_count, 2)
            self.assertTrue(menu.targeting)
            menu.wait.assert_called_with(.45)

    @patch("src.utils.garden_spell_menu.time.sleep")
    def test_only_our_just_released_button_gets_one_recheck(self, sleep):
        wait = Mock(side_effect=[InputStop(InputStop.LEFT), None])
        menu = SpellMenu(self.view, ((50, 555), Mock(), wait))
        menu._check_release(InputStop.LEFT)
        self.assertEqual(wait.call_args_list, [call(0), call(0)])
        sleep.assert_called_once()
        for control in ("F8", InputStop.RIGHT, "Middle mouse button"):
            wait.side_effect = [InputStop(control)]
            with self.assertRaises(InputStop):
                menu._check_release(InputStop.LEFT)
        wait.side_effect = [InputStop(InputStop.LEFT), InputStop(InputStop.LEFT)]
        with self.assertRaises(InputStop):
            menu._check_release(InputStop.LEFT)
        menu.move.assert_not_called()

    def test_only_menu_left_and_bed_right_are_allowed(self):
        pointer = [(50, 555)]
        actions = []
        api, gui = Mock(), Mock()
        api.GetSystemMetrics.return_value = 0
        api.mouse_event.side_effect = lambda flag, *_: actions.append((flag, pointer[0]))
        gui.GetCursorPos.side_effect = lambda: pointer[0]
        gui.GetAncestor.return_value = gui.GetForegroundWindow.return_value = 4
        move = lambda point, seconds: pointer.__setitem__(0, point)
        menu = SpellMenu(self.view, (pointer[0], move, Mock()))
        flags = Mock(MOUSEEVENTF_LEFTDOWN=1, MOUSEEVENTF_LEFTUP=2,
                     MOUSEEVENTF_RIGHTDOWN=3, MOUSEEVENTF_RIGHTUP=4)
        with patch.dict("sys.modules", win32api=api, win32gui=gui, win32con=flags):
            menu.find = Mock(return_value=(715, 260))
            with self.assertRaises(RuntimeError):
                menu.select("downpour")
            menu.find = Mock(side_effect=[(700, 610), None])
            with self.assertRaises(RuntimeError):
                menu.select("downpour")
            menu.find = Mock(side_effect=[(700, 610), (707, 610)])
            with self.assertRaises(RuntimeError):
                menu.select("downpour")
            self.assertFalse(actions)
            menu.find = Mock(return_value=(700, 610))
            menu.select("downpour")
            with self.assertRaises(RuntimeError):
                menu.select("flute_ensemble")
            with self.assertRaises(RuntimeError):
                menu.cancel(Mock(center=(475, 200), width=480))
            pointer[0] = (715, 260)
            menu.cancel(Mock(center=(475, 200), width=480))
            with self.assertRaises(RuntimeError):
                menu.select("flute_ensemble")
            self.assertEqual(actions, [(1, (700, 610)), (2, (700, 610)),
                                       (3, (715, 260)), (4, (715, 260))])
