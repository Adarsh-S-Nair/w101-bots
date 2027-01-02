"""Offline wizard switching and Character book regressions. No desktop input."""
import os
import time
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

import numpy as np

from src.utils.character_stats import Backpack, Balances, panel_balances
from src.utils.game_session import GameSession
from src.utils.wizard_reader import _parse, book_matches, sample_wizard, selected_wizard_matches
from src.wizard_profiles import EXPECTED_ENV, Profiles, Wizard, account_folder, data_folder


class WizardTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        settings = patch.dict(os.environ, LOCALAPPDATA=temp.name, QT_QPA_PLATFORM="offscreen")
        settings.start()
        self.addCleanup(settings.stop)
        self.fire = Wizard("Robin Dawn", "Fire", 135, "photo", "badge")
        self.ice = Wizard("Robin Frost", "Ice", 1)
        self.profiles = Profiles()
        self.profiles.bind()

    def test_quest_book_updates_only_the_selected_profile(self):
        from contextlib import redirect_stdout
        import io
        from src.launcher_control import QUEST_BOOK, report_book
        from src.launcher_wizards import WizardMonitor
        from PySide6.QtCore import QObject

        window = QObject()
        window.game_monitor = Mock()
        window.energy = Mock()
        self.profiles.remember(self.fire)
        self.profiles.remember(self.ice, select=True)
        self.profiles.bind()
        monitor = WizardMonitor(window, self.profiles)
        frame = np.zeros((1440, 3440, 3), np.uint8)
        with patch("src.utils.character_stats.panel_balances", return_value=None), \
                redirect_stdout(io.StringIO()) as stream:
            report_book(frame, self.fire)
            self.assertEqual(stream.getvalue(), "")
            report_book(frame, Wizard(self.ice.name, "Ice", 2))
        message = stream.getvalue().removeprefix(QUEST_BOOK)
        monitor.quest_book(message)
        updated = Profiles().entries[self.ice.key]
        self.assertEqual(updated.level, 2)
        self.assertTrue(updated.portrait.startswith("data:image/jpeg;base64,"))
        window.game_monitor.set_wizard.assert_called_once_with(updated)
        self.profiles.remember(self.fire, select=True)
        monitor.quest_book(message)
        self.assertEqual(Profiles().active, self.fire.key)
        self.assertEqual(window.game_monitor.set_wizard.call_count, 1)

    def test_both_banners_resolve_to_same_identity_across_levels(self):
        with patch("src.utils.wizard_reader._text", side_effect=[
                "ROBIN FROST", "NOVICE (LEVEL 1)", "THAUMA TURGE",
                "ROBIN FROST", "LEVEL 2 (NOVICE THAUMATURGE)",
                "ROBIN FROST", "LEVEL 3 (NOVICE UNKNOWN)"]):
            first = _parse([None]*3, True)
            second = _parse([None]*2, False)
            self.assertIsNone(_parse([None]*2, False))
        self.assertEqual(first, self.ice)
        self.assertEqual(second.key, first.key)
        self.assertEqual(second.level, 2)
        self.assertNotEqual(first.key, Wizard(first.name, "Fire", 1).key)

    def test_split_selection_school_requires_full_known_suffix(self):
        with patch("src.utils.wizard_reader._text", side_effect=[
                "ROBIN DAWN", "LEVEL 151 (PARAGON P YROMANCER)",
                "ROBIN DAWN", "LEVEL 151 (PARAGON YROMANCER)",
                "ROBIN DAWN", "LEVEL 151 (PARAGON XPYROMANCER)"]):
            self.assertEqual(_parse([None]*2, False), Wizard("Robin Dawn", "Fire", 151))
            self.assertIsNone(_parse([None]*2, False))
            self.assertIsNone(_parse([None]*2, False))

    def test_never_forget_a_portrait_when_selection_only_shows_the_name(self):
        self.profiles.remember(self.fire, 700)
        self.profiles.remember(self.ice)
        self.assertEqual(Profiles().active, self.fire.key)
        self.profiles.remember(Wizard(self.fire.name, "Fire", 136))
        saved = Profiles()
        self.assertEqual(len(saved.entries), 2)
        self.assertEqual(saved.entries[saved.active].portrait, "photo")
        self.assertEqual(saved.entries[saved.active].level, 136)
        self.assertEqual(saved.crowns, 700)
        self.assertEqual(saved.bind(), account_folder())

    def test_centered_full_energy_and_small_gold_balance(self):
        panel = np.full((790, 540, 3), 160, np.uint8)
        with patch("src.utils.character_stats._text", side_effect=["40/40", "2/\n300,000", "400"]) as read:
            balances, timer = panel_balances(panel, 100)
        self.assertGreater(read.call_args_list[0].args[0].shape[1], 300)
        self.assertIsNone(timer)
        self.assertEqual(balances, Balances(40, 40, 2, 300000, 400, 100))

    def test_selection_requires_unchanged_wizard_before_play(self):
        session = GameSession("client", 32)
        frame = Mock(session=session)
        os.environ[EXPECTED_ENV] = self.fire.key
        selected = ("selection", ("selection", 1), self.fire, None)
        changed = ("selection", ("selection", 2), self.ice, None)
        with patch("src.utils.game_capture.observe_window", return_value=("focused", frame)), \
                patch("src.utils.wizard_reader.sample_wizard", side_effect=[
                    selected, selected, selected, changed, changed]):
            self.assertTrue(selected_wizard_matches(session))
            self.assertFalse(selected_wizard_matches(session))
            self.assertFalse(selected_wizard_matches(session))

    def test_save_and_exit_rejects_another_wizards_book(self):
        os.environ[EXPECTED_ENV] = self.ice.key
        image = np.zeros((1440, 3440, 3), np.uint8)
        with patch("src.utils.wizard_reader._parse", side_effect=[self.fire, self.ice, None]):
            self.assertFalse(book_matches(image))
            self.assertTrue(book_matches(image))
            self.assertFalse(book_matches(image))

    def test_unrelated_screens_never_run_ocr(self):
        frame = Mock(width=3440, height=1440)
        frame.capture.side_effect = lambda r: np.zeros((r[3], r[2], 3), np.uint8)
        with patch("src.utils.wizard_reader._text") as read:
            self.assertEqual(sample_wizard(frame)[0], "world")
            read.assert_not_called()

    def test_switch_rebinds_only_character_data_and_drops_old_readers(self):
        from PySide6.QtWidgets import QApplication
        from launcher import Launcher, GardenAuto
        from src.garden_status import history_path
        from src.garden_auto import local_folder
        from src.pet_builds import builds_path
        from src.desktop import home_state
        app = QApplication.instance() or QApplication([])
        with patch("launcher.detect_game", return_value=GameSession("closed")):
            w = Launcher(GardenAuto(local_folder()), self.profiles)
            self.addCleanup(w.deleteLater)
            w.energy.start(data_folder())
            monitor = w.wizards
            monitor.entering(GameSession("client", 7))
            monitor.receive(("loading", ("selection",), None, None), 999)
            self.assertEqual(monitor.status, "selection")
            fire = Balances(12, 130, 8200, 525000, 90, 1000)
            monitor.receive(("book", ("book", 1), self.fire, (fire, 90)), 1000)
            w.energy.record_backpack(Backpack(23, 80), 1001)
            reader_types = [type(r.monitor) for r in w.observer.readers]
            old_watch = w.pets.library.watch
            w.gear.draft = {"sets": []}
            monitor.receive(("selection", ("selection", 2), self.ice, None), 1002)
            self.assertEqual(monitor.status, "selection")
            self.assertFalse(monitor.select(self.ice.key))
            self.assertEqual(self.profiles.active, self.fire.key)
            w.gear.draft = None
            monitor.receive(("selection", ("selection", 2), None, None), 1002)
            self.assertEqual(monitor.status, "selection")
            self.assertFalse(monitor.confirmed)
            self.assertEqual(monitor.wallet()["gold"], 8200)
            self.assertIn(self.ice.name, monitor.blocker)
            self.assertEqual(data_folder(), account_folder())
            self.assertTrue(monitor.select(self.ice.key))
            self.assertEqual(monitor.wallet(), {"crowns": 90})
            self.assertNotEqual(data_folder(), account_folder())
            self.assertEqual(data_folder(), w.pets.library.path.parent)
            self.assertEqual(data_folder(), builds_path().parent)
            self.assertEqual(data_folder(), history_path().parent)
            self.assertEqual(data_folder(), w.gear.path.parent)
            self.assertEqual(local_folder(), w.schedule.folder)
            self.assertEqual(data_folder(), w.companion.controls.folder)
            self.assertNotIn(old_watch, [r.monitor for r in w.observer.readers])
            self.assertEqual(w.companion.marker.parent, account_folder())
            self.assertEqual(os.environ[EXPECTED_ENV], self.ice.key)
            monitor.receive(("world", None, None, None), 1003)
            self.assertTrue(monitor.confirmed)
            ice = Balances(40, 40, 2, 300000, 85, 1004)
            monitor.receive(("book", ("book", 3), self.ice, (ice, None)), 1004)
            self.assertEqual(w.energy.gear.maximum, 40)
            self.assertTrue(monitor.select(self.fire.key))
            self.assertFalse(monitor.confirmed)
            self.assertEqual(monitor.wallet()["gold"], 8200)
            self.assertEqual(monitor.snapshot()["detected"], self.ice.key)
            monitor.receive(("book", ("book", 4), self.ice, (Balances(40, 40, 3, 300000, 85, 1006), None)), 1006)
            self.assertEqual(Profiles().active, self.fire.key)
            self.assertEqual(monitor.wallet()["gold"], 8200)
            self.assertTrue(monitor.select(self.ice.key))
            self.assertTrue(monitor.confirmed)
            monitor.focus(GameSession("client", 8))
            self.assertFalse(monitor.confirmed)
            self.assertFalse(any(r.active for r in w.observer.readers
                                 if r.monitor not in (monitor, w.observer.quest)))
            monitor.entering(GameSession("client", 8))
            monitor.receive(("world", None, None, None), 1005)
            self.assertTrue(monitor.confirmed)
            self.assertEqual(home_state(w)["lastExit"]["gold"], 3)
            monitor.reset("closed")
            w.observer.identity = ("closed",)
            monitor.select(self.fire.key)
            app.processEvents()
            self.assertEqual(w.energy.gear.maximum, 130)
            self.assertEqual(w.energy.backpack.used, 23)
            self.assertEqual(monitor.wallet()["gold"], 8200)
            self.assertEqual(monitor.wallet()["crowns"], 85)
            self.assertEqual(data_folder(), account_folder())
            self.assertCountEqual([type(r.monitor) for r in w.observer.readers], reader_types)
            self.assertIn(w.observer.patrols, [r.monitor for r in w.observer.readers])
            w.process = Mock()
            monitor.select(self.ice.key)
            self.assertEqual(self.profiles.active, self.fire.key)
            w.process = None

    def test_live_helper_caches_words_but_not_a_changed_count_or_client(self):
        from src.launcher_observer import QuestHelper
        monitor = QuestHelper(Mock(desktop=None))
        frame = Mock(width=3440, height=1440, session=GameSession("client", 7))
        pixels = np.zeros((37, 1280, 3), np.uint8)
        pixels[7:30, 550:730] = [0, 255, 255]
        frame.capture.side_effect = lambda rect: pixels if rect[1] == 1061 else np.zeros_like(pixels)
        with patch("src.utils.quest_reader.recognize", side_effect=[
                "Defeat Lost Soul (0 of 2)\n", "Defeat Lost Soul (1 of 2)"]) as ocr:
            monitor.receive(monitor.sample(frame), 0)
            monitor.receive(monitor.sample(frame), 1)
            self.assertEqual(ocr.call_count, 1)
            self.assertEqual(monitor.objective, "Defeat Lost Soul (0 of 2)")
            pixels[9:12, 716:719] = 0
            monitor.receive(monitor.sample(frame), 2)
            monitor.reset("background")
            self.assertEqual(monitor.objective, "Defeat Lost Soul (1 of 2)")
            monitor.reset("closed")
            self.assertIsNone(monitor.objective)

    def test_navigation_can_verify_in_worker_but_never_run_with_wrong_profile(self):
        import json
        from PySide6.QtWidgets import QApplication, QWidget
        from launcher import Launcher, GardenAuto
        from src.garden_auto import local_folder
        from src.desktop import Bridge
        app = QApplication.instance() or QApplication([])
        self.profiles.remember(self.fire)
        self.profiles.remember(self.ice, select=True)
        self.profiles.bind()
        session = GameSession("client", 7)
        with patch("launcher.detect_game", return_value=session), \
                patch("src.utils.game_session.detect_game", return_value=session), \
                patch("src.companion_controls.desktop_blocker", return_value=""), \
                patch("launcher.start_process") as launch, patch("launcher.save_settings"):
            w = Launcher(GardenAuto(local_folder()), self.profiles)
            self.addCleanup(w.deleteLater)
            w.observer.identity = ("focused", 7)
            w.wizards.focus(session)
            w.select("Questing")
            view = QWidget(w)
            view.show()
            bridge = Bridge(w, view)
            bridge.ready = True
            state = bridge.snapshot()
            self.assertFalse(state["wizardBlock"])
            self.assertIsNotNone(state["action"])
            self.assertFalse(state["navigationBlock"])
            self.assertNotIn("battle", state)
            self.assertNotIn("creatures", state)
            w.wizards.detected = self.fire.key
            self.assertTrue(bridge.snapshot()["navigationBlock"])
            bridge.command("navigate", json.dumps(self.ice.key))
            launch.assert_not_called()
            w.wizards.detected = None
            w.observer.identity = None  # stale observation after switching windows
            self.assertFalse(bridge.snapshot()["navigationBlock"])
            from PySide6.QtCore import QRect
            w.overlay.open((42, 7), QRect(0, 0, 1200, 780), minimized=True)
            with patch.object(w.game_monitor, "present", return_value=False):
                with patch("src.utils.game_session.detect_game", return_value=GameSession("closed")):
                    bridge.command("navigate", json.dumps(self.ice.key))
                self.assertIn("Open one Wizard101", bridge.snapshot()["status"][0])
                self.assertTrue(w.overlay.active)
                with patch("src.utils.game_session.detect_game", return_value=GameSession("client", 8)):
                    bridge.command("navigate", json.dumps(self.ice.key))
                self.assertTrue(w.overlay.active)
                self.assertIn("session changed", bridge.snapshot()["status"][0])
                launch.assert_not_called()
                bridge.command("navigate", json.dumps(self.ice.key))
                self.assertFalse(w.overlay.active)
            launch.assert_called_once()
            command = launch.call_args.args[0]
            self.assertEqual(command[command.index("--quest-profile")+1], self.ice.key)
            self.assertEqual(command[command.index("--quest-pid")+1], "7")
            self.assertIn("--navigation-runs", command)
            self.assertIn("--learned-navigation", command)
            self.assertIn("--custom-only", command)
            w.monitor.stop()
            w.process = None

    def test_manual_play_all_can_switch_but_scheduled_gardening_cannot(self):
        from PySide6.QtWidgets import QApplication
        from launcher import Launcher, GardenAuto
        from src.garden_auto import local_folder

        app = QApplication.instance() or QApplication([])
        self.profiles.remember(self.fire)
        self.profiles.remember(self.ice)
        self.profiles.bind()
        client = GameSession("client", 7)
        steps = dict(garden=True, runs=0, petStep=None, trivia=False)
        with patch("launcher.detect_game", return_value=client), patch("launcher.record_task"), \
                patch("src.play_all.detect_game", return_value=client), patch("src.play_all.blocked", return_value=""), \
                patch("src.play_all.plan", return_value=steps), patch("launcher.start_process") as launch:
            w = Launcher(GardenAuto(local_folder()), self.profiles)
            self.addCleanup(w.deleteLater)
            w.wizards.focus(client)
            w.wizards.detected = self.ice.key
            w.select("Gardening")
            w.toggle_run(automatic=True)
            launch.assert_not_called()
            with patch.object(w.game_monitor, "present", return_value=False):
                w.play_all.start()
            launch.assert_called_once()
            command = launch.call_args.args[0]
            self.assertIn("--garden-auto", command)
            self.assertEqual(command[command.index("--run-wizard")+1], self.fire.key)
            w.monitor.stop()
            w.process = None
            w.play_all.end()

    def test_shared_manual_choice_closed_and_in_game(self):
        import json
        from PySide6.QtWidgets import QApplication, QWidget
        from launcher import Launcher, GardenAuto
        from src.companion_api import Unavailable
        from src.desktop import Bridge
        from src.garden_auto import local_folder

        app = QApplication.instance() or QApplication([])
        self.profiles.remember(self.fire)
        self.profiles.remember(self.ice)
        self.profiles.bind()
        closed = GameSession("closed")
        with patch("launcher.detect_game", return_value=closed), \
                patch("src.companion_controls.detect_game", return_value=closed), \
                patch("src.companion_controls.desktop_blocker", return_value=""), \
                patch("launcher.start_process", side_effect=AssertionError("Unexpected worker")):
            w = Launcher(GardenAuto(local_folder()), self.profiles)
            self.addCleanup(w.deleteLater)
            w.energy.start(data_folder())
            w.observer.identity = ("closed",)
            view = QWidget(w)
            view.show()
            desktop = Bridge(w, view)
            desktop.ready = True
            phone = w.companion.controls

            def pick(key):
                return phone.action(dict(ticket=phone.state()["ticket"], name="wizard", value=key))

            self.assertTrue(phone.state()["profiles"]["canSwitch"])
            pick(self.ice.key)
            self.assertEqual(desktop.snapshot()["wizardId"], self.ice.key)
            self.assertEqual(Profiles().active, self.ice.key)
            self.assertEqual(data_folder(), phone.folder)
            with self.assertRaises(Unavailable):
                pick("fire-unknown")
            with self.assertRaises(Unavailable):
                pick([])
            stale = phone.state()["ticket"]
            desktop.command("wizard", json.dumps(self.fire.key))
            self.assertEqual(phone.state()["profiles"]["active"], self.fire.key)
            with self.assertRaises(Unavailable):
                phone.action(dict(ticket=stale, name="wizard", value=self.ice.key))

            w.observer.identity = ("focused", 7)
            monitor = w.wizards
            monitor.focus(GameSession("client", 7))
            w.dashboard.rows["Questing"].session_changed("client")
            w.observer.world = (monitor.session, time.monotonic())
            self.assertTrue(monitor.blocker)
            self.assertTrue(desktop.snapshot()["home"]["canExit"])
            monitor.receive(("selection", ("selection", 1), self.ice, None), 1)
            monitor.receive(("world", None, None, None), 2)
            self.assertFalse(desktop.snapshot()["home"]["canExit"])
            self.assertIn(self.ice.name, desktop.snapshot()["home"]["exitBlock"])
            state = phone.state()
            self.assertEqual(state["profiles"]["active"], self.fire.key)
            self.assertEqual(state["profiles"]["detected"], self.ice.key)
            self.assertTrue(state["profiles"]["canSwitch"])
            self.assertFalse(state["wizardBlock"])
            self.assertIn(self.ice.name, monitor.blocker)
            self.assertFalse(monitor.confirmed)
            self.assertFalse(state["canExit"])
            w.gear.start()
            self.assertFalse(w.gear.enabled)
            with patch.object(w.pets.library, "_launch_worker") as pet:
                w.pets.library.start()
                args = pet.call_args.args[0]
                self.assertEqual(args[args.index("--run-wizard")+1], self.fire.key)
            with patch("launcher.start_process") as launch, patch("launcher.record_task"), \
                    patch.object(w.game_monitor, "present", return_value=False):
                phone.action(dict(ticket=phone.state()["ticket"], name="questing"))
                args = launch.call_args.args[0]
                self.assertEqual(args[args.index("--run-wizard")+1], self.fire.key)
                w.monitor.stop()
                w.process = None
                w.lock(False)
            w.select("Home")
            pick(self.ice.key)
            self.assertTrue(monitor.confirmed)
            self.assertFalse(phone.state()["wizardBlock"])
            desktop.command("wizard", json.dumps(self.fire.key))
            self.assertEqual(Profiles().active, self.fire.key)
            self.assertFalse(monitor.confirmed)
            w.observer.identity = ("closed",)
            monitor.reset("closed")
            self.assertEqual(monitor.snapshot()["active"], self.fire.key)
            self.assertIsNone(monitor.detected)
            self.assertFalse(monitor.blocker)
            app.processEvents()
