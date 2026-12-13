"""Launcher tests that never start a real bot, load .env or touch the desktop."""
from pathlib import Path
from queue import Queue
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from src.launcher import bot_command, load_settings, save_settings, start_process
from src.launcher_control import LOGIN_PROMPT
from src.launcher_activity import parse_event


class LauncherTests(unittest.TestCase):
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
            args = bot_command("trivia", "Automatic")
        self.assertEqual(Path(args[0]).name, "python.exe")
        self.assertEqual(args[1:], ["-u", "main.py", "--desktop", "--type",
                                    "trivia", "--custom-only"])
        self.assertEqual(bot_command("trivia", "Manual")[-1], "--manual-login")

    def test_game_modes(self):
        for game in ("gardening", "farming"):
            base = bot_command(game, "Full workflow")
            self.assertEqual(base[-2:], ["--type", game])
            self.assertEqual(bot_command(game, "Already in game"), base + ["--custom-only"])
            self.assertEqual(bot_command(game, "Game startup only"), base + ["--core-only"])

    def test_only_known_settings_persist(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp, "data", "prefs.json")
            default = load_settings(path)
            prefs = dict(default, trivia="Manual", delay="5 seconds", gardening="Already in game", theme="Light")
            save_settings(dict(prefs, unrelated="ignored", username="private", password="private"), path)
            self.assertEqual(load_settings(path), prefs)
            self.assertNotIn("unrelated", path.read_text())
            self.assertNotIn("private", path.read_text())
            path.write_text('{"delay": -10, "trivia": "Manual", "farming": []}')
            self.assertEqual(load_settings(path), dict(default, trivia="Manual"))
            path.write_text("invalid")
            self.assertEqual(load_settings(path), default)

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
