"""Exercise the character reader and guarded exit without touching Wizard101."""
from dataclasses import replace
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, call, patch

import numpy as np

from src import launcher_exit as leave
from src.energy import Gear
from src.launcher_energy import EnergyMonitor
from src.utils import character_stats as stats
from src.utils.backpack import Backpack


SAMPLE = stats.Balances(150, 255, 12345, 500000, 6150, 5000)


class CharacterTests(unittest.TestCase):
    def test_quit_only_requires_matching_book_and_world(self):
        game = Mock(area=(0, 0, 3440, 1440))
        with patch.object(leave, "garden_menu_open", return_value=False), \
                patch.object(leave, "locate_control", return_value=None), \
                patch("src.automation.wizard_switch._identify", return_value=(Mock(key="active"), None)), \
                patch("src.utils.pve_reader.book_open", return_value=False), \
                patch("src.automation.wizard_switch._world", return_value=False) as world, \
                patch.object(leave, "_quit_and_exit") as quit_game:
            with self.assertRaisesRegex(RuntimeError, "profile"):
                leave._quit_verified(game, "other")
            with self.assertRaisesRegex(RuntimeError, "world"):
                leave._quit_verified(game, "active")
            quit_game.assert_not_called()
            world.return_value = True
            leave._quit_verified(game, "active")
            quit_game.assert_called_once_with(game)

    def test_backpack_snapshot_and_legacy_balances(self):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            path = folder / "character.json"
            SAMPLE.save(folder)
            old = json.loads(path.read_text())
            del old["backpack"]
            path.write_text(json.dumps(old))
            self.assertEqual(stats.Balances.load(folder), SAMPLE)
            for used, status in [(0, "ok"), (161, "ok"), (162, "low"), (180, "full"), (187, "full")]:
                reading = replace(SAMPLE, backpack=Backpack(used, 180))
                reading.save(folder)
                saved = stats.Balances.load(folder)
                self.assertEqual(saved, reading)
                self.assertEqual(saved.snapshot()["backpack"], dict(used=used, capacity=180, status=status))
            for invalid in [False, dict(used=True, capacity=180), dict(used=1, capacity=0)]:
                path.write_text(json.dumps(dict(old, backpack=invalid)))
                self.assertIsNone(stats.Balances.load(folder))

    def test_backpack_alert_only_on_entering_warning_or_full(self):
        monitor = Mock(backpack=None)
        for used, alert in [(90, ""), (162, "nearly full"), (167, ""), (180, "full"), (185, ""),
                            (125, ""), (177, "nearly full")]:
            worker = leave.ExitWorker(monitor)
            current = replace(SAMPLE, backpack=Backpack(used, 180))
            worker._record(current, 243)
            self.assertEqual(bool(worker.backpack_alert), bool(alert))
            self.assertIn(alert, worker.backpack_alert)
            monitor.backpack = current.backpack

    def test_reader_requires_the_book_and_matching_hud(self):
        frame = np.full((900, 700, 3), 210, np.uint8)
        self.assertIsNone(stats.read_balances(frame, 5000))
        for key, x, y in stats.BOOK.anchors:
            ink = stats.BOOK.masks[key]
            h, w = ink.shape
            u, v = int(x-w/2)-1050, int(y-h/2)-390
            frame[v:v+h, u:u+w][ink > 0] = 0
        for hud, gold, crowns, expected in [
            (150, "12 ,345/\n500,000", "6,150", (SAMPLE, 243)),
            (149, "12,345/500,000", "6,150", None),
            (150, "12,345/500,000", "6,l50", None),
            (150, "12,345/50,00", "6,150", None),
            (150, "12,345/500", "6,150", None),
        ]:
            with patch.object(stats, "hud_energy", return_value=hud), patch.object(
                    stats, "_text", side_effect=["150/255", gold, crowns, "4:03"]):
                self.assertEqual(stats.read_balances(frame, 5000), expected)

    def test_snapshot_survives_restart_and_matches_refill_clock(self):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            monitor = EnergyMonitor()
            monitor.start(folder)
            monitor.gear = Gear(regular=190)
            monitor.skip_pending = True
            monitor.record_exit(SAMPLE, 243)
            restored = EnergyMonitor()
            restored.start(folder)
            self.assertEqual(restored.last_exit, SAMPLE)
            self.assertEqual(restored.gear, Gear("energy", 190, 255))
            self.assertFalse(monitor.skip_pending)
            self.assertEqual(restored.state.forecast(now=5242)["current"], 150)
            self.assertEqual(restored.state.forecast(now=5243)["current"], 151)
            self.assertTrue(restored.state.synced)
            with patch("src.launcher_energy.time.time", return_value=5242):
                self.assertEqual(restored.snapshot()["nextAt"], 5243)
            # A late first HUD sample on reopening must not reset the clock.
            restored.accept((1, 151), 5399)
            restored.accept((1, 151), 5400)
            with patch("src.launcher_energy.time.time", return_value=5400):
                self.assertEqual(restored.snapshot()["nextAt"], 5693)
            self.assertFalse(restored.state.observe(144, 5420).synced)
            with self.assertRaisesRegex(ValueError, "Ctrl"):
                restored.record_exit(replace(SAMPLE, cap=190), 90)
            self.assertEqual(stats.Balances.load(folder), SAMPLE)
            (folder / "character.json").write_text('{"seen":false}')
            self.assertIsNone(stats.Balances.load(folder))


