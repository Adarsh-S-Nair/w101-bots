"""Exercise the Qt window with fake bot processes and no real desktop input."""
import importlib.util
import os
import unittest
from unittest.mock import Mock, patch

if importlib.util.find_spec("PySide6"):
    from PySide6.QtCore import Qt, QTimer
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication
    from launcher import Launcher
    from src.launcher_control import LOGIN_PROMPT


@unittest.skipUnless(importlib.util.find_spec("PySide6"), "Install requirements-launcher.txt")
class WindowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with patch.dict(os.environ, QT_QPA_PLATFORM="offscreen"):
            cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        settings = dict(trivia="Manual", gardening="Full workflow",
                        farming="Already in game", delay="3 seconds")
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
        self.assertTrue(w.log.isHidden())
        w.bar.maximize.click()
        self.assertTrue(w.isMaximized())
        self.assertFalse(w.log.isHidden())
        w.bar.maximize.click()
        self.assertFalse(w.isMaximized())
        self.assertTrue(w.log.isHidden())
        w.activity.click()
        self.assertFalse(w.log.isHidden())

    def test_dropdown_and_cancel(self):
        w = self.window

        def choose_last():
            menu = self.app.activePopupWidget()
            QTest.keyClick(menu, Qt.Key_Down)
            QTest.keyClick(menu, Qt.Key_Down)
            QTest.keyClick(menu, Qt.Key_Return)

        QTimer.singleShot(0, choose_last)
        w.selector.click()
        self.assertEqual(w.bot, "farming")
        self.assertEqual(w.mode.label.text(), "Already in game")
        QTimer.singleShot(0, choose_last)
        w.delay.click()
        self.assertEqual(w.settings["delay"], "10 seconds")
        self.save_settings.assert_called_once()
        w.action.click()
        self.assertFalse(w.selector.isEnabled())
        w.action.click()
        self.assertTrue(w.selector.isEnabled())
        self.start_process.assert_not_called()

    def test_login_stop_and_failure(self):
        w = self.window
        w.settings["delay"] = "No delay"
        w.action.click()
        self.assertTrue(w.isMinimized())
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
        w.output.put("Test error")
        w.output.put(None)
        w.poll()
        self.assertIn("Test error", w.log.toPlainText())
        self.assertTrue(w.log.isVisible())
        self.assertIn("Failed", w.status.text())
