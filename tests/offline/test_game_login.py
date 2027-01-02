"""Run both game startup paths against a fake launcher, vault and keyboard."""
from importlib import import_module
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import cv2
import numpy as np
from PIL import Image

from src.core.action_result import ActionResult
from src.core.element import BoundingBox
from src.launcher_activity import parse_event
from src.utils.game_session import GameSession, detect_game
from src.utils.local_ocr import OcrUnavailable


class GameLoginTests(unittest.TestCase):
    def setUp(self):
        self.config = Mock(LAUNCHER_PATH=str(Path("Wizard101.exe").resolve()),
                           USERNAME="legacy", PASSWORD="ignored")
        self.win = Mock()
        self.win.GetForegroundWindow.return_value = 42
        self.win.GetWindowRect.return_value = (0, 0, 800, 600)
        self.win.GetAncestor.return_value = 42
        self.system = Mock()
        self.system.process_iter.return_value = []
        self.system.Process.return_value.exe.return_value = self.config.LAUNCHER_PATH
        self.gui = Mock()
        move = patch("src.utils.mouse.move_to")
        self.move = move.start()
        self.addCleanup(move.stop)
        self.gui.click.side_effect = lambda x, y: setattr(self.gui.position, "return_value", (x, y))
        self.detector = Mock()
        self.detector.find_element.side_effect = self.detect
        self.logs = Mock()
        self.vault = Mock()
        self.vault.CredRead.return_value = dict(UserName="alice", CredentialBlob="Mock!2".encode("utf-16-le"))
        modules = patch.dict(sys.modules, {
            "pyautogui": self.gui, "win32gui": self.win, "psutil": self.system, "win32ts": None,
            "win32process": Mock(GetWindowThreadProcessId=Mock(return_value=(5, 10))),
            "win32cred": self.vault, "config": SimpleNamespace(config=self.config),
            "src.utils.logger": SimpleNamespace(logger=self.logs),
            "src.detection.ui_detector": SimpleNamespace(UIDetector=lambda: self.detector),
            "win32con": SimpleNamespace(GW_OWNER=4, SW_RESTORE=9),
        })
        modules.start()
        self.addCleanup(modules.stop)
        from src.core.bot_framework import BotFramework
        self.framework = BotFramework
        shop = patch("src.automation.enter_game_automation.dismiss_crown_shop", return_value=None)
        self.shop = shop.start()
        self.addCleanup(shop.stop)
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
        enter.execute = Mock(return_value=ok)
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

    def test_horizontal_fields_clear_remembered_name_and_verify_both_inputs(self):
        from src.detection.template_matcher import TemplateMatcher
        folder = Path(__file__).resolve().parents[2] / "assets/templates/launcher"
        self.config.get_launcher_template_path.side_effect = lambda name: folder / name
        matcher = TemplateMatcher()
        self.detector.find_element.side_effect = lambda criteria, silent: matcher.find_element(criteria)
        icons = {p.stem: Image.open(p).convert("RGB") for p in folder.glob("*.png")}
        self.win.GetWindowRect.return_value = (100, 80, 900, 680)
        user = (332, 645)

        def capture(region):
            screen = Image.new("RGB", (800, 600))
            screen.paste(icons["username_field"], (150, 544))
            # Simulate a custom edit box that ignores Ctrl+A.
            if self.gui.press.call_count < 4 or self.gui.write.called or self.gui.position() == user:
                screen.paste("black", (159, 552, 306, 579))
                screen.paste("white", (164, 560, 208, 571))
            if self.gui.click.called and self.gui.position() != user:
                screen.paste(icons["password_field_focused"], (325, 541))
            else:
                screen.paste(icons["password_field"], (326, 545))
            screen.paste(icons["login_button"], (632, 540))
            x, y, width, height = region
            return screen.crop((x-100, y-80, x-100+width, y-80+height))

        self.gui.screenshot.side_effect = capture
        with patch("src.utils.local_ocr.recognize", return_value="another-user"):
            self.assertTrue(self.run_game("gardening").success)
        self.gui.hotkey.assert_called_once_with("ctrl", "a")
        self.gui.click.assert_any_call(*user)
        self.assertEqual(self.typed(), "aliceMock!2")
        self.gui.click.assert_called_with(801, 644)

    def test_verified_remembered_username_only_types_password_and_still_requires_focus(self):
        from src.utils.game_login import GameLogin
        self.gui.screenshot.return_value = Image.new("RGB", (148, 26), "black")
        with patch.object(GameLogin, "adjacent_username", return_value=(232, 565)), \
                patch("src.utils.local_ocr.recognize", return_value="Alice\n"):
            self.assertTrue(self.run_game("gardening").success)
            self.gui.hotkey.assert_not_called()
            self.gui.press.assert_not_called()
            self.assertEqual(self.typed(), "Mock!2")
            self.gui.screenshot.assert_called_once_with(region=(158, 552, 148, 26))
            self.assertNotIn("Alice", str(self.logs.mock_calls))
            self.gui.reset_mock()
            self.stuck = True
            self.assertFalse(self.run_game("gardening").success)
            self.gui.write.assert_not_called()

    def test_cannot_reuse_partial_match_or_unreadable_username(self):
        from src.utils.game_login import GameLogin
        form = GameLogin(self.config, self.detector)
        form.gui = self.gui
        self.gui.screenshot.return_value = Image.new("RGB", (148, 26), "black")
        with patch("src.utils.local_ocr.recognize", return_value="Alice1"):
            self.assertFalse(form.matches_saved_name((232, 565), "Alice"))
        with patch("src.utils.local_ocr.recognize", side_effect=OcrUnavailable):
            self.assertFalse(form.matches_saved_name((232, 565), "Alice"))

    def test_unrelated_horizontal_field_blocks_typing_and_has_specific_error(self):
        self.remembered = False
        def moved(criteria, silent):
            if criteria.name == "username_field":
                box = BoundingBox(10, 70, 164, 42)
                return SimpleNamespace(center=box.center, bounding_box=box)
            return self.detect(criteria, silent)
        self.detector.find_element.side_effect = moved
        result = self.framework("gardening").core_modules[1].submit_login()
        self.assertFalse(result.success)
        self.assertEqual(parse_event(result.message).code, "game.layout")
        self.gui.write.assert_not_called()

    def test_wrong_executable_blocks_all_input(self):
        self.system.Process.return_value.exe.return_value = "other.exe"
        self.assertFalse(self.run_game("farming").success)
        self.gui.click.assert_not_called()
        self.gui.write.assert_not_called()

    def test_verified_patcher_handoff_in_either_bank(self):
        with TemporaryDirectory() as tmp, patch("src.utils.game_login._signed_by_kingsisle",
                                               return_value=True) as verify:
            self.config.LAUNCHER_PATH = str(Path(tmp, "Wizard101.exe"))
            for bank in ("BankA", "BankB"):
                exe = Path(tmp, "PatchClient", bank, "WizardLauncher.exe")
                exe.parent.mkdir(parents=True)
                exe.touch()
                self.system.Process.return_value.exe.return_value = str(exe)
                self.gui.reset_mock()
                self.assertTrue(self.run_game("gardening").success)
                self.assertEqual(self.typed(), "aliceMock!2")
                self.assertEqual(verify.call_args.args[0], exe)

    def test_unverified_or_misplaced_patcher_never_receives_input(self):
        with TemporaryDirectory() as tmp, patch("src.utils.game_login._signed_by_kingsisle") as verify:
            self.config.LAUNCHER_PATH = str(Path(tmp, "Wizard101.exe"))
            self.system.Process.return_value.exe.return_value = str(Path(tmp, "WizardLauncher.exe"))
            self.assertFalse(self.run_game("gardening").success)
            verify.assert_not_called()
            exe = Path(tmp, "PatchClient", "BankA", "WizardLauncher.exe")
            exe.parent.mkdir(parents=True)
            exe.touch()
            self.system.Process.return_value.exe.return_value = str(exe)
            verify.return_value = False
            self.assertFalse(self.run_game("gardening").success)
            verify.side_effect = subprocess.TimeoutExpired("powershell", 10)
            self.assertFalse(self.run_game("gardening").success)
            self.gui.write.assert_not_called()
            self.gui.click.assert_not_called()

    def test_signature_cache_rechecks_replaced_file(self):
        from src.utils.game_login import trusted_launcher
        with TemporaryDirectory() as tmp, patch.dict("os.environ", {"SystemRoot": tmp}), \
                patch("subprocess.run") as check:
            bootstrap = Path(tmp, "Wizard101.exe")
            exe = Path(tmp, "PatchClient", "BankB", "WizardLauncher.exe")
            exe.parent.mkdir(parents=True)
            exe.touch()
            check.side_effect = [SimpleNamespace(returncode=0), SimpleNamespace(returncode=1)]
            self.assertTrue(trusted_launcher(exe, bootstrap))
            self.assertTrue(trusted_launcher(exe, bootstrap))
            self.assertEqual(check.call_count, 1)
            exe.write_bytes(b"new version")
            self.assertFalse(trusted_launcher(exe, bootstrap))
            self.assertEqual(check.call_count, 2)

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

    def processes(self, *names):
        self.system.process_iter.return_value = [
            SimpleNamespace(pid=10+i, info={"name": name}) for i, name in enumerate(names)]

    def test_detection_uses_exact_names_and_prefers_client(self):
        self.processes(None, "Wizard101Helper.exe", "WizardGraphicalClient-crash.exe")
        self.assertEqual(detect_game(), GameSession("closed"))
        self.processes("Wizard101.exe")
        self.assertEqual(detect_game(), GameSession("launcher", 10))
        self.processes("WizardLauncher.exe", "WizardBrowser.exe")
        self.assertEqual(detect_game(), GameSession("launcher", 10))
        self.processes("WizardLauncher.exe", "WizardLauncher.exe")
        self.assertEqual(detect_game().kind, "multiple")
        self.processes("Wizard101.exe", "WIZARD101GRAPHICALCLIENT.EXE")
        self.assertEqual(detect_game(), GameSession("client", 11))

    def test_ambiguous_clients_never_launch_or_send_input(self):
        self.processes("WizardGraphicalClient.exe", "Wizard101GraphicalClient.exe")
        framework = self.framework("gardening")
        framework.custom_modules = [Mock()]
        with patch("subprocess.Popen") as spawn:
            result = framework.run_complete_workflow()
        self.assertEqual(parse_event(result.message).code, "game.multiple")
        spawn.assert_not_called()
        self.vault.CredRead.assert_not_called()
        framework.custom_modules[0].execute.assert_not_called()

    def test_minimized_game_restored_and_verified_before_gardening(self):
        self.processes("WizardGraphicalClient.exe")
        self.win.GetForegroundWindow.return_value = 0
        self.win.GetWindow.return_value = 0
        self.win.IsIconic.return_value = True
        self.win.EnumWindows.side_effect = lambda callback, windows: callback(42, windows)
        self.win.SetForegroundWindow.side_effect = lambda handle: setattr(
            self.win.GetForegroundWindow, "return_value", handle)
        framework = self.framework("gardening")
        launcher, login, enter = framework.core_modules
        self.detector.find_element.side_effect = lambda criteria, silent: criteria.name == "spellbook"
        self.detector.is_element_present.return_value = False
        garden = Mock(name="garden")
        garden.execute.return_value = ActionResult.success_result("ok")
        framework.custom_modules = [garden]
        with patch.object(launcher, "execute") as start, patch.object(login, "execute") as submit:
            self.assertTrue(framework.run_complete_workflow().success)
        self.win.ShowWindow.assert_called_once_with(42, 9)
        start.assert_not_called()
        submit.assert_not_called()
        self.vault.CredRead.assert_not_called()
        self.gui.press.assert_not_called()
        garden.execute.assert_called_once()

    def garden_workflow(self, *, spawned=True):
        framework = self.framework("gardening")
        framework.quit_after_gardening = True
        framework.custom_modules = [Mock(name="housing"), Mock(name="garden")]
        launcher, login, enter = framework.core_modules
        ok = ActionResult.success_result("ok")
        for module in framework.core_modules + framework.custom_modules:
            module.execute = Mock(return_value=ok)
        def spawn():
            launcher.launcher_process = object()
            return ok
        if spawned:
            launcher.execute.side_effect = spawn
        enter.startup_session = GameSession("client", 42)
        framework._resume_game = Mock(return_value=ok)
        framework.custom_modules[-1].execute.return_value = ActionResult.success_result(
            "saved", data={"garden_complete": True})
        return framework

    def test_training_uses_only_shared_startup_and_keeps_existing_patcher_open(self):
        from threading import Event
        from tools.pet_collection import start_training_game
        for initial, spawned, failed in [("closed", True, False), ("launcher", False, False),
                                         ("closed", False, False), ("closed", True, True)]:
            framework = self.garden_workflow(spawned=spawned)
            framework.bot_type = "training"
            framework.core_modules[1].play_pid = 10
            if failed:
                framework.core_modules[2].execute.return_value = ActionResult.failure_result("entry")
            with self.subTest(initial=initial, spawned=spawned, failed=failed), patch(
                    "src.core.bot_framework.BotFramework", return_value=framework) as factory, patch(
                    "src.utils.game_session.guard_scheduled_input") as guard, patch(
                    "tools.pet_collection.Thread"), patch("tools.pet_collection.detect_game",
                    return_value=GameSession(initial)), patch("src.core.bot_framework.detect_game",
                    return_value=GameSession(initial)):
                if failed:
                    with self.assertRaisesRegex(RuntimeError, "startup failed"):
                        start_training_game(Event(), Mock())
                else:
                    owned = start_training_game(Event(), Mock())
                    self.assertEqual(owned, GameSession("client", 42) if spawned else None)
                guard.assert_called_once()
                factory.assert_called_once_with("training")
                self.assertEqual(framework.core_modules[2].starting_patcher, 10 if spawned else None)
                for module in framework.custom_modules:
                    module.execute.assert_not_called()

    def test_training_reports_blocked_shop_after_successful_login(self):
        from threading import Event
        from src.utils.crown_shop import ShopBlocked
        from tools.pet_collection import start_training_game
        framework = self.garden_workflow()
        framework.bot_type = "training"
        enter = framework.core_modules[-1]
        enter.wait_and_click_play_button = Mock(return_value=ActionResult.success_result(
            "entered", data={"book_visible": True}))
        enter.execute.side_effect = enter._handle_fresh_startup
        self.shop.side_effect = ShopBlocked("Crown Shop close button changed")
        with patch("src.core.bot_framework.BotFramework", return_value=framework), \
                patch("src.utils.game_session.guard_scheduled_input"), patch("tools.pet_collection.Thread"), \
                patch("tools.pet_collection.detect_game", return_value=GameSession("closed")), \
                patch("src.core.bot_framework.detect_game", return_value=GameSession("closed")):
            with self.assertRaisesRegex(RuntimeError, "Crown Shop"):
                start_training_game(Event(), Mock())
        self.assertIsNone(framework.started_client)

    def test_fresh_entry_with_unconfirmed_shop_never_grants_exit_permission(self):
        framework = self.garden_workflow()
        enter = framework.core_modules[-1]
        enter.wait_and_click_play_button = Mock(return_value=ActionResult.success_result(
            "entered", data={"book_visible": True}))
        from src.utils.crown_shop import ShopBlocked
        self.shop.side_effect = ShopBlocked("Crown Shop still open")
        enter.execute.side_effect = enter._handle_fresh_startup
        with patch("src.core.bot_framework.detect_game", return_value=GameSession("closed")):
            result = framework.run_complete_workflow()
            self.assertFalse(result.success)
            self.assertIsNone(framework.started_client)
            framework.custom_modules[0].execute.assert_not_called()
            self.assertEqual(parse_event("Crown Shop still open").code, "game.shop_blocked")

    def test_open_client_stops_before_housing_if_shop_did_not_close(self):
        from src.utils.crown_shop import ShopBlocked
        self.processes("WizardGraphicalClient.exe")
        framework = self.framework("gardening")
        framework.custom_modules = [Mock()]
        self.detector.find_element.side_effect = lambda criteria, silent: criteria.name == "spellbook"
        self.shop.side_effect = ShopBlocked("Crown Shop still open")
        self.assertFalse(framework.run_complete_workflow().success)
        self.assertEqual(self.shop.call_args.kwargs["session"], GameSession("client", 10))
        framework.custom_modules[0].execute.assert_not_called()
        self.gui.press.assert_not_called()

    def test_only_newly_launched_garden_client_gets_auto_exit_permission(self):
        for opt_in, initial, spawned, expected in [
                (False, "closed", True, 0), (True, "closed", True, 1),
                (True, "client", False, 0), (True, "launcher", False, 0),
                (True, "closed", False, 0)]:
            framework = self.garden_workflow(spawned=spawned)
            with self.subTest(initial=initial, opt_in=opt_in, spawned=spawned), patch(
                    "src.core.bot_framework.detect_game",
                    side_effect=[GameSession(initial), GameSession("client", 42)]):
                framework.quit_after_gardening = opt_in
                result = framework.run_complete_workflow()
                self.assertTrue(result.success)
                self.assertEqual(result.data, {"save_exit_pid": 42} if expected else None)

    def test_no_auto_exit_after_entry_housing_garden_failure_or_missed_scan(self):
        for stage in ("entry", "housing", "garden", "missed", "exception"):
            framework = self.garden_workflow()
            enter = framework.core_modules[-1]
            housing, garden = framework.custom_modules
            if stage == "missed":
                garden.execute.return_value = ActionResult.success_result("No new reading")
            elif stage == "exception":
                garden.execute.side_effect = RuntimeError("navigation interrupted")
            else:
                module = {"entry": enter, "housing": housing, "garden": garden}[stage]
                module.execute.return_value = ActionResult.failure_result("timed out")
            with self.subTest(stage=stage), patch("src.core.bot_framework.detect_game",
                    side_effect=[GameSession("closed"), enter.startup_session]):
                result = framework.run_complete_workflow()
                self.assertEqual(result.success, stage == "missed")
                self.assertNotIn("save_exit_pid", result.data or {})
                if stage in ("entry", "housing"):
                    garden.execute.assert_not_called()
                else:
                    garden.execute.assert_called_once()

    def test_auto_run_never_quits_replaced_ambiguous_or_unsafe_client(self):
        for current, blocked in [(GameSession("client", 43), False), (GameSession("multiple"), False),
                                 (GameSession("closed"), False), (GameSession("client", 42), True)]:
            framework = self.garden_workflow()
            framework.custom_modules[0].execute.return_value = ActionResult.success_result(
                "housing", data={"stop_input": blocked})
            with self.subTest(current=current), patch("src.core.bot_framework.detect_game",
                    side_effect=[GameSession("closed"), current]):
                result = framework.run_complete_workflow()
                self.assertTrue(result.success)
                self.assertIsNone(result.data)

    def test_title_character_and_loading_lead_to_spellbook(self):
        self.processes("WizardGraphicalClient.exe")
        framework = self.framework("gardening")
        enter = framework.core_modules[-1]
        button = Mock()
        self.detector.find_element.side_effect = [
            None, None, True,  # title
            None, button,      # character selection
            None, True]        # loading and spellbook
        self.detector.is_element_present.return_value = False
        enter.click_element = Mock(return_value=ActionResult.success_result("ok"))
        self.assertTrue(framework.run_core_workflow().success)
        self.gui.press.assert_called_once_with("space")
        enter.click_element.assert_called_once_with(button)
        self.vault.CredRead.assert_not_called()

    def test_focus_loss_after_detection_blocks_play(self):
        self.processes("WizardGraphicalClient.exe")
        framework = self.framework("gardening")
        self.win.GetForegroundWindow.side_effect = [42, 42, 0]
        self.detector.find_element.side_effect = [None, Mock()]
        result = framework.run_core_workflow()
        self.assertEqual(parse_event(result.message).code, "game.focus")
        self.gui.click.assert_not_called()
        self.vault.CredRead.assert_not_called()

    def test_unrecognized_client_does_not_start_gardening(self):
        self.processes("WizardGraphicalClient.exe")
        framework = self.framework("gardening")
        self.detector.find_element.side_effect = None
        self.detector.find_element.return_value = None
        result = framework.run_core_workflow()
        self.assertEqual(parse_event(result.message).code, "game.screen")
        self.gui.press.assert_not_called()
        self.gui.click.assert_not_called()
        self.vault.CredRead.assert_not_called()

    def wait_for_fresh_launcher(self, *, blocker=""):
        import src.garden_auto as schedule

        launcher = self.framework("gardening").core_modules[0]
        launcher.launcher_process = SimpleNamespace(pid=5)  # bootstrapper handed off to PID 10
        with patch.object(schedule, "desktop_blocker", return_value=blocker), \
                patch("time.monotonic", side_effect=range(6)):
            return launcher.wait_for_launcher(timeout=4)

    def background_patcher(self):
        self.processes("WizardLauncher.exe")
        self.win.GetForegroundWindow.return_value = 55
        sys.modules["win32process"].GetWindowThreadProcessId.side_effect = (
            lambda handle: (5, 10 if handle == 42 else 99))
        self.system.Process.side_effect = lambda pid: SimpleNamespace(
            exe=lambda: self.config.LAUNCHER_PATH if pid == 10 else "other.exe")
        self.win.GetWindow.return_value = 0
        self.win.IsIconic.return_value = False
        self.win.EnumWindows.side_effect = lambda callback, windows: callback(42, windows)

    def test_client_startup_uses_pid_fallback_when_foreground_request_denied(self):
        self.background_patcher()
        self.processes("WizardGraphicalClient.exe")
        self.win.error = OSError
        self.win.SetForegroundWindow.side_effect = OSError()
        self.win.IsWindowVisible.side_effect = [False]*9 + [True]*4
        com, client = Mock(), Mock()
        shell = client.Dispatch.return_value
        shell.AppActivate.side_effect = lambda pid: setattr(self.win.GetForegroundWindow, "return_value", 42)
        with patch.dict(sys.modules, {"pythoncom": com, "win32com.client": client}):
            self.assertTrue(GameSession("client", 10).activate())
        client.Dispatch.assert_called_once_with("WScript.Shell")
        shell.AppActivate.assert_called_once_with(10)
        com.CoUninitialize.assert_called_once_with()
        self.win.SetForegroundWindow.assert_called_once_with(42)
        self.gui.press.assert_not_called()

    def test_client_focus_retry_requires_foreground_and_stops_on_session_change(self):
        self.background_patcher()
        self.processes("WizardGraphicalClient.exe")
        with patch("src.utils.game_session._activate_client_pid", return_value=True) as activate:
            self.assertFalse(GameSession("client", 10).activate())
            activate.assert_called_once_with(10)
            self.assertEqual(self.win.SetForegroundWindow.call_count, 2)
            activate.reset_mock()
            self.processes("WizardGraphicalClient.exe", "WizardGraphicalClient.exe")
            self.assertFalse(GameSession("client", 10).activate())
            activate.assert_not_called()
        self.gui.press.assert_not_called()
        self.gui.click.assert_not_called()

    def test_fresh_idle_launch_activates_late_patcher_and_rechecks_form(self):
        self.background_patcher()
        self.win.IsWindowVisible.side_effect = [False, True]
        self.win.SetForegroundWindow.side_effect = lambda handle: setattr(
            self.win.GetForegroundWindow, "return_value", handle)
        self.assertTrue(self.wait_for_fresh_launcher().success)
        self.win.SetForegroundWindow.assert_called_once_with(42)
        self.assertTrue(self.detector.find_element.called)
        self.gui.click.assert_not_called()
        self.vault.CredRead.assert_not_called()

    def test_denied_focus_never_scans_other_app_or_repeats_request(self):
        self.background_patcher()
        self.win.error = OSError
        self.win.SetForegroundWindow.side_effect = OSError()
        result = self.wait_for_fresh_launcher()
        self.assertEqual(parse_event(result.message).code, "game.focus")
        self.win.SetForegroundWindow.assert_called_once_with(42)
        self.detector.find_element.assert_not_called()
        self.gui.click.assert_not_called()
        self.gui.write.assert_not_called()
        self.vault.CredRead.assert_not_called()

    def test_no_startup_activation_for_active_desktop_or_uncertain_target(self):
        self.background_patcher()
        for blocker in ("active", "locked"):
            self.assertFalse(self.wait_for_fresh_launcher(blocker=blocker).success)
        self.processes("WizardLauncher.exe", "WizardLauncher.exe")
        self.assertEqual(parse_event(self.wait_for_fresh_launcher().message).code, "game.multiple")
        self.processes("WizardLauncher.exe")
        self.system.Process.side_effect = lambda pid: SimpleNamespace(exe=lambda: "other.exe")
        self.assertEqual(parse_event(self.wait_for_fresh_launcher().message).code, "game.identity")
        self.win.SetForegroundWindow.assert_not_called()
        self.detector.find_element.assert_not_called()

    def test_focused_launcher_missing_form_reports_field_not_focus(self):
        self.detector.find_element.side_effect = lambda criteria, silent: None
        result = self.wait_for_fresh_launcher()
        self.assertEqual(parse_event(result.message).code, "game.password_missing")
        self.win.SetForegroundWindow.assert_not_called()
        self.gui.write.assert_not_called()

    def test_existing_launcher_reuses_login_or_signed_in_play(self):
        self.processes("Wizard101.exe")
        for mode, signed_in in (("gardening", False), ("gardening", True), ("start", False), ("start", True)):
            with self.subTest(mode=mode, signed_in=signed_in):
                framework = self.framework(mode)
                launcher, login, enter = framework.core_modules
                self.assertEqual(enter.selection_only, mode == "start")
                login.is_logged_in = Mock(return_value=signed_in)
                launcher.is_launcher_ready = Mock(return_value=True)
                ok = ActionResult.success_result("ok")
                login.execute = Mock(return_value=ok)
                login.click_play_button = Mock(return_value=ok)
                enter.execute = Mock(return_value=ok)
                with patch("subprocess.Popen") as spawn:
                    self.assertTrue(framework.run_core_workflow().success)
                spawn.assert_not_called()
                self.assertEqual(login.execute.called, not signed_in)
                self.assertEqual(login.click_play_button.called, signed_in)
                enter.execute.assert_called_once()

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

    def test_large_patch_then_play_clicks_once_without_another_search(self):
        login = self.framework("gardening").core_modules[1]
        self.win.GetWindowRect.return_value = (350, 100, 1150, 700)
        play = SimpleNamespace(center=BoundingBox(700, 500, 140, 48).center)
        self.detector.find_element.side_effect = [None, None, play]
        with patch("src.automation.login.time.monotonic", side_effect=[0, 0, 0, 320, 320, 566]):
            self.assertTrue(login.click_play_button().success)
        self.assertEqual(login.play_pid, 10)
        self.assertEqual(self.detector.find_element.call_count, 3)
        self.assertEqual(self.detector.find_element.call_args.args[0].region,
                         BoundingBox(350, 100, 800, 600))
        self.gui.click.assert_called_once_with(770, 524)
        self.assertEqual(parse_event("Waiting for Wizard101 Play (9 min)").code, "game.patch_wait")

    def test_launcher_play_requires_same_window_and_click_owner(self):
        login = self.framework("gardening").core_modules[1]
        self.detector.find_element.side_effect = None
        self.detector.find_element.return_value = SimpleNamespace(center=BoundingBox(2, 2, 40, 40).center)
        self.win.GetAncestor.return_value = 90
        self.assertFalse(login.click_play_button().success)
        self.win.GetAncestor.return_value = 42
        self.win.GetForegroundWindow.side_effect = [42, 42, 99]
        self.assertFalse(login.click_play_button().success)
        self.gui.click.assert_not_called()

    def test_play_wait_pauses_until_same_launcher_returns(self):
        login = self.framework("gardening").core_modules[1]
        login.patch_window = (42, 10)
        self.win.GetForegroundWindow.return_value = 99
        self.detector.find_element.side_effect = [SimpleNamespace(center=BoundingBox(2, 2, 40, 40).center)]
        def refocus(seconds):
            self.detector.find_element.assert_not_called()
            self.gui.click.assert_not_called()
            self.win.GetForegroundWindow.return_value = 42
        with patch("src.automation.login.time") as clock:
            clock.monotonic.return_value = 0
            clock.sleep.side_effect = refocus
            self.assertTrue(login.click_play_button().success)
        self.gui.click.assert_called_once_with(22, 22)
        self.detector.find_element.assert_called_once()
        self.logs.info.assert_any_call("Waiting for original Wizard101 launcher focus")
        self.logs.info.assert_any_call("Wizard101 launcher focus restored")
        self.gui.write.assert_not_called()

    def test_closed_launcher_is_not_replaced_while_waiting_for_play(self):
        login = self.framework("gardening").core_modules[1]
        self.win.GetForegroundWindow.side_effect = [42, 42, 99, 99]
        self.win.IsWindow.return_value = False
        self.assertFalse(login.click_play_button().success)
        self.gui.click.assert_not_called()
        self.detector.find_element.assert_not_called()

    def test_patcher_timeout_does_not_click(self):
        login = self.framework("gardening").core_modules[1]
        self.assertFalse(login.click_play_button(timeout=0).success)
        self.gui.click.assert_not_called()

    def fresh_game(self, *screens):
        """Replay game client frames with real markers but no desktop capture or input."""
        from src.detection.template_matcher import TemplateMatcher
        folder = Path(__file__).resolve().parents[2] / "assets/templates/game"
        self.config.get_game_template_path.side_effect = lambda name: str(folder / name)
        self.detector.template_matcher = TemplateMatcher()
        self.processes("WizardGraphicalClient.exe")
        self.win.IsIconic.return_value = False
        self.win.GetClientRect.return_value = (0, 0, 800, 600)
        self.win.ClientToScreen.return_value = (100, 50)
        frames = []
        for name in screens:
            frame = Image.new("RGB", (800, 600))
            if name:
                with Image.open(folder / (name + ".png")) as icon:
                    frame.paste(icon, (70, 300))
            frames.append(frame)
        capture = patch("src.automation.enter_game_automation.ImageGrab.grab", side_effect=frames)
        self.capture = capture.start()
        self.addCleanup(capture.stop)
        enter = self.framework("gardening").core_modules[-1]
        enter.click_element = Mock(return_value=ActionResult.success_result("ok"))
        enter.wait_for_spellbook = Mock(return_value=ActionResult.success_result("ok"))
        self.detector.is_element_present.return_value = False
        return enter

    def test_fresh_and_open_clients_defer_play_to_the_selected_profile(self):
        enter = self.fresh_game("play_button")
        enter.run_wizard = "fire-adamraven"
        with patch.object(import_module("src.automation.wizard_switch"), "enter_profile") as switch:
            self.assertTrue(enter._handle_fresh_startup().success)
            self.assertEqual(switch.call_args.args[1], enter.run_wizard)
            self.assertFalse(switch.call_args.kwargs["already_playing"])
            self.detector.find_element.side_effect = [Mock()]
            switch.side_effect = RuntimeError("Unverified")
            result = enter.resume_game(enter.startup_session)
            self.assertFalse(result.success)
            self.assertEqual(switch.call_count, 2)
            self.assertTrue(switch.call_args.kwargs["already_playing"])
        enter.click_element.assert_not_called()
        enter.wait_for_spellbook.assert_not_called()

    def test_profile_start_never_taps_through_fading_character_selection(self):
        for intro in [(None, None), (None, "title_screen", "title_screen", None)]:
            with self.subTest(intro=intro):
                self.gui.press.reset_mock()
                enter = self.fresh_game(*intro, "play_button")
                enter.run_wizard = "fire-adamraven"
                with patch.object(import_module("src.automation.wizard_switch"), "enter_profile") as switch:
                    result = enter.execute()
                self.assertTrue(result.success, result.error)
                switch.assert_called_once()
                self.assertEqual(switch.call_args.args[1], enter.run_wizard)
                enter.click_element.assert_not_called()
                if "title_screen" in intro:
                    self.gui.press.assert_called_once_with("space")
                else:
                    self.gui.press.assert_not_called()

    def test_identity_only_start_does_not_advance_into_a_mismatched_wizard(self):
        import os
        from src.wizard_profiles import EXPECTED_ENV
        enter = self.fresh_game(None, "play_button")
        with patch.dict(os.environ, {EXPECTED_ENV: "fire-adamraven"}), \
                patch("src.automation.enter_game_automation.selected_wizard_matches", return_value=False) as check:
            result = enter.execute()
        self.assertFalse(result.success)
        check.assert_called_once_with(enter.startup_session)
        self.gui.press.assert_not_called()
        enter.click_element.assert_not_called()

    def test_pet_startup_verifies_profile_even_with_an_open_client(self):
        import os
        from threading import Event
        from tools.pet_collection import start_training_game
        from src.wizard_profiles import EXPECTED_ENV
        target = "fire-adamraven"
        framework = self.garden_workflow()
        framework.bot_type = "training"
        client = GameSession("client", 42)
        with patch.dict(os.environ, {EXPECTED_ENV: target}), patch("tools.pet_collection.GameBook") as book, \
                patch("src.core.bot_framework.BotFramework", return_value=framework), \
                patch("src.utils.game_session.guard_scheduled_input"), patch("tools.pet_collection.Thread"), \
                patch("tools.pet_collection.detect_game", return_value=client), \
                patch("src.core.bot_framework.detect_game", return_value=client):
            self.assertIsNone(start_training_game(Event(), Mock()))
            book.assert_not_called()
            framework._resume_game.assert_called_once_with(client)
            self.assertEqual(framework.core_modules[-1].run_wizard, target)

    def test_manual_start_only_advances_title_and_keeps_selection_for_player(self):
        enter = self.fresh_game(None, "title_screen", "title_screen", "play_button")
        framework = self.framework("start")
        launcher, login, entry = framework.core_modules
        entry.click_element = enter.click_element
        entry.wait_for_spellbook = enter.wait_for_spellbook
        ok = ActionResult.success_result("ok")
        def launch():
            launcher.launcher_process = object()
            return ok
        launcher.execute = launch
        login.submit_login = Mock(return_value=ok)
        login.wait_for_login_completion = Mock(return_value=ok)
        login.click_play_button = Mock(return_value=ok)
        login.play_pid = 10
        with patch("src.core.bot_framework.detect_game", return_value=GameSession("closed")), \
                patch("src.automation.enter_game_automation.remember_client") as remember:
            result = framework.run_core_workflow()
        self.assertTrue(result.success, result.error)
        login.submit_login.assert_called_once()
        login.click_play_button.assert_called_once()
        self.gui.press.assert_called_once_with("space")
        entry.click_element.assert_not_called()
        entry.wait_for_spellbook.assert_not_called()
        self.shop.assert_not_called()
        remember.assert_not_called()
        self.assertIsNone(framework.started_client)

    def test_manual_start_leaves_existing_client_untouched(self):
        self.processes("WizardGraphicalClient.exe")
        framework = self.framework("start")
        with patch.object(framework, "_resume_game") as resume:
            self.assertFalse(framework.run_core_workflow().success)
        resume.assert_not_called()
        self.gui.press.assert_not_called()

    def test_fresh_intro_starts_only_in_client_and_can_skip_title_entirely(self):
        enter = self.fresh_game(None, None, "play_button")
        with patch("src.automation.enter_game_automation.detect_game", side_effect=[
                GameSession("launcher", 10), GameSession("closed"), GameSession("client", 10)]) as detect:
            result = enter.execute()
        self.assertTrue(result.success, result.error)
        self.assertEqual(detect.call_count, 3)
        self.assertEqual(enter.startup_session, GameSession("client", 10))
        self.assertEqual(self.capture.call_count, 3)
        self.capture.assert_called_with(bbox=(100, 50, 900, 650), all_screens=True)
        self.assertEqual([tap.args for tap in self.gui.press.call_args_list], [("space",)] * 2)
        enter.click_element.assert_called_once()
        button = enter.click_element.call_args.args[0]
        self.assertEqual((button.bounding_box.x, button.bounding_box.y), (170, 350))
        enter.wait_for_spellbook.assert_called_once()

    def test_fresh_intro_stops_immediately_on_play_or_spellbook(self):
        for marker in ("play_button", "spellbook"):
            with self.subTest(marker=marker):
                enter = self.fresh_game(marker)
                result = enter.execute()
                self.assertTrue(result.success, result.error)
                self.gui.press.assert_not_called()
                self.assertEqual(enter.click_element.call_count, int(marker == "play_button"))
                self.assertEqual(enter.wait_for_spellbook.call_count, int(marker == "play_button"))

    def test_intro_focus_loss_during_scan_blocks_input(self):
        enter = self.fresh_game(None)
        with patch("src.automation.enter_game_automation.game_area",
                   side_effect=[(100, 50, 800, 600), None]):
            result = enter.execute()
        self.assertEqual(result.message, "Wizard101 window unavailable")
        self.gui.press.assert_not_called()
        enter.click_element.assert_not_called()

    def test_slow_start_stops_repeated_taps_but_still_handles_title(self):
        enter = self.fresh_game(None, None, "title_screen", "play_button")
        clock = Mock()
        clock.monotonic.return_value = 0
        times = iter([35, 40, 45])
        def advance(_):
            clock.monotonic.return_value = next(times)
        clock.sleep.side_effect = advance
        with patch("src.automation.enter_game_automation.time", clock):
            result = enter.execute()
        self.assertTrue(result.success, result.error)
        self.assertEqual([tap.args for tap in self.gui.press.call_args_list], [("space",)] * 2)
        enter.click_element.assert_called_once()

    def test_intro_never_taps_background_game_or_waits_indefinitely(self):
        enter = self.fresh_game()
        self.win.GetForegroundWindow.return_value = 0
        clock = Mock()
        clock.monotonic.side_effect = [0, 0, 0, 91]
        with patch("src.automation.enter_game_automation.time", clock):
            result = enter.execute()
        self.assertEqual(result.message, "Wizard101 window unavailable")
        self.capture.assert_not_called()
        self.gui.press.assert_not_called()

    def test_intro_capture_error_never_counts_as_splash(self):
        enter = self.fresh_game()
        enter.starting_patcher = 99
        self.capture.side_effect = OSError("no frame")
        with patch("src.automation.enter_game_automation.remember_client") as remember:
            self.assertFalse(enter.execute().success)
            remember.assert_called_once_with(GameSession("client", 10), 99)
        self.gui.press.assert_not_called()
        enter.click_element.assert_not_called()

    def test_real_patch_templates_use_desktop_coordinates_and_reject_disabled_play(self):
        from src.core.element import ElementSearchCriteria, ElementType
        from src.detection.template_matcher import TemplateMatcher
        folder = Path(__file__).resolve().parents[2] / "assets/templates/launcher"
        region = BoundingBox(450, 250, 800, 600)
        criteria = ElementSearchCriteria("play", ElementType.BUTTON, region=region,
                                         template_path=str(folder / "launcher_play_button.png"),
                                         confidence_threshold=0.8)
        matcher = TemplateMatcher()
        for enabled in (False, True):
            filename = "launcher_play_button.png" if enabled else "disabled_play_button.png"
            icon = cv2.imread(str(folder / filename))
            h, w = icon.shape[:2]
            frame = np.zeros((600, 800, 3), np.uint8)
            frame[400:400+h, 600:600+w] = icon
            self.gui.screenshot.return_value = Image.fromarray(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB))
            match = matcher.find_element(criteria)
            self.gui.screenshot.assert_called_with(region=(450, 250, 800, 600))
            if enabled:
                self.assertEqual(match.bounding_box, BoundingBox(1050, 650, w, h))
            else:
                self.assertIsNone(match)
