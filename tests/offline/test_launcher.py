"""Launcher tests that never start a real bot, load .env or touch the desktop."""
from pathlib import Path
from queue import Empty, Queue
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from src.launcher import bot_command, load_settings, save_settings, start_process
from src.launcher_control import LOGIN_PROMPT, REWARD_PROMPT
from src.launcher_activity import parse_event


class LauncherTests(unittest.TestCase):
    def test_trivia_login_recovery_reports_only_known_focus_reasons(self):
        retry = parse_event("Rechecking trivia login fields after keyboard_focus_missing")
        self.assertEqual(retry.code, "login.retry")
        prefix = "Automatic sign-in stopped: stage=image_username_focus category="
        for code, message in (("chrome_not_foreground", "window lost focus"),
                              ("keyboard_focus_missing", "keyboard input"),
                              ("form_changed", "fields changed"),
                              ("control_unavailable", "stopped reporting")):
            event = parse_event(prefix + code)
            self.assertIn("username field", event.title)
            self.assertIn(message, event.detail)
        self.assertEqual(parse_event(prefix + "private_data").detail, "")

    def test_activity_summarizes_selection_failures_without_raw_text(self):
        warning = parse_event("[W101:WARNING:trivia_automation:642] Answer selection spans multiple lines at option fourth")
        self.assertEqual(warning.level, "warning")
        self.assertIn("fourth", warning.detail)
        self.assertEqual(warning.source, "trivia_automation.py:642")
        self.assertIsNone(parse_event("First answer text: private content"))
        failure = parse_event("Custom module Trivia Automation failed: Answer option not found; nothing submitted")
        self.assertEqual(failure.code, "quiz.option")
        self.assertIn("Nothing submitted", failure.detail)

    def test_trivia_skips_game_startup(self):
        with patch.object(sys, "executable", "some path/pythonw.exe"):
            args = bot_command("trivia")
        self.assertEqual(Path(args[0]).name, "python.exe")
        self.assertEqual(args[1:], ["-u", "main.py", "--desktop", "--type",
                                    "trivia", "--custom-only"])
        self.assertNotIn("--manual-login", bot_command("trivia", "Manual"))
        with self.assertRaises(ValueError):
            bot_command("trivia", "practice")

    def test_game_modes(self):
        garden = bot_command("gardening")
        self.assertEqual(garden[1:], ["-u", "main.py", "--desktop", "--type", "gardening"])
        for stale in ("Full workflow", "Already in game", "Game startup only"):
            self.assertEqual(bot_command("gardening", stale), garden)
        base = bot_command("farming", "Full workflow")
        self.assertEqual(base[-2:], ["--type", "farming"])
        self.assertEqual(bot_command("farming", "Already in game"), base)
        self.assertEqual(bot_command("farming", "Game startup only"), base + ["--core-only"])

    def test_launcher_delegates_focus_only_to_the_game_worker(self):
        with patch("src.launcher.subprocess.Popen") as spawn, patch("src.launcher.threading.Thread"), \
                patch("src.launcher.sys.platform", "win32"), patch("ctypes.windll", create=True) as dll:
            spawn.return_value.pid = 83
            start_process(bot_command("trivia"), Queue())
            dll.user32.AllowSetForegroundWindow.assert_not_called()
            start_process(bot_command("questing"), Queue())
            dll.user32.AllowSetForegroundWindow.assert_called_once_with(83)

    def test_only_known_settings_persist(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp, "data", "prefs.json")
            default = load_settings(path)
            prefs = dict(default, farming="Already in game", theme="Light")
            path.parent.mkdir()
            path.write_text('{"gardening":"Game startup only"}')
            self.assertEqual(load_settings(path), default)
            self.assertNotIn("gardening", default)
            save_settings(dict(prefs, trivia="Manual", delay="5 seconds", unrelated="ignored",
                               username="private", password="private"), path)
            self.assertEqual(load_settings(path), prefs)
            self.assertNotIn("unrelated", path.read_text())
            self.assertNotIn("private", path.read_text())
            path.write_text('{"delay": -10, "trivia": "Manual", "farming": []}')
            self.assertEqual(load_settings(path), default)
            path.write_text("invalid")
            self.assertEqual(load_settings(path), default)

    def test_late_reward_confirmation_cannot_apply_to_next_quiz(self):
        script = """
from src.launcher_control import DesktopControl
control = DesktopControl()
control.start()
print(control.confirm_reward(lambda: True))
print(control.confirm_reward(lambda: False))
try:
    control.confirm_reward(lambda: False)
except KeyboardInterrupt:
    print('stopped')
"""
        lines = Queue()
        with start_process([sys.executable, "-u", "-c", script], lines) as process:
            try:
                self.assertEqual(lines.get(timeout=5), REWARD_PROMPT + " 1")
                self.assertEqual(lines.get(timeout=5), "screen")
                self.assertEqual(lines.get(timeout=5), REWARD_PROMPT + " 2")
                process.stdin.write("READY\nCOLLECTED 1\n")
                process.stdin.flush()
                with self.assertRaises(Empty):
                    lines.get(timeout=0.7)
                process.stdin.write("COLLECTED 2\n")
                process.stdin.flush()
                self.assertEqual(lines.get(timeout=5), "manual")
                self.assertEqual(lines.get(timeout=5), REWARD_PROMPT + " 3")
                process.stdin.write("STOP\n")
                process.stdin.flush()
                self.assertEqual(lines.get(timeout=5), "stopped")
                self.assertEqual(process.wait(timeout=5), 0)
            finally:
                if process.poll() is None:
                    process.kill()

    def test_control_channel(self):
        script = """
from src.launcher_control import DesktopControl
control = DesktopControl()
control.start()
try:
    if control.confirm_login():
        print("confirmed")
except KeyboardInterrupt:
    print("interrupted")
"""
        for reply, expected in [("READY", "confirmed"), ("STOP", "interrupted"),
                                (None, "interrupted")]:
            with self.subTest(reply=reply):
                lines = Queue()
                process = start_process([sys.executable, "-u", "-c", script], lines)
                try:
                    self.assertEqual(lines.get(timeout=5), LOGIN_PROMPT)
                    if reply:
                        process.stdin.write(reply + "\n")
                        process.stdin.flush()
                    else:
                        process.stdin.close()
                    self.assertEqual(lines.get(timeout=5), expected)
                    self.assertEqual(process.wait(timeout=5), 0)
                    self.assertIsNone(lines.get(timeout=5))
                finally:
                    process.stdin.close()
                    if process.poll() is None:
                        process.kill()
                        process.wait(timeout=5)
