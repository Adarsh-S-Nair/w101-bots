"""Run both game startup paths against a fake launcher, vault and keyboard."""
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from src.core.action_result import ActionResult
from src.core.element import BoundingBox
from src.launcher_activity import parse_event


class GameLoginTests(unittest.TestCase):
    def setUp(self):
        self.config = Mock(LAUNCHER_PATH=str(Path("Wizard101.exe").resolve()),
                           USERNAME="legacy", PASSWORD="ignored")
        self.win = Mock()
        self.win.GetForegroundWindow.return_value = 42
        self.win.GetAncestor.return_value = 42
        self.system = Mock()
        self.system.Process.return_value.exe.return_value = self.config.LAUNCHER_PATH
        self.gui = Mock()
        self.gui.click.side_effect = lambda x, y: setattr(self.gui.position, "return_value", (x, y))
        self.detector = Mock()
        self.detector.find_element.side_effect = self.detect
        self.logs = Mock()
        self.vault = Mock()
        self.vault.CredRead.return_value = dict(UserName="alice", CredentialBlob="Mock!2".encode("utf-16-le"))
        modules = patch.dict(sys.modules, {
            "pyautogui": self.gui, "win32gui": self.win, "psutil": self.system,
            "win32process": Mock(GetWindowThreadProcessId=Mock(return_value=(5, 10))),
            "win32cred": self.vault, "config": SimpleNamespace(config=self.config),
            "src.utils.logger": SimpleNamespace(logger=self.logs),
            "src.detection.ui_detector": SimpleNamespace(UIDetector=lambda: self.detector),
            "src.automation.enter_game_automation": Mock(),
        })
        modules.start()
        self.addCleanup(modules.stop)
        from src.core.bot_framework import BotFramework
        self.framework = BotFramework
        sleep = patch("src.utils.game_login.time.sleep")
        sleep.start()
        self.addCleanup(sleep.stop)
        self.remembered = True
        self.stuck = False

    def detect(self, criteria, silent):
        name = criteria.name
        clicks = self.gui.click.call_count
        typed = self.gui.write.call_count
        if name == "username_field":
            if typed or (self.remembered and not self.gui.press.called):
                return None
            box = BoundingBox(20, 20, 164, 42)
        elif name == "password_field":
            if not self.stuck and ((not clicks and self.remembered) or (clicks and self.gui.position()[1] != 41)):
                return None
            box = BoundingBox(20, 70, 163, 41)
        elif name == "password_field_focused":
            box = BoundingBox(20, 67, 284, 47)
        elif name == "login_button":
            box = BoundingBox(25, 125, 138, 49)
        else:
            raise AssertionError(name)
        return SimpleNamespace(center=box.center, bounding_box=box)

    def run_game(self, bot):
        framework = self.framework(bot)
        launcher, login, enter = framework.core_modules
        ok = ActionResult.success_result("ok")
        launcher.execute = Mock(return_value=ok)
        self.detector.is_element_present.side_effect = [False, True]
        login.click_play_button = Mock(return_value=ok)
        enter.execute.return_value = ok
        with patch("src.core.bot_framework.ProcessUtils.is_wizard101_running", return_value=False):
            return framework.run_core_workflow()

    def typed(self):
        return "".join(call.args[0] for call in self.gui.write.call_args_list)

    def test_farming_replaces_remembered_name_and_password(self):
        self.assertTrue(self.run_game("farming").success)
        self.gui.hotkey.assert_any_call("ctrl", "a")
        self.assertEqual(self.typed(), "aliceMock!2")
        self.gui.click.assert_called_with(94, 149)
        self.assertNotIn("Mock!2", str(self.logs.mock_calls))
        self.assertNotIn("alice", str(self.logs.mock_calls))

    def test_gardening_uses_same_account_for_blank_form(self):
        self.remembered = False
        self.assertTrue(self.run_game("gardening").success)
        self.gui.hotkey.assert_not_called()
        self.assertEqual(self.typed(), "aliceMock!2")

    def test_wrong_executable_blocks_all_input(self):
        self.system.Process.return_value.exe.return_value = "other.exe"
        self.assertFalse(self.run_game("farming").success)
        self.gui.click.assert_not_called()
        self.gui.write.assert_not_called()

    def test_focus_loss_during_password_aborts_submission(self):
        def interrupt(char, **kwargs):
            if char == "M":
                self.win.GetForegroundWindow.return_value = 99
        self.gui.write.side_effect = interrupt
        self.assertFalse(self.run_game("gardening").success)
        self.assertEqual(self.typed(), "aliceM")
        self.assertNotEqual(self.gui.click.call_args.args, (94, 149))

    def test_placeholder_still_present_never_types_password(self):
        self.stuck = True
        self.assertFalse(self.run_game("farming").success)
        self.assertEqual(self.typed(), "alice")

    def test_vault_failure_stops_instead_of_using_old_environment(self):
        self.vault.CredRead.side_effect = OSError("sensitive")
        self.assertFalse(self.run_game("gardening").success)
        self.gui.write.assert_not_called()
        self.assertNotIn("sensitive", str(self.logs.mock_calls))
        self.assertEqual(parse_event("Core module LoginAutomation failed: Wizard101 account unavailable").code,
                         "login.storage")

    def test_running_game_skips_vault(self):
        framework = self.framework("gardening")
        launcher, login, _ = framework.core_modules
        launcher.set_initial_state(True)
        login.set_initial_state(True)
        self.assertTrue(launcher.execute().success)
        self.assertTrue(login.execute().success)
        self.vault.CredRead.assert_not_called()

    def test_login_timeout_cannot_count_as_success(self):
        login = self.framework("farming").core_modules[1]
        self.detector.is_element_present.return_value = False
        self.assertFalse(login.is_logged_in())
        result = login.wait_for_login_completion(timeout=0)
        self.assertFalse(result.success)
        self.assertEqual(parse_event(result.message).code, "game.unconfirmed")
