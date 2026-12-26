"""Exercise pet scan startup without capturing a desktop or sending real input."""
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

import cv2
import numpy as np

from src.utils.garden_reentry import _icon
from src.utils.garden_cursor import InputStop, PointerInterrupted
from src.utils.pet_menu import Unreadable, find_panel, locate, read_menu
from src.utils.pet_scan import GameBook
from src.utils.pet_training import TrainingGame


def panel(tab):
    """Synthetic book with an offset, both yellow labels and the two tab colors."""
    frame = np.zeros((1120, 1390, 3), np.uint8)
    page = frame[30:1090, 100:1300]
    page[166:201, 750:1140] = (0, 0, 75)
    page[350:370, 718:1148] = (0, 200, 220)
    page[350:402, 300:570] = (180, 100, 40)
    if tab != "derby":
        page[357:395, 308:562] = (65, 23, 1)
    else:
        # A narrow gap separates the active tab and first blue ability row.
        page[404:460, 35:565] = (180, 100, 40)
    page[358:397, 35:290] = (62, 73, 177) if tab == "talents" else (0, 0, 66)
    for x in (45, 318):
        page[363:393, x:x+74] = (0, 255, 255)
    return frame


class PetStartupTests(TestCase):
    """Exercise the focus handoff and cursor guard without touching the desktop."""

    def setUp(self):
        self.now = 0.
        self.api, self.gui, self.report = Mock(), Mock(), Mock()
        self.gui.GetForegroundWindow.return_value = 42
        self.gui.GetAncestor.return_value = 42
        self.gui.GetCursorPos.return_value = (100, 200)
        self.api.GetAsyncKeyState.return_value = 0
        keys = SimpleNamespace(VK_F8=119, VK_LBUTTON=1, VK_RBUTTON=2, VK_MBUTTON=4,
                               MOUSEEVENTF_LEFTDOWN=2, MOUSEEVENTF_LEFTUP=4)
        self.clock = Mock()
        self.clock.monotonic.side_effect = self.clock.perf_counter.side_effect = lambda: self.now
        self.clock.sleep.side_effect = self.advance
        for fake in (patch.dict("sys.modules", ctypes=Mock(), win32api=self.api, win32gui=self.gui,
                                win32con=keys),
                     patch("src.utils.pet_scan.time", self.clock),
                     patch("src.utils.focused_game.time", self.clock),
                     patch("src.utils.garden_cursor.time", self.clock),
                     patch("src.utils.focused_game.detect_game", return_value=Mock(kind="client")),
                     patch("src.utils.focused_game.game_area", return_value=(0, 0, 1600, 900))):
            fake.start()
            self.addCleanup(fake.stop)

    def advance(self, seconds):
        self.now += seconds

    def tearDown(self):
        self.api.SetCursorPos.assert_not_called()
        self.api.mouse_event.assert_not_called()

    def test_focus_recenter_before_scan_then_strict_ownership(self):
        self.gui.GetCursorPos.side_effect = lambda: (100, 200) if self.now < .1 else (800, 450)
        book = GameBook(report=self.report)
        self.assertGreaterEqual(self.now, .3)
        self.assertLess(self.now, .35)
        self.report.assert_called_once()
        book.wait(0)
        self.gui.GetCursorPos.side_effect = lambda: (801, 450)
        with self.assertRaises(PointerInterrupted):
            book.move((900, 400))

    def test_idle_pointer_does_not_wait_for_timeout(self):
        GameBook(report=self.report)
        self.assertLess(self.now, .25)
        self.report.assert_not_called()

    def test_delayed_left_release_waits_in_place_without_a_second_click(self):
        book = GameBook(report=self.report)
        book.move = Mock()
        book.verify_hover = Mock()
        menu = Mock(origin=(0, 0), scale=1)
        menu.control.return_value = (100, 200)
        with patch.object(self.api, "mouse_event") as click:
            # Windows still reports the bot's left-down for two polls after up.
            readings = iter([0x8000, 0x8000, 0])
            self.api.GetAsyncKeyState.side_effect = lambda k: next(readings, 0) if k == 1 and click.call_count == 2 else 0
            book.click(menu, "next", quick=True)
            self.assertEqual([c.args[0] for c in click.call_args_list], [2, 4])
        self.assertEqual(book.move.call_count, 2)
        self.assertIn("release confirmed", self.report.call_args.args[0])

    def test_left_hold_and_other_stop_inputs_stay_guarded_during_release(self):
        book = GameBook(report=self.report)
        for key, label in ((119, "F8"), (2, "Right mouse button"), (4, "Middle mouse button"),
                           (1, "Left mouse button")):
            started = self.now
            self.api.GetAsyncKeyState.side_effect = lambda k: 0x8000 if k in (1, key) else 0
            with self.assertRaises(InputStop) as stop:
                book._confirm_release("equip")
            self.assertEqual(stop.exception.control, label)
            if key == 1:
                self.assertIn("still down after equip", stop.exception.reason)
                self.assertLess(self.now - started, .07)
            else:
                self.assertEqual(self.now, started)
        # An unrelated left click outside the post-release check stops immediately.
        with self.assertRaises(InputStop):
            book.wait(0)

    def test_read_recovers_once_from_a_shift_and_rechecks_page(self):
        book = GameBook(report=self.report)
        self.gui.GetCursorPos.return_value = (103, 204)
        book.frame = Mock(return_value=panel("talents"))
        with patch("src.utils.pet_scan.read_menu", return_value="Old Whiskers") as read:
            _, pet = book.read(expanded=True)
        self.assertEqual(pet, "Old Whiskers")
        read.assert_called_once()
        self.assertIn("5 px while reading", self.report.call_args_list[0].args[0])
        self.assertEqual(book.recoveries, 1)
        self.assertFalse(book.recovered_on_page)

    def test_recenter_after_pets_shortcut_rechecks_without_retoggling(self):
        book = GameBook(report=self.report)
        world = np.zeros((720, 1280, 3), np.uint8)
        book.frame = Mock(side_effect=[world, world, world, panel("talents")])
        book.press_pets = Mock(side_effect=lambda: setattr(self.gui.GetCursorPos, "return_value", (800, 450)))
        with patch("src.utils.pet_scan.spellbook_scale", return_value=1):
            self.assertEqual(book.open_talents(self.report).tab, "talents")
        book.press_pets.assert_called_once_with()
        self.assertEqual(book.recoveries, 1)
        self.assertIn("while opening Pets", str(self.report.call_args_list))

    def test_shift_after_tab_click_does_not_repeat_click(self):
        book = GameBook(report=self.report)
        book.click = Mock()
        book.press_pets = Mock()
        derby = panel("derby")
        book.frame = Mock(side_effect=[derby, PointerInterrupted("shift"), derby, panel("talents")])
        self.assertEqual(book.open_talents(self.report).tab, "talents")
        book.click.assert_called_once()
        book.press_pets.assert_not_called()

    def test_training_recovers_first_tooltip_move_only_on_same_talents_page(self):
        talents = panel("talents")
        for retry_page in (talents, panel("derby"), np.zeros_like(talents)):
            book = TrainingGame(report=self.report)
            book.frame = Mock(side_effect=[talents, retry_page, talents])
            book.press_pets = Mock()
            book.move = Mock(side_effect=PointerInterrupted("recenter", delta=(50, 20)))
            resumed = Mock()
            with patch("src.utils.pet_scan.guarded_cursor", return_value=((150, 220), resumed, Mock())):
                if retry_page is talents:
                    self.assertEqual(book.open_talents(self.report).tab, "talents")
                    resumed.assert_called_once_with((675, 642), seconds=.12)
                else:
                    with self.assertRaisesRegex(Unreadable, "Pets panel changed"):
                        book.open_talents(self.report)
                    resumed.assert_not_called()
            book.press_pets.assert_not_called()
            self.assertEqual(book.recoveries, 1)

    def test_repeated_shifts_on_same_page_resume_training(self):
        book = TrainingGame(report=self.report)
        book.frame = Mock(return_value=panel("talents"))
        book.move = Mock(side_effect=PointerInterrupted("shift"))
        resumed = Mock(side_effect=[PointerInterrupted("shift again"), None])
        with patch("src.utils.pet_scan.guarded_cursor", return_value=((100, 200), resumed, Mock())):
            self.assertEqual(book.open_talents(self.report).tab, "talents")
        self.assertEqual(resumed.call_count, 2)
        self.assertEqual(book.recoveries, 2)

    def test_training_waits_for_quiet_even_past_the_page_timeout(self):
        book = TrainingGame(report=self.report)
        finish = self.now + 6
        self.gui.GetCursorPos.side_effect = lambda: (round(min(self.now, finish)*100), 200)
        book.frame = Mock(return_value=panel("talents"))
        with patch("src.utils.pet_scan.read_menu", return_value="Sasha"):
            self.assertEqual(book.read(expanded=True)[1], "Sasha")
        self.assertGreaterEqual(self.now, finish + .6)
        self.assertEqual(book.recoveries, 1)
        book.wait(0)

    def test_stop_signals_remain_active_during_training_pause(self):
        for key in (1, 119):
            self.api.GetAsyncKeyState.side_effect = None
            book = TrainingGame(report=self.report)
            start = self.now
            self.api.GetAsyncKeyState.side_effect = lambda k: 0x8000 if k == key and self.now > start+.2 else 0
            with self.assertRaisesRegex(RuntimeError, "Mouse button|Training stopped"):
                book._recover_cursor(PointerInterrupted("shift"), "during training")
            self.assertEqual(book.recoveries, 0)

    def test_motion_at_mouse_up_cannot_replay_a_paid_click(self):
        book = TrainingGame(report=self.report)
        with patch.object(self.api, "mouse_event") as click:
            book._click_at_cursor((100, 200))
            self.gui.GetCursorPos.return_value = (112, 200)
            book._confirm_release("Skip Game")
            self.assertEqual([c.args[0] for c in click.call_args_list], [2, 4])
        self.assertEqual(book.recoveries, 1)
        book.wait(0)

    def test_recovery_rechecks_before_click_and_never_replays_after_click(self):
        menu = Mock(origin=(0, 0), scale=1)
        menu.control.return_value = (800, 450)
        for before in (True, False):
            book = GameBook(report=self.report)
            error = PointerInterrupted("shift", delta=(1, 0))
            book.move = Mock(side_effect=[error] if before else [None, error])
            book.verify_hover = Mock()
            resumed = Mock()
            self.report.reset_mock()
            with patch("src.utils.pet_scan.guarded_cursor", return_value=((103, 204), resumed, Mock())), \
                    patch.object(self.api, "mouse_event") as click:
                book.click(menu, "toggle")
                self.assertEqual([c.args[0] for c in click.call_args_list], [2, 4])
            book.verify_hover.assert_called_once_with(menu, "toggle", (800, 450))
            self.assertEqual(resumed.call_count, 2 if before else 0)
            self.assertIn("before" if before else "after", self.report.call_args_list[0].args[0])

    def test_recovery_rejects_changed_pet_and_repeated_shifts_before_input(self):
        menu = Mock()
        menu.control.return_value = (800, 450)
        for problem in (Unreadable("pet changed"), PointerInterrupted("shift again")):
            book = GameBook(report=self.report)
            book.move = Mock(side_effect=PointerInterrupted("shift"))
            book.verify_hover = Mock(side_effect=problem)
            with patch("src.utils.pet_scan.guarded_cursor", return_value=((100, 200), Mock(), Mock())):
                with self.assertRaisesRegex((Unreadable, RuntimeError), "pet changed|Repeated movement"):
                    book.click(menu, "next")

    def test_recovery_aborts_for_focus_buttons_outside_game_and_limit(self):
        book = GameBook(report=self.report)
        shift = PointerInterrupted("shift")
        self.gui.GetForegroundWindow.return_value = 99
        with self.assertRaisesRegex(RuntimeError, "lost focus"):
            book._recover_cursor(shift, "during a read")
        self.gui.GetForegroundWindow.return_value = 42
        for key, reason in ((119, "Scan stopped"), (1, "Mouse button")):
            self.api.GetAsyncKeyState.side_effect = lambda k: 0x8000 if k == key else 0
            with self.assertRaisesRegex(RuntimeError, reason):
                book._recover_cursor(shift, "during a read")
        self.api.GetAsyncKeyState.side_effect = None
        self.gui.GetCursorPos.return_value = (-10, 10)
        with self.assertRaisesRegex(RuntimeError, "left Wizard101"):
            book._recover_cursor(shift, "during a read")
        book.recoveries = 3
        with self.assertRaisesRegex(RuntimeError, "Repeated movement"):
            book._recover_cursor(shift, "during a read")

    def test_continuous_motion_has_a_deadline(self):
        self.gui.GetCursorPos.side_effect = lambda: (round(self.now * 100), 200)
        with self.assertRaisesRegex(RuntimeError, "kept moving"):
            GameBook(report=self.report)
        self.assertAlmostEqual(self.now, 4, delta=.03)
        self.report.assert_called_once()

    def test_startup_still_honors_stop_buttons_and_focus(self):
        with self.assertRaisesRegex(RuntimeError, "Scan stopped"):
            GameBook(lambda: True)
        for pressed, message in ((119, "Scan stopped"), (1, "Mouse button")):
            self.api.GetAsyncKeyState.side_effect = lambda key: 0x8000 if key == pressed else 0
            with self.assertRaisesRegex(RuntimeError, message):
                GameBook()
        self.api.GetAsyncKeyState.side_effect = None
        self.gui.GetForegroundWindow.side_effect = [42, 42, 99]
        with self.assertRaisesRegex(RuntimeError, "lost focus"):
            GameBook()


