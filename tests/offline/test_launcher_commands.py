import json
import os
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from PySide6.QtNetwork import QLocalSocket
from PySide6.QtWidgets import QApplication, QWidget

from src.launcher_commands import Commands, dispatch, endpoint
from src.wizard_profiles import Wizard
from tools.wizard import parse


class CommandsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.window = QWidget()
        self.addCleanup(self.window.deleteLater)
        w = self.window
        w.process = None
        w.pets = Mock()
        w.pets.library.worker = None
        w.gear = SimpleNamespace(enabled=False)
        w.game_monitor = Mock()
        w.game_monitor.detail.text.return_value = "Following quest"
        w.wizards = Mock(blocker="", run_blocker="", detected=None, status="saved")
        wizard = Wizard("Adam IceBlade", "Ice", 1)
        w.wizards.profiles = SimpleNamespace(active=wizard.key, entries={wizard.key: wizard}, owner="main")
        w.select = Mock(side_effect=lambda name: setattr(w, "bot", name.lower()))
        w.toggle_run = Mock(side_effect=lambda **kw: setattr(w, "process", object()))
        w._start_creation = Mock()
        w.reveal = Mock()
        for name, value in (("src.companion_controls.blocked", ""),
                            ("src.utils.game_session.detect_game", SimpleNamespace(kind="client", pid=12, activate=lambda: False))):
            replaced = patch(name, return_value=value)
            replaced.start()
            self.addCleanup(replaced.stop)

    def test_quest_is_a_launcher_job_and_duplicate_does_not_toggle_or_stop(self):
        w = self.window
        body = vars(parse(["quest", "ice-adamiceblade", "--steps", "3"]))
        self.assertEqual(dispatch(w, body)["job"], "Questing")
        w.toggle_run.assert_called_once_with(quest_options=("ice-adamiceblade", 12, False, 3))
        with self.assertRaisesRegex(ValueError, "already running"):
            dispatch(w, body)
        self.assertEqual(dispatch(w, {"task": "show"})["step"], "Following quest")
        w.game_monitor.raise_.assert_called_once()
        w.reveal.assert_not_called()
        self.assertEqual(w.toggle_run.call_count, 1)

    def test_navigation_runs_are_explicit_and_reject_mixed_modes(self):
        body = vars(parse(["navigate", "ice-adamiceblade", "--stall-limit", "4"]))
        for change in [dict(runs=True), dict(runs=11), dict(enter_new=True), dict(profile="main")]:
            with self.assertRaises(ValueError):
                dispatch(self.window, dict(body, **change))
        self.assertEqual(dispatch(self.window, body)["job"], "Questing")
        self.window.toggle_run.assert_called_once_with(
            quest_options=("ice-adamiceblade", 12, False, None), navigation_runs=4)

    def test_navigation_in_overlay_defers_only_missing_book_to_worker(self):
        from src.launcher_commands import navigation_blocker
        w = self.window
        w.observer = SimpleNamespace(kind=None)
        w.overlay = SimpleNamespace(active=True)
        w.wizards.status = "unconfirmed"
        w.wizards.blocker = "Open the Character book"
        profile = w.wizards.profiles.active
        self.assertEqual(navigation_blocker(w), "")
        with self.assertRaisesRegex(ValueError, "Character book"):
            dispatch(w, vars(parse(["quest", profile])))
        w.wizards.status = "selection"
        self.assertIn("Enter the world", navigation_blocker(w))
        with self.assertRaisesRegex(ValueError, "Enter the world"):
            dispatch(w, vars(parse(["navigate", profile])))
        w.toggle_run.assert_not_called()

    def test_reject_owner_wrong_selection_and_arbitrary_commands(self):
        for body in ({"task": "delete"}, {"task": "run", "name": "delete"},
                     vars(parse(["quest", "main"])), vars(parse(["quest", "ice-adamiceblade", "--enter-new"])),
                     dict(vars(parse(["quest", "ice-adamiceblade"])), steps=True)):
            with self.assertRaises(ValueError):
                dispatch(self.window, body)
        self.window.toggle_run.assert_not_called()

    def test_main_custom_quest_uses_the_same_launcher_gate(self):
        w = self.window
        body = dict(task="run", name="questing", custom=True)
        self.assertEqual(dispatch(w, body)["job"], "Questing")
        with self.assertRaisesRegex(ValueError, "already running"):
            dispatch(w, dict(task="run", name="gardening", custom=False))
        w.toggle_run.assert_called_once_with(custom_only=True, stream=True)

    def test_enter_new_verifies_same_banner_before_selecting(self):
        from src.launcher_commands import select_new
        wizard = Wizard("Adam IceBlade", "Ice", 1)
        session = Mock()
        w = self.window.wizards
        w.detected, w.status = wizard.key, "selection"
        frame = SimpleNamespace(session=session)
        result = ("selection", ("selection", 3), wizard, None)
        with patch("src.utils.game_capture.observe_window", return_value=("focused", frame)), \
                patch("src.utils.wizard_reader.sample_wizard",
                      side_effect=[result, ("selection", ("selection", 4), None, None), result, result]):
            self.assertFalse(select_new(w, session, wizard.key))
            w.select.assert_not_called()
            self.assertTrue(select_new(w, session, wizard.key))
            w.select.assert_called_once_with(wizard.key)

    def test_creation_is_preview_by_default(self):
        from src.launcher_creation import CreationWorker
        w = self.window
        w._start_creation.side_effect = lambda *args, **kw: setattr(w, "process", CreationWorker(*args))
        self.assertEqual(dispatch(w, vars(parse("create Ice Adam Ice Blade".split())))["job"], "New wizard")
        self.assertFalse(w.process.request.submit)

    def test_local_status_and_single_use_connection(self):
        with patch("src.launcher_commands.endpoint", return_value=endpoint() + "-test-" + str(os.getpid())):
            from src.launcher_commands import endpoint as name
            server = Commands(self.window)
            self.addCleanup(server.close)
            socket = QLocalSocket()
            socket.connectToServer(name())
            self.assertTrue(socket.waitForConnected(1000))
            socket.write(b'{"task":"status"}\n{"task":"quest"}\n')
            socket.flush()
            from PySide6.QtTest import QTest
            QTest.qWait(120)
            self.assertEqual(json.loads(bytes(socket.readAll()))["job"], "")
            self.window.toggle_run.assert_not_called()
