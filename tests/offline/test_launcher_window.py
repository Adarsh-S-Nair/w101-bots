"""Exercise the Qt window with fake bot processes and no real desktop input."""
import importlib.util
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

if importlib.util.find_spec("PySide6"):
    from PySide6.QtCore import QAbstractAnimation, Qt, QTimer
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication, QLabel, QLineEdit, QPushButton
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
        pets = patch("src.launcher_pets.builds_path", return_value=Path(tmp.name, "pets.json"))
        pets.start()
        self.addCleanup(pets.stop)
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
        attempts = patch("src.launcher_dashboard.load_attempts", return_value=([], ""))
        self.attempts = attempts.start()
        self.addCleanup(attempts.stop)
        game = patch("launcher.detect_game", return_value=Mock(kind="closed"))
        self.detect = game.start()
        self.addCleanup(game.stop)
        settings = dict(theme="Dark", farming="Already in game")
        with patch("launcher.load_settings", return_value=settings):
            self.window = Launcher()
        self.initial_section = self.window.bot
        self.window.select("Trivia")
        self.window.show()
        self.addCleanup(self.window.deleteLater)
        self.addCleanup(self.window.close)
        self.process = Mock()
        self.process.poll.return_value = None
        for name, value in (("start_process", self.process), ("save_settings", None)):
            mocked = patch("launcher." + name, return_value=value)
            self.addCleanup(mocked.stop)
            setattr(self, name, mocked.start())

    def test_home_is_the_start_page_and_never_launches_a_bot_by_itself(self):
        from src.trivia_history import Recent
        w = self.window
        self.assertEqual(self.initial_section, "home")
        self.read_history.return_value = Recent(10, frozenset({"one", "two"}), elapsed_seconds=85)
        w.select("Home")
        self.assertTrue(w.dashboard.isVisible())
        self.assertTrue(w.sidebar.items["Home"].isChecked())
        self.assertTrue(w.bot_panel.isHidden())
        tile = w.dashboard.rows["Trivia"]
        self.assertEqual((tile.value.text(), tile.meter.fraction, tile.meter.segments), ("2/10 quizzes", .2, 10))
        self.assertEqual(tile.primary.text(), "01:25")
        self.assertEqual(tile.when.text(), "Resume Trivia")
        w.toggle_run()
        tile.click()
        self.assertFalse(w.dashboard.clock.isActive())
        self.assertEqual(w.bot, "trivia")
        self.assertEqual(w.action.text(), "Resume Trivia")
        w.schedule.set_plan(True, reason="expired")
        w.select("Home")
        garden = w.dashboard.rows["Gardening"]
        self.assertEqual(garden.caption.text(), "Missed visit")
        self.assertEqual(garden.primary.text(), "Check now")
        with patch("launcher.detect_game", return_value=Mock(kind="closed")):
            garden.click()
            self.assertEqual(w.bot, "gardening")
            self.assertTrue(w.garden.missed.isVisible())
        self.start_process.assert_not_called()

    def test_home_widgets_use_small_icons_and_fit_both_themes(self):
        w = self.window
        w.select("Home")
        for theme in ("Light", "Dark"):
            w.change_theme(theme)
            self.app.processEvents()
            images = []
            bottom = -1
            for name, row in w.dashboard.rows.items():
                image = row.symbol.pixmap()
                self.assertFalse(image.isNull(), name)
                self.assertLessEqual(image.deviceIndependentSize().width(), 22)
                self.assertLessEqual(image.deviceIndependentSize().height(), 22)
                self.assertFalse(row.symbol.geometry().intersects(row.title.geometry()))
                if row.meter:
                    self.assertFalse(row.meter.geometry().intersects(row.value.geometry()))
                    self.assertFalse(row.primary.geometry().intersects(row.caption.geometry()))
                    self.assertGreater(row.primary.font().pixelSize(), row.title.font().pixelSize())
                self.assertGreater(row.geometry().top(), bottom)
                bottom = row.geometry().bottom()
                pixels = image.toImage()
                self.assertTrue(pixels.allGray(), name)
                self.assertEqual(pixels.pixelColor(0, 0).alpha(), 0)
                self.assertNotIn(pixels, images)
                images.append(pixels)
            self.assertEqual(len(images), 4)
        self.start_process.assert_not_called()

    def test_home_widgets_report_real_state_and_do_not_start_workers(self):
        from src.garden_status import PlantReading
        from src.pet_builds import EXAMPLE
        from src.trivia_history import Recent
        w = self.window
        garden, trivia, farm, pets = (w.dashboard.rows[name] for name in
                                      ("Gardening", "Trivia", "Farming", "Pets"))
        with patch("launcher.time.time", return_value=4600) as now:
            self.plants.return_value = [PlantReading(1000, "Young", progress=50,
                needs=("None currently",), pests="None currently")]
            self.read_history.return_value = Recent(10, frozenset(range(10)), 80000, 726)
            w.pets.builds = [EXAMPLE]
            w.select("Home")
            self.assertEqual(trivia.value.text(), "10/10 quizzes")
            self.assertIn("12:06", trivia.note.text())
            self.assertEqual(trivia.caption.text(), "Estimated reset")
            self.assertEqual(trivia.primary.text(), "20:56:40")
            self.assertIn("11%", garden.value.text())
            self.assertAlmostEqual(garden.meter.fraction, .1105)
            self.assertIn("Elder", garden.note.text())
            self.assertEqual(pets.value.text(), EXAMPLE.name)
            self.assertEqual([int(v.text()) for v in pets.caps], list(EXAMPLE.caps))
            self.assertTrue(w.game_timer.isActive())
            for kind in ("launcher", "client", "multiple", "unknown", "closed"):
                self.detect.return_value.kind = kind
                w.refresh_game()
                self.assertEqual(farm.session, kind)
            now.return_value = 60000
            w.refresh_overview(reuse=True)
            self.assertAlmostEqual(garden.meter.fraction, .1628)
            self.assertEqual(garden.primary.text(), "Check now")
            self.plants.return_value = []
            w.pets.builds = []
            self.read_history.side_effect = RuntimeError
            w.refresh_overview()
            self.assertEqual(garden.primary.text(), "No scan yet")
            self.assertEqual(trivia.primary.text(), "Unavailable")
            self.assertEqual(pets.value.text(), "No saved goals")
            w.dashboard.rows["Trivia"].click()
            self.assertFalse(w.game_timer.isActive())
            self.start_process.assert_not_called()

    def test_home_countdown_refreshes_at_expiry_without_polling_storage_each_second(self):
        from src.trivia_history import Recent
        w = self.window
        self.read_history.return_value = Recent(10, frozenset(range(10)), 4602, 726)
        with patch("launcher.time.time", return_value=4600) as now:
            w.select("Home")
            tile = w.dashboard.rows["Trivia"]
            self.assertEqual(tile.primary.text(), "00:00:02")
            self.assertTrue(w.dashboard.clock.isActive())
            self.read_history.reset_mock()
            now.return_value = 4601
            w.dashboard.tick()
            self.assertEqual(tile.primary.text(), "00:00:01")
            self.read_history.assert_not_called()
            self.read_history.return_value = Recent()
            now.return_value = 4602
            w.dashboard.tick()
            self.read_history.assert_called_once()
            self.assertEqual(tile.primary.text(), "Ready")
            self.assertEqual(tile.caption.text(), "")
            self.assertIsNone(tile.deadline)
            self.assertEqual(tile.meter.fraction, 0)
            self.start_process.assert_not_called()

    def test_history_is_only_inside_trivia_and_no_worker_actions(self):
        from datetime import datetime
        from src.trivia_stats import Attempt
        w = self.window
        self.attempts.return_value = ([Attempt(datetime.now(), 61, 2, 0, "Failed", "Test reason.")
                                       for _ in range(5)], "")
        w.select("Home")
        self.assertFalse(w.history_button.isVisible())
        self.attempts.assert_not_called()
        w.dashboard.rows["Trivia"].click()
        w.history_button.click()
        self.assertTrue(w.history.isVisible())
        self.assertEqual([v.text() for v in w.history.values], ["10", "100", "05:05"])
        self.assertEqual(w.history.range.text(), "1–4 of 5")
        w.history.rows[0][0].click()
        self.assertTrue(w.history.detail.isVisible())
        self.assertIn("Test reason", w.history.detail.text())
        w.history.next.click()
        self.assertTrue(w.history.detail.isHidden())
        self.assertEqual(w.history.range.text(), "5–5 of 5")
        self.assertFalse(w.history.next.isEnabled())
        w.history.prev.click()
        w.back.click()
        self.assertEqual(w.heading.text(), "Trivia")
        w.history_button.click()
        w.toggle_run()
        self.assertFalse(w.action.isVisible())
        w.escape_panel()
        self.assertTrue(w.action.isVisible())
        self.assertEqual(w.heading.text(), "Trivia")
        self.assertTrue(w.history.isHidden())
        self.start_process.assert_not_called()

    def test_history_weeks_are_independent_of_run_list_and_empty_state(self):
        from datetime import datetime, timedelta
        from src.trivia_stats import Attempt
        w = self.window
        w.history_button.click()
        self.assertTrue(w.history.empty.isVisible())
        self.assertFalse(w.history.earlier.isEnabled())
        w.back.click()
        now = datetime.now()
        self.attempts.return_value = ([Attempt(now, 60, 3, 7, "Completed", "Finished"),
                                       Attempt(now - timedelta(days=7), 61, 7, 0, "Failed", "Stopped")], "")
        w.history_button.click()
        self.assertFalse(w.history.empty.isVisible())
        self.assertEqual(w.history.values[0].text(), "3")
        w.history.earlier.click()
        self.assertFalse(w.history.earlier.isEnabled())
        self.assertEqual(w.history.values[0].text(), "7")
        self.assertEqual(w.history.range.text(), "1–2 of 2")
        w.history.later.click()
        self.assertFalse(w.history.later.isEnabled())
        self.assertEqual(w.history.values[0].text(), "3")
        self.start_process.assert_not_called()

    def test_frame_and_activity(self):
        w = self.window
        self.assertTrue(w.windowFlags() & Qt.FramelessWindowHint)
        self.assertFalse(w.windowFlags() & Qt.WindowMaximizeButtonHint)
        controls = {b.objectName(): b for b in w.bar.findChildren(QPushButton)}
        self.assertEqual(set(controls), {"menu", "settings", "minimize", "close"})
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

    def test_back_from_each_section_returns_home_without_starting_a_worker(self):
        w = self.window
        for section in ("Trivia", "Gardening", "Farming", "Pets", "Gear"):
            w.select(section)
            self.assertTrue(w.back.isVisible())
            self.assertEqual(w.heading.text(), "PvE" if section == "Farming" else section)
            w.back.click()
            self.assertEqual(w.bot, "home")
            self.assertTrue(w.back.isHidden())
        self.start_process.assert_not_called()

    def test_title_highlight_reverses_without_moving_the_button(self):
        w = self.window
        close = w.bar.controls["close"]
        bounds = close.geometry()
        normal = close.grab().toImage()
        close.highlight(True)
        close.sweep.setCurrentTime(close.sweep.duration() // 2)
        self.assertAlmostEqual(close.progress(), .5, places=2)
        self.assertNotEqual(close.grab().toImage(), normal)
        self.assertEqual(close.geometry(), bounds)
        close.highlight(False)
        self.assertAlmostEqual(close.progress(), .5, places=2)
        close.sweep.setCurrentTime(close.sweep.duration())
        self.assertEqual(close.grab().toImage(), normal)
        self.assertEqual(close.geometry(), bounds)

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
            window.return_value.overlay.active = False
            app.return_value.exec.side_effect = during_event_loop
            with self.assertRaises(SystemExit) as exit_result:
                launcher.main()
            self.assertEqual(exit_result.exception.code, 0)
            window.return_value.show.assert_called_once()
            window.return_value.restore_reload.assert_not_called()
        self.assertTrue(lock.tryLock(0))
        lock.unlock()

    def test_pets_collection_and_guide(self):
        from src.launcher_collection import Dot, Portrait
        from src.pet_builds import EXAMPLE
        from src.pet_collection import Pet
        w = self.window
        w.select("Pets")
        p = w.pets
        lib = p.library
        self.addCleanup(p.switch, "Goal")
        self.addCleanup(setattr, lib, "pets", lib.pets)
        pet = Pet("Scout", EXAMPLE.body, "Adult", 0, 525, (1,) * 5,
                  EXAMPLE.caps, EXAMPLE.talents[:2], "Locked")
        lib.pets = [pet]
        p.tabs["Collection"].click()
        self.assertTrue(lib.isVisible())
        self.assertTrue(lib.legend.isVisible())
        self.assertFalse(any("import" in b.text().lower() for b in lib.findChildren(QPushButton)))
        row = lib.view.widget().findChild(QPushButton, "petTile")
        self.assertTrue(row.findChild(Portrait).placeholder)
        self.assertEqual([d.color for d in row.findChildren(Dot)], ["success"] * 2 + ["track"] * 3)
        self.assertIn("Rank 1", row.accessibleName())
        row.click()
        self.assertFalse(lib.legend.isVisible())
        lib.primary.click()
        self.assertTrue(lib.guide)
        self.assertEqual(lib.review, pet)
        self.assertEqual(lib.goal, EXAMPLE)
        lines = [label.text() for label in lib.view.widget().findChildren(QLabel) if label.text()]
        self.assertEqual(len(lines), 2)
        self.assertIn("Scout", lines[0])
        self.assertIn("kiosk", lines[1])
        self.assertFalse(lib.note.isVisible())
        lib.primary.click()
        self.assertFalse(lib.guide)
        self.assertEqual(lib.selected, pet)
        self.assertTrue(w.back.isVisible())
        w.back.click()
        self.assertTrue(w.back.isVisible())
        self.assertEqual(w.bot, "pets")
        self.assertIsNone(lib.selected)
        self.assertIsNone(lib.worker)
        self.start_process.assert_not_called()

    def test_pet_header_back_and_escape_restore_the_gallery_position(self):
        from src.pet_builds import EXAMPLE
        from src.pet_collection import Pet
        w = self.window
        w.select("Pets")
        lib = w.pets.library
        lib.pets = [Pet(f"Scout {i}", EXAMPLE.body, "Adult", 0, 525, (1,) * 5,
                        EXAMPLE.caps, EXAMPLE.talents[:2], "Locked") for i in range(18)]
        w.pets.switch("Collection")
        self.app.processEvents()
        bar = lib.view.verticalScrollBar()
        bar.setValue(360)
        for go_back in (w.back.click, w.escape_panel):
            self.assertTrue(w.back.isVisible())
            lib.view.widget().findChildren(QPushButton, "petTile")[9].click()
            self.assertTrue(w.back.isVisible())
            self.assertTrue(w.escape.isEnabled())
            self.assertEqual(bar.value(), 0)
            go_back()
            self.app.processEvents()
            self.assertIsNone(lib.selected)
            self.assertEqual(bar.value(), 360)
            self.assertTrue(w.escape.isEnabled())
        w.escape_panel()
        self.assertEqual(w.bot, "home")

    def test_pet_scan_saves_only_the_portrait_and_shows_talent_dots(self):
        from base64 import b64encode
        from dataclasses import asdict
        from types import SimpleNamespace
        import cv2
        import numpy as np
        from src.launcher_collection import Dot, Portrait
        from src.pet_builds import EXAMPLE
        from src.pet_collection import Pet, portrait_path
        from src.utils.pet_scan import portrait_png

        self.window.select("Pets")
        panel = self.window.pets
        panel.switch("Collection")
        lib = panel.library
        pet = Pet("Scout", EXAMPLE.body, "Adult", 0, 525, (1,) * 5,
                  EXAMPLE.caps, ("Fire-Giver", "Fire-Boon"), "Locked")
        frame = np.zeros((1060, 1200, 3), np.uint8)
        frame[20:266, 43:287] = (100, 75, 60)
        data = portrait_png(SimpleNamespace(image=frame))
        with patch("src.launcher_collection.QProcess") as process:
            worker = process.return_value
            worker.canReadLine.side_effect = [True, True, False]
            worker.readLine.side_effect = [
                json.dumps(dict(pet=asdict(pet), portrait=b64encode(data).decode())).encode(),
                b'{"complete": true}']
            lib.start()
            lib.finished(0)
        saved = cv2.imread(str(portrait_path(lib.path, pet)))
        self.assertTrue((saved == (100, 75, 60)).all())
        tile = lib.view.widget().findChild(QPushButton, "petTile")
        photo = tile.findChild(Portrait)
        self.assertFalse(photo.placeholder)
        self.assertEqual(photo.width(), photo.height())
        self.assertEqual(photo.pixmap().toImage().pixelColor(0, 0).alpha(), 255)
        self.assertEqual([d.color for d in tile.findChildren(Dot)],
                         ["success", "error", "track", "track", "track"])
        self.assertTrue(lib.view.isEnabled())
        self.assertEqual(lib.result["title"], "Scan complete")
        self.assertEqual(self.window.game_monitor.detail.text(), "1 pet saved.")
        self.assertNotIn(b64encode(data).decode(), lib.report.read_text(encoding="utf-8"))

    def test_pet_scan_widget_and_failure_survive_gallery_refresh(self):
        from src.desktop import pets_state
        w = self.window
        w.select("Pets")
        w.pets.switch("Collection")
        lib, monitor = w.pets.library, w.game_monitor
        with patch("src.launcher_collection.QProcess") as process, \
                patch("launcher.QApplication.alert") as alert, \
                patch("src.launcher_monitor.exclude_from_capture", return_value=True):
            worker = process.return_value
            worker.canReadLine.side_effect = [True, False, True, False, False]
            worker.readLine.side_effect = [
                b'{"progress":"Opening Full Talent View"}',
                b'{"error":"The control moved."}']
            lib.start()
            lib.read_output()
            self.assertTrue(monitor.timer.isActive() and monitor.stop_hint.isVisible())
            self.assertTrue(w.isHidden())
            self.assertEqual(monitor.detail.text(), "Opening Full Talent View\n0 verified")
            lib.finished(1)
            alert.assert_called_once_with(w)
            self.assertTrue(w.isVisible() and monitor.notice_timer.isActive())
            self.assertFalse(monitor.timer.isActive() or monitor.stop_hint.isVisible())
            self.assertEqual(monitor.title.text(), "Scan failed")
            w.pets.switch("Guide")
            w.pets.switch("Collection")
            self.assertIn("The control moved.", lib.note.text())
            self.assertEqual(pets_state(w)["scanResult"]["level"], "error")
            events = [json.loads(line) for line in lib.report.read_text(encoding="utf-8").splitlines()]
            self.assertEqual(events[-1]["exit_code"], 1)
            self.assertEqual(events[-2]["message"], "The control moved.")
            lib.start()
            self.assertFalse(monitor.notice_timer.isActive())
            self.assertTrue(monitor.stop_hint.isVisible())
            self.assertIsNone(lib.result)
            w.stop()
            worker.write.assert_called_once_with(b"STOP\n")
            lib.finished(1)
            self.assertEqual(lib.result["title"], "Scan stopped")
            self.assertNotIn("control moved", lib.report.read_text(encoding="utf-8"))
            alert.assert_called_once()

    def test_pet_scan_partial_result_when_capture_exclusion_unavailable(self):
        from dataclasses import asdict
        from src.pet_builds import EXAMPLE
        from src.pet_collection import Pet, load_collection
        pet = Pet("Scout", EXAMPLE.body, "Adult", 0, 525, (1,) * 5,
                  EXAMPLE.caps, EXAMPLE.talents[:2], "Locked")
        w = self.window
        w.select("Pets")
        w.pets.switch("Collection")
        lib, monitor = w.pets.library, w.game_monitor
        with patch("src.launcher_collection.QProcess") as process, \
                patch("launcher.QApplication.alert"), \
                patch("src.launcher_monitor.exclude_from_capture", return_value=False):
            worker = process.return_value
            worker.canReadLine.side_effect = [True, True, False]
            worker.readLine.side_effect = [json.dumps(dict(pet=asdict(pet))).encode(),
                                           b'{"error":"Next pet unreadable."}']
            lib.start()
            self.assertTrue(monitor.isHidden())
            lib.finished(1)
            self.assertTrue(monitor.isVisible())
            self.assertEqual(monitor.title.text(), "Scan incomplete")
            self.assertEqual(monitor.detail.text(), "1 pet saved. Next pet unreadable.")
            self.assertEqual(load_collection(lib.path), [pet])

    def test_pet_scan_conflict_keeps_old_portrait_and_saves_new_pet(self):
        from dataclasses import asdict, replace
        from src.pet_builds import EXAMPLE
        from src.pet_collection import Pet, load_collection, merge_collection, portrait_path, save_portrait
        old = Pet("Scout", EXAMPLE.body, "Adult", 0, 525, (1,) * 5,
                  EXAMPLE.caps, EXAMPLE.talents[:2], "Locked")
        changed = replace(old, caps=(old.caps[0] - 1, *old.caps[1:]))
        new = replace(old, name="Remy")
        w = self.window
        w.select("Pets")
        w.pets.switch("Collection")
        lib = w.pets.library
        merge_collection(lib.path, [old])
        save_portrait(lib.path, old, b"original")
        with patch("src.launcher_collection.QProcess") as process, patch("launcher.QApplication.alert"):
            worker = process.return_value
            worker.canReadLine.side_effect = [True, True, True, False]
            worker.readLine.side_effect = [json.dumps(dict(pet=asdict(changed), portrait="bmV3")).encode(),
                                           json.dumps(dict(pet=asdict(new))).encode(), b'{"complete":true}']
            lib.start()
            lib.finished(0)
            self.assertEqual(lib.result["title"], "Scan incomplete")
            self.assertIn("1 pet saved. Kept saved Scout", lib.result["detail"])
            self.assertEqual(load_collection(lib.path), [old, new])
            self.assertEqual(portrait_path(lib.path, old).read_bytes(), b"original")

    def test_pets_collection_and_guide_rerank_after_goal_change(self):
        from dataclasses import replace
        from src.pet_builds import EXAMPLE
        from src.pet_collection import Pet
        w = self.window
        w.select("Pets")
        p = w.pets
        lib = p.library
        self.addCleanup(p.show_build, EXAMPLE)
        self.addCleanup(p.switch, "Goal")
        scout = Pet("Scout", EXAMPLE.body, "Adult", 0, 525, (1,) * 5,
                    EXAMPLE.caps, EXAMPLE.talents[:2], "Locked")
        ace = replace(scout, name="Ace", talents=("Fire-Boon", "Fire-Giver"))
        lib.pets = [ace, scout]
        for goal, expected in [(EXAMPLE, scout), (replace(EXAMPLE, talents=(
                "Fire-Boon", *EXAMPLE.talents[1:])), ace)]:
            p.switch("Goal")
            p.show_build(goal)
            p.switch("Collection")
            row = lib.view.widget().findChildren(QPushButton, "petTile")[0]
            self.assertTrue(row.accessibleName().startswith(expected.name))
            p.switch("Guide")
            self.assertEqual(lib.review, expected)
            lib.primary.click()
            self.assertEqual(lib.selected, expected)
        self.start_process.assert_not_called()

    def test_pets_icons_and_rounded_popups(self):
        from src.launcher_pets import stat_icon
        from src.pet_builds import RULES
        for effect in {rule.effect for rule in RULES.values()}:
            self.assertFalse(stat_icon(effect).pixmap(22, 22).isNull(), effect)
        w = self.window
        w.select("Pets")
        p = w.pets
        p.switch("Goal")
        self.addCleanup(p.show_build, p.original)
        field = p.choices[0]
        self.assertIs(p.icons[0].parentWidget(), field)
        self.assertEqual(p.icons[0].toolTip(), "Damage")
        field.setEditText("Unknown")
        self.assertTrue(p.icons[0].pixmap().isNull())
        field.setEditText("Armor Piercer")
        self.assertEqual(p.icons[0].toolTip(), "Pierce")
        for theme in ("Dark", "Light"):
            w.change_theme(theme)
            field.showPopup()
            popup = field.view().window()
            self.assertTrue(popup.isVisible())
            self.assertEqual(popup.grab().toImage().pixelColor(0, 0).alpha(), 0)
            field.hidePopup()
            completer = field.completer()
            completer.setCompletionPrefix("dealer")
            completer.complete()
            view = completer.popup()
            self.assertTrue(view.isVisible())
            image = view.grab().toImage()
            self.assertEqual(image.pixelColor(0, 0).alpha(), 0)
            self.assertEqual(image.pixelColor(image.width() // 2, 2).alpha(), 255)
            view.hide()

    def test_pets_local_editor(self):
        from src.launcher_pets import PetPanel
        from src.pet_builds import EXAMPLE, MAX_CAPS
        w = self.window
        w.select("Pets")
        p = w.pets
        self.assertEqual(p.page, "Guide")
        p.switch("Goal")
        self.addCleanup(p.show_build, EXAMPLE)
        self.assertTrue(p.isVisible())
        self.assertFalse(w.action.isVisible())
        w.toggle_run()
        self.start_process.assert_not_called()
        self.assertEqual(p.build(), EXAMPLE)
        self.assertEqual(p.save.text(), "Save goal")
        self.assertTrue(p.open.isVisible())
        self.assertEqual(p.open.text(), EXAMPLE.name)
        self.assertEqual(p.results[0].text(), "+11% damage")
        self.assertFalse(p.path.exists())
        self.assertIn("+25% Fire damage", p.total.toolTip())
        p.caps[0].setValue(220)
        self.assertEqual(p.results[0].text(), "+10% damage · 11% max")
        self.assertEqual(p.results[1].text(), "+7% damage")
        self.assertIn("2 of 6", p.note.text())
        w.select("Trivia")
        self.assertFalse(p.open.isVisible())
        self.assertTrue(w.action.isVisible())
        w.select("Pets")
        self.assertEqual(p.page, "Goal")
        self.assertEqual(p.caps[0].value(), 220)
        p.fill_caps()
        self.assertEqual(p.build().caps, MAX_CAPS)
        p.choices[-1].setEditText("mighty")
        self.assertFalse(p.save.isEnabled())
        p.choices[-1].setEditText("Spell-Defying")
        p.save.click()
        self.assertEqual(w.current_status[0], "Saved locally")
        self.assertTrue(p.open.isVisible())
        self.assertEqual(p.open.text(), p.build().name)
        first = p.build()
        p.new()
        self.assertFalse(p.save.isEnabled())
        p.body.setEditText("Another pet")
        p.name.setText(first.name.lower())
        for box, name in zip(p.choices, first.talents):
            box.setEditText(name)
        self.assertFalse(p.save.isEnabled())
        p.name.setText("Second")
        p.choices[1].setEditText("Incredibly Infallible")
        self.assertIn("Partial", p.note.text())
        p.save.click()
        restored = PetPanel()
        self.addCleanup(restored.deleteLater)
        self.assertEqual(restored.build(), p.build())
        self.assertEqual(restored.builds, [p.build(), first])
        self.assertEqual(restored.build().body, "Another pet")
        self.assertEqual(restored.build().jewel, "")

        def open_first():
            menu = self.app.activePopupWidget()
            menu.setActiveAction(menu.actions()[1])
            QTest.keyClick(menu, Qt.Key_Return)
            menu.close()

        QTimer.singleShot(0, open_first)
        p.open.click()
        self.assertEqual(p.build(), first)
        p.show_build(p.builds[0])
        p.name.setText("Renamed")
        p.save.click()
        self.assertEqual(len(p.builds), 2)
        from PySide6.QtWidgets import QMessageBox
        with patch.object(QMessageBox, "question", return_value=QMessageBox.Yes):
            p.remove.click()
        self.assertEqual(p.build(), first)
        self.assertEqual(p.builds, [first])

    def test_pet_header_switches_goals_across_gallery_detail_and_guide(self):
        from dataclasses import replace
        from PySide6.QtWidgets import QMessageBox
        from src.pet_builds import EXAMPLE
        from src.pet_collection import Pet
        w = self.window
        w.select("Pets")
        panel = w.pets
        lib = panel.library
        other = replace(EXAMPLE, name="Second", talents=("Fire-Boon", *EXAMPLE.talents[1:]))
        panel.builds = [EXAMPLE, other]
        scout = Pet("Scout", EXAMPLE.body, "Adult", 0, 525, (1,) * 5,
                    EXAMPLE.caps, EXAMPLE.talents[:2], "Locked")
        ace = replace(scout, name="Ace", talents=other.talents[:2])
        lib.pets = [scout, ace]

        def pick(index):
            def choose():
                menu = self.app.activePopupWidget()
                menu.setActiveAction(menu.actions()[index])
                QTest.keyClick(menu, Qt.Key_Return)
            QTimer.singleShot(0, choose)
            panel.open.click()

        panel.switch("Collection")
        pick(1)
        self.assertEqual(lib.goal, other)
        tiles = lib.view.widget().findChildren(QPushButton, "petTile")
        self.assertTrue(tiles[0].accessibleName().startswith("Ace"))
        tiles[0].click()
        self.assertTrue(lib.matches.accessibleName().startswith("2 match"))
        pick(0)
        self.assertEqual(lib.selected, ace)
        self.assertTrue(lib.matches.accessibleName().startswith("1 match · 1 off goal"))
        self.assertTrue(w.back.isVisible())
        w.back.click()
        panel.switch("Guide")
        self.assertEqual(lib.review, scout)
        pick(1)
        self.assertEqual(lib.review, ace)
        self.assertEqual(panel.page, "Guide")
        panel.scan_busy(True)
        self.assertFalse(panel.open.isEnabled())
        panel.scan_busy(False)
        pick(-1)
        self.assertEqual(panel.page, "Goal")
        panel.name.setText("In progress")
        with patch.object(QMessageBox, "question", return_value=QMessageBox.Cancel):
            pick(0)
        self.assertEqual(panel.name.text(), "In progress")
        self.assertFalse(panel.path.exists())
        panel.show_build(EXAMPLE)

    def test_pets_storage_failures_and_unsaved_changes(self):
        from src.launcher_pets import PetPanel
        from PySide6.QtWidgets import QMessageBox
        p = self.window.pets
        self.addCleanup(p.show_build, p.original)
        p.name.setText("My draft")
        with patch.object(QMessageBox, "question", return_value=QMessageBox.Cancel):
            p.new()
            self.assertEqual(p.name.text(), "My draft")
            self.assertFalse(self.window.close())
        with patch("src.launcher_pets.save_builds", side_effect=OSError):
            p.save.click()
        self.assertIn("write", p.note.text())
        self.assertFalse(p.builds)
        p.path.write_text("broken", encoding="utf-8")
        restored = PetPanel()
        self.addCleanup(restored.deleteLater)
        self.assertFalse(restored.save.isEnabled())
        self.assertEqual(restored.status[0], "File error")
        self.assertEqual(p.path.read_text(encoding="utf-8"), "broken")

    def test_shadow_surrounds_shell_without_filtering_content(self):
        w = self.window
        for theme in ("Dark", "Light"):
            w.change_theme(theme)
            self.app.processEvents()
            shell = w.shell.geometry()
            self.assertEqual(w.shadow_surface.geometry(), shell)
            self.assertIsNone(w.shell.graphicsEffect())
            image = w.grab().toImage()
            scale = image.devicePixelRatio()
            def sample(offset):
                return image.pixelColor(round((shell.center().x()) * scale),
                                        round((shell.bottom() + offset) * scale))
            rim = sample(-1)
            self.assertEqual(rim.alpha(), 255)
            self.assertGreater(rim.red(), rim.blue() + 50)
            # The title bar is solid. The lower edge includes the star chart.
            header = image.pixelColor(round(shell.center().x() * scale), round((shell.top() + 4) * scale))
            self.assertEqual(header.name(), w.colors["surface"])
            self.assertEqual(sample(-4).alpha(), 255)
            self.assertGreater(sample(2).alpha(), sample(9).alpha())
            self.assertLess(sample(2).alpha(), 255)

    def test_sidebar_slides_left_and_closes_on_escape(self):
        w = self.window
        area = w.screen().availableGeometry()
        w.move(area.left() + 10, area.top() + 10)
        original = w.geometry()
        shell = w.shell.geometry()
        self.assertTrue(w.sidebar.isHidden())
        self.assertIsInstance(w.heading, QLabel)
        w.bar.menu.click()
        self.assertTrue(w.sidebar.isVisible())
        self.assertTrue(w.sidebar.items["Trivia"].isChecked())
        w.slide.setCurrentTime(w.slide.duration() // 2)
        self.assertEqual(w.geometry(), original)
        self.assertEqual(w.shell.geometry(), shell)
        self.assertFalse(w.sidebar.overlay)
        self.assertGreater(w.sidebar.exposed, 0)
        self.assertLess(w.sidebar.exposed, w.sidebar.WIDTH)
        drawer = w.sidebar.drawer
        self.assertGreater(drawer.x(), w.sidebar.GUTTER)
        self.assertEqual(drawer.y(), w.sidebar.INSET)
        self.assertEqual(drawer.height(), w.shell.height() - 2 * w.sidebar.INSET)
        self.assertEqual(w.sidebar.shade.geometry().right() + 1, w.shell.x())
        w.slide.setCurrentTime(w.slide.duration())
        self.assertEqual(w.geometry(), original)
        self.assertEqual(w.shell.geometry(), shell)
        self.assertEqual(drawer.x(), w.sidebar.GUTTER)
        self.assertEqual(drawer.geometry().right() + 1, w.shell.x())
        self.assertTrue(drawer.graphicsEffect().isEnabled())
        self.app.processEvents()
        QTest.keyClick(w.sidebar.items["Trivia"], Qt.Key_Escape)
        w.slide.setCurrentTime(0)
        self.assertTrue(w.sidebar.isHidden())
        self.assertFalse(w.bar.menu.isChecked())
        self.assertEqual(w.geometry(), original)

    def test_sidebar_reversals_leave_main_window_and_menu_unchanged(self):
        w = self.window
        w.move(w.screen().availableGeometry().topLeft())
        self.app.processEvents()
        original, shell = w.geometry(), w.shell.geometry()
        for theme in ("Dark", "Light"):
            w.change_theme(theme)
            w.setFocus()
            before = w.shell.grab().toImage()
            end = w.slide.duration()
            for tick in (end // 2, end // 4, end, 0, end, 0):
                w.bar.menu.click()
                w.slide.setCurrentTime(tick)
                self.assertEqual(w.geometry(), original)
                self.assertEqual(w.shell.geometry(), shell)
                self.assertEqual(w.shell.grab().toImage(), before)
            self.assertTrue(w.sidebar.isHidden())

    def test_sidebar_at_screen_edge_and_during_settings(self):
        w = self.window
        area = w.screen().availableGeometry()
        w.move(area.left() + 12 - w.sidebar.WIDTH, area.top() + 10)
        original = w.geometry()
        w.bar.menu.click()
        w.bar.menu.click()
        self.assertTrue(w.sidebar.isHidden())
        w.bar.menu.click()
        w.slide.setCurrentTime(w.slide.duration())
        self.assertEqual(w.geometry(), original)
        self.assertTrue(w.sidebar.overlay)
        self.assertEqual(w.sidebar.x(), w.shell.x())
        self.assertGreaterEqual(w.sidebar.y(), w.bar.height())
        self.assertTrue(w.sidebar.scrim.isVisible())
        w.sidebar.scrim.click()
        w.slide.setCurrentTime(0)
        self.assertTrue(w.sidebar.isHidden())
        w.bar.menu.click()
        w.slide.setCurrentTime(w.slide.duration())
        w.sidebar.items["Pets"].click()
        w.slide.setCurrentTime(0)
        self.assertEqual(w.heading.text(), "Pets")
        self.assertTrue(w.pets.isVisible())
        self.assertEqual(w.x(), original.x())
        self.assertEqual(w.width(), original.width())
        w.bar.menu.click()
        w.slide.setCurrentTime(w.slide.duration() // 2)
        with patch("src.account.account_name", return_value=None):
            w.bar.settings.click()
        self.assertTrue(w.sidebar.isHidden())
        self.assertFalse(w.bar.menu.isEnabled())
        self.assertEqual(w.width(), original.width())
        w.toggle_settings()
        self.assertTrue(w.bar.menu.isEnabled())
        self.assertTrue(w.pets.isVisible())
        self.start_process.assert_not_called()

    def test_sidebar_and_game_mode(self):
        w = self.window
        self.assertFalse(w.mode.isVisible())
        self.assertTrue(w.progress.isVisible())
        self.assertFalse(hasattr(w, "delay"))

        w.bar.menu.click()
        w.slide.setCurrentTime(w.slide.duration())
        self.app.processEvents()
        QTest.keyClick(w.sidebar.items["Trivia"], Qt.Key_Down)
        QTest.keyClick(w.sidebar.items["Gardening"], Qt.Key_Down)
        self.assertTrue(w.sidebar.items["Farming"].hasFocus())
        QTest.keyClick(w.sidebar.items["Farming"], Qt.Key_Return)
        w.slide.setCurrentTime(0)
        self.assertTrue(w.sidebar.isHidden())
        self.assertTrue(w.sidebar.items["Farming"].isChecked())
        self.assertEqual(w.bot, "farming")
        self.assertEqual(w.mode.label.text(), "Already in game")
        self.assertTrue(w.mode.isVisible())
        self.assertFalse(w.progress.isVisible())
        w.mode.set_value("Full workflow")
        w.mode.changed.emit("Full workflow")
        self.assertEqual(w.settings["farming"], "Full workflow")
        self.save_settings.assert_called_once()
        w.action.click()
        self.assertFalse(w.bar.menu.isEnabled())
        w.action.click()
        self.process.stdin.write.assert_called_once_with("STOP\n")
        self.process.poll.return_value = 1
        w.output.put(None)
        w.poll()
        self.assertTrue(w.bar.menu.isEnabled())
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
                self.assertEqual(panel.title.text(), "PvE" if bot == "Farming" else bot)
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
            self.assertTrue(w.game_monitor.isHidden())
            self.assertFalse(w.game_monitor.notice_timer.isActive())

    @patch("src.launcher_monitor.exclude_from_capture", return_value=True)
    def test_failed_run_keeps_specific_reason_on_widget_and_activity(self, exclude):
        w = self.window
        w.select("Gardening")
        w.action.click()
        w.output.put("[W101:ERROR:movement_automation:93] Failed to navigate to garden: "
                     "No stable match on both sides of the deck. Stopped in place.")
        w.output.put("[W101:ERROR:bot_framework:180] Custom module failed with private data")
        w.output.put(None)
        self.process.poll.return_value = 1
        w.poll()
        panel = w.game_monitor
        self.assertTrue(panel.isVisible())
        self.assertTrue(panel.stop_hint.isHidden())
        self.assertFalse(panel.timer.isActive())
        self.assertTrue(panel.notice_timer.isActive())
        self.assertEqual(panel.notice_timer.interval(), 10000)
        self.assertEqual(panel.title.text(), "Gardening failed")
        self.assertIn("verify the garden deck", panel.detail.text())
        self.assertIn("Stopped before checking plants", panel.detail.text())
        self.assertEqual(panel.detail.text(), w.description.text())
        report = json.loads(w.log.history[-1])
        self.assertEqual(report["level"], "error")
        self.assertIn("exit 1", report["detail"])
        self.assertIn(panel.detail.text(), report["detail"])
        self.assertNotIn("private data", report["detail"])
        self.process.poll.return_value = None
        w.action.click()
        self.assertFalse(panel.notice_timer.isActive())
        self.assertTrue(panel.timer.isActive())
        self.assertTrue(panel.stop_hint.isVisible())
        w.output.put(None)
        self.process.poll.return_value = 3
        w.poll()
        self.assertIn("code 3", panel.detail.text())
        self.assertNotIn("deck", panel.detail.text())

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

    def test_debug_tools_keep_gardening_idle_and_restore_the_view(self):
        from src.garden_status import PlantReading
        w = self.window
        self.assertTrue(w.debug_button.isHidden())
        with patch("launcher.time.time", return_value=1000) as clock:
            self.plants.return_value = [
                PlantReading(1000, "Young", progress=15, needs=("None currently",), pests="None currently")]
            w.select("Gardening")
            w.auto_switch.click()
            due = w.schedule.due
            w.debug_button.click()
            self.assertTrue(w.debug.isVisible())
            self.assertFalse(w.action.isVisible())
            w.toggle_run()
            clock.return_value = due
            w.check_auto()
            self.assertEqual(w.schedule.blocker, "busy")
            self.assertEqual(w.schedule.due, due)
            self.start_process.assert_not_called()
            w.back.click()
            self.assertTrue(w.action.isVisible())
            self.assertTrue(w.game_timer.isActive())
            w.auto_switch.click()
            w.debug_button.click()
            w.bar.controls["close"].click()
            self.assertFalse(w.isVisible())

    def test_mock_activity_survives_failure_before_first_preview(self):
        w = self.window
        w.select("Gardening")
        w.debug_button.click()
        d = w.debug
        path = self.report.parent / "mock" / "cycle.json"
        with patch.object(d, "last_path", return_value=path), \
                patch("src.launcher_garden_debug.QProcess") as worker, patch.object(d, "monitor"):
            d.start.click()
            process = worker.return_value
            self.assertTrue(d.log.isVisible())
            self.assertFalse(d.log.copy.isEnabled())
            process.canReadLine.side_effect = [True, True, True, False]
            process.readLine.side_effect = [b"raw worker output", b'{"step":"Downpour","detail":"Bed found"}',
                                           b'{"error":"Icon changed"}']
            d.finished(process)
            self.assertTrue(d.log.isVisible())
            self.assertTrue(d.log.copy.isEnabled())
            self.assertEqual(d.title.text(), "Test stopped")
            self.assertTrue(d.review.isHidden())
            self.assertFalse(self.report.exists())
            self.assertFalse(path.exists())
            entries = [json.loads(entry) for entry in d.log.history]
            self.assertEqual([e["title"] for e in entries], ["Starting mock cycle", "Bed found", "Icon changed"])
            self.assertEqual(entries[-1]["level"], "error")
            w.back.click()
            d.log.clear()
            d.cycle.setChecked(False)
            self.assertTrue(w.mock_log.isVisible())
            w.mock_log.click()
            self.assertTrue(d.log.isVisible())
            self.assertIn("Icon changed", d.hint.text())
            self.assertEqual(entries, [json.loads(entry) for entry in d.log.history])
            self.assertEqual(d.log.rows.topLevelItemCount(), 3)
            d.activity.click()
            self.assertTrue(d.instructions.isVisible())
            self.assertEqual(d.title.text(), "Mock gardening run")
            d.cycle.click()
            self.assertTrue(d.activity.isHidden())

    def test_debug_cycle_switch_and_per_spell_results(self):
        w = self.window
        w.select("Gardening")
        w.debug_button.click()
        d = w.debug
        self.assertTrue(d.cycle.isChecked())
        self.assertEqual(d.start.text(), "Start mock cycle")
        self.assertFalse(any("Shift" in label.text() for row in d.rows for label in row))
        reports = [dict(spell=spell, canceled=True, title="Coverage estimate",
                        detail="Test", metrics="Stable") for spell in
                   ["Downpour", "Flute Ensemble", "Gusty Winds"]]
        reports[1]["turn"] = dict(key="D", ms=55, dx=-107, dy=3)
        with patch.object(d, "last_path", return_value=self.report), patch.object(d, "display"):
            d.result(dict(reports=reports, count=3, seconds=17.4, complete=True))
            for i in (0, 1, 2, 0):
                self.assertIn(reports[i]["spell"], d.title.text())
                if i == 1:
                    self.assertIn("D for 55 ms", d.hint.text())
                    self.assertIn("-107 px", d.hint.text())
                self.assertEqual(d.folder, self.report.parent / str(i))
                d.next_spell.click()
            d.cycle.click()
            self.assertTrue(d.next_spell.isHidden())
            self.assertEqual(d.start.text(), "Start aim test")
        self.start_process.assert_not_called()

    def test_elder_check_shows_success_and_explains_why_harvest_stopped(self):
        from src.utils.game_session import GameSession
        w = self.window
        self.detect.return_value = GameSession("client", 44)
        w.select("Gardening")
        w.action.click()
        w.output.put("Garden backpack 100/180 required=69")
        w.output.put("[W101:INFO:gardening_automation:87] Elder preview complete with sufficient backpack space")
        w.output.put(None)
        self.process.poll.return_value = 0
        w.poll()
        self.assertEqual(w.current_status, ("Elder check passed", "success"))
        self.assertIn("Elder harvesting is disabled", w.description.text())
        end = json.loads(w.log.history[-1])
        self.assertEqual(end["level"], "success")
        self.assertEqual(end["detail"], w.description.text())

    def test_elder_route_reports_prompt_coverage_without_reporting_a_harvest(self):
        from src.utils.game_session import GameSession
        w = self.window
        self.detect.return_value = GameSession("client", 44)
        w.select("Gardening")
        for hits, level in ((8, "success"), (7, "warning")):
            self.process.poll.return_value = None
            w.action.click()
            w.output.put(f"[W101:INFO:gardening_automation:84] Elder walk complete prompts={hits} stops=8")
            w.output.put(None)
            self.process.poll.return_value = 0
            w.poll()
            self.assertEqual(w.current_status, (f"Elder prompt at {hits}/8 stops", level))
            self.assertIn("No X presses", w.description.text())

    def test_inspection_shows_verified_counts_and_planting_disabled(self):
        from src.utils.game_session import GameSession
        w = self.window
        self.detect.return_value = GameSession("client", 44)
        w.select("Gardening")
        w.action.click()
        w.output.put("Garden inspection empty=True seeds=69 target=69 energy=261 cost=138")
        w.output.put(None)
        self.process.poll.return_value = 0
        w.poll()
        self.assertEqual(w.current_status, ("Plot looks empty · 69/69 seeds", "success"))
        self.assertIn("261 energy available, 138 needed", w.description.text())
        self.assertIn("Planting is disabled", w.description.text())

    @patch("src.launcher_monitor.exclude_from_capture", return_value=True)
    def test_single_planting_displays_confirmed_result_or_warning(self, exclude):
        from src.utils.game_session import GameSession
        w = self.window
        self.detect.return_value = GameSession("client", 44)
        w.select("Gardening")
        for result, level, detail in (("verified items=156/250 seeds=68", "success", "68 seeds left"),
                                      ("placement unconfirmed items=155/250 seeds=69 expected=156/250 remaining=68",
                                       "warning", "69 seeds, house items 155/250")):
            self.process.poll.return_value = None
            w.action.click()
            w.output.put("First seed check empty=True seeds=69 target=69 energy=261 cost=138")
            w.output.put("First seed placement clicked")
            w.output.put("First seed " + result)
            w.output.put(None)
            self.process.poll.return_value = 0
            w.poll()
            self.assertEqual(w.current_status[1], level)
            self.assertIn(detail, w.description.text())
            panel = w.game_monitor
            self.assertTrue(panel.isVisible())
            self.assertTrue(panel.notice_timer.isActive())
            self.assertEqual(panel.title.text(), "Gardening succeeded" if level == "success" else "Gardening warning")
            self.assertIn(detail, panel.detail.text())
            self.assertIn("Plant All" if level == "success" else "Check the soil", panel.detail.text())
            self.assertEqual(panel.notice_timer.interval(), 6000 if level == "success" else 10000)
            panel.notice_timer.timeout.emit()
            self.assertTrue(panel.isHidden())
            self.assertIn(detail, json.loads(w.log.history[-1])["detail"])

    def test_plant_all_replaces_mature_timer_with_observed_seedling(self):
        from src.garden_status import PlantReading, growth_estimate
        from src.utils.game_session import GameSession
        self.detect.return_value = GameSession("client", 44)
        w = self.window
        old = PlantReading(100, "Mature", progress=92)
        self.plants.return_value = [old]
        w.select("Gardening")
        w.action.click()
        fresh = PlantReading(125, "Seedling", progress=0, likes=("This house",))
        self.plants.return_value = [fresh, old]
        for line in ("Plant All verified items=224/250 planted=68", "Garden scan waiting",
                     "Garden scan saved", "Plant All seedling timer updated", None):
            w.output.put(line)
        self.process.poll.return_value = 0
        w.poll()
        self.assertEqual(w.current_status, ("Plant All · Seedling", "success"))
        self.assertEqual(w.garden.stage.text(), "Seedling")
        self.assertEqual(w.garden.records, [fresh, old])
        self.assertEqual(w.garden.deadline, 125 + growth_estimate(fresh).hours * 3600)
        self.assertEqual(w.garden.elder_deadline, 125 + growth_estimate(fresh).elder_hours * 3600)
        self.assertIn("Growth timer updated", w.description.text())

    def test_closing_warning_survives_saved_plant_all_status(self):
        from src.utils.game_session import GameSession
        self.detect.return_value = GameSession("client", 44)
        w = self.window
        w.select("Gardening")
        w.action.click()
        for line in ("Plant All verified items=224/250 planted=68", "Garden scan saved",
                     "Garden menu close unconfirmed (RuntimeError)", "Plant All seedling timer updated", None):
            w.output.put(line)
        self.process.poll.return_value = 0
        w.poll()
        self.assertEqual(w.current_status, ("Plant All · Seedling", "warning"))
        self.assertIn("Growth timer updated", w.description.text())
        self.assertIn("Wizard101 was left open", w.description.text())
        self.assertFalse(w.garden.scan_missed)

    def test_failed_seedling_scan_reports_verified_fill_and_warning(self):
        from src.utils.game_session import GameSession
        self.detect.return_value = GameSession("client", 44)
        w = self.window
        w.select("Gardening")
        w.action.click()
        for line in ("Plant All verified items=224/250 planted=68", "Garden scan seedling", None):
            w.output.put(line)
        self.process.poll.return_value = 0
        w.poll()
        self.assertEqual(w.current_status, ("Plant All · 68 more planted", "warning"))
        self.assertIn("Previous reading kept", w.description.text())
        self.assertTrue(w.garden.scan_missed)

    def test_elder_cycle_completes_with_fresh_seedling_after_intermediate_steps(self):
        import time
        from src.garden_status import PlantReading
        from src.utils.game_session import GameSession
        w = self.window
        self.detect.return_value = GameSession("client", 44)
        w.select("Gardening")
        w.action.click()
        self.plants.return_value = [PlantReading(time.time(), "Seedling", progress=0,
                                                needs=("None currently",), pests="None currently")]
        for line in ("Elder harvest completed presses=69", "First seed verified items=156/250 seeds=68",
                     "Plant All verified items=224/250 planted=68", "Elder replant verified",
                     "Garden scan saved", None):
            w.output.put(line)
        self.process.poll.return_value = 0
        w.poll()
        self.assertIsNone(w.garden_review)
        self.assertEqual(w.current_status, ("Completed", "success"))
        self.assertEqual(w.garden.stage.text(), "Seedling")
        self.assertIsNotNone(w.garden.deadline)

    def test_harvest_only_ends_with_attempt_count_and_replant_paused(self):
        from src.utils.game_session import GameSession
        w = self.window
        self.detect.return_value = GameSession("client", 44)
        w.select("Gardening")
        w.action.click()
        w.output.put("Elder harvest stop 0: 14 X presses")
        w.output.put("Elder harvest pass ended presses=65")
        w.output.put(None)
        self.process.poll.return_value = 0
        w.poll()
        self.assertEqual(w.current_status, ("Elder pass · 65 X presses", "info"))
        self.assertIn("Stopped before replanting", w.description.text())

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
            self.assertEqual(g.check_at, now.return_value + 86400)
            now.return_value = g.check_at
            g.tick()
            self.assertEqual(g.next_check.text(), "Now · Check Mature plants")
            self.assertEqual(g.elder_remaining.text(), "3d 12:00:00")
            g.load([PlantReading(now.return_value, "Mature", progress=95,
                                 needs=("None currently",), pests="None currently")])
            self.assertAlmostEqual(g.check_at, now.return_value + 11.3 * 3600)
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
            self.assertTrue(w.quit_row.isHidden())
            w.auto_switch.click()
            self.assertFalse(w.quit_row.isHidden())
            self.assertFalse(w.quit_switch.isChecked())
            w.quit_switch.click()
            self.assertTrue(GardenAuto(folder).quit_after_auto)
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
            self.assertEqual(self.start_process.call_args.args[0][-4:],
                             ["--type", "gardening", "--garden-auto", "--garden-quit"])
            self.assertIsNone(GardenAuto(folder).due)
            self.assertFalse(w.auto_timer.isActive())
            clock.return_value += 65
            fresh = replace(sample, observed_at=clock.return_value, stage="Mature", progress=1)
            self.plants.return_value = [fresh]
            w.output.put("Garden scan saved")
            w.output.put("[W101:SAVE_EXIT] 42")
            w.output.put(None)
            self.process.poll.return_value = 0
            with patch.object(w, "_start_save_exit") as start:
                w.poll()
                start.assert_called_once_with("gardening", GameSession("client", 42))
                self.assertEqual(GardenAuto(folder).due, next_visit(fresh))
                # An exit failure must not undo the visit or repeat any gardening.
                w.exit_source = "gardening"
                w.process = Mock(saved=False, error="Couldn’t verify energy")
                w.exit_finished()
                start.assert_called_once()
            self.assertEqual(GardenAuto(folder).due, next_visit(fresh))
            self.assertTrue(w.auto_timer.isActive())
            w.auto_switch.click()
            self.assertFalse(GardenAuto(folder).enabled)
            self.assertTrue(w.quit_row.isHidden())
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
            self.assertTrue(w.garden.missed.isVisible())
            self.assertTrue(w.garden.last_scan.isVisible())
            self.assertEqual(w.current_status, ("Action needed", "warning"))
            self.assertFalse(w.auto_timer.isActive())
            w.auto_switch.click()
            self.assertTrue(w.garden.missed.isHidden())
            self.assertEqual(w.current_status, ("Ready", "success"))

    def test_missed_run_from_older_launcher_and_manual_recovery(self):
        from datetime import datetime
        from src.garden_auto import GardenAuto
        from src.garden_status import PlantReading
        folder = self.report.parent / "old-schedule"
        folder.mkdir()
        (folder / "schedule.json").write_text(json.dumps(
            dict(enabled=True, due=None, observed=None, state="expired")))
        w, g = self.window, self.window.garden
        w.schedule = GardenAuto(folder)
        start = datetime(2026, 12, 13, 17).timestamp()
        with patch("launcher.time.time", return_value=start+16*3600) as clock:
            self.plants.return_value = [PlantReading(start, "Young", progress=50,
                                       needs=("None currently",), pests="None currently")]
            w.select("Gardening")
            w.show_auto()
            self.assertEqual(g.missed.when.text(), "Today, 8:00 AM")
            self.assertIn(w.action.text(), g.missed.accessibleName())
            self.assertTrue(g.growth.isVisible())
            self.assertEqual(g.growth.width(), g.growth.height())
            self.assertTrue(g.growth.motion.state() == QAbstractAnimation.Running)
            g.growth.motion.setCurrentTime(g.growth.motion.duration())
            self.assertEqual(g.growth.percent, 16.28)
            self.assertEqual(g.note.text(), "paused until visit")
            clock.return_value += 24*3600
            w.refresh_game()
            self.assertEqual(g.missed.when.text(), "Yesterday, 8:00 AM")
            w.select("Trivia")
            self.assertFalse(g.missed.isVisible())
            w.select("Gardening")
            self.assertTrue(g.missed.isVisible())
            w.check_auto()
            self.start_process.assert_not_called()
            w.action.click()
            self.start_process.assert_called_once()
            self.assertTrue(g.missed.isHidden())
            self.assertTrue(g.last_scan.isHidden())
            self.assertNotIn("--garden-auto", self.start_process.call_args.args[0])
            self.process.poll.return_value = 0
            w.output.put(None)
            w.poll()

    @patch("src.launcher_monitor.exclude_from_capture", return_value=True)
    def test_trivia_monitor_tracks_only_finished_quizzes(self, exclude):
        w = self.window
        original = w.pos()
        w.action.click()
        self.start_process.assert_called_once()
        panel = w.game_monitor
        self.assertTrue(w.isHidden())
        self.assertTrue(panel.isVisible())
        self.assertTrue(panel.meters.isVisible())
        self.assertFalse(w.isMinimized())
        for flag in (Qt.WindowTransparentForInput, Qt.WindowStaysOnTopHint, Qt.WindowDoesNotAcceptFocus):
            self.assertTrue(panel.windowFlags() & flag)
        for line in ("Loaded 10 trivia quizzes", "Opening quiz 1 of 10",
                     "Reading trivia question 12", "Starting reward claiming process"):
            w.output.put(line)
        w.poll()
        p = w.progress
        self.assertEqual((p.total, p.completed, p.quiz, p.question), (10, 0, 1, 12))
        self.assertEqual(panel.meters.session, "0 of 10 complete")
        w.output.put("Reward flow completed")
        w.output.put("Reward flow completed")
        w.output.put("Opening quiz 2 of 10")
        w.poll()
        self.assertEqual((p.completed, p.quiz, p.question), (1, 2, 0))
        w.output.put("Reading trivia question 4")
        w.poll()
        self.assertEqual(p.caption, "Question 4 of 12")
        self.assertEqual(panel.meters.quiz, "Quiz 2 of 10")
        self.assertEqual(panel.meters.question, "Question 4 of 12")
        self.assertEqual(panel.meters.session, "1 of 10 complete")
        w.log.clear()
        w.stop()
        self.process.poll.return_value = 1
        w.output.put(None)
        w.poll()
        self.assertEqual(w.pos(), original)
        self.assertTrue(w.isVisible())
        self.assertTrue(panel.isHidden())
        self.assertFalse(w.windowFlags() & Qt.WindowStaysOnTopHint)
        self.assertFalse(w.windowFlags() & Qt.WindowDoesNotAcceptFocus)
        self.assertEqual((p.completed, p.quiz, p.question), (1, 2, 4))
        w.action.click()
        self.assertEqual((p.completed, p.quiz, p.question), (0, 0, 0))
        w.output.put(None)
        w.poll()

    def test_trivia_meter_colors_follow_submissions_and_confirmed_rewards(self):
        from src.launcher_activity import parse_event
        from src.launcher_theme import DARK, LIGHT
        w = self.window
        p, meters = w.progress, w.game_monitor.meters
        meters.resize(306, 82)

        def send(line):
            p.consume(parse_event(line))
            p.motion.setCurrentTime(p.motion.duration())
            meters.refresh()

        def check_row(y, count, expected):
            image = meters.grab().toImage()
            scale = image.devicePixelRatio()
            step = (meters.width() + 3) / count
            actual = [image.pixelColor(int(((i+.5)*step-1.5)*scale), int(y*scale)).name()
                      for i in range(len(expected))]
            self.assertEqual(actual, [p.colors[key] for key in expected])

        for colors in (DARK, LIGHT):
            p.colors = colors
            p.reset(10, 1)
            send("Opening quiz 2 of 10")
            check_row(70, 10, ["success", "active", "track"])
            check_row(29, 12, ["track"] * 12)
            send("Reading trivia question 4")
            check_row(29, 12, ["success"] * 3 + ["active", "track"])
            send("Trivia selection: scans=2 scan_ms=8 ready_ms=50")
            check_row(29, 12, ["success"] * 4 + ["track"])
            send("Reading trivia question 12")
            check_row(29, 12, ["success"] * 11 + ["active"])
            send("Trivia selection: scans=1 scan_ms=8 ready_ms=8")
            check_row(29, 12, ["success"] * 12)
            check_row(70, 10, ["success", "active", "track"])
            self.assertEqual(meters.question, "12 of 12 answered")
            send("Reward flow completed")
            check_row(70, 10, ["success", "success", "track"])
            send("Opening quiz 3 of 10")
            send("Reading trivia question 8")
            send("Submitted resumed trivia results after 8 questions")
            self.assertEqual(meters.question, "12 of 12 answered")
            self.assertEqual(p.completed, 2)
            send("Reward flow completed")
            self.assertEqual(p.completed, 3)

    def test_settings_preserve_size_and_back_returns_to_previous_bot(self):
        w = self.window
        w.select("Farming")
        self.assertFalse(w.bar.settings.icon().isNull())
        self.assertEqual(w.bar.settings.text(), "")
        self.assertEqual(w.colors["primary"], "#ffffff")
        self.assertEqual(w.colors["ink"], "#000000")
        with patch("src.account.account_name", return_value=None):
            geometry = w.geometry()
            w.bar.settings.click()
            self.app.processEvents()
            self.assertEqual(w.geometry(), geometry)
            self.assertTrue(w.bar.settings.isHidden())
            self.assertEqual(w.bar.controls["close"].accessibleName(), "Close launcher")
            w.account.username.setText("private-user")
            w.account.password.setText("private-value")
            w.account.theme.set_value("Light")
            w.account.theme.changed.emit("Light")
            self.save_settings.assert_called_once()
            self.assertNotIn("private", str(self.save_settings.call_args))
            self.assertEqual(w.settings["theme"], "Light")
            self.assertEqual(w.colors["primary"], "#000000")
            self.assertEqual(w.colors["ink"], "#ffffff")
            self.assertEqual(w.geometry(), geometry)
            w.account.back.click()
            self.assertTrue(w.isVisible())
            self.assertTrue(w.bar.settings.isVisible())
            self.assertEqual(w.bot, "farming")
            self.assertFalse(w.account.password.text())
            w.bar.settings.click()
            self.app.processEvents()
            QTest.keyClick(w, Qt.Key_Escape)
            self.assertTrue(w.home.isVisible())

    @patch("src.account.account_name", return_value=None)
    def test_quick_sell_settings_search_save_cancel_and_restore(self, account_name):
        from src.quick_sell_settings import DEFAULT_KEEP, load_keep, seed_catalog
        panel = self.window.account
        editor = panel.editor
        editor.folder = self.report.parent
        self.window.bar.settings.click()
        panel.edit_keep.click()
        self.app.processEvents()
        self.assertEqual(editor.choices.keys(), seed_catalog() | set(DEFAULT_KEEP))
        self.assertEqual(editor.selected(), set(DEFAULT_KEEP))
        self.assertFalse(editor.choices["Couch Potatoes"].isEnabled())
        editor.search.setText("pEas")
        self.assertEqual({n for n, b in editor.choices.items() if not b.isHidden()},
                         {"Evil Snow Peas", "Evil Magma Peas"})
        editor.choices["Evil Snow Peas"].click()
        editor.choices["Evil Magma Peas"].click()
        self.assertIn("Evil Magma Peas", editor.notice.text())
        editor.kept.click()
        self.assertTrue(editor.choices["Evil Magma Peas"].isHidden())
        self.assertFalse(editor.choices["Evil Snow Peas"].isHidden())
        editor.save.click()
        expected = {"Couch Potatoes", "Evil Snow Peas", "Pink Dandelion"}
        self.assertEqual(load_keep(editor.folder), expected)
        self.assertIn("Evil Snow Peas", panel.keep_summary.text())
        panel.edit_keep.click()
        editor.defaults.click()
        self.assertEqual(editor.selected(), set(DEFAULT_KEEP))
        panel.back.click()
        self.assertTrue(editor.isHidden())
        panel.edit_keep.click()
        self.assertEqual(editor.selected(), expected)
        editor.defaults.click()
        editor.save.click()
        self.assertEqual(load_keep(editor.folder), set(DEFAULT_KEEP))

    @patch("src.account.account_name", return_value=None)
    def test_quick_sell_invalid_file_requires_explicit_repair(self, account_name):
        from src.quick_sell_settings import FILENAME, load_keep
        panel = self.window.account
        editor = panel.editor
        editor.folder = self.report.parent
        path = editor.folder / FILENAME
        for data in ("{", "[]", '{"keepSeeds":[]}', '{"keepSeeds":["Couch Potatoes","unknown"]}'):
            path.write_text(data)
            with self.assertRaises(ValueError):
                load_keep(editor.folder)
        self.window.bar.settings.click()
        self.assertIn("paused", panel.keep_summary.text())
        panel.edit_keep.click()
        self.assertIn("unreadable", editor.notice.text())
        with patch("src.launcher_quick_sell.save_keep", side_effect=OSError()):
            editor.save.click()
        self.assertTrue(editor.isVisible())
        self.assertEqual(path.read_text(), data)
        editor.save.click()
        self.assertEqual(load_keep(editor.folder), editor.selected())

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
            self.assertFalse(w.isVisible())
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

    @patch("launcher.QProcess.startDetached", return_value=(True, 123))
    def test_ctrl_r_reloads_the_current_section_in_place(self, launch):
        import launcher
        w = self.window
        w.select("Farming")
        w.move(105, 97)
        w.activateWindow()
        self.app.processEvents()
        args = [str(launcher.ROOT / "launcher.py"), "--reload", "Farming", str(w.x()), str(w.y())]
        QTest.keyClick(w, Qt.Key_R, Qt.ControlModifier)
        launch.assert_called_once_with(launcher.sys.executable, args, str(launcher.ROOT))
        self.assertFalse(w.isVisible())
        self.assertFalse(w.reload_key.autoRepeat())
        self.start_process.assert_not_called()

    @patch("launcher.QProcess.startDetached", return_value=(False, 0))
    def test_reload_does_not_interrupt_workers_or_discard_unsaved_edits(self, launch):
        w = self.window
        w.process = self.process
        w.reload_launcher()
        self.process.stdin.write.assert_not_called()
        w.process = None
        w.debug.worker = Mock()
        w.reload_launcher()
        w.debug.worker = None
        with patch("src.account_settings.account.account_name", return_value=None):
            w.toggle_settings()
        w.account.password.setText("unsaved")
        w.reload_launcher()
        self.assertEqual(w.account.password.text(), "unsaved")
        w.toggle_settings()
        with patch.object(w.pets, "can_discard", return_value=False):
            w.reload_launcher()
        launch.assert_not_called()
        w.reload_launcher()
        launch.assert_called_once()
        self.assertTrue(w.isVisible())
        self.assertFalse(w.reloading)

    @patch("src.launcher_monitor.exclude_from_capture", return_value=True)
    def test_single_trivia_action_checks_rewards_during_cooldown(self, exclude):
        from src.trivia_history import Recent
        w = self.window
        w.select("Trivia")
        self.assertEqual(w.action.text(), "Run Trivia")
        self.assertTrue(w.action.isVisible())
        buttons = [b.text() for b in w.findChildren(QPushButton)]
        self.assertNotIn("Offline replay", buttons)
        self.assertNotIn("Run practice", buttons)
        self.read_history.return_value = Recent(2, frozenset({"one", "two"}), 2000000000, 943)
        w.select("Trivia")
        self.assertTrue(w.countdown.isVisible())
        self.assertTrue(w.action.isVisible())
        self.assertEqual(w.action.text(), "Run Trivia")
        self.assertFalse(w.action.geometry().intersects(w.countdown.geometry()))
        self.assertEqual(w.run_timer.display, "15:43")
        w.action.click()
        self.assertIn("--retry-completed", self.start_process.call_args.args[0])
        self.assertTrue(w.countdown.isHidden())
        self.assertEqual(w.progress.completed, 0)
        self.assertEqual(w.run_timer.base, 0)
        w.output.put("Trivia site says come back tomorrow")
        self.process.poll.return_value = 0
        w.output.put(None)
        w.poll()
        self.assertIn("No reward available", w.status.text())
        self.assertEqual(w.run_timer.display, "15:43")
        self.assertTrue(w.countdown.isVisible())
        self.assertEqual(w.progress.completed, 2)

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
            self.assertTrue(w.action.isVisible())
            self.assertEqual(w.action.text(), "Run Trivia")
            self.assertTrue(w.countdown.isVisible())
            self.assertIn("01:01:01", w.countdown.text())
            self.assertEqual(w.progress.completed, 2)
            self.start_process.assert_called_once()
            self.assertNotIn("--retry-completed", self.start_process.call_args.args[0])
            w.select("Farming")
            self.assertTrue(w.countdown.isHidden())
            self.assertTrue(w.action.isVisible())
            self.assertEqual(w.action.text(), "Launch PvE")
            w.select("Trivia")
            clock.return_value += 1
            w.update_reset()
            self.assertIn("01:01:00", w.countdown.text())
            self.read_history.return_value = Recent(2)
            clock.return_value += 3660
            w.update_reset()
            self.assertTrue(w.action.isVisible())
            self.assertEqual(w.action.text(), "Run Trivia")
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

    def test_restore_prompt_pause_identifies_the_prompt(self):
        from src.launcher_activity import parse_event
        w = self.window
        w.action.click()
        with patch("launcher.QApplication.alert"):
            w.trivia_event(parse_event("Waiting for Chrome Restore pages"))
            self.assertTrue(w.waiting_on_chrome)
            self.assertIn("Restore pages", w.game_monitor.detail.text())
            w.trivia_event(parse_event("Original Chrome window is back"))
            self.assertFalse(w.waiting_on_chrome)
        self.assertEqual(parse_event("Dismissed Chrome Restore pages").code, "login.restore_closed")
        self.process.poll.return_value = 0
        w.output.put(None)
        w.poll()

    @patch("src.launcher_monitor.exclude_from_capture", return_value=True)
    def test_missing_session_markers_show_which_check_is_pending(self, exclude):
        w = self.window
        w.action.click()
        w.output.put("Clicked first Login")
        w.output.put("Trivia session check (account_missing)")
        w.poll()
        self.assertTrue(w.game_monitor.isVisible())
        self.assertIn("account name", w.game_monitor.detail.text())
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

    @patch("src.launcher_monitor.exclude_from_capture", return_value=True)
    def test_reward_review_keeps_timer_running_until_worker_confirms(self, exclude):
        w = self.window
        w.action.click()
        for line in ("Opening quiz 1 of 10", "Clicked second reward button", REWARD_PROMPT + " 1"):
            w.output.put(line)
        w.poll()
        self.assertTrue(w.run_timer.tick.isActive())
        self.assertEqual(w.progress.completed, 0)
        self.assertTrue(w.confirm.isVisible())
        self.assertTrue(w.game_monitor.isHidden())
        self.assertIn("CAPTCHA", w.hint.text())
        self.assertEqual(w.confirm.text(), "Reward collected")
        self.process.stdin.write.assert_not_called()
        w.output.put("Reward flow completed")
        w.output.put("Opening quiz 2 of 10")
        w.poll()
        self.assertTrue(w.confirm.isHidden())
        self.assertTrue(w.game_monitor.isVisible())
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

    @patch("src.launcher_monitor.exclude_from_capture", return_value=True)
    def test_question_progress_is_compact_and_expandable(self, exclude):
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