class SaveExitTests(unittest.TestCase):
    def setUp(self):
        self.game = Mock()
        self.actions = Mock()
        for name, value in [("BOOK", Mock(locate=Mock(return_value=None))),
                            ("forget_client", Mock()),
                            ("hud_energy", Mock(return_value=150)),
                            ("_press", self.actions.press), ("_click_control", self.actions.quit),
                            ("garden_menu_open", Mock(return_value=False)),
                            ("locate_control", Mock(return_value=None)),
                            ("detect_game", Mock(return_value=self.game.session)),
                            ("read_balances", Mock(return_value=(SAMPLE, 243)))]:
            item = patch.object(leave, name, value)
            item.start()
            self.addCleanup(item.stop)
        self.modules = patch.dict(sys.modules, pyautogui=Mock(press=self.actions.key))
        self.modules.start()
        self.addCleanup(self.modules.stop)
        pid = patch.object(leave.psutil, "pid_exists", return_value=False)
        pid.start()
        self.addCleanup(pid.stop)

    def run_exit(self):
        leave.save_and_exit(self.game, self.actions.save, Mock())

    def test_unconfirmed_profile_is_verified_before_gear_and_again_before_save(self):
        leave.BOOK.locate.side_effect = [None, None, True, None, None]
        with patch.object(leave, "book_matches", return_value=True) as matches:
            leave.save_and_exit(self.game, self.actions.save, Mock(), profile="fire-adamraven")
        self.assertEqual([c.args[1] for c in matches.call_args_list], ["fire-adamraven"] * 2)
        self.assertEqual([c.args[1] for c in self.actions.press.call_args_list], ["C", "C", "3", "C", "C"])
        self.actions.save.assert_called_once()

    def test_wrong_wizard_stops_before_gear_save_or_quit(self):
        leave.BOOK.locate.side_effect = [None, True]
        with patch.object(leave, "book_matches", return_value=False), \
                self.assertRaisesRegex(RuntimeError, "selected wizard"):
            leave.save_and_exit(self.game, self.actions.save, Mock(), profile="fire-adamraven")
        self.actions.press.assert_called_once_with(self.game, "C")
        self.actions.save.assert_not_called()
        self.actions.quit.assert_not_called()

    def test_order_and_initially_open_book(self):
        leave.BOOK.locate.side_effect = [True, None, None]
        self.run_exit()
        g = self.game
        leave.forget_client.assert_called_once_with(g.session)
        self.assertEqual(self.actions.mock_calls, [
            call.press(g, "C"), call.press(g, "3", ctrl=True), call.press(g, "C"),
            call.save(SAMPLE, 243), call.press(g, "C"), call.key("esc"),
            call.quit(g, "quit", 8), call.quit(g, "exit", 45)])

    def test_verified_backpack_before_character_and_exit(self):
        from tests.offline.test_garden_backpack import book
        bag = book("90/180")
        world = np.zeros_like(bag)
        g = self.game
        g.frame.side_effect = [world, bag, bag, bag, bag, world, world, world, world]
        with patch("src.utils.backpack._text", side_effect=["91/180", "90/180", "90/180"]):
            self.run_exit()
        self.assertEqual(self.actions.mock_calls, [
            call.press(g, "3", ctrl=True), call.press(g, "B"), call.press(g, "B"), call.press(g, "C"),
            call.save(replace(SAMPLE, backpack=Backpack(90, 180)), 243), call.press(g, "C"),
            call.key("esc"), call.quit(g, "quit", 8), call.quit(g, "exit", 45)])

    def test_unreadable_backpack_does_not_invent_a_count_or_block_balances(self):
        from tests.offline.test_garden_backpack import book
        bag = book("90/180")
        world = np.zeros_like(bag)
        self.game.frame.side_effect = [world] + [bag]*7 + [world]*4
        with patch("src.utils.backpack._text", side_effect=["90/180", "9/180"]*3):
            self.run_exit()
        self.actions.save.assert_called_once_with(SAMPLE, 243)

    def test_stuck_backpack_does_not_send_quit(self):
        from tests.offline.test_garden_backpack import book
        bag = book("90/180")
        self.game.frame.side_effect = [np.zeros_like(bag)] + [bag]*8
        with patch("src.utils.backpack._text", return_value="90/180"), self.assertRaisesRegex(
                RuntimeError, "closed"):
            self.run_exit()
        self.actions.save.assert_not_called()
        self.actions.quit.assert_not_called()

    def test_backpack_ocr_timeout_closes_bag_before_mandatory_checks(self):
        from tests.offline.test_garden_backpack import book
        bag = book("90/180")
        world = np.zeros_like(bag)
        self.game.frame.side_effect = [world, bag, bag] + [world]*4
        with patch("src.utils.backpack._text", side_effect=leave.OcrUnavailable):
            self.run_exit()
        self.actions.save.assert_called_once_with(SAMPLE, 243)
        self.assertEqual([c.args[1] for c in self.actions.press.call_args_list], ["3", "B", "B", "C", "C"])

    def test_more_in_retries_unreadable_timer_and_rollover(self):
        leave.read_balances.side_effect = [
            (SAMPLE, None), (SAMPLE, 601), (SAMPLE, 601), (replace(SAMPLE, seen=5001), 600)]
        self.assertEqual(leave._confirmed_balances(self.game), (replace(SAMPLE, seen=5001), 600))
        self.assertEqual(leave.read_balances.call_count, 4)

    def test_bad_timer_does_not_block_saving_verified_balances(self):
        leave.read_balances.side_effect = [(SAMPLE, 440), (SAMPLE, 220)] * 3
        self.assertEqual(leave._confirmed_balances(self.game), (SAMPLE, None))

    def test_changed_session_after_save_cannot_receive_quit(self):
        leave.detect_game.return_value = Mock()
        with self.assertRaisesRegex(RuntimeError, "session changed"):
            self.run_exit()
        self.actions.save.assert_called_once()
        leave.forget_client.assert_not_called()
        self.actions.key.assert_not_called()
        self.actions.quit.assert_not_called()

    def test_recovery_rechecks_game_before_focus_and_after_finish(self):
        session = self.game.session
        for before, after, activated, saved in [(None, None, False, False),
                                                (session, None, True, False),
                                                (session, session, True, True)]:
            session.activate.reset_mock()
            worker = leave.ExitWorker(Mock(), expected_session=session, recovered=True)
            with patch.object(leave, "remembered_client", side_effect=[before, after]), \
                    patch.object(leave, "FocusedGame", return_value=self.game), \
                    patch("src.utils.pet_snacks.locate", side_effect=[True, None, None]), \
                    patch.object(leave, "save_and_exit") as save:
                worker.run()
                self.assertEqual(session.activate.called, activated)
                self.assertEqual(save.called, saved, worker.error)
                self.assertEqual(bool(worker.error), not saved)

    def test_inconsistent_or_missing_readings_do_not_exit(self):
        leave.read_balances.side_effect = [(SAMPLE, 243), (replace(SAMPLE, gold=9), 243), None]*2
        with self.assertRaisesRegex(RuntimeError, "verify"):
            self.run_exit()
        self.actions.save.assert_not_called()
        self.actions.quit.assert_not_called()

    def test_failed_save_or_book_stuck_prevents_quit(self):
        self.actions.save.side_effect = OSError()
        with self.assertRaises(OSError):
            self.run_exit()
        self.actions.quit.assert_not_called()
        self.actions.save.side_effect = None
        leave.BOOK.locate.side_effect = [None] + [True]*5
        with self.assertRaisesRegex(RuntimeError, "closed"):
            self.run_exit()
        self.actions.quit.assert_not_called()

    def test_no_input_outside_world(self):
        leave.hud_energy.return_value = None
        with self.assertRaisesRegex(RuntimeError, "Enter"):
            self.run_exit()
        self.assertEqual(self.actions.mock_calls, [])


class KeyTests(unittest.TestCase):
    def test_interrupt_releases_ctrl_and_3(self):
        api = Mock(GetAsyncKeyState=Mock(return_value=0), MapVirtualKey=Mock(return_value=1))
        con = Mock(VK_CONTROL=17, KEYEVENTF_KEYUP=2)
        game = Mock()
        game.wait.side_effect = [None, None, None, RuntimeError("Stopped")]
        with patch.dict(sys.modules, win32api=api, win32con=con), self.assertRaises(RuntimeError):
            leave._press(game, "3", ctrl=True)
        self.assertEqual(api.keybd_event.call_args_list,
                         [call(17, 1, 0, 0), call(51, 1, 0, 0), call(51, 1, 2, 0), call(17, 1, 2, 0)])
