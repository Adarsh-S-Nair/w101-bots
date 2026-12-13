"""Render the real Qt components with synthetic data, without desktop interaction."""
import argparse
import time
from pathlib import Path
import tempfile
from unittest.mock import patch

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from launcher import BOTS, Launcher
from src.launcher import default_settings
from src.launcher_activity import Event, parse_event
from src.trivia_history import Recent
from src.garden_status import PlantReading
from src.utils.game_session import GameSession


def render(app, directory, bot, theme):
    prefs = dict(default_settings(), theme=theme)
    with patch("launcher.load_settings", return_value=prefs), \
            patch("launcher.detect_game", return_value=GameSession("closed")) as session, \
            patch("launcher.readings", return_value=[]) as observations, \
            patch("launcher.launcher_recent", return_value=Recent()) as history, \
            patch("launcher.save_settings"), patch("src.account.account_name", return_value=None), \
            patch("launcher.start_process", side_effect=AssertionError("No bot in preview")):
        window = Launcher()
        window.setAttribute(Qt.WA_DontShowOnScreen)
        window.select(bot)
        window.show()

        def capture(view):
            app.processEvents()
            target = directory / f"{bot.lower()}-{theme.lower()}-{view}.png"
            if not window.grab().save(str(target)):
                raise OSError(f"Failed to render {target}")
            print(target)

        try:
            capture("home")
            if bot == "Gardening":
                session.return_value = GameSession("client", 42)
                observations.return_value = [PlantReading(time.time(), "Young", likes=(
                    "Garden Gnomes", "King Parsley", "Litter", "Sandwich Station", "This house"),
                    needs=("None currently",), pests="None currently", progress=6),
                    PlantReading(time.time()-3600, "Seedling", likes=("This house", "Litter"),
                                 dislikes=("Stinkweed",),
                                 needs=("Water", "Music"), pests="Present", progress=68)]
                window.refresh_game()
                window.garden.growth.motion.setCurrentTime(360)
                capture("open")
                window.garden.preferences.click()
                window.garden.expand.setCurrentTime(window.garden.expand.duration() // 2)
                capture("opening")
                window.garden.expand.setCurrentTime(window.garden.expand.duration())
                capture("expanded")
                window.garden.preferences.click()
                window.garden.expand.setCurrentTime(0)
                window.garden.older.click()
                window.garden.growth.motion.setCurrentTime(360)
                capture("needs")
                window.garden.preferences.click()
                window.garden.expand.setCurrentTime(window.garden.expand.duration())
                capture("mixed")
            window.toggle_settings()
            capture("settings")
            window.dismiss()
            if bot == "Trivia":
                window.lock(True)
                if hasattr(window, "hotkey"):
                    window.hotkey.stop()
                window.action.setText("Stop   F8")
                window.status_text("Running")
                window.run_timer.show_total(396)
                window.run_timer.start()
                window.pin_monitor(True)
                window.trivia_event(parse_event("Loaded 10 trivia quizzes"))
                for quiz in range(1, 5):
                    window.trivia_event(parse_event(f"Opening quiz {quiz} of 10"))
                    if quiz < 4:
                        window.trivia_event(parse_event("Reward flow completed"))
                window.trivia_event(parse_event("Reading trivia question 7"))
                window.progress.motion.setCurrentTime(window.progress.motion.duration())
                capture("progress")
                window.trivia_event(parse_event("Reading trivia question 12"))
                window.trivia_event(parse_event("Clicked second reward button"))
                window.ask_reward("1")
                window.progress.motion.setCurrentTime(window.progress.motion.duration())
                capture("reward")
                window.trivia_event(parse_event("Reward flow completed"))
                window.pin_monitor(False)
                window.lock(False)
                history.return_value = Recent(10, frozenset(str(i) for i in range(10)),
                                              time.time() + 21 * 3600 + 43 * 60 + 17, 1018)
                window.select(bot)
                capture("countdown")
                history.return_value = Recent(10, frozenset({"one", "two", "three"}),
                                              time.time() + 3600, 396)
                window.select(bot)
                capture("resume")
            window.log.add(Event("info", "Checking the sign-in form", "login.form"))
            window.log.add(Event("success", "Signed in to Wizard101", "login.verified"))
            if bot == "Trivia":
                window.log.add(parse_event("Opening quiz 3 of 10"))
                window.log.add(parse_event("Reading trivia question 12"))
                window.log.add(parse_event("Starting reward claiming process"))
                window.log.add(parse_event("Reward flow completed"))
            window.set_log(True)
            window.log.animator.motion.setCurrentTime(420)
            capture("activity")
        finally:
            window.close()
            window.deleteLater()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bot", choices=BOTS, default="Trivia")
    parser.add_argument("--theme", choices=["Dark", "Light", "Both"], default="Both")
    parser.add_argument("--output", type=Path, default=Path(tempfile.gettempdir(), "w101-preview"))
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    app = QApplication([])
    app.setStyle("Fusion")
    for theme in ("Dark", "Light") if args.theme == "Both" else (args.theme,):
        render(app, args.output, args.bot, theme)


if __name__ == "__main__":
    main()