class PetNavigationTests(TestCase):
    def setUp(self):
        self.book = GameBook.__new__(GameBook)
        self.book.wait = Mock()
        self.book.frame = Mock()
        self.book.press_pets = Mock()
        self.book.click = Mock()
        self.report = Mock()
        self.world = np.zeros((720, 1280, 3), np.uint8)
        icon = _icon("spellbook", 1)
        h, w = icon.shape[:2]
        self.world[-h:, -w:] = icon
        self.derby = panel("derby")
        self.talents = panel("talents")

    def test_existing_talents_needs_no_input(self):
        self.book.frame.return_value = self.talents
        self.book.open_talents(self.report)
        self.book.press_pets.assert_not_called()
        self.book.click.assert_not_called()

    def test_world_opens_once_then_waits_for_tab_change(self):
        self.book.frame.side_effect = [self.world] * 3 + [self.derby] * 2 + [self.talents]
        self.book.open_talents(self.report)
        self.book.press_pets.assert_called_once_with()
        self.book.click.assert_called_once()
        menu, action = self.book.click.call_args.args
        self.assertEqual(action, "talents")
        self.assertEqual(menu.control(action), (260, 408))
        self.assertEqual(self.book.frame.call_count, 6)

    def test_derby_requires_only_a_tab_click_and_cannot_be_read(self):
        self.book.frame.side_effect = [self.derby, self.talents]
        self.book.open_talents(self.report)
        self.book.press_pets.assert_not_called()
        self.book.click.assert_called_once()
        with self.assertRaises(Unreadable):
            locate(self.derby)
        with self.assertRaises(Unreadable):
            read_menu(find_panel(self.derby))
        with self.assertRaises(Unreadable):
            locate(self.talents).control("talents")
        for action in ("toggle", "next"):
            with self.assertRaises(Unreadable):
                find_panel(self.derby).control(action)

    def test_scaled_panel_and_highlight_on_hover(self):
        scaled = cv2.resize(self.derby, None, fx=.5, fy=.5, interpolation=cv2.INTER_AREA)
        self.assertEqual(find_panel(scaled).control("talents"), (130, 204))
        hovered = self.derby.copy()
        hovered[390:425, 225:390] = (62, 73, 177)
        self.assertIsNone(find_panel(hovered).tab)
        self.assertEqual(find_panel(hovered).control("talents"), (260, 408))

    def test_unrecognized_game_and_ambiguous_tabs_do_not_send_input(self):
        for frame in (np.zeros_like(self.world), panel(None)):
            self.book.frame.return_value = frame
            with patch("src.utils.pet_scan.time.monotonic", side_effect=range(10)):
                with self.assertRaises(Unreadable):
                    self.book.open_talents(self.report)
        self.book.press_pets.assert_not_called()
        self.book.click.assert_not_called()

    def test_full_talent_hover_grows_and_brightens_before_click(self):
        # Exercise the whole pre-click check with simulated frames and input.
        page = self.talents[30:1090, 100:1300]
        glyph = page[1014:1052, 735:773]
        glyph[:] = (130, 90, 35)
        for y in (6, 19, 32):
            cv2.rectangle(glyph, (4, y-4), (32, y+4), (10, 180, 240), -1)
            cv2.rectangle(glyph, (5, y-2), (30, y+2), (0, 0, 75), -1)
        menu = locate(self.talents)
        self.book.area = (100, 70, 1390, 1120)
        self.book.move = Mock()
        self.book.window = 42
        hovered = self.talents.copy()
        hovered[1044:1082, 835:873] = cv2.add(
            cv2.resize(glyph[4:-4, 4:-4], (38, 38)), (65, 65, 65, 0))
        with self.assertRaises(Unreadable):
            locate(hovered).control("toggle")
        api, gui = Mock(), Mock()
        gui.GetAncestor.return_value = self.book.window
        with patch.dict("sys.modules", win32api=api, win32gui=gui, win32con=Mock()), \
                patch("src.utils.pet_scan.time.sleep"):
            self.book.frame.return_value = hovered
            GameBook.click(self.book, menu, "toggle")
            self.assertEqual(api.mouse_event.call_count, 2)
            gui.WindowFromPoint.assert_called_once_with((954, 1133))
            api.reset_mock()
            covered = hovered.copy()
            covered[1044:1082, 835:873] = (50, 50, 190)
            moved = np.roll(hovered, 10, axis=1)
            changed = hovered.copy()
            changed[100:150, 825:1228] = 255
            for frame in (covered, moved, changed, self.derby):
                self.book.frame.return_value = frame
                with self.assertRaises(Unreadable):
                    GameBook.click(self.book, menu, "toggle")
                api.mouse_event.assert_not_called()
            self.book.frame.side_effect = [covered, hovered]
            GameBook.click(self.book, menu, "toggle")
            self.assertEqual(api.mouse_event.call_count, 2)

    def test_stuck_tab_times_out_without_retry_or_shortcut(self):
        self.book.frame.return_value = self.derby
        with patch("src.utils.pet_scan.time.monotonic", side_effect=range(10)):
            with self.assertRaisesRegex(Unreadable, "confirm Talents"):
                self.book.open_talents(self.report)
        self.book.click.assert_called_once()
        self.book.press_pets.assert_not_called()

    def test_shortcut_checks_focus_immediately_before_input(self):
        keys, api = Mock(), Mock()
        api.GetAsyncKeyState.return_value = 0
        with patch.dict("sys.modules", pyautogui=keys, win32api=api, win32con=Mock()):
            self.book.wait.side_effect = RuntimeError("Focus lost")
            with self.assertRaisesRegex(RuntimeError, "Focus lost"):
                GameBook.press_pets(self.book)
            keys.press.assert_not_called()
            self.book.wait.side_effect = None
            GameBook.press_pets(self.book)
            keys.press.assert_called_once_with("i", _pause=False)
