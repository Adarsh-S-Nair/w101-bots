"""Exercise the Qt window with fake bot processes and no real desktop input."""
import importlib.util
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

if importlib.util.find_spec("PySide6"):
    from PySide6.QtCore import QAbstractAnimation, Qt, QTimer
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication, QLineEdit, QPushButton
    from launcher import Launcher
    from src.launcher_control import CAPTCHA_PROMPT, LOGIN_PROMPT, REWARD_PROMPT


@unittest.skipUnless(importlib.util.find_spec("PySide6"), "Install requirements-launcher.txt")
class WindowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with patch.dict(os.environ, QT_QPA_PLATFORM="offscreen"):
            cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.report = Path(tmp.name, "activity.jsonl")
        report = patch("src.launcher_feed.REPORT", self.report)
        report.start()
        self.addCleanup(report.stop)
        from src.trivia_history import Recent
        history = patch("launcher.launcher_recent", return_value=Recent())
        self.read_history = history.start()
        self.addCleanup(history.stop)
        plants = patch("launcher.readings", return_value=[])
        self.plants = plants.start()
        self.addCleanup(plants.stop)
        settings = dict(theme="Dark", farming="Already in game")
        with patch("launcher.load_settings", return_value=settings):
            self.window = Launcher()
        self.window.show()
        self.addCleanup(self.window.deleteLater)
        self.addCleanup(self.window.close)
        self.process = Mock()
        self.process.poll.return_value = None
        for name, value in (("start_process", self.process), ("save_settings", None)):
            mocked = patch("launcher." + name, return_value=value)
            self.addCleanup(mocked.stop)
            setattr(self, name, mocked.start())

    def test_frame_and_activity(self):
        w = self.window
        self.assertTrue(w.windowFlags() & Qt.FramelessWindowHint)
        self.assertFalse(w.windowFlags() & Qt.WindowMaximizeButtonHint)
        controls = {b.objectName(): b for b in w.bar.findChildren(QPushButton)}
        self.assertEqual(set(controls), {"settings", "minimize", "close"})
        compact = w.size()
        controls["minimize"].click()
        self.assertTrue(w.isMinimized())
        w.reveal()
        self.assertTrue(w.log.isHidden())
        w.activity.click()
        self.assertFalse(w.log.isHidden())
        self.assertGreater(w.height(), compact.height())
        w.activity.click()
        self.assertEqual(w.size(), compact)
        controls["close"].click()
        self.assertFalse(w.isVisible())

    def test_entry_point_acquires_and_releases_real_launcher_lock(self):
        import launcher
        from PySide6.QtCore import QLockFile
        folder = self.report.parent / "isolated"
        lock = QLockFile(str(folder / "launcher.lock"))
        def during_event_loop():
            self.assertFalse(lock.tryLock(0))
            return 0
        with patch("launcher.local_folder", return_value=folder), \
                patch("launcher.sys.platform", "offline"), \
                patch("launcher.sys.argv", ["launcher.py"]), \
                patch("launcher.QApplication") as app, patch("launcher.Launcher") as window:
            window.return_value.auto_timer.isActive.return_value = False
            app.return_value.exec.side_effect = during_event_loop
            with self.assertRaises(SystemExit) as exit_result:
                launcher.main()
            self.assertEqual(exit_result.exception.code, 0)
            window.return_value.show.assert_called_once()
        self.assertTrue(lock.tryLock(0))
        lock.unlock()

    def test_bot_dropdown_and_game_mode(self):
        w = self.window
        self.assertFalse(w.mode.isVisible())
        self.assertTrue(w.progress.isVisible())
        self.assertFalse(hasattr(w, "delay"))

        def choose_last():
            menu = self.app.activePopupWidget()
            QTest.keyClick(menu, Qt.Key_Down)
            QTest.keyClick(menu, Qt.Key_Down)
            QTest.keyClick(menu, Qt.Key_Return)

        QTimer.singleShot(0, choose_last)
        w.selector.click()
        self.assertEqual(w.bot, "farming")
        self.assertEqual(w.mode.label.text(), "Already in game")
        self.assertTrue(w.mode.isVisible())
        self.assertFalse(w.progress.isVisible())
        w.mode.set_value("Full workflow")
        w.mode.changed.emit("Full workflow")
        self.assertEqual(w.settings["farming"], "Full workflow")
        self.save_settings.assert_called_once()
        w.action.click()
        self.assertFalse(w.selector.isEnabled())
        w.action.click()
        self.process.stdin.write.assert_called_once_with("STOP\n")
        self.process.poll.return_value = 1
        w.output.put(None)
        w.poll()
        self.assertTrue(w.selector.isEnabled())
        self.start_process.assert_called_once()

    def test_game_runs_show_passive_panel_and_restore_launcher(self):
        from src.utils.game_session import GameSession
        w = self.window
        panel = w.game_monitor
        with patch("launcher.detect_game", return_value=GameSession("closed")), \
                patch("src.launcher_monitor.exclude_from_capture", return_value=True):
            for bot in ("Gardening", "Farming"):
                w.select(bot)
                pos = w.pos()
                w.action.click()
                self.assertTrue(panel.isVisible())
                self.assertTrue(w.isHidden())
                self.assertFalse(w.isMinimized())
                self.assertTrue(panel.timer.isActive())
                self.assertEqual(panel.title.text(), bot)
                for flag in (Qt.WindowTransparentForInput, Qt.WindowStaysOnTopHint, Qt.WindowDoesNotAcceptFocus):
                    self.assertTrue(panel.windowFlags() & flag)
                w.output.put("Waiting for original Wizard101 launcher focus")
                w.poll()
                self.assertIn("front", panel.detail.text())
                w.output.put("Wizard101 launcher focus restored")
                w.poll()
                self.assertIn("Play", panel.detail.text())
                w.stop()
                self.assertIn("Stopping", panel.detail.text())
                self.process.poll.return_value = 0
                w.output.put(None)
                w.poll()
                self.assertTrue(panel.isHidden())
                self.assertFalse(panel.timer.isActive())
                self.assertTrue(w.isVisible())
                self.assertEqual(w.pos(), pos)
                self.process.poll.return_value = None

    def test_game_panel_stays_out_of_captures_if_exclusion_fails(self):
        w = self.window
        with patch("src.launcher_monitor.exclude_from_capture", return_value=False):
            w.select("Farming")
            w.action.click()
            self.assertTrue(w.game_monitor.isHidden())
            self.assertFalse(w.game_monitor.timer.isActive())
            self.assertIn("monitor.hidden", w.log.history[-1])
            self.process.poll.return_value = 1
            w.output.put(None)
            w.poll()
            self.assertTrue(w.isVisible())

    def test_gardening_status_replaces_mode_and_rechecks_on_launch(self):
        from src.utils.game_session import GameSession
        w = self.window
        with patch("launcher.detect_game", return_value=GameSession("closed")) as detect:
            w.select("Gardening")
            self.assertTrue(w.mode.isHidden())
            self.assertTrue(w.game_timer.isActive())
            self.assertIn("closed", w.hint.text())
            detect.return_value = GameSession("client", 42)
            w.refresh_game()
            self.assertIn("current session", w.hint.text())
            w.action.click()
            self.assertFalse(w.game_timer.isActive())
            self.assertEqual(self.start_process.call_args.args[0][-2:], ["--type", "gardening"])
            self.process.poll.return_value = 0
            w.output.put(None)
            w.poll()
            self.assertTrue(w.game_timer.isActive())
            w.select("Farming")
            self.assertFalse(w.game_timer.isActive())
            self.assertTrue(w.mode.isVisible())

    def test_garden_auto_updates_preferences_and_history(self):
        from src.garden_status import PlantReading
        from src.utils.game_session import GameSession
        w = self.window
        g = w.garden
        with patch("launcher.detect_game", return_value=GameSession("client", 44)), \
                patch("src.launcher_garden.time.time", return_value=124):
            w.select("Gardening")
            self.assertTrue(g.details.isHidden())
            self.assertFalse(g.findChild(QPushButton, "scan"))
            w.action.click()
            self.assertEqual(self.start_process.call_args.args[0][-2:], ["--type", "gardening"])
            self.plants.return_value = [
                PlantReading(124, "Young", likes=("This house",), needs=("None currently",),
                             pests="None currently", progress=2),
                PlantReading(123, "Seedling", dislikes=("Stinkweed",), needs=("Water",))]
            w.output.put("Garden scan saved")
            w.poll()
            self.assertEqual(g.growth.percent, 5.26)
            self.assertEqual(g.percent.text(), "5.26% to Elder")
            w.output.put(None)
            self.process.poll.return_value = 0
            w.poll()
            self.assertIn("Young", g.stage.text())
            self.assertIn("Mature in", g.remaining.text())
            self.assertEqual(g.health.text(), "No needs or pests")
            self.assertTrue(g.listing.isHidden())
            self.assertTrue(g.missing.isVisible())
            self.assertIn(("Summon Pixie", -20, "20%"), g.missing.rows)
            self.assertNotIn("Red Barn Farm", g.missing.accessibleName())
            height = w.height()
            self.assertLessEqual(g.expand.duration(), 180)
            self.assertFalse(g.preferences.toolTip())
            self.assertFalse(g.growth.toolTip())
            g.preferences.click()
            self.assertEqual(g.expand.state(), QAbstractAnimation.Running)
            g.expand.setCurrentTime(g.expand.duration() // 2)
            self.assertTrue(g.listing.isVisible())
            self.assertGreater(w.height(), height)
            halfway = w.height()
            g.expand.setCurrentTime(g.expand.duration())
            self.assertGreater(w.height(), halfway)
            self.assertIn(("This house", -15, "−15%"), g.listing.rows)
            self.assertTrue(g.missing.isVisible())
            self.assertNotIn("Summon Pixie", g.listing.accessibleName())
            self.assertIn("No dislikes detected", g.listing.accessibleName())
            self.assertEqual(g.counts.text(), "15% less time")
            g.older.click()
            w.refresh_game()
            self.assertEqual(g.index, 1)
            self.assertIn("Needs water", g.health.text())
            self.assertIn("Pests unknown", g.health.text())
            self.assertIn(("Stinkweed", 25, "+25%"), g.listing.rows)
            self.assertIn(("Remove Stinkweed", -20, "20%"), g.listing.rows)
            self.assertNotIn("Stinkweed", g.missing.accessibleName())
            self.assertIn("Red Barn Farm", g.missing.accessibleName())
            self.assertEqual(g.counts.text(), "25% more time")
            self.assertIn("Earlier reading", g.note.text())
            g.newer.click()
            self.assertEqual(g.index, 0)
            g.preferences.click()
            g.expand.setCurrentTime(g.expand.duration() // 2)
            self.assertEqual(w.height(), halfway)
            g.expand.setCurrentTime(0)
            self.assertTrue(g.listing.isHidden())
            self.assertEqual(w.height(), height)
            deadline = g.deadline
            w.action.click()
            w.output.put("Garden scan unreadable")
            w.output.put(None)
            w.poll()
            self.assertIn("No new reading", w.description.text())
            self.assertEqual(w.current_status, ("No plant reading", "warning"))
            self.assertIn("Gardening · No plant reading", w.log.history[-1])
            self.assertEqual(g.deadline, deadline)
            self.assertEqual(g.next_check.text(), "Rescan to update")
            self.assertIn("Young", g.stage.text())
            self.plants.return_value = [PlantReading(125, "Elder")]
            w.refresh_game()
            self.assertEqual(g.stage.text(), "Elder")
            self.assertEqual(g.next_check.text(), "Now · Harvest")
            self.assertTrue(g.missing.isHidden())
            self.assertNotIn("No new reading", w.description.text())
            self.assertEqual(g.growth.percent, 100)
            self.assertEqual(g.percent.text(), "100% complete")
            w.select("Trivia")
            self.assertTrue(g.isHidden())

    def test_missing_likes_update_with_new_reading_without_expanding(self):
        from dataclasses import replace
        from src.garden_status import PlantReading
        from src.utils.game_session import GameSession
        w, g = self.window, self.window.garden
        sample = PlantReading(1000, "Young", likes=("Garden Gnomes", "King Parsley",
                              "Litter", "Sandwich Station", "This house"), progress=6)
        with patch("launcher.detect_game", return_value=GameSession("client", 44)):
            self.plants.return_value = [sample]
            w.select("Gardening")
            self.assertEqual(g.missing.rows[1:], [("Summon Pixie", -20, "20%")])
            self.assertEqual(g.counts.text(), "59% less time")
            self.plants.return_value = [replace(sample, observed_at=1001, likes=sample.likes + ("Pixie",))]
            w.refresh_game()
            self.assertTrue(g.listing.isHidden())
            self.assertIn("All known likes detected", g.missing.accessibleName())
            self.assertNotIn("Summon Pixie", g.missing.accessibleName())
            self.assertEqual(g.counts.text(), "67% less time")

    def test_countdown_uses_record_time_and_never_promotes_a_stage(self):
        from src.garden_status import PlantReading
        from src.utils.game_session import GameSession
        w, g = self.window, self.window.garden
        with patch("launcher.detect_game", return_value=GameSession("closed")), \
                patch("src.launcher_garden.time.time", return_value=4600) as now:
            self.plants.return_value = [PlantReading(1000, "Young", progress=50,
                                                     needs=("None currently",), pests="None currently"),
                                        PlantReading(900, "Seedling", progress=50)]
            w.select("Gardening")
            self.assertEqual(g.remaining.text(), "Mature in 13:30:00")
            self.assertTrue(g.visit.isVisible())
            self.assertEqual(g.check_at, g.deadline + 1800)
            self.assertIn("in 14h 00m", g.until_check.text())
            self.assertEqual(g.elder_remaining.text(), "9d 13:30:00")
            self.assertEqual(g.growth.percent, 11.05)
            self.assertTrue(g.timer.isActive())
            now.return_value += 361
            g.tick()
            self.assertEqual(g.remaining.text(), "Mature in 13:23:59")
            self.assertIn("in 13h 54m", g.until_check.text())
            self.assertEqual(g.elder_remaining.text(), "9d 13:23:59")
            self.assertEqual(g.growth.percent, 11.09)
            g.older.click()
            self.assertFalse(g.timer.isActive())
            self.assertTrue(g.visit.isHidden())
            self.assertTrue(g.remaining.isHidden())
            self.assertTrue(g.elder_remaining.isHidden())
            self.assertEqual(g.growth.percent, 2.52)
            self.assertEqual(g.records[1].progress, 50)
            g.newer.click()
            self.assertEqual(g.remaining.text(), "Mature in 13:23:59")
            now.return_value = g.deadline
            g.tick()
            self.assertEqual(g.remaining.text(), "Mature estimate elapsed")
            self.assertEqual(g.note.text(), "paused until visit")
            self.assertIn("in 30m", g.until_check.text())
            self.assertEqual(g.records[0].stage, "Young")
            self.assertEqual(g.records[0].progress, 50)
            self.assertEqual(g.growth.percent, 16.28)
            self.assertEqual(g.elder_remaining.text(), "9d 00:00:00")
            self.assertTrue(g.timer.isActive())
            now.return_value = g.check_at
            g.tick()
            self.assertEqual(g.next_check.text(), "Now · Check for Mature")
            self.assertTrue(g.until_check.isHidden())
            self.assertFalse(g.timer.isActive())
            now.return_value = g.elder_deadline
            g.tick()
            self.assertEqual(g.growth.percent, 16.28)
            self.assertEqual(g.elder_remaining.text(), "9d 00:00:00")
            g.load([PlantReading(now.return_value, "Mature", progress=50,
                                 needs=("None currently",), pests="None currently")])
            self.assertEqual(g.elder_remaining.text(), "4d 12:00:00")
            self.assertTrue(g.remaining.isHidden())
            self.assertEqual(g.growth.percent, 58.14)
            self.assertEqual(g.stage.text(), "Mature")
            now.return_value = g.check_at
            g.tick()
            self.assertEqual(g.note.text(), "Elder estimate elapsed")
            self.assertEqual(g.growth.percent, 100)
            self.assertEqual(g.next_check.text(), "Now · Check for Elder")
            self.assertFalse(g.timer.isActive())
            for reading in [PlantReading(1000, "Elder"), PlantReading(1000, "Young"),
                            PlantReading(1000, "Mature", condition="Dead", progress=10)]:
                g.load([reading])
                self.assertTrue(g.remaining.isHidden())
                self.assertTrue(g.elder_remaining.isHidden())
                self.assertTrue(g.note.isHidden())
                if reading.stage != "Elder":
                    self.assertTrue(g.growth.isHidden())
                    self.assertTrue(g.percent.isHidden())

    def test_visit_time_survives_midnight_and_prioritizes_care(self):
        from dataclasses import replace
        from datetime import datetime
        from src.garden_status import PlantReading
        from src.utils.game_session import GameSession
        w, g = self.window, self.window.garden
        start = datetime(2026, 12, 13, 17, 0).timestamp()
        with patch("launcher.detect_game", return_value=GameSession("closed")), \
                patch("src.launcher_garden.time.time", return_value=start) as now:
            sample = PlantReading(start, "Young", progress=50, needs=("None currently",),
                                  pests="None currently")
            self.plants.return_value = [sample]
            w.select("Gardening")
            self.assertEqual(g.next_check.text(), "Tomorrow, 8:00 AM")
            now.return_value += 8 * 3600
            g.tick()
            self.assertEqual(g.next_check.text(), "Today, 8:00 AM")
            g.load([sample])
            self.assertEqual(g.next_check.text(), "Today, 8:00 AM")
            for changes, expected in [
                (dict(needs=("Water",)), "Now · Tend plants"),
                (dict(pests="Present"), "Now · Tend plants"),
                (dict(condition="Wilting"), "Now · Tend plants"),
                (dict(pests=None), "Verify needs and pests first"),
                (dict(progress=None), "Rescan for timing"),
                (dict(progress=100), "Now · Check for Mature"),
            ]:
                g.load([replace(sample, **changes)])
                self.assertEqual(g.next_check.text(), expected)
                self.assertTrue(g.until_check.isHidden())

    def test_first_missed_reading_explains_the_empty_panel(self):
        from src.utils.game_session import GameSession
        w = self.window
        with patch("launcher.detect_game", return_value=GameSession("client", 44)):
            w.select("Gardening")
            w.action.click()
            w.output.put("[W101:WARNING:gardening_automation:950] Garden scan missing")
            w.output.put("Plant scan metrics: menu=True attempts=10 frames=20 panels=0 titles=0")
            w.output.put(None)
            self.process.poll.return_value = 0
            w.poll()
            self.assertIn("No plant tooltip", w.description.text())
            self.assertIn("No plant details saved", w.garden.empty.text())
            self.assertIn("frames=20", w.log.history[-2])
            self.assertIn("No plant reading", w.log.history[-1])
            self.assertFalse(w.garden.records)

    def test_minimized_auto_run_waits_consumes_once_and_rearms_from_fresh_scan(self):
        from dataclasses import replace
        from src.garden_auto import GardenAuto, next_visit
        from src.garden_status import PlantReading
        from src.utils.game_session import GameSession
        folder = self.report.parent / "garden"
        w = self.window
        w.schedule = GardenAuto(folder)
        with patch("launcher.detect_game", return_value=GameSession("closed")) as game, \
                patch("launcher.desktop_blocker", return_value="locked") as blocker, \
                patch("launcher.time.time", return_value=1797199012.73) as clock:
            sample = PlantReading(clock.return_value, "Young", progress=6,
                                  needs=("None currently",), pests="None currently")
            self.plants.return_value = [sample]
            w.select("Gardening")
            w.auto_switch.click()
            due = next_visit(sample)
            self.assertEqual(GardenAuto(folder).due, due)
            self.assertTrue(w.auto_timer.isActive())
            w.select("Trivia")
            w.showMinimized()
            clock.return_value = due - 1
            w.check_auto()
            blocker.assert_not_called()
            clock.return_value = due
            w.check_auto()
            self.assertEqual(w.schedule.blocker, "locked")
            blocker.return_value = "active"
            w.check_auto()
            game.return_value = GameSession("multiple")
            blocker.return_value = ""
            w.check_auto()
            self.start_process.assert_not_called()
            game.return_value = GameSession("closed")
            w.check_auto()
            w.check_auto()
            self.start_process.assert_called_once()
            self.assertEqual(self.start_process.call_args.args[0][-3:], ["--type", "gardening", "--garden-auto"])
            self.assertIsNone(GardenAuto(folder).due)
            self.assertFalse(w.auto_timer.isActive())
            clock.return_value += 65
            fresh = replace(sample, observed_at=clock.return_value, stage="Mature", progress=1)
            self.plants.return_value = [fresh]
            w.output.put("Garden scan saved")
            w.output.put(None)
            self.process.poll.return_value = 0
            w.poll()
            self.assertEqual(GardenAuto(folder).due, next_visit(fresh))
            self.assertTrue(w.auto_timer.isActive())
            w.auto_switch.click()
            self.assertFalse(GardenAuto(folder).enabled)
            self.assertFalse(w.auto_timer.isActive())

    def test_scheduled_check_does_not_interrupt_another_run_or_launch_hours_late(self):
        from src.garden_status import PlantReading
        from src.utils.game_session import GameSession
        w = self.window
        with patch("launcher.detect_game", return_value=GameSession("closed")), \
                patch("launcher.time.time", return_value=1000) as clock:
            self.plants.return_value = [PlantReading(1000, "Young", progress=15,
                                        needs=("None currently",), pests="None currently")]
            w.select("Gardening")
            w.auto_switch.click()
            clock.return_value = w.schedule.due
            w.process = self.process
            w.check_auto()
            self.assertEqual(w.schedule.blocker, "busy")
            self.process.stdin.write.assert_not_called()
            w.process = None
            clock.return_value += 901
            w.check_auto()
            self.start_process.assert_not_called()
            self.assertEqual(w.schedule.reason, "expired")

    def test_trivia_stays_visible_and_tracks_only_finished_quizzes(self):
        w = self.window
        original = w.pos()
        w.action.click()
        self.start_process.assert_called_once()
        self.assertTrue(w.isVisible())
        self.assertFalse(w.isMinimized())
        self.assertTrue(w.windowFlags() & Qt.WindowStaysOnTopHint)
        self.assertTrue(w.windowFlags() & Qt.WindowDoesNotAcceptFocus)
        for line in ("Loaded 10 trivia quizzes", "Opening quiz 1 of 10",
                     "Reading trivia question 12", "Starting reward claiming process"):
            w.output.put(line)
        w.poll()
        p = w.progress
        self.assertEqual((p.total, p.completed, p.quiz, p.question), (10, 0, 1, 12))
        w.output.put("Reward flow completed")
        w.output.put("Reward flow completed")
        w.output.put("Opening quiz 2 of 10")
        w.poll()
        self.assertEqual((p.completed, p.quiz, p.question), (1, 2, 0))
        w.output.put("Reading trivia question 4")
        w.poll()
        self.assertEqual(p.caption, "Question 4 of 12")
        w.log.clear()
        w.stop()
        self.process.poll.return_value = 1
        w.output.put(None)
        w.poll()
        self.assertEqual(w.pos(), original)
        self.assertFalse(w.windowFlags() & Qt.WindowStaysOnTopHint)
        self.assertFalse(w.windowFlags() & Qt.WindowDoesNotAcceptFocus)
        self.assertEqual((p.completed, p.quiz, p.question), (1, 2, 4))
        w.action.click()
        self.assertEqual((p.completed, p.quiz, p.question), (0, 0, 0))
        w.output.put(None)
        w.poll()

    def test_theme_change_preserves_bot_and_closes_settings_with_x(self):
        w = self.window
        w.select("Farming")
        self.assertFalse(w.bar.settings.icon().isNull())
        self.assertEqual(w.bar.settings.text(), "")
        self.assertEqual(w.colors["primary"], "#ffffff")
        self.assertEqual(w.colors["ink"], "#000000")
        with patch("src.account.account_name", return_value=None):
            w.bar.settings.click()
            self.assertTrue(w.bar.settings.isHidden())
            self.assertEqual(w.bar.controls["close"].accessibleName(), "Close settings")
            w.account.username.setText("private-user")
            w.account.password.setText("private-value")
            w.account.theme.set_value("Light")
            w.account.theme.changed.emit("Light")
            self.save_settings.assert_called_once()
            self.assertNotIn("private", str(self.save_settings.call_args))
            self.assertEqual(w.settings["theme"], "Light")
            self.assertEqual(w.colors["primary"], "#000000")
            self.assertEqual(w.colors["ink"], "#ffffff")
            w.bar.controls["close"].click()
            self.assertTrue(w.isVisible())
            self.assertTrue(w.bar.settings.isVisible())
            self.assertEqual(w.bot, "farming")
            self.assertFalse(w.account.password.text())
            w.bar.settings.click()
            self.app.processEvents()
            QTest.keyClick(w, Qt.Key_Escape)
            self.assertTrue(w.home.isVisible())

    def test_account_settings_never_show_saved_password(self):
        w = self.window
        with patch("src.account.account_name", return_value="tester"), \
                patch("src.account.save_account") as save, \
                patch("src.account.remove_account") as remove:
            w.bar.settings.click()
            panel = w.account
            self.assertFalse(w.home.isVisible())
            self.assertEqual(panel.username.text(), "tester")
            self.assertEqual(panel.password.text(), "")
            self.assertEqual(panel.password.echoMode(), QLineEdit.Password)
            panel.password.setText("dummy")
            panel.save.click()
            save.assert_called_once_with("tester", "dummy")
            self.assertFalse(panel.password.text())
            self.assertFalse(panel.password.isUndoAvailable())
            panel.remove.click()
            remove.assert_not_called()
            panel.remove.click()
            remove.assert_called_once()
            panel.password.setText("dummy")
            w.bar.controls["close"].click()
            self.assertFalse(panel.password.text())
            self.save_settings.assert_not_called()

    def test_login_stop_and_failure(self):
        w = self.window
        w.action.click()
        self.assertFalse(w.isMinimized())
        w.output.put(LOGIN_PROMPT)
        w.poll()
        self.assertFalse(w.isMinimized())
        self.assertTrue(w.confirm.isVisible())
        w.confirm.click()
        self.process.stdin.write.assert_called_with("READY\n")
        w.stop()
        self.process.stdin.write.assert_called_with("STOP\n")
        self.process.poll.return_value = 1
        w.output.put(None)
        w.poll()
        self.assertIn("Stopped", w.status.text())
        self.assertTrue(w.action.isEnabled())
        w.action.click()
        w.output.put("Unknown or ambiguous question; manual review needed")
        w.output.put(None)
        w.poll()
        self.assertIn("quiz.unknown", self.report.read_text(encoding="utf-8"))
        self.assertTrue(w.log.isHidden())
        self.assertIn("Run failed", w.status.text())

    def test_run_timer_resumes_freezes_and_rolls_over_to_hours(self):
        from src.trivia_history import Recent
        w = self.window
        timer = w.run_timer
        self.assertTrue(timer.isHidden())
        self.read_history.return_value = Recent(2, frozenset({"one"}), None, 396.166)
        w.select("Trivia")
        self.assertEqual(timer.display, "06:36")
        self.assertFalse(timer.tick.isActive())
        with patch("src.launcher_progress.time.monotonic", return_value=1000) as clock:
            w.action.click()
            self.assertEqual(self.start_process.call_args.kwargs["trivia_started"], 1000)
            self.assertTrue(timer.tick.isActive())
            clock.return_value += 10
            timer.advance()
            self.assertEqual(timer.display, "06:46")
            self.read_history.return_value = Recent(2, frozenset({"one"}), None, 406.166)
            self.process.poll.return_value = 1
            w.output.put(None)
            w.poll()
            clock.return_value += 1200
            timer.advance()
            self.assertFalse(timer.tick.isActive())
            self.assertEqual(timer.display, "06:46")
            w.action.click()
            clock.return_value += 3200
            timer.advance()
            self.assertEqual(timer.display, "01:00:06")
            self.read_history.return_value = Recent(2, frozenset({"one", "two"}), 2000000000, 3606.166)
            self.process.poll.return_value = 0
            w.output.put(None)
            w.poll()
            self.assertTrue(w.countdown.isVisible())
            self.assertFalse(timer.tick.isActive())
            self.assertEqual(timer.display, "01:00:06")
            w.select("Farming")
            self.assertTrue(timer.isHidden())
            self.read_history.return_value = Recent(2)
            w.select("Trivia")
            self.assertTrue(timer.isHidden())

    def test_partial_progress_and_full_countdown_follow_wall_clock(self):
        from src.trivia_history import Recent
        w = self.window
        now = 1800000000
        with patch("launcher.time.time", return_value=now) as clock:
            self.read_history.return_value = Recent(2, frozenset({"one"}), now + 3600)
            w.select("Trivia")
            self.assertEqual(w.progress.completed, 1)
            self.assertEqual(w.action.text(), "Resume Trivia")
            w.action.click()
            self.assertEqual(w.progress.completed, 1)
            self.read_history.return_value = Recent(2, frozenset({"one", "two"}), now + 3661)
            self.process.poll.return_value = 0
            w.output.put(None)
            w.poll()
            self.assertTrue(w.action.isHidden())
            self.assertTrue(w.countdown.isVisible())
            self.assertIn("01:01:01", w.countdown.text())
            self.assertEqual(w.progress.completed, 2)
            w.toggle_run()
            self.start_process.assert_called_once()
            w.select("Farming")
            self.assertTrue(w.countdown.isHidden())
            self.assertTrue(w.action.isVisible())
            w.select("Trivia")
            clock.return_value += 1
            w.update_reset()
            self.assertIn("01:01:00", w.countdown.text())
            self.read_history.return_value = Recent(2)
            clock.return_value += 3660
            w.update_reset()
            self.assertTrue(w.action.isVisible())
            self.assertEqual(w.action.text(), "Launch Trivia")
            self.assertEqual(w.progress.completed, 0)
            self.assertTrue(w.countdown.isHidden())
            self.assertFalse(w.reset_timer.isActive())

    def test_activity_animates_only_when_visible(self):
        from src.launcher_activity import parse_event
        panel = self.window.log
        animation = panel.animator.motion
        panel.add(parse_event("Opening quiz 1 of 10"))
        self.assertEqual(animation.state(), QAbstractAnimation.State.Stopped)
        self.window.activity.click()
        self.assertEqual(animation.state(), QAbstractAnimation.State.Running)
        self.assertTrue(panel.animator.reveal_all)
        panel.add(parse_event("Reading trivia question 5"))
        self.assertFalse(panel.animator.reveal_all)
        animation.setCurrentTime(120)
        self.window.grab()
        self.window.activity.click()
        self.assertEqual(animation.state(), QAbstractAnimation.State.Stopped)

    def test_focus_pause_does_not_take_focus_or_request_login(self):
        w = self.window
        w.action.click()
        with patch("launcher.QApplication.alert") as alert:
            w.output.put("[W101:WARNING:trivia_session:192] Waiting for the original Chrome window")
            w.poll()
            self.assertIn("Waiting for Chrome", w.status.text())
            self.assertFalse(w.isMinimized())
            alert.assert_called_once_with(w)
        w.output.put("[W101:INFO:trivia_session:198] Original Chrome window is back")
        w.poll()
        self.assertIn("Running", w.status.text())
        self.assertFalse(w.waiting_on_chrome)
        self.assertFalse(w.confirm.isVisible())
        self.process.stdin.write.assert_not_called()
        self.process.poll.return_value = 0
        w.output.put(None)
        w.poll()
        self.assertIn("login.focus_back", self.report.read_text(encoding="utf-8"))

    def test_missing_session_markers_show_which_check_is_pending(self):
        w = self.window
        w.action.click()
        w.output.put("Clicked first Login")
        w.output.put("Trivia session check (account_missing)")
        w.poll()
        self.assertTrue(w.hint.isVisible())
        self.assertIn("account name", w.hint.text())
        w.output.put("Trivia session check (logout_missing)")
        w.poll()
        self.assertIn("Log out", w.hint.text())
        w.output.put("Trivia sign-in verified")
        w.output.put("Opening quiz 1 of 10")
        w.poll()
        self.assertFalse(w.hint.isVisible())
        self.assertEqual(w.progress.quiz, 1)
        self.process.poll.return_value = 0
        w.output.put(None)
        w.poll()

    def test_reward_review_keeps_timer_running_until_worker_confirms(self):
        w = self.window
        w.action.click()
        for line in ("Opening quiz 1 of 10", "Clicked second reward button", REWARD_PROMPT + " 1"):
            w.output.put(line)
        w.poll()
        self.assertTrue(w.run_timer.tick.isActive())
        self.assertEqual(w.progress.completed, 0)
        self.assertTrue(w.confirm.isVisible())
        self.assertIn("CAPTCHA", w.hint.text())
        self.assertEqual(w.confirm.text(), "Reward collected")
        self.process.stdin.write.assert_not_called()
        w.output.put("Reward flow completed")
        w.output.put("Opening quiz 2 of 10")
        w.poll()
        self.assertTrue(w.confirm.isHidden())
        self.assertTrue(w.hint.isHidden())
        self.assertEqual(w.progress.completed, 1)
        self.process.stdin.write.assert_not_called()
        w.output.put(REWARD_PROMPT + " 2")
        w.poll()
        w.confirm.click()
        self.process.stdin.write.assert_called_once_with("COLLECTED 2\n")
        self.assertEqual(w.progress.completed, 1)
        w.output.put("Reward confirmed by user")
        w.output.put("Reward flow completed")
        w.output.put(None)
        self.process.poll.return_value = 0
        w.poll()
        self.assertEqual(w.progress.completed, 2)
        self.assertIn("reward.manual", self.report.read_text(encoding="utf-8"))

    def test_captcha_handoff_and_diagnostics(self):
        w = self.window
        w.action.click()
        w.output.put("First answer text: PRIVATE")
        w.output.put(CAPTCHA_PROMPT)
        w.poll()
        self.assertIn("CAPTCHA", w.hint.text())
        self.assertFalse(w.log.copy.isEnabled())
        self.process.stdin.write.assert_not_called()
        self.assertFalse(w.confirm.isVisible())
        w.output.put("Clicked second Login after CAPTCHA")
        w.poll()
        self.process.stdin.write.assert_not_called()
        self.assertFalse(w.isMinimized())
        w.output.put("Trivia sign-in verified")
        w.output.put(None)
        self.process.poll.return_value = 0
        w.poll()
        self.assertTrue(w.log.copy.isEnabled())
        data = self.report.read_text(encoding="utf-8")
        self.assertNotIn("PRIVATE", data)
        self.assertIn("login.captcha_prompt", data)
        self.assertIn("login.verified", data)
        with patch("src.launcher_feed.QApplication.clipboard") as clipboard:
            w.log.copy_details()
            clipboard.return_value.setText.assert_called_once_with(data.strip())

    def test_question_progress_is_compact_and_expandable(self):
        w = self.window
        w.action.click()
        for i in range(1, 5):
            w.output.put(f"[W101:INFO:trivia_automation:488] Reading trivia question {i}")
        w.poll()
        self.assertEqual(w.log.rows.topLevelItemCount(), 2)
        latest = w.log.rows.topLevelItem(1)
        self.assertIn("4 of 12", latest.text(1))
        w.log.expand(latest, 1)
        self.assertTrue(latest.isExpanded())
        self.assertIn("trivia_automation.py:488", latest.child(0).text(0))
        self.assertEqual(self.report.read_text(encoding="utf-8").count("quiz.question"), 4)
        w.stop()
        self.process.poll.return_value = 0
        w.output.put(None)
        w.poll()
