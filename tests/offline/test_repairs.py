"""Exercise the recovery handoff without opening Codex, Chrome or Wizard101."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace as Object
import unittest
from unittest.mock import Mock, patch

from src import repair, launcher_repair as coordinator
from src.utils.game_session import GameSession


class RepairTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.w = Mock(closing=False, reloading=False, settings={"farming": "Already in game"},
                      schedule=Object(enabled=True, reason="paused", due=None, quit_after_auto=True),
                      energy=Object(state=Object(rate=450, reserve=40, plants=69)))
        self.job = ""
        self.w.history.isHidden.return_value = True
        self.w.toggle_run.side_effect = lambda **kw: setattr(self, "job", "Gardening")
        self.w.reload_launcher.side_effect = lambda: setattr(self.w, "reloading", True)
        for target, replacement in (
            ("QTimer", Mock()), ("blocked", lambda w: ""), ("current_job", lambda w: self.job),
            ("desktop_blocker", lambda: ""), ("detect_game", lambda: GameSession("client", 27)),
            ("Thread", lambda target, **kw: Object(start=target))):
            stub = patch.object(coordinator, target, replacement)
            stub.start()
            self.addCleanup(stub.stop)
        for func in ("game_crop", "diagnose", "check_copy", "install", "validate", "undo", "publish"):
            stub = patch.object(repair, func)
            setattr(self, func, stub.start())
            self.addCleanup(stub.stop)
        self.diagnose.return_value = dict(decision="retry", summary="Slow screen.", choice=0)
        self.r = self.manager()
        self.r.configure(True)

    def manager(self, token=""):
        return coordinator.Repairs(self.w, self.root, token)

    def report_failure(self, **kw):
        self.r.finished("gardening", "error", "Crown Shop", automatic=True, **kw)

    def handoff(self):
        with patch.object(repair, "prepare", return_value={"path": "candidate"}):
            self.report_failure(safe=True)
        self.r.tick()
        self.assertEqual(self.r.phase, "Restarting")
        self.install.assert_called_once()
        self.w.reload_launcher.assert_called_once()
        self.w.reloading = False
        self.assertNotIn(self.r.handoff, json.dumps(self.r.snapshot()))
        return self.r.handoff

    def test_fresh_install_and_opt_out(self):
        self.assertFalse(coordinator.Repairs(self.w, self.root / "new").enabled)
        self.r.configure(False)
        self.report_failure(safe=True)
        self.diagnose.assert_not_called()
        self.assertFalse(self.manager().enabled)

    def test_stopped_run_and_sensitive_steps_never_call_codex(self):
        self.r.finished("train", "warning", "Training stopped")
        self.r.finished("trivia", "error", "CAPTCHA required", safe=True)
        self.assertEqual(self.r.phase, "Review")
        self.diagnose.assert_not_called()
        self.game_crop.assert_not_called()

    def test_no_marker_no_retry_despite_model_request(self):
        self.report_failure()
        self.r.tick()
        self.assertEqual(self.r.phase, "Review")
        self.w.toggle_run.assert_not_called()
        self.game_crop.assert_not_called()
        self.assertEqual(self.diagnose.call_args.args[1], [])

    def test_transient_waits_for_idle_and_retries_just_once(self):
        self.report_failure(safe=True)
        with patch.object(coordinator, "desktop_blocker", return_value="active"):
            self.r.tick()
            self.w.toggle_run.assert_not_called()
        self.r.tick()
        self.r.tick()
        self.w.toggle_run.assert_called_once_with(automatic=True)
        self.report_failure(safe=True)
        self.assertEqual(self.r.phase, "Review")
        self.diagnose.assert_called_once()
        self.publish.assert_not_called()

    def test_config_change_cancels(self):
        self.report_failure(safe=True)
        self.w.energy.state.reserve = 41
        self.r.tick()
        self.w.toggle_run.assert_not_called()
        self.assertEqual(self.r.phase, "Review")

    def test_non_repair_start_cancels_stale_worker(self):
        self.report_failure(safe=True)
        self.r.started()
        self.r.tick()
        self.assertEqual(self.r.phase, "Cancelled")
        self.w.toggle_run.assert_not_called()

    def test_failed_retry_rolls_back_and_stops(self):
        r = self.manager(self.handoff())
        r.tick()
        self.assertEqual(r.phase, "Retrying")
        r.finished("gardening", "warning", "No reading")
        self.undo.assert_called_once()
        self.publish.assert_not_called()
        self.assertEqual(r.phase, "Review")

    def test_ordinary_restart_and_stale_token_cannot_replay(self):
        token = self.handoff()
        r = self.manager()
        self.assertEqual(r.phase, "Review")
        self.undo.assert_called_once()
        self.manager(token).tick()
        self.w.toggle_run.assert_not_called()

    def test_session_change_after_reload_blocks_replay(self):
        r = self.manager(self.handoff())
        with patch.object(coordinator, "detect_game", return_value=GameSession("client", 999)):
            r.tick()
        self.undo.assert_called_once()
        self.w.toggle_run.assert_not_called()

    def test_retry_success_publishes_once_and_consumes_token(self):
        token = self.handoff()
        r = self.manager(token)
        r.tick()
        self.publish.return_value = "abcd"
        r.finished("gardening", "success", "Done")
        r.tick()
        self.assertEqual(r.phase, "Recovered")
        self.publish.assert_called_once()
        self.manager(token).tick()
        self.w.toggle_run.assert_called_once()
        self.undo.assert_not_called()

    def test_train_revalidates_budget_through_existing_controls(self):
        arg = {"id": "target", "runs": 7}
        self.r.finished("train", "error", "Loading screen", safe=True, arg=arg)
        self.r.tick()
        self.w.companion.controls.state.assert_called_once()
        self.w.companion.controls.start.assert_called_once_with("train", arg)
        self.assertNotIn("target", json.dumps(self.r.snapshot()))

    def test_report_omits_freeform_details(self):
        rows = [json.dumps(dict(code="game.shop", level="error", title="Crown Shop", detail="private"))]
        self.assertNotIn("private", str(coordinator.safe_events(rows)))
        self.assertNotIn("private", coordinator.pet_issue("private"))
        self.assertEqual(coordinator.pet_issue("Couldn’t verify Exclusive Pets under the pointer. private"),
                         "Kiosk could not verify the Exclusive Pets tab on hover")

    def test_model_cannot_inject_code_or_choose_an_invalid_option(self):
        for choice in [False, 0, -1, 1000, "1"]:
            self.diagnose.return_value = dict(decision="patch", summary="ok", choice=choice)
            with self.assertRaises(repair.Review):
                repair.prepare(dict(task="gardening", replayAllowed=True), None, Mock())
        self.check_copy.assert_not_called()

    def test_only_known_pre_action_workers_are_replayable(self):
        from main import before_actions
        from src.automation.gardening_automation import GardeningAutomation
        from src.automation.housing_navigation import HousingNavigationAutomation
        from src.automation.trivia_automation import TriviaAutomation
        housing = object.__new__(HousingNavigationAutomation)
        garden = object.__new__(GardeningAutomation)
        garden.garden_config = {}
        trivia = object.__new__(TriviaAutomation)
        for task, modules in (("gardening", [housing, garden]), ("trivia", [trivia])):
            self.assertFalse(before_actions(task, modules))
            modules[-1].actions_started = False
            self.assertTrue(before_actions(task, modules))
            modules[-1].actions_started = True
            self.assertFalse(before_actions(task, modules))
        garden.actions_started = False
        garden.garden_config = {"garden_actions": {"manual_elder_mode": "plant_all"}}
        self.assertFalse(before_actions("gardening", [housing, garden]))
        self.assertFalse(before_actions("gardening", []))
        self.assertFalse(before_actions("gardening", [trivia]))


class CheckoutTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.path = self.root / "src/utils/crown_shop.py"
        self.path.parent.mkdir(parents=True)
        self.before = b"def wait_for_close():\r\n    clear = 0\r\n    for _ in range(15):\r\n        time.sleep(.15)\r\n"
        self.path.write_bytes(self.before)
        for args in [("init", "-b", "master"), ("config", "user.email", "test@example.invalid"),
                     ("config", "user.name", "Offline"), ("config", "commit.gpgsign", "false"),
                     ("add", "."), ("commit", "-m", "baseline")]:
            repair.git(self.root, *args)

    def prepare(self):
        answer = dict(decision="patch", choice=1, summary="Allow the shop to close.", path="../other.py")
        with patch.object(repair, "diagnose", return_value=answer), \
                patch.object(repair, "check_copy", return_value=100):
            return repair.prepare(dict(task="gardening", replayAllowed=True), None, Mock(), self.root)

    def test_numeric_patch_and_exact_rollback(self):
        change = self.prepare()
        repair.install("gardening", change, self.root)
        self.assertEqual(self.path.read_bytes(), self.before.replace(b".15", b".20"))
        repair.undo(change, self.root)
        self.assertEqual(self.path.read_bytes(), self.before)

    def test_dirty_tree_and_subsequent_user_edits_are_protected(self):
        change = self.prepare()
        repair.install("gardening", change, self.root)
        self.path.write_bytes(b"# user change")
        with self.assertRaises(repair.Review):
            repair.undo(change, self.root)
        with self.assertRaises(repair.Review):
            self.prepare()
        self.assertEqual(self.path.read_bytes(), b"# user change")

    def test_failed_checks_never_install(self):
        with patch.object(repair, "diagnose", return_value=dict(decision="patch", choice=1, summary="wait")), \
                patch.object(repair, "check_copy", side_effect=repair.Review("Checks failed")):
            with self.assertRaises(repair.Review):
                repair.prepare(dict(task="gardening", replayAllowed=True), None, Mock(), self.root)
        self.assertEqual(self.path.read_bytes(), self.before)

    def test_publication_uses_only_verified_commit_in_local_test_repo(self):
        with TemporaryDirectory() as remote:
            repair.git(Path(remote), "init", "--bare", "-b", "master")
            repair.git(self.root, "remote", "add", "origin", remote)
            repair.git(self.root, "push", "origin", "master")
            change = self.prepare()
            repair.install("gardening", change, self.root)
            commit = repair.publish(change, self.root)
            self.assertEqual(commit, repair.git(Path(remote), "rev-parse", "master")[:8])
            self.assertEqual(repair.git(self.root, "status", "--porcelain"), "")
