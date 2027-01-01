"""Qt/React boundary tests. No browser windows, bot processes or saved accounts."""
from importlib.util import find_spec
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
import time
import unittest
from unittest.mock import Mock, patch


@unittest.skipUnless(find_spec("PySide6") and find_spec("PySide6.QtWebEngineWidgets"),
                     "Install requirements-launcher.txt")
class DesktopTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtCore import Qt
        from PySide6.QtWidgets import QApplication
        from src.desktop import Bridge
        cls.bridge_type = Bridge
        if not QApplication.instance():
            QApplication.setAttribute(Qt.AA_ShareOpenGLContexts)
        with patch.dict(os.environ, QT_QPA_PLATFORM="offscreen"):
            cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        from PySide6.QtWidgets import QWidget
        from launcher import Launcher
        from src.launcher import default_settings
        from src.trivia_history import Recent
        from src.utils.game_session import GameSession
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        for target, value in (("launcher.detect_game", GameSession("closed")),
                              ("src.utils.game_ownership._path", Path(tmp.name, "bot-client.json")),
                              ("src.launcher_collection.detect_game", GameSession("closed")),
                              ("launcher.load_settings", default_settings()),
                              ("launcher.readings", []), ("launcher.launcher_recent", Recent()),
                              ("src.desktop.load_attempts", ([], "")),
                              ("src.launcher_pets.builds_path", Path(tmp.name, "builds.json"))):
            item = patch(target, return_value=value)
            item.start()
            self.addCleanup(item.stop)
        self.window = Launcher()
        self.addCleanup(self.window.deleteLater)
        self.view = QWidget(self.window)
        self.view.show()
        self.bridge = self.bridge_type(self.window, self.view)
        self.bridge.ready = True

    def command(self, name, value=None):
        self.bridge.command(name, json.dumps(value))

    def test_page_extends_under_clickable_title_bar(self):
        from PySide6.QtWidgets import QWidget
        w = self.window
        self.command("select", "Home")
        view = QWidget(w.shell)
        view.sync = Mock(return_value=True)
        view.bridge = Mock()
        with patch("src.desktop.Desktop", return_value=view):
            w.enable_desktop()
        w.shell.layout().activate()
        w.bar.layout().activate()
        self.assertEqual(view.geometry(), w.shell.contentsRect())
        settings = w.bar.settings
        point = settings.mapTo(w.shell, settings.rect().center())
        self.assertIs(w.shell.childAt(point), settings)

    def test_start_game_is_separate_from_play_all_and_leaves_focus_on_game(self):
        from src.utils.game_session import GameSession
        w = self.window
        with patch("launcher.start_process") as launch, patch.object(w, "reveal") as reveal, \
                patch("src.launcher_monitor.exclude_from_capture", return_value=True), \
                patch.object(w, "showMinimized") as minimize:
            self.command("select", "Home")
            with patch("launcher.detect_game", return_value=GameSession("client", 22)):
                self.command("startGame")
            launch.assert_not_called()
            self.command("startGame")
            launch.assert_called_once()
            self.assertEqual(launch.call_args.args[0][-2:], ["--type", "start"])
            self.assertFalse(w.play_all.active)
            self.assertFalse(w.schedule.run)
            w.process.poll.return_value = 0
            w.output.put(None)
            w.poll()
            self.assertIsNone(w.process)
            minimize.assert_called_once()
            reveal.assert_not_called()

    def test_creation_handoff_requires_valid_names_and_success(self):
        from src.utils.game_session import GameSession
        from src.automation.wizard_creation import CreationRequest
        w = self.window
        client = GameSession("client", 22)
        payload = dict(school="Ice", style="A", preset=0, parts=["Adam", "Ice", "Blade"], submit=False)
        self.command("select", "Home")
        with patch("launcher.start_process") as launch, patch.object(w, "_start_creation") as start, \
                patch("src.launcher_monitor.exclude_from_capture", return_value=True):
            self.command("createWizard", dict(payload, style="B"))
            launch.assert_not_called()
            for code in (1, 0):
                with patch("launcher.detect_game", return_value=GameSession("closed")):
                    self.command("createWizard", payload)
                request = w.creation_after_start
                self.assertIsInstance(request, CreationRequest)
                self.assertFalse(request.submit)
                w.process.poll.return_value = code
                w.output.put(None)
                with patch("launcher.detect_game", return_value=client):
                    w.poll()
                self.assertIsNone(w.creation_after_start)
                if code:
                    start.assert_not_called()
            start.assert_called_once_with(request, client)

    def test_desktop_review_starts_game_then_hands_off_only_on_success(self):
        from src.utils.game_session import GameSession
        from src.wizard_profiles import Wizard
        w = self.window
        target = Wizard("Adam IceBlade", "Ice", 2)
        client = GameSession("client", 22)
        self.command("select", "Home")
        with patch.object(w, "wizards", Mock()), patch("launcher.disposable_wizard", return_value=target), \
                patch("src.desktop.disposable_wizard", return_value=target), \
                patch("launcher.start_process") as launch, patch.object(w, "_start_review") as review, \
                patch("src.launcher_monitor.exclude_from_capture", return_value=True):
            w.wizards.blocker = w.wizards.run_blocker = w.wizards.exit_blocker = ""
            w.wizards.profiles.active = target.key
            w.wizards.snapshot.return_value = {}
            w.wizards.wallet.return_value = {}

            def open_dialog():
                self.command("beginWizardDeletion", target.key)
                return dict(token=self.bridge.snapshot()["deletionToken"], id=target.key, phrase="abracadabra")

            self.command("reviewWizard", target.key)
            self.command("beginWizardDeletion", "fire-adamraven")
            self.assertIsNone(self.bridge.deletion_review)
            canceled = open_dialog()
            self.command("cancelWizardDeletion")
            self.command("confirmWizardDeletion", canceled)
            self.command("confirmWizardDeletion", dict(open_dialog(), phrase="ABRACADABR"))
            changed = open_dialog()
            with patch("launcher.disposable_wizard", return_value=Wizard(target.name, "Ice", 1)):
                self.command("confirmWizardDeletion", changed)
            review.assert_not_called()
            launch.assert_not_called()
            for kind, code in (("closed", 1), ("launcher", 0)):
                with patch("launcher.detect_game", return_value=GameSession(kind)):
                    self.command("confirmWizardDeletion", open_dialog())
                self.assertEqual(launch.call_args.args[0][-2:], ["--type", "start"])
                request = w.review_after_start
                self.assertEqual(request.target, target)
                w.process.poll.return_value = code
                w.output.put(None)
                with patch("launcher.detect_game", return_value=client):
                    w.poll()
                self.assertIsNone(w.review_after_start)
                if code:
                    review.assert_not_called()
            review.assert_called_once_with(request, client, selection_only=True)
            review.reset_mock()
            with patch("launcher.detect_game", return_value=client):
                payload = open_dialog()
                self.command("confirmWizardDeletion", payload)
                self.command("confirmWizardDeletion", payload)
            review.assert_called_once()
            self.assertEqual(review.call_args.args[1], client)
            self.assertEqual(review.call_args.args[0].target, target)
            self.assertEqual(launch.call_count, 2)

    def test_overlay_play_all_checks_before_handback_and_starts_visible_monitor(self):
        from PySide6.QtCore import QRect
        from src.utils.game_session import GameSession
        from src.companion_controls import blocked
        w = self.window
        w.overlay.open((42, 33), QRect(0, 0, 1200, 780), minimized=True)
        self.assertTrue(w.overlay.active)
        self.assertTrue(blocked(w))  # A phone request may not take over the desktop overlay.
        session = GameSession("client", 33)
        steps = dict(garden=True, runs=0, petStep=None, trivia=False)
        with patch("src.companion_controls.desktop_blocker",
                   side_effect=lambda: "active" if w.overlay.active else "focus"), \
                patch("src.play_all.plan", return_value=steps), \
                patch("src.play_all.detect_game", return_value=session), \
                patch("launcher.detect_game", return_value=session), \
                patch("src.launcher_monitor.exclude_from_capture", return_value=True), \
                patch.object(w.schedule, "record") as record, patch("launcher.start_process") as launch:
            self.command("playAll")
            launch.assert_called_once()
            self.assertFalse(w.overlay.active)
            self.assertTrue(w.game_monitor.isVisible())
            self.assertTrue(w.game_monitor.timer.isActive())
            record.assert_any_call("play_all.started", stage="gardening", widget=True)
            w.monitor.stop()
            w.game_monitor.dismiss()
            w.process = None
            w.play_all.end()
            w.lock(False)

    def test_blocked_overlay_play_all_stays_visible_and_explains_why(self):
        from PySide6.QtCore import QRect
        w = self.window
        w.overlay.open((42, 33), QRect(0, 0, 1200, 780), minimized=True)
        for state, reason in (("locked", "Unlock"), ("focus", "switching windows")):
            with patch("src.companion_controls.desktop_blocker", return_value=state), \
                    patch.object(w.schedule, "record") as record, patch("launcher.start_process") as launch:
                self.command("playAll")
                launch.assert_not_called()
                self.assertTrue(w.overlay.active)
                self.assertFalse(w.isMinimized())
                self.assertTrue(w.isVisible())
                message = self.bridge.snapshot()["home"]["playAll"]["message"]
                self.assertIn(reason, message)
                record.assert_any_call("play_all.stopped", reason=message)

    def test_play_all_rechecks_energy_and_finishes_in_order(self):
        self._play_garden_and_train(owned=True)

    def test_play_all_preserves_a_game_already_open(self):
        self._play_garden_and_train(owned=False)

    def test_play_all_recovers_bot_game_after_gardening_and_training(self):
        self._play_garden_and_train(owned=False, recovered=True)

    def _play_garden_and_train(self, owned, recovered=False):
        from src.energy import Energy, Gear
        from src.garden_status import PlantReading
        from src.pet_collection import merge_collection
        from src.utils.game_session import GameSession
        from tests.offline.test_pet_strategy import LEXIE, B, C
        w = self.window
        lib = w.pets.library
        self.command("select", "Pets")
        self.command("tab", "Goal")
        self.command("save")
        lib.pets = merge_collection(lib.path, [LEXIE, B, C])
        now = int(time.time())
        w.energy.gear = Gear(regular=261)
        w.energy.state = Energy().observe(57, now)
        alert = PlantReading(now, stage="Young", needs=("Music",), pests="Present")
        client = GameSession("client", 42)
        initial = GameSession("closed") if owned else client
        with patch("src.play_all.remembered_client", side_effect=[client, None] if recovered else [None]), \
                patch("launcher.readings", return_value=[alert]) as scans, \
                patch("src.companion_controls.desktop_blocker", return_value=""), \
                patch("src.play_all.detect_game", return_value=initial) as game, \
                patch("launcher.detect_game", return_value=initial), \
                patch("launcher.start_process") as launch, \
                patch("src.launcher_collection.QProcess") as process, \
                patch("src.launcher_monitor.exclude_from_capture", return_value=True), \
                patch("src.launcher_exit.ExitWorker.start") as save, patch.object(w, "reveal"):
            self.command("select", "Home")
            self.assertEqual(self.bridge.snapshot()["home"]["playAll"]["runs"], 5)
            self.command("playAll")
            self.assertEqual(w.bot, "gardening")
            launch.assert_called_once()
            self.assertIn("--garden-auto", launch.call_args.args[0])
            self.assertEqual("--garden-quit" in launch.call_args.args[0], owned)
            w.monitor.stop()
            w.process = None
            w.garden_exit_session = client if owned else None
            # Date the new reading from the actual run start, even across a second boundary.
            now = int(w.schedule.wall_start)
            scans.return_value = [PlantReading(now + 1, stage="Young", progress=1,
                                               needs=("None currently",), pests="None currently")]
            game.return_value = client
            w.finish("Completed")
            self.assertEqual(w.play_all.stage, "energy", w.play_all.message)
            save.assert_not_called()
            w.energy.receive((42, 6), now + 1)
            w.play_all.poll()
            process.assert_not_called()
            w.energy.receive((42, 6), now + 2)
            with patch("src.energy.time.time", return_value=now + 2):
                w.play_all.poll()
            self.assertEqual(w.play_all.stage, "training", w.play_all.message)
            self.assertEqual(lib.batch_limit, 1)
            worker = process.return_value
            args = worker.start.call_args.args[1]
            self.assertEqual(args[args.index("--garden-client") + 1], "42")
            self.assertEqual("--quit-after-batch" in args, owned)
            launch.assert_called_once()
            worker.canReadLine.side_effect = [True] * 4 + [False]
            worker.readLine.side_effect = [
                b'{"skip":{"before":6,"cost":6}}',
                b'{"reward":{"xp":55,"trained":[61,1,131,71,171],"snack":"Captain Canteloupe"}}',
                b'{"trainingSummary":"1 run"}', b'{"complete":true,"saveExitPid":42}']
            lib.finished(0)
            if owned or recovered:
                save.assert_called_once()
                launch.assert_called_once()
                self.assertEqual(w.process.expected_session, client)
                self.assertEqual(w.process.recovered, recovered)
                w.process.saved = True
                w.exit_finished()
            else:
                save.assert_not_called()
            self.assertEqual(w.bot, "trivia")
            self.assertEqual(launch.call_count, 2)
            w.monitor.stop()
            w.process = None
            w.finish("Completed")
            self.assertFalse(w.play_all.active)

    def test_matching_reveals_continue_through_epic_in_one_game(self):
        self._train_egg("Epic")

    def test_off_goal_reveal_saves_and_stops_mid_batch(self):
        self._train_egg("Mismatch")

    def test_unreadable_second_reveal_keeps_first_save_and_holds_training(self):
        self._train_egg("Unreadable")

    def test_failed_checkpoint_never_authorizes_another_skip(self):
        self._train_egg("Save failure")

    def test_bonus_level_up_keeps_energy_limit_and_saves_next_age_xp(self):
        self._train_egg("Bonus")

    def _train_egg(self, outcome):
        from contextlib import ExitStack
        from dataclasses import replace
        from queue import Queue
        from src.energy import Energy, Gear
        from src.pet_collection import learned_talent, load_collection, merge_collection
        from src.pet_eggs import Egg, save_egg
        from src.utils import pet_training as training
        from tests.offline.test_pet_strategy import EPIC_LEXIE, GIVER, PAIN, PROOF, BREAKER, pet
        from tools import pet_collection as worker

        self.command("select", "Pets")
        self.command("tab", "Goal")
        self.command("save")
        w = self.window
        lib = w.pets.library
        baby = replace(pet("Lil' Tyson"), xp_max=125, pool=(
            "Rare", "Uncommon", "Ultra-Rare", "Epic", "Rare", "Ultra-Rare", "Common",
            "Ultra-Rare", "Epic", "Ultra-Rare"))
        lib.pets = merge_collection(lib.path, [EPIC_LEXIE, baby])
        save_egg(lib.path.with_name("pet-eggs.json"), Egg(
            baby.name, "Otherworldly Egg", EPIC_LEXIE.name, "Young Leo", 1000, 2000,
            goal=lib.goal.name, body=baby.body))
        self.command("tab", "Guide")
        self.assertEqual(lib.step["target"], "Epic")
        w.energy.gear = Gear(regular=200)
        w.energy.state = Energy().observe(180, int(time.time()))
        w.energy.garden_action = "care"
        w.energy.due = int(time.time())
        decisions = Queue()
        costs, saves = [], []
        reveals = iter([("Teen", 1, GIVER), ("Adult", 9, "Armor Piercer") if outcome == "Mismatch"
                        else ("Adult", 2, PAIN), ("Ancient", 3, PROOF), ("Epic", 8, BREAKER)])

        def skip(game, current, budget, report, charged, **kw):
            charged(180-sum(costs), budget.cost)
            costs.append(budget.cost)
            return Mock(energy=180-sum(costs)+budget.cost, cost=budget.cost, cap=200)

        def feed(game, current, report, **kw):
            if outcome == "Bonus" and current.age == "Teen":
                snack = Mock(count=50)
                snack.name = "Fancy Yogurt"
                return replace(current, xp=current.xp+50), snack, Mock()
            raise training.TalentCheck(panel=Mock(), snack="Fancy Yogurt")

        def reveal(game, current, panel, report, preview):
            age, index, name = next(reveals)
            if outcome == "Unreadable" and age == "Adult":
                raise training.Unreadable("Cannot verify the new talent.")
            pool = list(current.pool)
            pool[index] = name
            new = replace(current, age=age, talents=(*current.talents, name), pool=tuple(pool))
            preview(learned_talent(current, new))
            return new

        def reply(command):
            saves.append(load_collection(lib.path)[-1].age)
            decisions.put(None if command.startswith(b"S") else command)

        def receive(**message):
            process.canReadLine.side_effect = [True, False]
            process.readLine.return_value = json.dumps(message).encode()
            lib.read_output()

        with ExitStack() as stack:
            mock = lambda target, **kw: stack.enter_context(patch(target, **kw))
            process = mock("src.launcher_collection.QProcess").return_value
            mock("src.launcher_monitor.exclude_from_capture", return_value=True)
            self.command("trainBatch", dict(id=lib.step["trainingId"], runs=4 if outcome == "Bonus" else 20))
            process.write.side_effect = reply
            args = process.start.call_args.args[1]
            stack.enter_context(patch("sys.argv", args[2:]))
            mock("tools.pet_collection.Thread")
            mock("tools.pet_collection.Queue", return_value=decisions)
            mock("tools.pet_collection.emit", side_effect=receive)
            mock("tools.pet_collection.builds_path", return_value=lib.path.with_name("builds.json"))
            mock("tools.pet_collection.start_training_game", return_value=None)
            game = mock("src.utils.pet_training.TrainingGame")
            from src.utils.game_session import GameSession
            game.return_value.session = GameSession("client", 42)
            mock("src.utils.pet_training.prepare_training", return_value=baby)
            mock("src.utils.pet_training.skip_once", side_effect=skip)
            mock("src.utils.pet_training.feed_once", side_effect=feed)
            mock("src.utils.pet_training._click")
            mock("src.utils.pet_training.capture_reveal", return_value=3)
            mock("src.utils.pet_training.verify_level_up", side_effect=reveal)
            enter = mock("src.utils.pet_training.enter_gobblers")
            if outcome == "Save failure":
                mock("src.launcher_collection.merge_collection", side_effect=OSError())
            code = worker.main()
            process.canReadLine.side_effect = None
            process.canReadLine.return_value = False
            lib.finished(code)
            if outcome == "Mismatch":
                self.assertTrue(lib.searching, lib.step)
                request = json.loads(process.start.call_args.args[1][-1])
                self.assertEqual(request["afterLevelPid"], 42)
                self.assertEqual(request["parent"]["name"], EPIC_LEXIE.name)
                receive(search=dict(cooldown=13809, checkedAt=int(time.time())))
                receive(complete=True)
                process.canReadLine.side_effect = None
                lib.finished(0)
                self.assertIn("cooldown", lib.train_result["title"])
                self.assertIn("No gold spent", lib.train_result["detail"])
                self.assertFalse(lib.searching)
            else:
                self.assertEqual(process.start.call_count, 1)
        saved = load_collection(lib.path)[-1]
        if outcome == "Bonus":
            self.assertEqual(costs, [2, 4, 4], lib.train_result)
            self.assertEqual((saved.age, saved.xp), ("Teen", 100))
            self.assertEqual((lib.energy_spent, lib.energy_limit), (10, 10))
            self.assertTrue(lib.batch_complete)
            return
        self.assertEqual(costs, {"Epic": [2, 4, 6, 8], "Save failure": [2]}.get(outcome, [2, 4]),
                         lib.train_result)
        self.assertEqual(enter.call_count, len(costs)-1)
        self.assertEqual(w.energy.state.value, 180-sum(costs))
        if outcome in ("Unreadable", "Save failure"):
            self.assertTrue(lib._check_path(baby).exists())
            self.assertFalse(lib.batch_complete)
            self.assertIsNone(lib.exit_session)
            self.assertEqual(saved.age, "Teen" if outcome == "Unreadable" else "Baby")
        else:
            self.assertEqual(lib.train_result["level"], "success", lib.train_result)
            self.assertTrue(lib.batch_complete)
            self.assertFalse(lib._check_path(baby).exists())
            self.assertEqual(saves, ["Teen", "Adult", "Ancient", "Epic"] if outcome == "Epic"
                             else ["Teen", "Adult"])
            self.assertEqual(saved.talents[-1], BREAKER if outcome == "Epic" else "Armor Piercer")
            if outcome == "Mismatch":
                self.assertIn("outside Fire PvE", lib.train_result["detail"])

    def test_play_all_verified_level_up_saves_exits_and_starts_trivia(self):
        self._play_level_up(owned=True)

    def test_play_all_verified_level_up_preserves_existing_game(self):
        self._play_level_up(owned=False)

    def test_level_up_save_failure_preserves_hold_and_stops_play_all(self):
        self._play_level_up(owned=True, fail=True)

    def _play_level_up(self, owned, fail=False):
        from dataclasses import asdict, replace
        from src.activity_timeline import load_timeline
        from src.energy import Energy, Gear
        from src.garden_status import PlantReading
        from src.pet_collection import load_collection, merge_collection
        from src.utils.game_session import GameSession
        from tests.offline.test_pet_strategy import LEXIE, B, C
        w = self.window
        self.command("select", "Pets")
        self.command("tab", "Goal")
        self.command("save")
        lib = w.pets.library
        pet = replace(LEXIE, xp=440)
        updated = replace(pet, age="Ancient", xp=5, xp_max=1050, socket="Empty",
                          talents=(*pet.talents, "Armor Piercer"),
                          pool=(*pet.pool[:2], "Armor Piercer", *pet.pool[3:]))
        lib.pets = merge_collection(lib.path, [pet, B, C])
        now = int(time.time())
        w.energy.gear = Gear(regular=261)
        w.energy.state = Energy().observe(12, now)
        scan = PlantReading(now, stage="Young", progress=1, needs=("None currently",), pests="None currently")
        client = GameSession("client", 42)
        initial = GameSession("closed") if owned else client
        with patch("launcher.readings", return_value=[scan]), patch.object(w, "reveal"), \
                patch("src.companion_controls.desktop_blocker", return_value=""), \
                patch("src.play_all.detect_game", return_value=initial), \
                patch("src.launcher_collection.detect_game", return_value=initial), \
                patch("src.launcher_collection.QProcess") as process, \
                patch("src.launcher_monitor.exclude_from_capture", return_value=True), \
                patch("src.launcher_exit.ExitWorker.start") as save, patch("launcher.start_process") as launch:
            self.command("select", "Home")
            self.command("playAll")
            self.assertEqual(w.play_all.stage, "training", w.play_all.message)
            self.assertEqual(lib.batch_limit, 2)
            token = lib.step["trainingId"]
            worker = process.return_value
            messages = [dict(skip=dict(before=12, cost=6)), dict(talentCheck=True),
                        dict(revealPreview="Ancient · Armor Piercer"),
                        dict(levelUp=asdict(updated), snack="Captain Canteloupe"),
                        dict(trainingSummary="Ancient · Armor Piercer"), dict(complete=True, saveExitPid=42)]
            worker.canReadLine.side_effect = [True]*len(messages) + [False]
            worker.readLine.side_effect = [json.dumps(m).encode() for m in messages]
            if fail:
                with patch("src.launcher_collection.merge_collection", side_effect=OSError()):
                    lib.finished(0)
                self.assertTrue(lib._check_path(pet).exists())
                self.assertEqual(load_collection(lib.path)[0], pet)
                self.assertFalse(w.play_all.active)
                save.assert_not_called()
                launch.assert_not_called()
                return
            lib.finished(0)
            self.assertEqual(lib.train_result["level"], "success", lib.train_result)
            self.assertEqual(load_collection(lib.path)[0], updated)
            self.assertTrue(lib.batch_complete)
            self.assertFalse(lib._check_path(pet).exists())
            self.assertNotEqual(lib.step.get("trainingId"), token)
            self.assertTrue(any(r["title"] == "New talent" and "Armor Piercer" in r["summary"]
                                for r in load_timeline(lib.path.parent)))
            if owned:
                save.assert_called_once()
                launch.assert_not_called()
                self.assertEqual(w.process.expected_session, client)
                w.process.saved = True
                w.exit_finished()
            else:
                save.assert_not_called()
            self.assertEqual(w.bot, "trivia")
            launch.assert_called_once()
            w.monitor.stop()
            w.process = None
            w.finish("Completed")

    def test_play_all_training_only_starts_game_and_pauses_for_talents(self):
        from src.energy import Energy, Gear
        from src.garden_status import PlantReading
        from src.trivia_history import Recent
        from src.utils.game_session import GameSession
        from tests.offline.test_pet_strategy import LEXIE, B, C
        w = self.window
        self.command("select", "Pets")
        self.command("tab", "Goal")
        self.command("save")
        lib = w.pets.library
        lib.pets = [LEXIE, B, C]
        now = int(time.time())
        w.energy.gear = Gear(regular=261)
        w.energy.state = Energy().observe(12, now)
        scan = PlantReading(now, stage="Young", progress=1, needs=("None currently",), pests="None currently")
        done = Recent(10, frozenset(map(str, range(10))), now + 4000, 700)
        with patch("launcher.readings", return_value=[scan]), patch("launcher.launcher_recent", return_value=done), \
                patch("src.companion_controls.desktop_blocker", return_value=""), \
                patch("src.play_all.detect_game", return_value=GameSession("closed")), \
                patch("src.launcher_collection.QProcess") as process, \
                patch("src.launcher_monitor.exclude_from_capture", return_value=True), \
                patch.object(w, "_start_save_exit") as save, patch.object(w, "reveal"), \
                patch.object(w, "toggle_run") as launch:
            self.command("select", "Home")
            self.command("playAll")
            self.assertEqual(w.play_all.stage, "training", w.play_all.message)
            args = process.return_value.start.call_args.args[1]
            self.assertIn("--start-game", args)
            self.assertIn("--quit-after-batch", args)
            self.assertNotIn("--garden-client", args)
            self.assertEqual(lib.batch_limit, 2)
            lib.talent_check = True
            process.return_value.canReadLine.return_value = False
            lib.finished(0)
            self.assertFalse(w.play_all.active)
            save.assert_not_called()
            launch.assert_not_called()

    def test_play_all_stops_on_review_failure_or_cancel(self):
        w = self.window
        queue = w.play_all
        with patch.object(w, "_start_save_exit") as save, patch.object(w, "toggle_run") as launch, \
                patch.object(w, "reveal"), patch.object(w.game_monitor, "show_result"):
            queue.trivia = True
            queue.stage = "gardening"
            self.assertFalse(queue.garden_done(False, None))
            queue.stage = "energy"
            queue.timer.start()
            w.stop()
            self.assertFalse(queue.timer.isActive())
            self.assertFalse(queue.active)
            queue.cancelled = False
            queue.stage = "training"
            queue.requested = 1
            lib = w.pets.library
            lib.training_saved, lib.feeds, lib.talent_check = True, 1, True
            self.assertFalse(queue.trained(True, False))
            queue.stage = "training"
            lib.talent_check, lib.feeds = False, 0
            self.assertFalse(queue.trained(True, False))
            save.assert_not_called()
            launch.assert_not_called()

    def test_play_all_garden_only_requires_owned_client_and_successful_exit_before_trivia(self):
        from src.utils.game_session import GameSession
        w = self.window
        q = w.play_all
        client = GameSession("client", 42)
        with patch("src.play_all.detect_game", return_value=client), patch.object(w, "reveal"), \
                patch("src.launcher_exit.ExitWorker.start") as save, patch.object(w, "toggle_run") as trivia, \
                patch("src.launcher_monitor.exclude_from_capture", return_value=True):
            q.trivia = True
            q.stage, q.session = "gardening", GameSession("closed")
            q.garden_done(True, None)
            self.assertFalse(q.active)
            save.assert_not_called()
            trivia.assert_not_called()
            q.stage, q.session = "gardening", GameSession("closed")
            q.garden_done(True, client)
            save.assert_called_once()
            self.assertEqual(q.stage, "saving")
            trivia.assert_not_called()
            w.process.error = "Could not verify balances"
            w.exit_finished()
            self.assertFalse(q.active)
            trivia.assert_not_called()

    def test_play_all_remembers_failed_run_before_trivia_only_retry(self):
        from src.utils.game_session import GameSession
        w = self.window
        q = w.play_all
        client = GameSession("client", 42)
        with patch("src.play_all.remembered_client", return_value=client) as remembered, \
                patch("src.play_all.plan", return_value=dict(garden=False, runs=0, petStep=None, trivia=True)), \
                patch("src.launcher_exit.ExitWorker.start") as save, patch.object(w, "reveal"), \
                patch("src.launcher_monitor.exclude_from_capture", return_value=True), \
                patch("launcher.start_process") as launch:
            q.start()
            save.assert_called_once()
            self.assertEqual(q.stage, "saving")
            self.assertTrue(w.process.recovered)
            self.assertEqual(w.process.expected_session, client)
            launch.assert_not_called()
            w.process.error = "Failed to exit"
            w.exit_finished()
            self.assertFalse(q.active)
            launch.assert_not_called()
            q.start()
            self.assertEqual(save.call_count, 2)
            launch.assert_not_called()
            remembered.return_value = None
            w.process.saved = True
            w.exit_finished()
            self.assertEqual(q.stage, "trivia")
            launch.assert_called_once()
            w.monitor.stop()
            w.process = None
            w.finish("Completed")

    def test_play_all_blocks_trivia_when_saved_game_is_ambiguous(self):
        w = self.window
        w.play_all.trivia = True
        with patch("src.play_all.remembered_client", side_effect=RuntimeError("Multiple games")), \
                patch.object(w, "reveal"), patch.object(w, "toggle_run") as trivia:
            w.play_all.last()
            self.assertFalse(w.play_all.active)
            self.assertEqual(w.play_all.message, "Multiple games")
            trivia.assert_not_called()

    def test_play_all_skips_completed_trivia_and_future_visit(self):
        from src.trivia_history import Recent
        w = self.window
        w.schedule.due = time.time() + 3600
        done = Recent(10, frozenset(map(str, range(10))), time.time() + 4000, 700)
        with patch("launcher.launcher_recent", return_value=done), \
                patch("src.companion_controls.desktop_blocker", return_value=""), \
                patch.object(w, "toggle_run") as launch:
            self.command("select", "Home")
            self.command("playAll")
            self.assertFalse(w.play_all.active)
            launch.assert_not_called()
            self.assertFalse(self.bridge.snapshot()["home"]["playAll"]["garden"])

    def test_home_timeline_rechecks_image_before_display_and_caches_reports(self):
        with TemporaryDirectory() as folder:
            garden = Path(folder, "gardening")
            path = garden / "probes/last-care/unverified-ring.png"
            path.parent.mkdir(parents=True)
            path.write_bytes(b"sample")
            row = dict(id="test", bot="Gardening", preview=True, aimFailure=True,
                       at=int(path.stat().st_mtime * 1000) + 1000)
            with patch.object(self.window.schedule, "folder", garden), \
                    patch("src.desktop.load_timeline", return_value=[row]) as load:
                self.assertEqual(self.bridge.snapshot()["home"]["timeline"], [row])
                self.bridge.snapshot()
                load.assert_called_once_with(Path(folder))
                self.assertEqual(self.bridge.gardenPreview(str(path)), "")
                self.assertEqual(self.bridge.gardenPreview("test"), "data:image/png;base64,c2FtcGxl")
                os.utime(path, (1, 1))
                self.assertEqual(self.bridge.gardenPreview("test"), "")
                self.command("select", "Trivia")
                self.bridge.snapshot()
                self.assertIsNone(self.bridge.timeline)

    def test_gear_scan_preserves_order_and_waits_for_local_review(self):
        from src.launcher_gear import GearPanel
        from src.utils.gear_reader import EquipmentPage
        self.command("gearScan")
        w = self.window
        self.assertFalse(w.gear.enabled)
        self.command("select", "Gear")
        self.assertTrue(w.bot_panel.isHidden())
        with patch("launcher.start_process") as launch:
            w.toggle_run()
            launch.assert_not_called()
        self.command("gearScan")
        self.assertTrue(w.gear.enabled)
        names = ("FIRST SET", "SECOND SET", "THIRD SET")
        w.gear.receive(EquipmentPage(names, 3), 123)
        for i in (2, 1, 3):
            w.gear.receive(EquipmentPage(names, 3, i, (f"ITEM {i}",)*9), 123+i)
        result = self.bridge.snapshot()["gear"]
        self.assertTrue(result["review"])
        self.assertFalse(result["scanning"])
        self.assertEqual(result["equipped"], 3)
        self.assertEqual([row["items"][0] for row in result["sets"]], ["Item 1", "Item 2", "Item 3"])
        self.command("gearSave", result["sets"][:1])
        self.assertFalse(w.gear.path.exists())
        rows = json.loads(json.dumps(result["sets"]))
        rows[2]["items"][0] = "Corrected Hat"
        self.command("gearSave", rows)
        self.assertFalse(w.gear.snapshot()["review"])
        self.assertEqual(GearPanel(w.gear.path).snapshot()["sets"], rows)
        self.command("gearScan")
        w.gear.receive(EquipmentPage(names, 3, 1, ("BOOT",)*9), 456)
        w.gear.receive(EquipmentPage(names, 2), 457)
        self.assertFalse(w.gear.enabled)
        self.assertEqual(w.gear.snapshot()["sets"], rows)
        self.command("gearScan")
        self.command("select", "Pets")
        self.assertFalse(w.gear.enabled)
        self.assertEqual(GearPanel(w.gear.path).snapshot()["sets"], rows)

    def wait_for(self, condition):
        until = time.monotonic() + 3
        while not condition():
            self.assertLess(time.monotonic(), until, "Timed out waiting for the observer")
            self.app.processEvents()
            time.sleep(.005)

    def start_observer(self, status="focused"):
        from src.utils.game_session import GameSession
        from src.utils.game_capture import GameFrame
        probe = patch("src.launcher_observer.observe_window", return_value=(status, None))
        lookup = probe.start()
        if status == "focused":
            lookup.side_effect = lambda: (status, GameFrame(GameSession("client", 42), 11, (0, 0, 1920, 1080)))
        self.addCleanup(probe.stop)
        observer = self.window.observer
        self.addCleanup(observer.stop)
        observer.start(self.window.pets.library.path.parent)
        return observer, lookup

    def test_observer_shares_one_probe_and_caches_only_within_a_pass(self):
        import numpy as np
        w = self.window
        lib = w.pets.library
        gui = Mock()
        gui.GetForegroundWindow.return_value = gui.WindowFromPoint.return_value = 11
        gui.ClientToScreen.return_value = (0, 0)
        gui.GetClientRect.return_value = (0, 0, 1920, 1080)
        def pixel(frame):
            from src.utils.energy_reader import regions
            _, rect = next(regions(frame.width, frame.height))
            return int(frame.capture(rect)[0, 0, 0])
        with patch.dict("sys.modules", win32gui=gui), \
                patch("src.utils.game_capture.game_area", return_value=(0, 0, 1920, 1080)), \
                patch("src.utils.game_capture._grab", side_effect=lambda *_: np.ones((1, 1, 3), np.uint8)) as grab, \
                patch.object(w.energy, "sample", side_effect=lambda frame: (42, pixel(frame))) as energy, \
                patch.object(lib.watch, "sample", side_effect=lambda frame: (Mock(last=pixel(frame)), None)) as pets:
            observer, lookup = self.start_observer()
            self.wait_for(lambda: w.energy.pending and lib.watch.reader)
            self.assertIs(energy.call_args.args[0], pets.call_args.args[0])
            self.assertEqual((lookup.call_count, grab.call_count), (1, 1))
            self.wait_for(lambda: pets.call_count == 2 and grab.call_count == 2)
            self.assertEqual((lookup.call_count, energy.call_count, pets.call_count), (2, 1, 2))
            observer.stop()

    def test_observer_never_captures_when_unfocused_or_disabled(self):
        w = self.window
        watch = w.pets.library.watch
        with patch.object(w.energy, "sample") as energy, patch.object(watch, "sample") as pets:
            observer, lookup = self.start_observer("background")
            self.wait_for(lambda: w.energy.status == "background")
            self.assertEqual(observer.kind, "client")
            self.assertTrue(0 < observer.timer.remainingTime() <= 2200)
            w.energy.configure({"enabled": False})
            self.assertTrue(observer.timer.isActive())
            watch.configure(False)
            self.assertFalse(observer.timer.isActive())
            self.assertIsNone(observer.kind)
            lookup.return_value = ("closed", None)
            w.energy.configure({"enabled": True})
            self.wait_for(lambda: w.energy.status == "closed")
            self.assertGreater(observer.timer.remainingTime(), 4000)
            energy.assert_not_called()
            pets.assert_not_called()

    def test_manual_backpack_visit_updates_both_overviews_without_save_exit(self):
        from src.companion_controls import Controls
        from src.launcher_backpack import BackpackMonitor
        from src.launcher_energy import EnergyMonitor
        from src.utils.backpack import COUNTER, TITLE
        from src.utils.game_session import GameSession
        from tests.offline.test_garden_backpack import book

        w = self.window
        self.command("select", "Home")
        folder = w.pets.library.path.parent
        frame = Mock(width=3440, height=1440, session=GameSession("client", 42),
                     window=11, area=(0, 0, 3440, 1440))
        screen = book("90/180")

        def capture(rect):
            x, y, width, height = rect
            return screen[y:y+height, x:x+width]

        frame.capture.side_effect = capture
        with patch("src.utils.backpack._text", return_value="90/180") as ocr, \
                patch.object(w.energy, "sample", return_value=None), \
                patch.object(w.pets.library.watch, "sample", return_value=None), \
                patch("src.companion_controls.readings", return_value=[]), \
                patch("src.companion_controls.launcher_recent", return_value=None), \
                patch("src.companion_controls.desktop_blocker", return_value=""):
            observer, lookup = self.start_observer()
            lookup.side_effect = lambda: ("focused", frame)
            monitor = next(r.monitor for r in observer.readers if isinstance(r.monitor, BackpackMonitor))
            self.wait_for(lambda: w.energy.backpack is not None)
            self.assertEqual(ocr.call_count, 2)
            self.assertIsNone(w.energy.last_exit)
            self.assertFalse((folder / "character.json").exists())
            saved = self.bridge.snapshot()["home"]["lastExit"]
            self.assertEqual(saved["backpack"], dict(used=90, capacity=180, status="ok"))
            self.assertNotIn("gold", saved)
            self.assertEqual(Controls(w, folder).state()["balances"], saved)
            self.assertEqual([c.args[0] for c in frame.capture.call_args_list
                              if c.args[0] in (TITLE, COUNTER)], [TITLE, COUNTER]*2)
            monitor.receive(monitor.sample(frame), saved["backpackSeen"] + 1)
            self.assertEqual(ocr.call_count, 2)
            frame.capture.reset_mock()
            screen.fill(0)
            monitor.receive(monitor.sample(frame), saved["backpackSeen"] + 2)
            frame.capture.assert_called_once_with(TITLE)
            self.assertIsNone(monitor.confirmed)
            observer.stop()
        restored = EnergyMonitor()
        restored.start(folder)
        self.assertEqual(restored.wallet(), saved)

    def test_backpack_requires_two_stable_reads_and_notifies_once_per_threshold(self):
        from src.launcher_backpack import BackpackMonitor
        from src.launcher_exit import ExitWorker
        from src.utils.backpack import Backpack
        from src.utils.character_stats import Balances
        from tests.offline.test_garden_backpack import book

        w = self.window
        folder = w.pets.library.path.parent
        w.energy.start(folder)
        original = Balances(100, 261, 5000, 525000, 500, 1000, Backpack(125, 180))
        w.energy.record_exit(original, 60)
        reader = BackpackMonitor(w)
        frame = Mock(width=3440, height=1440)
        pixels = book("170/180")

        def capture(rect):
            x, y, width, height = rect
            return pixels[y:y+height, x:x+width]

        frame.capture.side_effect = capture
        with patch.object(w, "companion") as phone, patch("src.utils.backpack._text", return_value="170/180") as text:
            reader.receive(reader.sample(frame), 1001)
            frame.current.return_value = False
            reader.receive(reader.sample(frame), 1002)
            frame.current.return_value = True
            reader.receive(reader.sample(frame), 1003)
            self.assertEqual(w.energy.backpack, original.backpack)
            reader.reset("background")
            reader.receive(reader.sample(frame), 1004)
            phone.notify.assert_not_called()
            reader.receive(reader.sample(frame), 1005)
            self.assertEqual(w.energy.wallet()["seen"], 1000)
            self.assertEqual(w.energy.wallet()["backpackSeen"], 1005)
            self.assertEqual(Balances.load(folder), original)
            phone.notify.assert_called_once()
            # Change a small part of one digit while the same page stays open.
            pixels[1181:1185, 1340:1345] = 0
            text.return_value = "171/180"
            reader.receive(reader.sample(frame), 1006)
            reader.receive(reader.sample(frame), 1007)
            self.assertEqual(w.energy.backpack, Backpack(171, 180))
            phone.notify.assert_called_once()
            worker = ExitWorker(w.energy)
            worker._record(Balances(96, 261, 5100, 525000, 500, 1010, Backpack(172, 180)), 42)
            self.assertEqual(worker.backpack_alert, "")
            w.energy.start(folder)
            self.assertEqual(w.energy.backpack, Backpack(172, 180))
            self.assertNotIn("backpackSeen", w.energy.wallet())

    def test_slow_pet_read_does_not_queue_or_block_energy_and_manual_scan_supersedes_it(self):
        from tests.offline.test_pet_strategy import LEXIE
        w = self.window
        lib = w.pets.library
        release = Event()
        def slow(frame):
            release.wait(4)
            return Mock(last=True), (LEXIE, b"")
        with patch.object(lib.watch, "sample", side_effect=slow) as pet, \
                patch.object(w.energy, "sample", return_value=(42, 33)):
            observer, lookup = self.start_observer()
            self.addCleanup(release.set)
            self.wait_for(lambda: w.energy.status == "observed")
            self.assertEqual((lookup.call_count, pet.call_count), (2, 1))
            self.assertEqual(w.energy.state.value, 33)
            with patch.object(lib, "worker", True):
                observer.wake()
                release.set()
                self.wait_for(lambda: all(r.future is None for r in observer.readers))
                self.assertEqual(lib.pets, [])
                self.assertFalse(lib.path.exists())

    def test_observer_discards_energy_after_toggle_and_isolates_reader_errors(self):
        w = self.window
        watch = w.pets.library.watch
        release = Event()
        def slow(frame):
            release.wait(4)
            return 42, 34
        with patch.object(watch, "sample", side_effect=ValueError("bad scan")), \
                patch.object(w.energy, "sample", side_effect=slow):
            observer, _ = self.start_observer()
            self.addCleanup(release.set)
            self.wait_for(lambda: "verify" in watch.message)
            w.energy.configure({"enabled": False})
            release.set()
            self.wait_for(lambda: all(r.future is None for r in observer.readers))
            self.assertIsNone(w.energy.pending)
            self.assertTrue(observer.timer.isActive())
            w.energy.configure({"enabled": True})
            self.wait_for(lambda: w.energy.status == "confirming")
            self.assertFalse(w.energy.error)
            observer.stop()
            self.assertFalse(observer.timer.isActive())

    def test_focus_loss_breaks_confirmation_and_shutdown_cannot_save_a_late_pet(self):
        from tests.offline.test_pet_strategy import LEXIE
        w = self.window
        lib = w.pets.library
        release = Event()
        def slow(frame):
            release.wait(4)
            return Mock(last=True), (LEXIE, b"")
        with patch.object(w.energy, "sample", return_value=(42, 33)), \
                patch.object(lib.watch, "sample", side_effect=slow):
            observer, lookup = self.start_observer()
            self.addCleanup(release.set)
            self.wait_for(lambda: w.energy.pending is not None)
            lookup.side_effect = None
            lookup.return_value = ("background", None)
            self.wait_for(lambda: w.energy.status == "background")
            self.assertIsNone(w.energy.pending)
            self.assertEqual(w.energy.state.seen, 0)
            delayed = next(r.future for r in observer.readers if r.monitor is lib.watch)
            observer.stop()
            release.set()
            self.wait_for(delayed.done)
            self.app.processEvents()
            self.assertFalse(lib.path.exists())
            self.assertFalse(observer.timer.isActive())

    def test_talent_metadata_in_guide_and_collection(self):
        from tests.offline.test_pet_strategy import EPIC_LEXIE, GIVER, PROOF, BREAKER
        self.command("select", "Pets")
        self.window.pets.library.pets = [EPIC_LEXIE]
        for tab in ("Guide", "Collection"):
            self.command("tab", tab)
            data = self.bridge.snapshot()["pets"]
            info = data["talentInfo"]
            self.assertEqual(info[GIVER], dict(effect="Damage", rarity="Uncommon"))
            self.assertEqual(info[PROOF], dict(effect="Resist", rarity="Epic"))
            self.assertEqual(info[BREAKER]["effect"], "Pierce")
            self.assertEqual(data["rarities"].index(info[PROOF]["rarity"]), 4)

    def test_waiting_bots_omit_actions_until_due(self):
        from src.trivia_history import Recent
        from src.garden_status import PlantReading
        now = time.time()
        growing = PlantReading(now, "Mature", progress=50, needs=("None currently",), pests="None currently")
        full = Recent(2, frozenset({"one", "two"}), now + 600)
        with patch("launcher.readings", return_value=[growing]) as scans, \
                patch("launcher.launcher_recent", return_value=full) as history, \
                patch.object(self.window, "toggle_run") as start:
            self.command("select", "Gardening")
            self.assertIsNone(self.bridge.snapshot()["action"])
            self.command("run", "gardening")
            scans.return_value = [PlantReading(now, "Elder")]
            self.window.refresh_game()
            self.assertTrue(self.bridge.snapshot()["action"])
            self.command("select", "Trivia")
            self.assertIsNone(self.bridge.snapshot()["action"])
            self.command("run", "trivia")
            start.assert_not_called()
            history.return_value = Recent(2)
            self.window.refresh_history()
            self.assertTrue(self.bridge.snapshot()["action"])

    def test_only_matching_visible_bot_can_start(self):
        with patch.object(self.window, "toggle_run") as start:
            self.command("run", "home")
            self.command("select", "Trivia")
            self.command("run", "farming")
            self.command("select", "unrecognized")
            self.command("launch", "trivia")
            start.assert_not_called()
            self.command("run", "trivia")
            start.assert_called_once_with()
            self.view.hide()
            self.command("run", "trivia")
            start.assert_called_once_with()

    def test_overview_quick_run_starts_one_manual_visit_and_keeps_details_separate(self):
        w = self.window
        w.schedule.set_plan(True, reason="paused")
        w.select("Home")
        self.assertEqual(self.bridge.snapshot()["home"]["Gardening"]["action"], "Check now")
        with patch.object(w, "toggle_run") as start:
            self.command("select", "Gardening")
            self.command("quickRun", "Gardening")
            start.assert_not_called()
            self.command("select", "Home")
            self.command("quickRun", "Gear")
            self.command("quickRun", "gardening")
            start.assert_not_called()
            self.command("quickRun", "Gardening")
            self.assertEqual(w.bot, "gardening")
            self.command("quickRun", "Gardening")
            start.assert_called_once_with()

    def test_overview_rechecks_available_actions_before_starting(self):
        from src.garden_status import PlantReading
        from src.trivia_history import Recent
        w = self.window
        w.select("Home")
        home = self.bridge.snapshot()["home"]
        self.assertEqual(home["Trivia"]["action"], "Run Trivia")
        self.assertEqual(home["Questing"]["action"], "Start Questing")
        now = time.time()
        fresh = PlantReading(now, stage="Young", progress=1,
                             needs=("None currently",), pests="None currently")
        done = Recent(10, frozenset(map(str, range(10))), now + 4000, 700)
        with patch.object(w, "toggle_run") as start:
            with patch("launcher.readings", return_value=[fresh]), patch("launcher.launcher_recent", return_value=done):
                self.command("quickRun", "Gardening")
                self.command("quickRun", "Trivia")
                home = self.bridge.snapshot()["home"]
                self.assertIsNone(home["Gardening"]["action"])
                self.assertIsNone(home["Trivia"]["action"])
            self.command("quickRun", "Farming")
            start.assert_not_called()
            self.command("quickRun", "Questing")
            start.assert_called_once_with()
            self.assertEqual(w.bot, "questing")
            start.reset_mock()
            self.command("select", "Home")
            self.command("quickRun", "Trivia")
            self.assertEqual(w.bot, "trivia")
            start.assert_called_once_with()
            self.command("select", "Home")

    def test_snapshots_omit_account_fields_and_support_empty_collections(self):
        w = self.window
        w.account.password.setText("ignore-this-example")
        w.account.username.setText("private-example")
        for page in ("Home", "Gardening", "Trivia", "Questing", "Pets"):
            self.command("select", page)
            state = self.bridge.snapshot()
            self.assertEqual(state["page"], page.lower())
            self.assertNotIn("example", json.dumps(state))
        self.assertEqual(state["pets"]["tab"], "Guide")
        self.assertEqual(state["pets"]["tabs"], ["Guide", "Collection", "Family tree", "Goal"])
        self.command("tab", "Collection")
        self.assertFalse(self.bridge.snapshot()["pets"]["collection"])
        self.command("select", "Home")
        self.command("select", "Pets")
        self.assertEqual(self.bridge.snapshot()["pets"]["tab"], "Guide")
        self.assertEqual(self.bridge.snapshot()["pets"]["guide"]["heading"], "Scan your pets")

    def test_editor_and_gallery_share_one_build_and_scan_lock(self):
        self.command("select", "Pets")
        self.command("tab", "Goal")
        self.command("edit", [0, "New Fire"])
        self.command("save")
        self.command("tab", "Collection")
        p = self.window.pets
        self.assertEqual(p.library.goal.name, "New Fire")
        self.assertTrue(p.path.exists())
        with patch.object(p.library, "start") as scan:
            self.command("scan")
            scan.assert_called_once()
        with patch.object(p.library, "worker", True), patch.object(self.window, "stop") as stop:
            self.command("select", "Questing")
            self.assertEqual(self.window.bot, "pets")
            self.command("scanStop")
            stop.assert_called_once()

    def test_first_collection_scan_from_home_requests_game_start(self):
        self.command("select", "Home")
        self.assertEqual(self.bridge.snapshot()["home"]["Pets"]["action"], "Scan collection")
        with patch("src.launcher_collection.QProcess") as process, \
                patch("src.launcher_monitor.exclude_from_capture", return_value=True):
            self.command("quickRun", "Pets")
            worker = process.return_value
            args = worker.start.call_args.args[1]
            self.assertIn("--start-game", args)
            self.assertNotIn("--partner", args)
            worker.canReadLine.return_value = False
            self.window.pets.library.finished(1)

    def test_passive_updates_keep_selection_and_respect_scan_and_switch(self):
        from dataclasses import replace
        from src.pet_collection import load_collection, portrait_path
        from tests.offline.test_pet_strategy import LEXIE
        self.command("select", "Pets")
        self.command("tab", "Collection")
        lib = self.window.pets.library
        watch = lib.watch
        self.assertTrue(self.bridge.snapshot()["pets"]["autoUpdate"])
        self.assertTrue(watch.accept(LEXIE, b"first"))
        self.command("pet", 0)
        trained = replace(LEXIE, xp=291, pool=())
        self.assertTrue(watch.accept(trained, b"different pose"))
        self.assertEqual(lib.selected, replace(LEXIE, xp=291))
        self.assertEqual(portrait_path(lib.path, LEXIE).read_bytes(), b"first")
        self.assertFalse(watch.accept(LEXIE, b"old"))
        self.assertIn("unchanged", watch.message)
        with patch.object(lib, "worker", True):
            self.assertFalse(watch.accept(replace(trained, xp=300), b""))
        self.command("petAuto", False)
        self.assertTrue(watch.disabled.exists())
        self.assertFalse(watch.accept(replace(trained, xp=300), b""))
        self.assertEqual(load_collection(lib.path), [lib.selected])
        self.command("petAuto", True)
        self.assertFalse(watch.disabled.exists())

    def test_exit_presence_requires_hud_and_expires_on_switch_or_timeout(self):
        from src.launcher_observer import _observe
        from src.utils.game_session import GameSession
        frame = Mock(width=1920, height=1080, session=GameSession("client", 42))
        observer = self.window.observer
        with patch("src.launcher_observer.observe_window", return_value=("focused", frame)) as probe, \
                patch("src.utils.energy_reader.energy_patch", return_value=object()) as hud, \
                patch("src.launcher_observer.passive_client", return_value=frame.session) as client:
            observer.world = _observe(None)[2]
            self.assertEqual(observer.world_session, frame.session)
            self.assertFalse(self.bridge.snapshot()["home"]["canExit"])
            self.window.dashboard.rows["Questing"].session = "client"
            self.assertTrue(self.bridge.snapshot()["home"]["canExit"])
            probe.return_value = ("background", None)
            observer.world = _observe(observer.world)[2]
            self.assertEqual(observer.world_session, frame.session)
            client.return_value = GameSession("client", 44)
            self.assertIsNone(_observe(observer.world)[2])
            observer.world = (frame.session, time.monotonic() - 31)
            self.assertIsNone(observer.world_session)
            probe.return_value = ("focused", frame)
            hud.return_value = None
            self.assertIsNone(_observe(observer.world)[2])

    def test_overlay_exit_survives_expired_hud_but_only_targets_original_client(self):
        from PySide6.QtCore import QRect
        from src.utils.game_session import GameSession
        w = self.window
        w.energy.start(w.pets.library.path.parent)
        w.dashboard.rows["Questing"].session_changed("client")
        session = GameSession("client", 33)
        w.observer.world = (session, time.monotonic() - 31)
        home = self.bridge.snapshot()["home"]
        self.assertFalse(home["canExit"])
        self.assertIn("Shift + Tab", home["exitBlock"])
        w.overlay.open((42, 33), QRect(0, 0, 1200, 780), minimized=True)
        self.assertTrue(self.bridge.snapshot()["home"]["canExit"])
        with patch("launcher.detect_game", return_value=GameSession("client", 44)) as client, \
                patch.object(w.game_monitor, "present"), patch("src.launcher_exit.ExitWorker.start") as start:
            self.command("saveExit")
            start.assert_not_called()
            client.return_value = session
            self.command("saveExit")
            self.command("saveExit")
            start.assert_called_once()
            self.assertFalse(w.overlay.active)
            self.assertEqual(w.process.expected_session, session)

    def test_save_exit_persists_before_quit_and_blocks_duplicate_launch(self):
        from src.utils.character_stats import Balances
        from src.utils.game_session import GameSession
        w = self.window
        folder = w.pets.library.path.parent
        w.energy.start(folder)
        reading = Balances(150, 255, 12345, 500000, 6150, 5000)
        saved = []

        def simulate(game, save, report, *, rate, profile):
            self.assertIsNone(profile)
            self.assertEqual(rate, w.energy.state.rate)
            save(reading, 243)
            saved.append(Balances.load(folder))
            raise RuntimeError("Quit unavailable")

        with patch("src.launcher_exit.FocusedGame") as game, patch(
                "src.launcher_exit.save_and_exit", side_effect=simulate), patch.object(
                w.game_monitor, "present"), patch.object(w.game_monitor, "show_result") as result, patch.object(
                w, "reveal"):
            self.command("saveExit")
            self.assertIsNone(w.process)
            with patch("launcher.detect_game", return_value=GameSession("client", 42)):
                self.command("saveExit")
                self.assertIsNone(w.process)
                w.observer.world = (GameSession("client", 42), time.monotonic())
                self.command("saveExit")
                self.command("saveExit")
                self.wait_for(lambda: w.process is None)
            game.assert_called_once()
            self.assertEqual(saved, [reading])
            self.assertEqual(self.bridge.snapshot()["home"]["lastExit"]["gold"], reading.gold)
            result.assert_called_once_with("Saved · Exit stopped", "Quit unavailable", "error")

    def test_automatic_save_exit_keeps_client_identity_and_updates_home(self):
        from src.utils.backpack import Backpack
        from src.utils.character_stats import Balances
        from src.utils.game_session import GameSession
        w = self.window
        folder = w.pets.library.path.parent
        w.energy.start(folder)
        reading = Balances(150, 261, 12345, 500000, 6150, 5000, Backpack(168, 180))
        session = GameSession("client", 42)
        w.pets.library.train_result = dict(level="success", title="Trained", detail="1 run")
        def simulate(game, save, report, *, rate, profile):
            self.assertIsNone(profile)
            self.assertEqual(rate, w.energy.state.rate)
            report("Equipping energy gear with Ctrl+3…")
            save(reading, 243)

        with patch("src.launcher_exit.FocusedGame") as game, patch(
                "src.launcher_exit.save_and_exit", side_effect=simulate) as save, patch.object(
                w, "_show_pet_result") as result, patch.object(w, "finish") as finish:
            for source in ("pets", "gardening"):
                w._start_save_exit(source, session)
                self.wait_for(lambda: w.process is None)
                self.assertEqual(game.call_args.kwargs["expected_session"], session)
                self.assertEqual(Balances.load(folder), reading)
                self.assertEqual(self.bridge.snapshot()["home"]["lastExit"]["backpack"],
                                 dict(used=168, capacity=180, status="low"))
            self.assertEqual(save.call_count, 2)
            result.assert_called_once()
            finish.assert_called_once()

    def test_passive_result_refreshes_home(self):
        from dataclasses import replace
        from unittest.mock import Mock
        from src.pet_collection import merge_collection
        from tests.offline.test_pet_strategy import LEXIE, B, C
        self.command("select", "Pets")
        self.command("tab", "Goal")
        self.command("save")
        lib = self.window.pets.library
        lib.pets = merge_collection(lib.path, [LEXIE, B, C])
        self.command("select", "Home")
        w = self.window
        watch = lib.watch
        watch.receive((Mock(), (replace(LEXIE, xp=510), b"")), 1000)
        self.assertEqual(self.bridge.snapshot()["home"]["energy"]["pet"]["scanned"], 510)

    def test_train_requires_current_guide_recommendation_and_preserves_collection(self):
        from src.desktop import pets_state
        from src.pet_collection import Pet
        from tests.offline.test_pet_strategy import LEXIE, B, C
        w = self.window
        w.select("Pets")
        self.command("tab", "Goal")
        self.command("save")
        lib = w.pets.library
        lib.pets = [LEXIE, B, C]
        saved = lib.result = dict(title="Scan complete", detail="1 pet saved.", level="success")
        with patch("src.launcher_collection.QProcess") as process, \
                patch("src.launcher_monitor.exclude_from_capture", return_value=True), \
                patch("src.launcher_collection.merge_collection") as merge:
            worker = process.return_value
            worker.canReadLine.side_effect = [True, False, True, False]
            worker.readLine.side_effect = [b'{"progress":"Turning left"}', b'{"complete":true}']
            self.command("train", "invalid")
            self.command("tab", "Guide")
            guide = pets_state(w)["guide"]
            self.assertIn(LEXIE.name, guide["heading"])
            self.command("train", "stale")
            self.command("tab", "Collection")
            self.command("train", guide["trainingId"])
            self.command("tab", "Guide")
            lib.pets = [C]
            self.command("train", guide["trainingId"])
            self.assertNotIn("trainingId", lib.step)
            process.assert_not_called()
            lib.pets = [LEXIE, B, C]
            lib.render()
            self.command("train", lib.step["trainingId"])
            args = worker.start.call_args.args[1]
            self.assertEqual(Pet.decode(json.loads(args[args.index("--train")+1])), LEXIE)
            self.assertTrue(pets_state(w)["training"])
            lib.read_output()
            self.assertEqual(w.game_monitor.detail.text(), "Turning left")
            self.command("train")
            worker.start.assert_called_once()
            lib.finished(0)
            self.assertFalse(pets_state(w)["training"])
            self.assertEqual(w.game_monitor.title.text(), "Plucky Lexie equipped")
            self.assertEqual(lib.report.name, "pet-train-latest.jsonl")
            self.assertIs(lib.result, saved)
            merge.assert_not_called()

    def test_paid_skip_requires_budget_and_debits_even_if_worker_exits_after_click(self):
        from src.energy import Energy, Gear
        from tests.offline.test_pet_strategy import LEXIE, B, C
        w = self.window
        self.command("select", "Pets")
        self.command("tab", "Goal")
        self.command("save")
        lib = w.pets.library
        lib.pets = [LEXIE, B, C]
        self.command("tab", "Guide")
        token = lib.step["trainingId"]
        now = int(time.time())
        w.energy.gear = Gear(regular=261)
        w.energy.garden_action = "replant"
        w.energy.due = now
        with patch("src.launcher_collection.QProcess") as process, \
                patch("src.launcher_monitor.exclude_from_capture", return_value=True):
            w.energy.state = Energy().observe(138, now)
            self.command("skipOnce", token)
            process.assert_not_called()
            w.energy.state = Energy().observe(192, now)
            self.command("skipOnce", "stale")
            process.assert_not_called()
            worker = process.return_value
            self.command("skipOnce", token)
            args = worker.start.call_args.args[1]
            self.assertIn("--skip-once", args)
            self.assertEqual(json.loads(args[args.index("--budget")+1])["runs"], 9)
            worker.canReadLine.side_effect = [True, False]
            worker.readLine.return_value = b'{"skip":{"before":192,"cost":6}}'
            lib.finished(1)
            self.assertEqual(lib.train_result["level"], "error")
            self.assertIn("Skip was clicked", lib.train_result["detail"])
            energy = self.bridge.snapshot()["pets"]["energy"]
            self.assertEqual((energy["current"], energy["pet"]["runsNow"]), (186, 8))
            self.assertFalse(energy["live"])
            w.energy.accept((42, 180), now+1)
            w.energy.accept((42, 180), now+2)
            self.assertEqual(w.energy.state.value, 180)
            self.assertFalse(w.energy.skip_pending)

    def test_batch_debits_every_skip_and_saves_verified_progress_on_failure(self):
        from src.energy import Energy, Gear
        from src.pet_collection import merge_collection, load_collection
        from tests.offline.test_pet_strategy import LEXIE, B, C
        self.command("select", "Pets")
        self.command("tab", "Goal")
        self.command("save")
        w = self.window
        lib = w.pets.library
        lib.pets = merge_collection(lib.path, [LEXIE, B, C])
        self.command("tab", "Guide")
        token = lib.step["trainingId"]
        now = int(time.time())
        w.energy.gear = Gear(regular=261)
        w.energy.garden_action = "replant"
        w.energy.due = now
        with patch("src.launcher_collection.QProcess") as process, \
                patch("src.launcher_monitor.exclude_from_capture", return_value=True):
            w.energy.state = Energy().observe(138, now)
            self.command("trainBatch", dict(id=token, runs=9))
            w.energy.state = Energy().observe(150, now)
            self.command("trainBatch", dict(id=token, runs=True))
            self.command("trainBatch", dict(id="stale", runs=9))
            process.assert_not_called()
            self.command("trainBatch", dict(id=token, runs=9))
            worker = process.return_value
            args = worker.start.call_args.args[1]
            self.assertIn("--batch", args)
            self.assertNotIn("--quit-after-batch", args)  # allowance reduced from nine runs to two
            self.assertEqual(json.loads(args[args.index("--budget")+1])["runs"], 2)
            worker.canReadLine.side_effect = [True, True, True, False]
            worker.readLine.side_effect = [
                b'{"skip":{"before":150,"cost":6}}',
                b'{"reward":{"xp":55,"trained":[61,1,131,71,171],"snack":"Captain Canteloupe"}}',
                b'{"skip":{"before":144,"cost":6}}']
            lib.finished(1)
            self.assertEqual(lib.train_result["level"], "error")
            self.assertEqual(w.energy.state.value, 138)
            self.assertEqual(lib.review.xp, 55)
            self.assertEqual(load_collection(lib.path)[0].trained, (61, 1, 131, 71, 171))
            self.assertNotEqual(lib.step["trainingId"], token)

    def test_recover_paid_tray_only_before_snack_selection_or_feeding(self):
        from src.launcher_activity import timestamp
        from src.launcher_collection import pending_feed
        from tests.offline.test_pet_strategy import LEXIE
        error = "Golden Wheat Bread shows 11, expected 111 after the last feed."
        start = [dict(event="step", message=f"Skipping once for {LEXIE.name} · 6 energy"),
                 dict(event="skip_clicked", cost=6, time=timestamp())]
        end = [dict(event="step", message=f"Rechecking the feeding screen · {error}"),
               dict(event="error", message=error), dict(event="finish", level="error")]
        with TemporaryDirectory() as tmp:
            report = Path(tmp) / "report.jsonl"
            def check(*extra):
                report.write_text("\n".join(map(json.dumps, [*start, *extra, *end])))
                return pending_feed(report, LEXIE)
            self.assertEqual(check()["selection"], {"Golden Wheat Bread": 111})
            self.assertIsNone(check(dict(event="step", message="Feeding Golden Wheat Bread…")))
            self.assertIsNone(check(dict(event="feed_verified")))
            end[1]["message"] = "Couldn’t verify the reward."
            self.assertIsNone(check())
            end[1]["message"] = "Couldn’t read the mega snack quantities."
            end[0]["message"] = "Rechecking the feeding screen · " + end[1]["message"]
            start[1]["verified"] = 0
            self.assertEqual(check()["selection"], {})
            self.assertIsNone(check(dict(event="step", message="Feeding Golden Wheat Bread…")))
            start[1]["verified"] = 1
            self.assertIsNone(check())

    def test_retry_after_snack_selection_saves_reward_without_second_debit(self):
        from src.energy import Energy, Gear
        from src.launcher_collection import pending_feed
        from src.pet_collection import merge_collection, load_collection
        from tests.offline.test_pet_strategy import LEXIE, B, C
        self.command("select", "Pets")
        self.command("tab", "Goal")
        self.command("save")
        w = self.window
        lib = w.pets.library
        lib.pets = merge_collection(lib.path, [LEXIE, B, C])
        self.command("tab", "Guide")
        now = int(time.time())
        w.energy.gear = Gear(regular=261)
        w.energy.garden_action = "replant"
        w.energy.due = now
        w.energy.state = Energy().observe(150, now)
        choice = "Mega snacks Fancy Yogurt 85 / Captain Canteloupe 86 / Golden Wheat Bread 86 · Selecting Captain Canteloupe"
        with patch("src.launcher_collection.QProcess") as process, \
                patch("src.launcher_monitor.exclude_from_capture", return_value=True):
            worker = process.return_value
            token = lib.step["trainingId"]
            self.command("trainBatch", dict(id=token, runs=1))
            lines = [dict(progress=f"Skipping once for {LEXIE.name} · 6 energy"),
                     dict(skip=dict(before=150, cost=6)), dict(progress=choice),
                     dict(error="Couldn’t read the mega snack quantities.")]
            worker.canReadLine.side_effect = [True]*len(lines) + [False]
            worker.readLine.side_effect = [json.dumps(row).encode() for row in lines]
            lib.finished(1)
            self.assertEqual(w.energy.state.value, 144)
            self.assertIsNone(pending_feed(lib.report, C))
            with patch("src.launcher_collection.time.time", return_value=now+7200):
                self.assertIsNone(pending_feed(lib.report, LEXIE))
            self.command("trainBatch", dict(id=token, runs=1))
            args = worker.start.call_args.args[1]
            self.assertEqual(json.loads(args[args.index("--pending-feed")+1])["selection"], choice)
            worker.canReadLine.side_effect = [True]*4 + [False]
            worker.readLine.side_effect = [
                b'{"resumedFeed":true}',
                b'{"reward":{"xp":55,"trained":[61,1,131,71,171],"snack":"Captain Canteloupe"}}',
                b'{"trainingSummary":"1 run, 0 energy"}', b'{"complete":true}']
            lib.finished(0)
            self.assertTrue(lib.batch_complete)
            self.assertEqual(w.energy.state.value, 144)
            self.assertEqual(load_collection(lib.path)[0].xp, 55)
            self.assertIsNone(pending_feed(lib.report, LEXIE))

    def test_pending_view_pet_preserves_open_game_and_updates_guide(self):
        self._pending_view_pet(owned=False)

    def test_pending_view_pet_uses_save_exit_for_its_own_game(self):
        self._pending_view_pet(owned=True)

    def test_pending_view_pet_rejects_another_pet(self):
        self._pending_view_pet(owned=True, wrong=True)

    def _pending_view_pet(self, owned, wrong=False):
        from dataclasses import asdict
        from src.pet_collection import merge_collection, load_collection
        from src.utils.game_session import GameSession
        from tests.offline.test_level_up import EPIC, MEGA
        from tests.offline.test_pet_strategy import LEXIE
        w = self.window
        self.command("select", "Pets")
        self.command("tab", "Goal")
        self.command("save")
        lib = w.pets.library
        lib.pets = merge_collection(lib.path, [EPIC])
        lib.talent_checks.add(EPIC.key)
        lib._check_path(EPIC).touch()
        self.command("tab", "Guide")
        token = lib.step["checkId"]
        client = GameSession("client", 42)
        initial = GameSession("closed") if owned else client
        with patch("src.launcher_collection.QProcess") as process, \
                patch("src.launcher_monitor.exclude_from_capture", return_value=True), \
                patch("src.launcher_collection.detect_game", return_value=initial), \
                patch("src.launcher_exit.ExitWorker.start") as save, patch.object(w, "reveal"):
            self.command("checkTalents", "stale")
            process.assert_not_called()
            if owned:
                self.command("checkTalents", token)
            else:
                lib.primary_action()
            worker = process.return_value
            args = worker.start.call_args.args[1]
            self.assertIn("--check-talents", args)
            self.assertIn("--start-game", args)
            self.assertNotIn("--train", args)
            self.assertEqual(json.loads(args[args.index("--check-talents")+1])["name"], EPIC.name)
            worker.canReadLine.side_effect = [True, True, False]
            worker.readLine.side_effect = [json.dumps(dict(pet=asdict(LEXIE if wrong else MEGA))).encode(),
                                           b'{"complete":true,"saveExitPid":42}']
            lib.finished(0)
            self.assertEqual(lib._check_path(EPIC).exists(), wrong)
            self.assertEqual(load_collection(lib.path), [EPIC if wrong else MEGA])
            if wrong:
                self.assertEqual(lib.result["level"], "error")
                self.assertEqual(lib.step.get("checkId"), token)
                save.assert_not_called()
                return
            self.assertEqual(lib.result["level"], "success")
            self.assertIn("Armor Piercer", lib.result["detail"])
            self.assertNotIn("checkId", lib.step)
            if owned:
                save.assert_called_once()
                self.assertEqual(w.process.expected_session, client)
                w.process.saved = True
                w.exit_finished()
            else:
                save.assert_not_called()

    def test_talent_pause_keeps_verified_feeds_and_releases_after_fresh_read(self):
        from dataclasses import replace
        from src.energy import Energy, Gear
        from src.pet_collection import merge_collection
        from src.activity_timeline import load_timeline
        from tests.offline.test_pet_strategy import LEXIE, B, C, LUCKY, DEALER
        w = self.window
        self.command("select", "Pets")
        self.command("tab", "Goal")
        self.command("save")
        lib = w.pets.library
        lib.pets = merge_collection(lib.path, [LEXIE, B, C])
        self.command("tab", "Guide")
        now = int(time.time())
        w.energy.gear = Gear(regular=261)
        w.energy.garden_action = "replant"
        w.energy.due = now
        w.energy.state = Energy().observe(192, now)
        with patch("src.launcher_collection.QProcess") as process, \
                patch("src.launcher_monitor.exclude_from_capture", return_value=True), \
                patch.object(w, "_start_save_exit") as start:
            self.command("trainBatch", dict(id=lib.step["trainingId"], runs=2))
            worker = process.return_value
            worker.canReadLine.side_effect = [True]*6 + [False]
            worker.readLine.side_effect = [
                b'{"skip":{"before":192,"cost":6}}',
                b'{"reward":{"xp":55,"trained":[61,1,131,71,171],"snack":"Captain Canteloupe"}}',
                b'{"skip":{"before":186,"cost":6}}',
                b'{"talentCheck":true}', b'{"revealPreview":"Ancient - Armor Piercer"}',
                b'{"complete":true,"revealFrames":3}']
            lib.finished(0)
            start.assert_not_called()
        self.assertEqual(lib.train_result["level"], "warning")
        self.assertEqual(lib.updated_pet.xp, 55)
        self.assertIn("Armor Piercer", lib.train_result["detail"])
        self.assertNotIn("Armor Piercer", lib.updated_pet.talents)
        self.assertTrue(lib._check_path(LEXIE).exists())
        self.assertNotIn("trainingId", lib.step)
        self.assertEqual(lib.breeding_plan().route, "verify")
        self.assertTrue(lib.watch.accept(lib.updated_pet, b""))
        self.assertFalse(lib._check_path(LEXIE).exists())
        self.assertEqual(lib.breeding_plan().route, "train")
        self.assertTrue(lib.watch.accept(LUCKY, b""))
        lib.talent_checks.add(LUCKY.key)
        mega = replace(LUCKY, age="Mega", xp=0, xp_max=2250, talents=LUCKY.talents+(DEALER,), pool=())
        self.assertFalse(lib.watch.accept(replace(mega, talents=mega.talents[:-2]+("Other", DEALER)), b""))
        self.assertIn(LUCKY.key, lib.talent_checks)
        self.assertTrue(lib.watch.accept(mega, b""))
        self.assertNotIn(LUCKY.key, lib.talent_checks)
        self.assertIn(DEALER, lib.watch.message)
        self.assertTrue(any(row["title"] == "New talent" and DEALER in row["summary"]
                            for row in load_timeline(lib.path.parent)))

    def test_train_once_hands_off_to_save_exit_only_after_saving_the_reward(self):
        self._train_and_request_exit(save_failure=False)

    def test_training_save_error_prevents_exit(self):
        self._train_and_request_exit(save_failure=True)

    def _train_and_request_exit(self, save_failure):
        from src.utils.game_session import GameSession
        from src.energy import Energy, Gear
        from src.pet_collection import merge_collection, load_collection
        from tests.offline.test_pet_strategy import LEXIE, B, C
        self.command("select", "Pets")
        self.command("tab", "Goal")
        self.command("save")
        w = self.window
        lib = w.pets.library
        lib.pets = merge_collection(lib.path, [LEXIE, B, C])
        self.command("tab", "Guide")
        now = int(time.time())
        w.energy.gear = Gear(regular=261)
        w.energy.garden_action = "replant"
        w.energy.due = now
        w.energy.state = Energy().observe(150, now)
        with patch("src.launcher_collection.QProcess") as process, patch(
                "src.launcher_monitor.exclude_from_capture", return_value=True):
            self.command("trainBatch", dict(id=lib.step["trainingId"], runs=1))
            worker = process.return_value
            self.assertIn("--quit-after-batch", worker.start.call_args.args[1])
            self.assertIn("--start-game", worker.start.call_args.args[1])
            worker.canReadLine.side_effect = [True, True, True, True, False]
            worker.readLine.side_effect = [
                b'{"skip":{"before":150,"cost":6}}',
                b'{"reward":{"xp":55,"trained":[61,1,131,71,171],"snack":"Captain Canteloupe"}}',
                b'{"trainingSummary":"1 run"}', b'{"complete":true,"saveExitPid":42}']
            with patch.object(w, "_start_save_exit") as start:
                lib.read_output()
                start.assert_not_called()
                worker.canReadLine.side_effect = [False]
                if save_failure:
                    with patch("src.launcher_collection.merge_collection", side_effect=OSError()):
                        lib.finished(0)
                    start.assert_not_called()
                    self.assertEqual(lib.train_result["level"], "error")
                    return
                lib.finished(0)
                start.assert_called_once_with("pets", GameSession("client", 42))
            self.assertEqual(load_collection(lib.path)[0].xp, 55)
            self.assertEqual(lib.train_result["level"], "success")

    def test_egg_replaces_partner_and_verified_baby_gets_epic_plan(self):
        from dataclasses import asdict, replace
        from src.pet_collection import merge_collection
        from src.pet_eggs import Egg, save_egg
        from src.pet_family import Family
        from tests.offline.test_pet_strategy import EPIC_LEXIE, GIVER, LEO, pet
        self.command("select", "Pets")
        self.command("tab", "Goal")
        self.command("save")
        lib = self.window.pets.library
        lib.pets = merge_collection(lib.path, [EPIC_LEXIE])
        self.command("tab", "Guide")
        stale = lib.step["partnerId"]
        now = int(time.time())
        egg = Egg("Lil' Tyson", "Otherworldly Egg", EPIC_LEXIE.name, LEO.name, now, now+3600,
                  goal=lib.goal.name, body=lib.goal.body, donor_pool=LEO.pool)
        path = lib.path.with_name("pet-eggs.json")
        save_egg(path, egg)
        child = replace(pet(egg.name), xp_max=125)
        with patch("src.launcher_collection.QProcess") as process, \
                patch("src.launcher_monitor.exclude_from_capture", return_value=True):
            self.command("findPartner", stale)
            self.command("hatchEgg", "stale")
            process.assert_not_called()
            self.assertEqual(lib.step["heading"], "Hatch Lil' Tyson")
            self.assertNotIn("partnerId", lib.step)
            self.assertEqual(lib.breeding_plan(project=lib.goal).route, "egg")
            token = lib.step["eggId"]
            self.command("select", "Home")
            self.assertEqual(self.bridge.snapshot()["home"]["Pets"]["step"]["id"], token)
            self.command("select", "Pets")
            self.command("hatchEgg", token)
            worker = process.return_value
            args = worker.start.call_args.args[1]
            self.assertIn("--egg", args)
            self.assertIn("--start-game", args)
            self.assertNotIn("--partner", args)
            worker.canReadLine.side_effect = [True, True, False]
            worker.readLine.side_effect = [json.dumps(dict(pet=asdict(child))).encode(), b'{"complete":true}']
            lib.finished(0)
            self.command("hatchEgg", token)
            self.assertEqual(worker.start.call_count, 1)
        self.assertEqual(lib.step["heading"], "Train Lil' Tyson to Epic")
        self.assertNotIn("partnerId", lib.step)
        self.assertEqual(lib.step["skipCost"], 2)
        self.assertEqual(lib.egg_inventory(), [])
        lib.sync_hatches()
        family = Family.load(lib.family_path)
        self.assertEqual(len(family.hatches), 1)
        hatch = family.hatches[0]
        self.assertEqual((hatch.first, family.kiosk[hatch.second], hatch.child), (EPIC_LEXIE, LEO, child))
        self.assertEqual(hatch.gold, 45000)
        lib.pets = [EPIC_LEXIE, pet(egg.name, GIVER)]
        self.assertEqual(lib.breeding_plan().target, "Epic")
        lib.pets = [EPIC_LEXIE, pet(egg.name, "Fire-Boon")]
        self.assertNotEqual(lib.breeding_plan().parent.pet.name, egg.name)

    def test_kiosk_starts_budgeted_training_for_verified_baby(self):
        self._hatch_to_training("kiosk")

    def test_saved_egg_starts_training_on_same_client(self):
        self._hatch_to_training("egg")

    def test_play_all_waits_for_hatchling_training(self):
        self._hatch_to_training("all")

    def test_hatchling_cannot_spend_garden_reserve(self):
        self._hatch_to_training("reserve")

    def test_hatchling_cannot_switch_clients(self):
        self._hatch_to_training("changed")

    def test_retry_hatch_trains_before_automatic_exit(self):
        self._hatch_to_training("retry")

    def _hatch_to_training(self, mode):
        from dataclasses import asdict, replace
        from src.energy import Energy, Gear
        from src.garden_status import PlantReading
        from src.pet_collection import load_collection, merge_collection
        from src.pet_eggs import Egg, save_egg
        from src.utils.game_session import GameSession
        from tests.offline.test_pet_strategy import EPIC_LEXIE, LEO, LEXIE, pet

        w = self.window
        self.command("select", "Pets")
        self.command("tab", "Goal")
        self.command("save")
        lib = w.pets.library
        lib.pets = merge_collection(lib.path, [EPIC_LEXIE])
        now = int(time.time())
        child = replace(pet("Lil' Sasha"), xp_max=125, pool=(
            "Rare", "Uncommon", "Ultra-Rare", "Epic", "Rare", "Uncommon",
            "Epic", "Ultra-Rare", "Ultra-Rare", "Epic"))
        egg = Egg(child.name, "Otherworldly Egg", EPIC_LEXIE.name, LEO.name, now, now+3600,
                  goal=lib.goal.name, body=child.body, donor_pool=LEO.pool)
        path = lib.path.with_name("pet-eggs.json")
        w.energy.gear = Gear(regular=261)
        w.energy.state = Energy(plants=69).observe({"reserve": 138, "kiosk": 152}.get(mode, 144), now)
        if mode == "egg":
            save_egg(path, egg)
        elif mode == "retry":
            old = replace(LEXIE, name="Lil' Tyson")
            failed = replace(old, age="Ancient", xp=8, xp_max=1050, socket="Empty",
                             talents=("Pain-Bringer", *old.talents), pool=("Pain-Bringer", *old.pool[1:]))
            lib.pets = merge_collection(lib.path, [old])
            save_egg(path, replace(egg, name=old.name, observed=1000, ready=2000))
            lib.talent_checks.add(old.key)
            lib._check_path(old).touch()
        self.command("tab", "Guide")
        with patch("src.launcher_collection.QProcess") as process, \
                patch("src.launcher_monitor.exclude_from_capture", return_value=True), \
                patch("src.companion_controls.desktop_blocker", return_value=""), \
                patch("launcher.detect_game", return_value=GameSession("client", 43 if mode == "changed" else 42)), \
                patch("launcher.readings", return_value=[PlantReading(now, stage="Elder")]) as scans, \
                patch.object(w, "_start_save_exit") as save:
            if mode == "egg":
                self.command("hatchEgg", lib.step["eggId"])
                lines = [dict(pet=asdict(child), babyClient=42)]
            else:
                if mode == "all":
                    scans.return_value = []
                    self.command("select", "Home")
                    self.command("playAll", self.bridge.snapshot()["home"]["Pets"]["step"]["id"])
                    self.assertEqual(w.play_all.stage, "pets")
                    scans.return_value = [PlantReading(now, stage="Elder")]
                elif mode == "retry":
                    self.command("checkTalents", lib.step["checkId"])
                    worker = process.return_value
                    worker.canReadLine.side_effect = [True, True, True, False]
                    worker.readLine.side_effect = [json.dumps(dict(pet=asdict(failed))).encode(),
                                                   b'{"levelClient":42}', b'{"complete":true,"saveExitPid":42}']
                    lib.finished(0)
                    self.assertTrue(lib.following_level)
                else:
                    self.command("findPartner", lib.step["partnerId"])
                save_egg(path, egg)
                found = dict(parent=egg.parent, checked=5, child=asdict(child), hatchGold=45000,
                             top=[dict(name=egg.donor, matches=5, verdict="Good hatch")])
                lines = [dict(search=dict(egg=child.name)), dict(partners=found, babyClient=42)]
            worker = process.return_value
            worker.canReadLine.side_effect = [True]*(len(lines)+1) + [False]
            worker.readLine.side_effect = [json.dumps(row).encode() for row in lines + [dict(complete=True)]]
            lib.finished(0)
            self.assertIn(child, load_collection(lib.path))
            save.assert_not_called()
            if mode in ("changed", "reserve"):
                self.assertEqual(worker.start.call_count, 1)
                self.assertIn("Training paused", lib.search_result["detail"])
                return
            self.assertEqual(worker.start.call_count, 3 if mode == "retry" else 2, lib.search_result or lib.result)
            args = worker.start.call_args.args[1]
            self.assertEqual("--quit-after-batch" in args, mode == "retry")
            self.assertEqual(lib.retry_used, mode == "retry")
            self.assertIn("--batch", args)
            self.assertEqual(args[args.index("--handoff-client")+1], "42")
            self.assertEqual(json.loads(args[args.index("--train")+1])["name"], child.name)
            self.assertEqual((lib.trainee, lib.batch_target), (child, "Epic"))
            if mode == "kiosk":
                # Three Baby runs, then two Teen runs at the higher price.
                self.assertEqual((lib.batch_limit, lib.energy_limit), (5, 14))
                teen = replace(child, age="Teen", xp=10, xp_max=250, talents=("Fire-Giver",),
                               pool=(child.pool[0], "Fire-Giver", *child.pool[2:]))
                messages = []
                for before, cost, xp in [(152, 2, 45), (150, 2, 90), (148, 2, None), (146, 4, 55), (142, 4, 100)]:
                    messages.append(dict(skip=dict(before=before, cost=cost)))
                    if xp is None:
                        messages.extend([dict(talentCheck=True), dict(revealPreview="Teen · Fire-Giver"),
                                         dict(levelUp=asdict(teen), snack="Fancy Yogurt", nextRuns=2)])
                    else:
                        messages.append(dict(reward=dict(xp=xp, trained=child.trained, snack="Fancy Yogurt")))
                messages.extend([dict(trainingSummary="Teen · 5 runs"), dict(complete=True)])
                worker.canReadLine.side_effect = [True]*len(messages) + [False]
                worker.readLine.side_effect = [json.dumps(row).encode() for row in messages]
                lib.finished(0)
                worker.write.assert_called_once_with(b"G")
                self.assertEqual(lib.train_result["level"], "success", lib.train_result)
                self.assertIn(replace(teen, xp=100), load_collection(lib.path))
                self.assertEqual(w.energy.state.value, 138)
                return
            self.assertEqual((lib.batch_limit, lib.energy_limit), (3, 6))
            if mode == "all":
                self.assertEqual((w.play_all.stage, w.play_all.requested), ("training", 3))
            worker.canReadLine.side_effect = [False]
            lib.finished(1)
            self.assertFalse(w.play_all.active)

    def test_view_pet_resumes_training_after_passing_talent(self):
        self._passing_check("guide")

    def test_play_all_waits_for_training_after_passing_talent(self):
        self._passing_check("all")

    def test_passing_check_respects_gardening_reserve(self):
        self._passing_check("reserve")

    def test_passing_check_cannot_switch_clients(self):
        self._passing_check("changed")

    def _passing_check(self, mode):
        from dataclasses import asdict, replace
        from src.energy import Energy, Gear
        from src.garden_status import PlantReading
        from src.pet_collection import load_collection, merge_collection
        from src.pet_eggs import Egg, save_egg
        from src.utils.game_session import GameSession
        from tests.offline.test_pet_strategy import EPIC_LEXIE, LEO, pet

        w = self.window
        self.command("select", "Pets")
        self.command("tab", "Goal")
        self.command("save")
        lib = w.pets.library
        now = int(time.time())
        old = replace(pet("Happy Nikki"), xp=91, xp_max=125, pool=(
            "Rare", "Uncommon", "Ultra-Rare", "Epic", "Uncommon", "Epic", "Ultra-Rare",
            "Common", "Ultra-Rare", "Epic"))
        teen = replace(old, age="Teen", xp=11, xp_max=250, talents=("Fire-Dealer",),
                       pool=(*old.pool[:6], "Fire-Dealer", *old.pool[7:]))
        lib.pets = merge_collection(lib.path, [EPIC_LEXIE, old])
        save_egg(lib.path.with_name("pet-eggs.json"), Egg(
            old.name, "Otherworldly Egg", EPIC_LEXIE.name, LEO.name, now, now+3600,
            goal=lib.goal.name, body=old.body, donor_pool=LEO.pool))
        lib.talent_checks.add(old.key)
        lib._check_path(old).touch()
        w.energy.gear = Gear(regular=261)
        w.energy.state = Energy(plants=69).observe(141 if mode == "reserve" else 150, now)
        self.command("tab", "Guide")
        client = GameSession("client", 42)
        with patch("src.launcher_collection.QProcess") as process, \
                patch("src.launcher_monitor.exclude_from_capture", return_value=True), \
                patch("src.companion_controls.desktop_blocker", return_value=""), \
                patch("src.launcher_collection.detect_game", return_value=GameSession("closed") if mode == "all" else client), \
                patch("launcher.detect_game", return_value=GameSession("client", 43) if mode == "changed" else client), \
                patch("launcher.readings", return_value=[]) as scans, patch.object(w, "_start_save_exit") as save:
            if mode == "all":
                self.command("select", "Home")
                self.command("playAll", self.bridge.snapshot()["home"]["Pets"]["step"]["id"])
                self.assertEqual(w.play_all.stage, "pets")
            else:
                self.command("checkTalents", lib.step["checkId"])
            scans.return_value = [PlantReading(now, stage="Elder")]
            worker = process.return_value
            worker.canReadLine.side_effect = [True, True, True, False]
            worker.readLine.side_effect = [json.dumps(dict(pet=asdict(teen))).encode(),
                                           b'{"levelClient":42}', b'{"complete":true,"saveExitPid":42}']
            lib.finished(0)
            save.assert_not_called()
            self.assertIn(teen, load_collection(lib.path))
            self.assertFalse(lib._check_path(old).exists())
            if mode in ("changed", "reserve"):
                self.assertEqual(worker.start.call_count, 1)
                self.assertIn("Training paused", lib.result["detail"])
                return
            self.assertEqual(worker.start.call_count, 2, lib.result)
            args = worker.start.call_args.args[1]
            self.assertIn("--batch", args)
            self.assertEqual(args[args.index("--handoff-client")+1], "42")
            self.assertEqual("--quit-after-batch" in args, mode == "all")
            self.assertEqual((lib.trainee, lib.skip_cost, lib.batch_limit), (teen, 4, 3))
            if mode == "all":
                self.assertEqual((w.play_all.stage, w.play_all.requested), ("training", 3))
            worker.canReadLine.side_effect = [False]
            lib.finished(1)

    def test_pending_check_saves_ancient_before_kiosk_and_defers_exit(self):
        from dataclasses import asdict, replace
        from src.pet_collection import load_collection, merge_collection
        from src.pet_eggs import Egg, save_egg
        from tests.offline.test_pet_strategy import EPIC_LEXIE, LEXIE
        self.command("select", "Pets")
        self.command("tab", "Goal")
        self.command("save")
        lib = self.window.pets.library
        old = replace(LEXIE, name="Lil' Tyson")
        current = replace(old, age="Ancient", xp=8, xp_max=1050, socket="Empty",
                          talents=("Pain-Bringer", *old.talents), pool=("Pain-Bringer", *old.pool[1:]))
        lib.pets = merge_collection(lib.path, [EPIC_LEXIE, old])
        save_egg(lib.path.with_name("pet-eggs.json"), Egg(
            old.name, "Otherworldly Egg", EPIC_LEXIE.name, "Young Leo", 1000, 2000,
            goal=lib.goal.name, body=old.body))
        lib.talent_checks.add(old.key)
        lib._check_path(old).touch()
        self.command("tab", "Guide")
        with patch("src.launcher_collection.QProcess") as process, \
                patch("src.launcher_monitor.exclude_from_capture", return_value=True), \
                patch.object(self.window, "_start_save_exit") as save:
            self.command("checkTalents", lib.step["checkId"])
            worker = process.return_value
            worker.canReadLine.side_effect = [True, True, True, False]
            worker.readLine.side_effect = [json.dumps(dict(pet=asdict(current))).encode(),
                                           b'{"levelClient":42}', b'{"complete":true,"saveExitPid":42}']
            lib.finished(0)
            save.assert_not_called()
            self.assertTrue(lib.searching, lib.step)
            self.assertEqual(load_collection(lib.path)[-1], current)
            self.assertFalse(lib._check_path(old).exists())
            self.assertEqual(process.return_value.start.call_count, 2)
            worker.canReadLine.side_effect = [True, True, False]
            checked = int(time.time())
            worker.readLine.side_effect = [
                json.dumps(dict(search=dict(cooldown=13809, checkedAt=checked))).encode(),
                b'{"complete":true}']
            lib.finished(0)
            save.assert_called_once()
            from src.desktop import home_state, pets_state
            guide = pets_state(self.window)
            self.assertTrue(guide["guide"]["kiosk"])
            timer = guide["hatchTimer"]
            self.assertEqual(timer["ready"], checked + 13809)
            self.assertEqual(lib.hatch_timer(600), dict(ready=lib.hatch_ready, hours=24))
            self.assertEqual(lib.hatch_timer(450), dict(ready=lib.hatch_ready, hours=12))
            self.assertEqual(home_state(self.window)["Pets"]["hatchTimer"], timer)
            self.assertNotIn("searchResult", guide)
            with patch("src.launcher_collection.time.time", return_value=lib.hatch_ready):
                self.assertIsNone(lib.hatch_timer(600))
                self.assertEqual(pets_state(self.window)["guide"]["partnerId"], guide["guide"]["partnerId"])
            self.assertIn("Pain-Bringer", lib.result["detail"])
            self.assertEqual(int(lib.timer_path.read_text()), lib.hatch_ready)

    def test_home_runs_kiosk_once_and_respects_live_cooldown(self):
        from tests.offline.test_pet_strategy import EPIC_LEXIE
        from src.utils.game_session import GameSession
        self.command("select", "Pets")
        self.command("tab", "Goal")
        self.command("save")
        lib = self.window.pets.library
        lib.pets = [EPIC_LEXIE]
        self.command("select", "Home")
        home = self.bridge.snapshot()["home"]
        step = home["Pets"]["step"]
        self.assertEqual(step["kind"], "kiosk")
        self.assertEqual(home["playAll"]["petStep"], step)
        with patch("src.launcher_collection.QProcess") as process, \
                patch("src.launcher_monitor.exclude_from_capture", return_value=True), \
                patch("src.launcher_collection.detect_game", return_value=GameSession("closed")):
            self.command("quickPet", "stale")
            process.assert_not_called()
            self.command("quickPet", step["id"])
            worker = process.return_value
            args = worker.start.call_args.args[1]
            self.assertIn("--partner", args)
            self.assertIn("--start-game", args)
            worker.canReadLine.side_effect = [True, True, False]
            worker.readLine.side_effect = [
                json.dumps(dict(search=dict(cooldown=300, checkedAt=int(time.time())))).encode(),
                b'{"complete":true}']
            lib.finished(0)
            self.assertEqual(lib.search_result["title"], "Hatching on cooldown")
            self.command("select", "Home")
            home = self.bridge.snapshot()["home"]
            self.assertIsNone(home["Pets"]["action"])
            self.assertIsNone(home["playAll"]["petStep"])
            self.command("quickPet", step["id"])
            self.assertEqual(worker.start.call_count, 1)

    def test_play_all_only_runs_the_displayed_kiosk_step(self):
        from tests.offline.test_pet_strategy import EPIC_LEXIE
        self.command("select", "Pets")
        self.command("tab", "Goal")
        self.command("save")
        w = self.window
        lib = w.pets.library
        lib.pets = [EPIC_LEXIE]
        self.command("select", "Home")
        step = self.bridge.snapshot()["home"]["playAll"]["petStep"]
        with patch("src.launcher_collection.QProcess") as process, \
                patch("src.companion_controls.desktop_blocker", return_value=""), \
                patch("src.launcher_monitor.exclude_from_capture", return_value=True), \
                patch.object(w, "toggle_run") as run:
            self.command("playAll", "stale")
            process.assert_not_called()
            self.command("playAll", step["id"])
            worker = process.return_value
            self.assertEqual(w.play_all.stage, "pets")
            self.assertIn("--partner", worker.start.call_args.args[1])
            worker.canReadLine.return_value = False
            lib.finished(1)
            self.assertFalse(w.play_all.active)
            run.assert_not_called()

    def test_find_partner_rechecks_guide_and_keeps_search_separate(self):
        from src.desktop import pets_state
        from tests.offline.test_pet_strategy import LEXIE, B, C
        self.command("select", "Pets")
        self.command("tab", "Goal")
        self.command("save")
        p = self.window.pets
        lib = p.library
        lib.pets = [LEXIE, B, C]
        self.command("tab", "Guide")
        step = pets_state(self.window)["guide"]
        self.assertEqual(step["partnerName"], LEXIE.name)
        self.assertIn("trainingId", step)
        self.assertIn("45,000 gold", step["retryNote"])
        with patch("src.launcher_collection.QProcess") as process, \
                patch("src.launcher_monitor.exclude_from_capture", return_value=True), \
                patch("src.launcher_collection.merge_collection") as merge:
            self.command("findPartner", "invalid")
            lib.pets = [C]
            self.command("findPartner", step["partnerId"])
            process.assert_not_called()
            lib.pets = [LEXIE, B, C]
            lib.render()
            self.command("findPartner", lib.step["partnerId"])
            self.assertTrue(pets_state(self.window)["searching"])
            worker = process.return_value
            args = worker.start.call_args.args[1]
            request = json.loads(args[args.index("--partner")+1])
            self.assertIn("--start-game", args)
            self.assertEqual(request["parent"]["name"], LEXIE.name)
            self.assertEqual(request["hatchGold"], 45000)
            self.assertEqual(step["hatchGold"], 45000)
            self.assertNotIn("--train", args)
            top = [dict(name="Young Leo", matches=5, verdict="Good hatch")]
            result = dict(parent=LEXIE.name, checked=4, top=top, hatchGold=45000)
            worker.canReadLine.side_effect = [True, True, False]
            worker.readLine.side_effect = [json.dumps(dict(partners=result)).encode(), b'{"complete":true}']
            lib.finished(0)
            self.assertEqual(pets_state(self.window)["partners"], result)
            self.assertEqual(lib.search_result["level"], "success")
            self.assertIn("Hatch submitted for 45,000 gold", lib.search_result["detail"])
            self.assertEqual(lib.report.name, "pet-kiosk-latest.jsonl")
            merge.assert_not_called()

    def test_training_stop_shows_and_logs_the_specific_reason(self):
        from tests.offline.test_pet_strategy import LEXIE, B, C
        self.command("select", "Pets")
        self.command("tab", "Goal")
        self.command("save")
        lib = self.window.pets.library
        lib.pets = [LEXIE, B, C]
        self.command("tab", "Guide")
        reason = "Left mouse button still down after next click."
        with patch("src.launcher_collection.QProcess") as process, \
                patch("src.launcher_monitor.exclude_from_capture", return_value=True):
            worker = process.return_value
            worker.canReadLine.side_effect = [True, False]
            worker.readLine.return_value = json.dumps(dict(error="Training stopped.", reason=reason)).encode()
            self.command("train", lib.step["trainingId"])
            lib.finished(1)
        self.assertEqual(lib.train_result, dict(level="warning", title="Training stopped", detail=reason))
        events = [json.loads(line) for line in lib.report.read_text(encoding="utf-8").splitlines()]
        self.assertEqual(events[-2]["reason"], reason)
        self.assertEqual(events[-1]["detail"], reason)

    def test_pet_notices_only_on_change_and_dismiss_on_menu_exit(self):
        from dataclasses import replace
        from tests.offline.test_pet_strategy import LEXIE
        lib = self.window.pets.library
        watch = lib.watch
        notices, cleared = [], []
        watch.notice.connect(lambda title, *_: notices.append(title))
        watch.cleared.connect(lambda: cleared.append(True))
        reader = Mock(last=b"first", pending=None, kiosk=False)
        watch.receive((reader, None), 0)
        watch.receive((reader, (LEXIE, b"")), 0)
        watch.receive((reader, None), 0)
        self.assertEqual(notices, ["Checking pet…", "Added to collection"])
        trained = replace(LEXIE, xp=91)
        reader.last = b"later"
        watch.receive((reader, None), 0)
        watch.receive((reader, (trained, b"")), 0)
        self.assertEqual(notices[-1], "Pet updated")
        self.assertEqual(lib.pets, [trained])
        reader.last = None
        watch.receive((reader, None), 0)
        watch.receive((reader, None), 0)
        self.assertEqual(cleared, [True])
        reader.last = b"later"
        watch.receive((reader, None), 0)
        watch.receive((reader, (trained, b"")), 0)
        self.assertEqual(notices[-1], "Up to date")
        watch.configure(False)
        self.assertEqual(len(cleared), 2)

    def test_kiosk_notice_does_not_write_collection_or_repeat(self):
        from src.pet_builds import EXAMPLE
        from tests.offline.test_pet_kiosk import PAIR
        w = self.window
        w.pets.builds = [EXAMPLE]
        lib = w.pets.library
        reader = Mock(last=b"pair", pending=None, kiosk=True)
        notices = []
        lib.watch.notice.connect(lambda *args: notices.append(args))
        for result in (None, PAIR, None, None):
            lib.watch.receive((reader, result), 0)
        self.assertEqual([n[0] for n in notices], ["Comparing pets…", "Good hatch"])
        self.assertIn("Young Leo", notices[-1][1])
        self.assertIn(EXAMPLE.name, notices[-1][1])
        self.assertEqual(notices[-1][-1], 0)
        self.assertFalse(lib.path.exists())
        self.assertFalse(lib.family_path.exists())

    def test_pet_overlay_tracks_client_without_activation_and_hides_on_focus_loss(self):
        from PySide6.QtCore import Qt
        from PySide6.QtGui import QGuiApplication
        w = self.window
        overlay = w.pet_notice
        self.addCleanup(overlay.dismiss)
        overlay.setAttribute(Qt.WA_DontShowOnScreen)
        self.assertTrue(overlay.windowFlags() & Qt.WindowTransparentForInput)
        self.assertTrue(overlay.windowFlags() & Qt.WindowDoesNotAcceptFocus)
        screen = QGuiApplication.primaryScreen()
        box, ratio = screen.geometry(), screen.devicePixelRatio()
        area = (box.x()+15, box.y()+20, round(590*ratio), round(450*ratio))
        w.observer.identity = ("focused", 123, 11, area)
        with patch.object(overlay, "_focused", return_value=True) as focused, \
                patch("src.launcher_monitor.exclude_from_capture", return_value=True) as exclude:
            overlay.notify("Comparing pets…", "Checking your saved goals", "active", 6000)
            self.assertTrue(overlay.isVisible())
            self.assertTrue(overlay.notice_timer.isActive())
            self.assertEqual(overlay.x()+overlay.width()+12, box.x()+round((15+area[2])/ratio))
            self.assertGreater(overlay.y(), box.y()+round(20/ratio)+60)
            overlay.notify("Good hatch", "Two pets", "success", 0)
            self.assertFalse(overlay.notice_timer.isActive())
            focused.return_value = False
            overlay.tick()
            self.assertTrue(overlay.isHidden())
            self.assertFalse(overlay.timer.isActive())
            focused.return_value = True
            exclude.return_value = False
            overlay.notify("Checking pet…", "Collection", "active", 6000)
            self.assertTrue(overlay.isHidden())

    def test_ctrl_drag_live_notice_pauses_expiry_and_saves_relative_position(self):
        from PySide6.QtCore import QPoint, QRect, Qt
        from PySide6.QtTest import QTest
        from src.widget_position import WidgetPosition
        w = self.window
        notice = w.pet_notice
        self.addCleanup(notice.dismiss)
        notice.setAttribute(Qt.WA_DontShowOnScreen)
        area = QRect(20, 35, 680, 500)
        with patch.object(notice, "_focused", return_value=True), \
                patch("src.launcher_monitor.client_rect", return_value=area), \
                patch("src.launcher_monitor.exclude_from_capture", return_value=True):
            w.observer.identity = ("focused", 10, 11, area.getRect())
            notice.notify("Updated", "Princess Remy", "success", 1400)
            w.overlay.update_drag(area, True)
            self.assertTrue(w.pets.library.watch.hold)
            self.assertFalse(notice.notice_timer.isActive())
            self.assertFalse(notice.windowHandle().flags() & Qt.WindowTransparentForInput)
            QTest.mousePress(notice, Qt.LeftButton, Qt.ControlModifier, QPoint(30, 24))
            w.overlay.update_drag(area, False)  # Ctrl up before the mouse button.
            self.assertTrue(notice.movable)
            QTest.mouseRelease(notice, Qt.LeftButton, pos=QPoint(-100, 260))
            w.overlay.update_drag(area, False)
            self.assertTrue(notice.windowHandle().flags() & Qt.WindowTransparentForInput)
            self.assertTrue(notice.notice_timer.isActive())
            self.assertFalse(w.pets.library.watch.hold)
            saved = WidgetPosition(w.widget_position.path)
            self.assertEqual(notice.pos(), saved.point(area, notice.size()))
            self.assertGreater(saved.fractions[1], .65)
            w.overlay.update_drag(None, True)
            self.assertFalse(notice.movable)

    def test_overlay_requires_focused_game_and_restores_launcher_on_shade_click(self):
        from PySide6.QtCore import QPoint, QRect, Qt
        from PySide6.QtTest import QTest
        w = self.window
        w.setAttribute(Qt.WA_DontShowOnScreen)
        w.show()
        w.move(52, 40)
        old = w.geometry()
        area = QRect(-1240, 30, 1200, 780)
        with patch.object(w.widget_position, "focused_game", return_value=None) as target:
            w.overlay.toggle()
            self.assertFalse(w.overlay.active)
            target.return_value = ((42, 33), area)
            w.process = Mock()
            w.overlay.toggle()
            self.assertFalse(w.overlay.active)
            w.process = None
            w.overlay.toggle()
        self.assertTrue(w.overlay.shade.isVisible())
        self.assertEqual(w.geometry(), area)
        self.assertEqual(w.overlay.shade.geometry(), w.rect())
        self.assertEqual(w.shell.geometry().center(), w.rect().center())
        QTest.mouseClick(w.overlay.shade, Qt.LeftButton, pos=QPoint(4, 5))
        self.assertFalse(w.overlay.active)
        self.assertEqual(w.geometry(), old)

    def test_overlay_title_drag_moves_only_panel_and_remembers_relative_position(self):
        from PySide6.QtCore import QPoint, QRect, Qt
        from PySide6.QtTest import QTest
        from src.launcher_overlay import OverlayPosition
        w = self.window
        w.setAttribute(Qt.WA_DontShowOnScreen)
        w.show()
        original = w.geometry()
        area = QRect(-1240, 30, 1200, 780)
        w.overlay.open((42, 33), area)
        start = QPoint(200, 18)
        old = w.shell.pos()
        shift = QPoint(130, 56)
        QTest.mousePress(w.bar, Qt.LeftButton, pos=start)
        QTest.mouseMove(w.bar, start + shift)
        self.assertEqual(w.shell.pos(), old + shift)
        QTest.mouseRelease(w.bar, Qt.LeftButton, pos=start)
        self.assertEqual(w.geometry(), area)
        self.assertEqual(w.overlay.shade.geometry(), w.rect())
        self.assertEqual(w.shadow_surface.geometry(), w.shell.geometry())
        self.assertFalse(w.widget_position.path.exists())
        saved = OverlayPosition(w.overlay.placement.path)
        self.assertEqual(saved.point(w.rect(), w.shell.size()), old + shift)
        w.overlay.leave()
        self.assertEqual(w.geometry(), original)
        w.overlay.open((42, 33), QRect(0, 0, 1500, 900))
        self.assertEqual(w.shell.pos(), saved.point(w.rect(), w.shell.size()))
        QTest.mousePress(w.bar, Qt.LeftButton, pos=start)
        QTest.mouseRelease(w.bar, Qt.LeftButton, pos=QPoint(-1500, 1500))
        self.assertTrue(w.rect().contains(w.shell.geometry()))
        QTest.mouseDClick(w.bar, Qt.LeftButton, pos=start)
        self.assertEqual(w.shell.geometry().center(), w.rect().center())
        w.overlay.leave()

    def test_overlay_reload_keeps_previous_position_and_checks_original_game(self):
        from PySide6.QtCore import QRect, Qt
        from src.utils.game_session import GameSession
        w = self.window
        w.setAttribute(Qt.WA_DontShowOnScreen)
        area = QRect(20, 40, 1024, 760)
        args = ["--overlay", "101", "23", "1"]
        with patch("src.launcher_overlay.sys.platform", "win32"), \
                patch("src.launcher_overlay.passive_client") as session, \
                patch("src.launcher_overlay.game_rect", return_value=None) as rect, \
                patch.object(w.widget_position, "focused_game", return_value=None) as target:
            for client in (GameSession("multiple"), GameSession("closed"), GameSession("client", 24)):
                session.return_value = client
                w.overlay.restore(args)
                self.assertFalse(w.overlay.active)
            rect.assert_not_called()
            session.return_value = GameSession("client", 23)
            w.overlay.restore(args)
            self.assertFalse(w.overlay.active)
            rect.assert_called_once_with((101, 23))
            rect.return_value = area
            w.restore_reload(["Pets", "74", "50", *args])
            target.assert_not_called()
        self.assertTrue(w.overlay.active)
        self.assertTrue(w.overlay.minimized)
        self.assertEqual(w.geometry(), area)
        w.pets.switch("Guide")
        with patch("launcher.QProcess.startDetached", return_value=(True, 555)) as launch:
            w.reload_launcher()
        self.assertEqual(launch.call_args.args[1][1:], ["--reload", "Pets", "74", "50", *args,
                                                       "--pet-tab", "Guide", "--goal="])
        self.assertFalse(w.overlay.active)

    def test_reload_restores_guide_and_saved_goal(self):
        from dataclasses import replace
        from src.pet_builds import EXAMPLE
        w = self.window
        goal = replace(EXAMPLE, name="Second goal")
        w.pets.builds = [EXAMPLE, goal]
        args = ["--overlay", "101", "23", "0"]
        with patch.object(w.overlay, "restore") as restore:
            w.restore_reload(["Pets", "74", "50", *args, "--pet-tab", "Guide", "--goal=Second goal"])
        restore.assert_called_once_with(args)
        self.assertEqual(w.pets.page, "Guide")
        self.assertEqual(w.pets.library.goal, goal)

    def test_overlay_reload_waits_for_focus_only_during_handoff(self):
        from PySide6.QtCore import QRect, Qt
        w = self.window
        w.setAttribute(Qt.WA_DontShowOnScreen)
        area = QRect(20, 40, 1024, 760)
        w.overlay.open((101, 23), area)
        with patch("src.launcher_overlay.sys.platform", "win32"), \
                patch("src.launcher_overlay.QApplication.platformName", return_value="windows"), \
                patch("src.launcher_overlay.win32gui", create=True) as gui, \
                patch("src.launcher_overlay.game_rect", return_value=area), \
                patch.object(w.overlay, "bind") as bind, patch.object(w.overlay, "focus") as focus:
            gui.GetForegroundWindow.return_value = 0
            w.overlay.start()
            w.overlay.timer.stop()
            gui.GetForegroundWindow.return_value = 101
            w.overlay.poll()
            self.assertTrue(w.overlay.active)
            focus.assert_called_with(int(w.winId()))
            gui.GetForegroundWindow.return_value = int(w.winId())
            w.overlay.poll()
            bind.assert_called_with(True)
            self.assertEqual(w.overlay.restore_until, 0)
            gui.GetForegroundWindow.return_value = 101
            w.overlay.poll()
            self.assertFalse(w.overlay.active)

    def test_overlay_reload_does_not_retry_after_timeout_or_app_switch(self):
        from PySide6.QtCore import QRect, Qt
        w = self.window
        w.setAttribute(Qt.WA_DontShowOnScreen)
        area = QRect(20, 40, 1024, 760)
        with patch("src.launcher_overlay.win32gui", create=True) as gui, \
                patch("src.launcher_overlay.game_rect", return_value=area), \
                patch.object(w.overlay, "bind"), patch.object(w.overlay, "focus") as focus:
            for handle, deadline in ((101, -1), (999, time.monotonic() + 1)):
                w.overlay.open((101, 23), area)
                w.overlay.restore_until = deadline
                gui.GetForegroundWindow.return_value = handle
                w.overlay.poll()
                self.assertFalse(w.overlay.active)
            focus.assert_not_called()

    def test_overlay_tracks_resize_and_releases_shortcut_on_focus_loss(self):
        from PySide6.QtCore import QRect, Qt
        w = self.window
        w.setAttribute(Qt.WA_DontShowOnScreen)
        w.show()
        original = w.geometry()
        moved = QRect(-900, 130, 840, 670)
        w.overlay.open((42, 33), QRect(0, 0, 1220, 700))
        with patch("src.launcher_overlay.win32gui", create=True) as gui, \
                patch("src.launcher_overlay.game_rect", return_value=moved), \
                patch.object(w.overlay, "bind") as bind:
            gui.GetForegroundWindow.return_value = int(w.winId())
            w.overlay.poll()
            self.assertEqual(w.geometry(), moved)
            bind.assert_called_with(True)
            gui.GetForegroundWindow.return_value = 9876
            w.overlay.poll()
            bind.assert_called_with(False)
            gui.SetForegroundWindow.assert_not_called()
        self.assertFalse(w.overlay.active)
        self.assertEqual(w.geometry(), original)
        w.overlay.open((42, 33), moved)
        w.lock(True)
        self.assertFalse(w.overlay.active)
        w.lock(False)

    def test_widget_preview_saves_relative_position_and_reset_restores_default(self):
        from PySide6.QtCore import QPoint, QRect, Qt
        from PySide6.QtTest import QTest
        from src.widget_position import WidgetPosition
        w = self.window
        preview = w.widget_preview
        placement = w.widget_position
        self.addCleanup(preview.dismiss)
        preview.setAttribute(Qt.WA_DontShowOnScreen)
        self.assertFalse(preview.windowFlags() & Qt.WindowTransparentForInput)
        self.assertIs(w.pet_notice.placement, placement)
        self.assertIs(w.debug.monitor.placement, placement)
        client = QRect(100, 40, 660, 530)
        with patch.object(placement, "focused", return_value=client) as focused:
            w.account.move_widget.click()
            self.assertTrue(preview.isVisible())
            self.assertEqual(preview.pos(), placement.point(client, preview.size()))
            QTest.mousePress(preview, Qt.LeftButton, pos=QPoint(35, 25))
            QTest.mouseRelease(preview, Qt.LeftButton, pos=QPoint(-100, 220))
            self.assertTrue(preview.isHidden())
            x, y = WidgetPosition(placement.path).fractions
            self.assertLess(x, 1.)
            self.assertGreater(y, .6)
            self.assertEqual(placement.fractions, (x, y))
            w.account.move_widget.click()
            focused.return_value = QRect(-1550, -80, 1440, 900)
            preview.tick()
            self.assertEqual(preview.pos(), placement.point(focused.return_value, preview.size()))
            self.assertTrue(focused.return_value.contains(preview.geometry()))
            w.account.move_widget.click()
            self.assertTrue(preview.isHidden())
            w.account.reset_widget.click()
            self.assertEqual(WidgetPosition(placement.path).fractions, WidgetPosition.DEFAULT)

    def test_game_widget_clamps_at_edges_and_trivia_keeps_its_position(self):
        from PySide6.QtCore import QRect, Qt
        w = self.window
        monitor = w.game_monitor
        self.addCleanup(monitor.dismiss)
        monitor.setAttribute(Qt.WA_DontShowOnScreen)
        screen = w.screen()
        area = QRect(20, 12, 720, 560)
        w.widget_position.save((0., 1.))
        with patch.object(w.widget_position, "focused", return_value=area), \
                patch("src.launcher_monitor.exclude_from_capture", return_value=True):
            self.assertTrue(monitor.present("gardening", w.colors, screen))
            monitor.set_step("Line one\nLine two\nLine three")
            self.assertEqual(monitor.x(), area.left()+12)
            self.assertEqual(monitor.geometry().bottom(), area.bottom()-12)
            self.assertTrue(monitor.present("trivia", w.colors, screen))
            w.overlay.update_drag(area, True)
            self.assertFalse(monitor.movable)
            monitor.tick()
            self.assertEqual(monitor.geometry().topRight(), screen.availableGeometry().adjusted(12,12,-12,-12).topRight())

    def test_guide_names_backups_by_collection_id_and_respects_them_in_detail(self):
        from tests.offline.test_pet_strategy import LEXIE, B, C
        self.command("select", "Pets")
        lib = self.window.pets.library
        lib.pets = [B, LEXIE, C]
        self.command("tab", "Guide")
        step = self.bridge.snapshot()["pets"]["guide"]
        self.assertEqual(step["heading"], "Train Plucky Lexie to Ancient")
        self.assertEqual(step["pets"], [1])
        self.assertEqual(set(step["backups"]), {0, 2})
        self.command("pet", 2)
        self.assertEqual(lib.selected, C)
        self.command("tab", "Guide")
        self.assertEqual(lib.step["heading"], "Keep C at Ancient")
        self.command("collectionPlan")
        self.assertIsNone(lib.selected)
        self.assertEqual(lib.step, step)
        self.assertIsNone(lib.worker)

    def test_home_plant_uses_last_observed_stage_even_when_estimate_expires(self):
        from src.garden_status import PlantReading

        now = int(time.time())
        for stage in ("Seedling", "Young", "Mature", "Elder", None):
            records = [PlantReading(now - 7*86400, stage=stage, progress=95)] if stage else []
            with self.subTest(stage=stage), patch("launcher.readings", return_value=records):
                self.window.select("Home")
                tile = self.bridge.snapshot()["home"]["Gardening"]
                self.assertEqual(tile["stage"], stage)

    def test_gardening_and_home_share_forecast_and_skip_old_readings(self):
        from src.energy import Energy, Gear
        from src.garden_status import PlantReading
        now = int(time.time())
        latest = PlantReading(now, stage="Mature", progress=95,
                              needs=("None currently",), pests="None currently")
        self.window.energy.state = Energy().observe(120, now)
        self.window.energy.gear = Gear(regular=261)
        with patch("launcher.readings", return_value=[latest, PlantReading(now-1000, stage="Young")]):
            self.window.select("Home")
            self.assertEqual(self.bridge.snapshot()["home"]["energy"]["reserve"], 138)
            self.command("energy", {"plants": 60})
            home = self.bridge.snapshot()["home"]["energy"]
            self.assertEqual((home["reserve"], home["careBudget"]), (120, 40))
            self.command("select", "Gardening")
            visit = self.bridge.snapshot()["garden"]["energy"]
            for key in ("reserve", "due", "garden", "short", "gardenAction"):
                self.assertEqual(visit[key], home[key])
            self.command("reading", 1)
            self.assertNotIn("energy", self.bridge.snapshot()["garden"])
            self.assertEqual(self.bridge.snapshot()["garden"]["reading"]["stage"], "Young")
            self.window.select("Home")
            self.assertEqual(self.bridge.snapshot()["home"]["Gardening"]["stage"], "Mature")

    def test_home_and_gardening_share_mature_care_and_replant_deadlines(self):
        from src.energy import Energy, Gear
        from src.garden_status import PlantReading
        now = int(time.time())
        latest = PlantReading(now, "Mature", progress=2,
                              needs=("None currently",), pests="None currently")
        self.window.energy.state = Energy(rate=600).observe(84, now)
        self.window.energy.gear = Gear(regular=261)
        with patch("launcher.readings", return_value=[latest]):
            self.window.select("Home")
            home = self.bridge.snapshot()["home"]["energy"]
            self.command("select", "Gardening")
            garden = self.bridge.snapshot()["garden"]
            self.assertIn("Mature care", garden["until"])
            for forecast in (home, garden["energy"]):
                self.assertEqual(forecast["due"], now + 86400)
                self.assertEqual((forecast["gardenAction"], forecast["reserve"]), ("care", 40))
        checked = PlantReading(now, "Mature", progress=36, mature_since=now-86400,
                               needs=("None currently",), pests="None currently")
        with patch("launcher.readings", return_value=[checked]):
            self.command("select", "Home")
            home = self.bridge.snapshot()["home"]["energy"]
            self.command("select", "Gardening")
            garden = self.bridge.snapshot()["garden"]
            self.assertNotIn("Mature care", garden["until"])
            for forecast in (home, garden["energy"]):
                self.assertAlmostEqual(forecast["due"], now + (216*.64 + .5)*3600)
                self.assertEqual((forecast["gardenAction"], forecast["reserve"]), ("replant", 138))

    def test_home_and_guide_share_training_allowance_and_follow_new_care_alert(self):
        from src.energy import Energy, Gear
        from src.garden_status import PlantReading
        from tests.offline.test_pet_strategy import LEXIE, B, C
        self.command("select", "Pets")
        self.command("tab", "Goal")
        self.command("save")
        self.window.pets.library.pets = [LEXIE, B, C]
        now = int(time.time())
        self.window.energy.gear = Gear(regular=261)
        self.window.energy.state = Energy().observe(57, now)
        alert = PlantReading(now, stage="Young", needs=("Music",), pests="Present")
        with patch("launcher.readings", return_value=[alert]):
            self.command("select", "Home")
            home = self.bridge.snapshot()["home"]["energy"]
            self.assertEqual((home["reserve"], home["pet"]["runsNow"]), (25, 5))
            with patch.object(self.window.pets.library, "start") as start:
                self.command("quickRun", "Pets")
                self.assertTrue(self.bridge.snapshot()["pets"]["offerTraining"])
                start.assert_not_called()
            self.command("select", "Home")
            self.command("select", "Pets")
            self.command("tab", "Guide")
            self.assertFalse(self.bridge.snapshot()["pets"]["offerTraining"])
            guide = self.bridge.snapshot()["pets"]["energy"]
            self.assertEqual(guide["pet"]["runsNow"], 5)
            self.assertEqual(guide["pet"]["atVisit"], 27)
            self.command("select", "Gardening")
            self.assertEqual(self.bridge.snapshot()["garden"]["energy"]["reserve"], 25)
        with patch("launcher.readings", return_value=[PlantReading(now, stage="Elder")]):
            self.command("select", "Pets")
            self.command("tab", "Guide")
            guide = self.bridge.snapshot()["pets"]["energy"]
            self.assertEqual((guide["reserve"], guide["pet"]["runsNow"]), (138, 0))
            self.command("select", "Home")
            self.assertIsNone(self.bridge.snapshot()["home"]["Pets"]["action"])
            self.command("quickRun", "Pets")
            self.assertEqual(self.window.bot, "home")

    def test_companion_portrait_follows_training_pet_even_during_hatch_cooldown(self):
        from base64 import b64decode
        from PySide6.QtGui import QImage
        from src.companion_controls import Controls
        from src.pet_collection import portrait_path
        from tests.offline.test_pet_strategy import LEXIE, B, C

        self.command("select", "Pets")
        self.command("tab", "Goal")
        self.command("save")
        lib = self.window.pets.library
        lib.pets = [LEXIE, B, C]
        lib.selected = C
        lib.hatch_ready = int(time.time()) + 3600
        self.command("select", "Home")
        photo = QImage(238, 238, QImage.Format_RGB32)
        photo.fill(0xff0000)
        path = portrait_path(lib.path, LEXIE)
        path.parent.mkdir(exist_ok=True)
        self.assertTrue(photo.save(str(portrait_path(lib.path, C))))
        self.assertIsNone(lib.training_portrait(self.window.energy.pet))
        self.assertIsNone(lib.training_portrait(None))

        photo.fill(0x00ff00)
        self.assertTrue(photo.save(str(path)))
        home = self.bridge.snapshot()["home"]
        self.assertEqual(home["energy"]["pet"]["name"], LEXIE.name)
        self.assertEqual(home["Pets"]["hatchTimer"]["ready"], lib.hatch_ready)
        self.assertNotIn("portrait", home["Pets"])
        portrait = lib.training_portrait(self.window.energy.pet)
        thumb = QImage.fromData(b64decode(portrait.split(",")[1]))
        self.assertEqual((thumb.width(), thumb.height()), (64, 64))
        self.assertGreater(thumb.pixelColor(0, 0).green(), 240)
        with patch("src.companion_controls.readings", return_value=[]), \
                patch("src.companion_controls.launcher_recent", return_value=None), \
                patch("src.companion_controls.desktop_blocker", return_value=""):
            self.assertEqual(Controls(self.window, lib.path.parent).state()["pets"]["portrait"], portrait)

        path.write_bytes(b"unreadable")
        os.utime(path, (1000, 1000))
        self.assertIsNone(lib.training_portrait(self.window.energy.pet))

    def test_home_uses_project_training_step_and_current_energy(self):
        from src.energy import Energy
        from tests.offline.test_pet_strategy import LEXIE, B, C
        self.command("select", "Pets")
        self.command("tab", "Goal")
        self.command("save")
        panel = self.window.pets
        panel.library.pets = [LEXIE, B, C]
        panel.library.selected = C
        self.window.energy.state = Energy().observe(10, 1000)
        self.command("select", "Home")
        self.command("energy", {"cap": 261})
        with patch("src.energy.time.time", return_value=1000):
            home = self.bridge.snapshot()["home"]
            self.assertNotIn("caps", home["Pets"])
            self.assertEqual(home["Pets"]["route"], "train")
            self.assertEqual(home["energy"]["fullAt"], 1000 + 251 * 450)
            self.assertEqual(home["Trivia"]["segments"], self.window.dashboard.rows["Trivia"].meter.segments)
            self.assertEqual(home["Questing"]["session"], self.window.dashboard.rows["Questing"].session)
            plan = home["energy"]["pet"]
            self.assertEqual((plan["nextStage"], plan["xp"], plan["total"]), ("Ancient", 10, 525))
            self.assertEqual((plan["name"], plan["target"]), (LEXIE.name, "Ancient"))
            self.assertEqual(plan["ready"], 1000 + (plan["cost"] - 10) * 450)
            self.command("energy", {"xp": 510})
            refreshed = self.bridge.snapshot()["home"]["energy"]["pet"]
            self.assertEqual(refreshed["xp"], 510)
            self.assertEqual(refreshed["cost"], 6)
            self.assertEqual(refreshed["ready"], 1000)
            self.assertEqual(LEXIE.xp, 10)

    def test_manual_patrol_overlay_draws_floor_behind_body_and_expires(self):
        from src import launcher_vision as vision
        from src.navigation.camera import FloorCamera
        from src.navigation.local_map import PATROL_RADIUS
        camera = FloorCamera()
        ground = [[[1200, 400], [2240, 400], [2240, 1000], [1200, 1000]]]
        sample = dict(manual=True, at=10., client=[15, 42], camera=(camera.horizon, camera.feet),
                      territory=ground, path_floor=ground,
                      zones=[(1720, 700, 700, PATROL_RADIUS)],
                      figures=[[[1660, 540], [1780, 540], [1780, 685], [1660, 685]]])
        image = vision.QImage(3440, 1440, vision.QImage.Format_ARGB32)
        image.fill(0)
        with vision.QPainter(image) as painter:
            vision._draw(painter, sample)
        self.assertEqual(image.pixelColor(1720, 665).alpha(), 0)
        self.assertGreater(image.pixelColor(1800, 665).alpha(), 0)
        self.assertGreater(image.pixelColor(1720, 700).alpha(), 0)
        sample["territory"] = []
        image.fill(0)
        with vision.QPainter(image) as painter:
            vision._draw(painter, sample)
        self.assertEqual(image.pixelColor(1800, 665).alpha(), 0)
        with patch.object(vision, "_current", sample), patch.object(vision.time, "monotonic", return_value=10.5):
            self.window.vision.refresh()
            self.assertIsNone(vision._current)

    def test_patrol_territory_survives_missing_labels_and_clips_to_visible_ground(self):
        from src import launcher_vision as vision
        image = vision.QImage(3440, 1440, vision.QImage.Format_ARGB32)
        image.fill(0)
        sample = dict(manual=True, camera=(370, 1100), zones=[],
                      path_floor=[[[800, 500], [1400, 500], [1400, 900], [800, 900]]],
                      territory=[[[600, 500], [1400, 500], [1400, 900], [600, 900]],
                                 [[880, 600], [980, 600], [980, 800], [880, 800]]],
                      figures=[[[1180, 600], [1230, 600], [1230, 800], [1180, 800]]])
        with vision.QPainter(image) as painter:
            vision._draw(painter, sample)
        amber = image.pixelColor(1050, 700)
        self.assertGreater(amber.red(), amber.green())
        for x in (700, 920, 1200):
            self.assertEqual(image.pixelColor(x, 700).alpha(), 0)

    def test_manual_path_warns_even_when_avatar_blocks_the_floor(self):
        from src import launcher_vision as vision
        image = vision.QImage(3440, 1440, vision.QImage.Format_ARGB32)
        image.fill(0)
        sample = dict(manual=True, camera=(370, 1100), path_floor=[], zones=[], decision="Stop",
                      percent=75, has_arrow=True, path=[(1720, 1100, 0), (1720, 1050, 0),
                                                     (1720, 1000, 1), (1720, 950, 2)])
        with vision.QPainter(image) as painter:
            vision._draw(painter, sample)
        clear = image.pixelColor(1720, 1075)
        self.assertGreater(clear.green(), clear.red())
        hit = image.pixelColor(1720, 950)
        self.assertGreater(hit.red(), hit.green())

    def test_patrol_overlay_is_view_only_and_scoped_to_questing(self):
        w = self.window
        with patch("launcher.save_settings"), patch("launcher.start_process") as launch, \
                patch("src.desktop.start_navigation") as navigate, patch.object(w.vision, "dismiss") as hide:
            self.command("select", "Questing")
            self.command("patrolOverlay", "true")
            self.assertFalse(self.bridge.snapshot()["patrolOverlay"])
            self.command("patrolOverlay", True)
            self.assertTrue(self.bridge.snapshot()["patrolOverlay"])
            self.assertEqual(self.bridge.snapshot()["patrolRadius"], 75)
            self.command("patrolRadius", 100)
            for bad in (False, 0, 200, "50"):
                self.command("patrolRadius", bad)
            self.assertEqual(self.bridge.snapshot()["patrolRadius"], 100)
            w.observer.patrols.painting = True
            self.command("patrolOverlay", False)
            hide.assert_called_once()
            self.assertFalse(w.observer.patrols.enabled)
            self.command("patrolOverlay", True)
            self.command("select", "Home")
            self.assertFalse(w.observer.patrols.enabled)
            self.command("patrolOverlay", True)
            self.assertFalse(w.observer.patrols.enabled)
            launch.assert_not_called()
            navigate.assert_not_called()

    def test_questing_launches_a_separate_worker_and_never_starts_play_all(self):
        w = self.window
        with patch("launcher.save_settings"), patch("launcher.start_process") as launch, \
                patch.object(w, "reveal"), patch.object(w.game_monitor, "present", return_value=False), \
                patch("launcher.record_task"):
            w.settings["farming"] = "Full workflow"
            self.command("select", "Home")
            self.assertNotIn("Farming", self.bridge.snapshot()["home"])
            self.assertNotIn("Farming", w.sidebar.items)
            self.command("select", "Farming")
            self.assertEqual(w.bot, "home")
            self.command("select", "Questing")
            self.assertEqual(self.bridge.snapshot()["page"], "questing")
            self.assertNotIn("modes", self.bridge.snapshot())
            self.assertEqual(self.bridge.snapshot()["action"], "Start Questing")
            self.assertEqual(w.sidebar.items["Questing"].accessibleName(), "Questing")
            self.command("mode", "Already in game")
            self.assertEqual(w.settings["farming"], "Full workflow")
            self.command("run", "farming")
            launch.assert_not_called()
            self.command("run", "questing")
            launch.assert_called_once()
            self.assertEqual(launch.call_args.args[0][-2:], ["--type", "questing"])
            self.assertFalse(w.play_all.active)
            w.process.poll.return_value = 0
            w.output.put(None)
            w.poll()
            self.assertEqual(self.bridge.snapshot()["action"], "Start Questing")

    def test_invalid_auto_arguments_are_ignored(self):
        self.command("select", "Gardening")
        with patch.object(self.window, "toggle_auto") as auto:
            self.command("auto", "false")
            auto.assert_not_called()
            self.command("auto", False)
            auto.assert_called_once_with(False)

    def test_guide_and_home_train_lexie_while_keeping_nikki_at_epic(self):
        from src.pet_family import Family
        from tests.offline.test_pet_strategy import EPIC_LEXIE, LEO, NIKKI
        self.command("select", "Pets")
        self.command("tab", "Goal")
        self.command("save")
        lib = self.window.pets.library
        lib.pets = [EPIC_LEXIE, NIKKI]
        lib.family = Family().record(self.window.pets.build(), EPIC_LEXIE, LEO, NIKKI, "2026-12-19")
        self.command("tab", "Guide")
        step = self.bridge.snapshot()["pets"]["guide"]
        self.assertEqual(step["heading"], "Train Plucky Lexie to Mega")
        self.assertEqual((step["pets"], step["backups"]), ([0], [1]))
        self.assertIn("Aim for Pain-Giver", step["detail"])
        self.command("pet", 1)
        self.command("tab", "Guide")
        self.assertEqual(lib.step["heading"], "Keep Happy Nikki at Epic")
        self.assertNotIn("trainingId", lib.step)
        self.command("select", "Home")
        target = self.bridge.snapshot()["home"]["energy"]["pet"]
        self.assertEqual((target["name"], target["target"]), ("Plucky Lexie", "Mega"))

    def test_project_recognizes_an_unlinked_epic_without_inventing_a_hatch(self):
        from src.pet_family import Family
        from tests.offline.test_pet_strategy import (
            DEALER, EPIC_LEXIE, GIVER, LEO, LEXIE, LUCKY, MIGHTY, PAIN, PROOF, pet)
        self.command("select", "Pets")
        self.command("tab", "Goal")
        self.command("save")
        lib = self.window.pets.library
        zoe = pet("Sheriff Zoe", GIVER, PAIN, PROOF, "Fire-Boon")
        remy = pet("Princess Remy", GIVER, DEALER, MIGHTY, "Armor Piercer")
        goal = self.window.pets.build()
        lib.family = Family().record(goal, zoe, LEO, LEXIE, "2026-12-15")
        lib.family = lib.family.record(goal, LEXIE, next(iter(lib.family.kiosk)), remy, "2026-12-16")
        lib.pets = [zoe, remy, EPIC_LEXIE, LUCKY, pet("Unrelated baby")]
        self.command("tab", "Guide")
        step = self.bridge.snapshot()["pets"]["guide"]
        self.assertEqual(step["heading"], "Train Princess Lucky to Mega")
        self.assertEqual((step["pets"], step["backups"]), ([3], [2]))
        self.assertIn("Fire-Dealer or Armor Breaker", step["detail"])
        self.assertIn("hidden socket", step["detail"])
        self.command("pet", 3)
        self.command("tab", "Guide")
        self.assertEqual(lib.step, step)
        self.command("pet", 2)
        self.command("tab", "Guide")
        self.assertEqual(lib.step["heading"], "Keep Plucky Lexie at Epic")
        self.assertNotIn(LUCKY.key, lib.family.members(lib.goal))
        self.command("select", "Home")
        target = self.bridge.snapshot()["home"]["energy"]["pet"]
        self.assertEqual((target["name"], target["target"], target["scanned"]), (LUCKY.name, "Mega", 239))

    def test_project_guide_and_family_survive_scans_and_follow_the_recorded_child(self):
        from dataclasses import replace
        from src.pet_family import Family, Kiosk
        from tests.offline.test_pet_strategy import LEXIE, B, GIVER, MIGHTY, pet
        self.command("select", "Pets")
        self.command("tab", "Goal")
        self.command("save")
        panel = self.window.pets
        lib = panel.library
        goal = panel.build()
        remy = replace(B, name="Remy", pool=("Rare", GIVER, "Ultra-Rare", "Epic", "Rare",
                                             "Ultra-Rare", "Common", MIGHTY, "Epic", "Ultra-Rare"))
        starter = pet("Starter", GIVER, "Fire-Boon")
        unrelated = pet("Unrelated")
        baby = pet("New baby")
        lib.pets = [starter, unrelated, remy, LEXIE, baby]
        initial = Family().record(goal, starter, Kiosk("Leo", "Elf"), LEXIE, "2026-12-15", 99000)
        initial.save(lib.family_path)
        lib.family = Family.load(lib.family_path)
        self.command("tab", "Family tree")
        state = self.bridge.snapshot()["pets"]["family"]
        key = state["kiosk"][0]["ref"]
        self.command("recordHatch", dict(goal=goal.name, first=3, second=key, child=2,
                                         day="2026-12-16", gold=45000))
        self.assertFalse(lib.hatch_error)
        saved = Family.load(lib.family_path)
        self.assertEqual(len(saved.kiosk), 1)
        self.assertEqual([h.second for h in saved.hatches], [key, key])
        self.assertEqual(len(lib.pets), 5)
        self.assertEqual(self.bridge.snapshot()["pets"]["family"]["suggested"], [3, 2])
        self.command("tab", "Guide")
        self.assertEqual(lib.step["heading"], "Hatch Plucky Lexie with Remy")
        self.assertIn("Pain-Giver", lib.step["detail"])
        self.command("tab", "Family tree")
        self.command("recordHatch", dict(goal=goal.name, first=3, second=2, child=4, day="2026-12-16"))
        self.assertFalse(lib.hatch_error)
        lib.family = Family.load(lib.family_path)
        lib.pets = [baby, unrelated, starter, LEXIE, remy]
        self.command("tab", "Guide")
        self.assertEqual(lib.step["heading"], "Train New baby to Ancient")
        self.assertEqual(set(lib.step["backups"]), {3, 4})
        panel.library.goal = replace(goal, name="Another build")
        self.assertFalse(lib.family.members(panel.library.goal))

    def test_tree_guards_bad_links_and_preserves_the_saved_file(self):
        from src.pet_family import Family
        from tests.offline.test_pet_strategy import LEXIE, B, C
        self.command("select", "Pets")
        self.command("tab", "Goal")
        self.command("save")
        lib = self.window.pets.library
        lib.pets = [LEXIE, B, C]
        self.command("tab", "Family tree")
        args = dict(goal=lib.goal.name, first=0, second=1, child=2, day="2026-12-16")
        self.command("recordHatch", args)
        saved = lib.family_path.read_bytes()
        for invalid in [args, dict(args, first=2, child=0), dict(args, second=0),
                        dict(args, child=-1), dict(args, second="unknown"), dict(args, gold=-1)]:
            self.command("recordHatch", invalid)
            self.assertTrue(lib.hatch_error)
            self.assertEqual(lib.family_path.read_bytes(), saved)
        lib.family_path.write_text("corrupt", encoding="utf-8")
        self.command("recordHatch", args)
        self.assertEqual(lib.family_path.read_text(encoding="utf-8"), "corrupt")
        with self.assertRaises(ValueError):
            Family.load(lib.family_path)
