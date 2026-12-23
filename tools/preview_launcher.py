"""Render the real Qt components with synthetic data, without desktop interaction."""
import argparse
from datetime import datetime, timedelta
import os
import time
from pathlib import Path
import tempfile
from unittest.mock import patch

from PySide6.QtCore import Qt
from PySide6.QtGui import QFontDatabase
from PySide6.QtWidgets import QApplication

from launcher import SECTIONS, Launcher
from src.launcher import default_settings
from src.launcher_activity import Event, parse_event
from src.trivia_history import Recent
from src.trivia_stats import Attempt
from src.garden_status import PlantReading
from src.pet_builds import EXAMPLE
from src.pet_collection import Pet
from src.utils.game_session import GameSession


def render(app, directory, bot, theme):
    prefs = dict(default_settings(), theme=theme)
    with patch("launcher.load_settings", return_value=prefs), \
            patch("src.launcher_pets.load_builds", return_value=[]), \
            patch("src.launcher_collection.load_collection", return_value=[]), \
            patch("launcher.detect_game", return_value=GameSession("closed")) as session, \
            patch("launcher.readings", return_value=[]) as observations, \
            patch("launcher.launcher_recent", return_value=Recent()) as history, \
            patch("src.launcher_dashboard.load_attempts", return_value=([], "")) as attempts, \
            patch("launcher.save_settings"), patch("src.account.account_name", return_value=None), \
            patch("launcher.start_process", side_effect=AssertionError("No bot in preview")):
        window = Launcher()
        window.setAttribute(Qt.WA_DontShowOnScreen)
        window.move(window.screen().availableGeometry().topLeft())
        if bot == "Home":
            window.pets.builds = [EXAMPLE]
            history.return_value = Recent(10, frozenset(map(str, range(10))),
                                          time.time() + 16*3600, 726)
            observations.return_value = [PlantReading(time.time(), "Mature", progress=95,
                                         needs=("None currently",), pests="None currently")]
            samples = [Attempt(datetime.now() - timedelta(days=i), 726 + 12*i, count, 0,
                               "Completed" if count == 10 else "Stopped", "Example run.")
                       for i, count in enumerate((10, 8, 10, 6, 10, 10, 4))]
            attempts.return_value = (samples, "")
        window.select(bot)
        window.show()

        def capture(view):
            app.processEvents()
            target = directory / f"{bot.lower()}-{theme.lower()}-{view}.png"
            bounds = window.shell.geometry()
            if window.sidebar.isVisible() and not window.sidebar.overlay:
                bounds.adjust(-window.sidebar.exposed, 0, 0, 0)
            if not window.grab(bounds).save(str(target)):
                raise OSError(f"Failed to render {target}")
            print(target)

        try:
            if bot == "Home":
                app.processEvents()
                for tile in window.dashboard.rows.values():
                    if tile.meter:
                        tile.meter.motion.setCurrentTime(tile.meter.motion.duration())
            capture("home")
            window.bar.menu.click()
            window.slide.setCurrentTime(window.slide.duration() // 2)
            capture("navigation-opening")
            window.slide.setCurrentTime(window.slide.duration())
            capture("navigation")
            window.move(window.x() - window.sidebar.WIDTH, window.y())
            capture("navigation-edge")
            window.reset_sidebar()
            window.move(window.screen().availableGeometry().topLeft())
            if bot == "Home":
                window.dashboard.rows["Trivia"].click()
                window.history_button.click()
                capture("trivia-history")
                return
            if bot == "Pets":
                window.pets.switch("Goal")
                window.pets.caps[0].setValue(220)
                capture("below-max")
                window.pets.show_build(window.pets.original)
                library = window.pets.library
                library.pets = [Pet("Scout", EXAMPLE.body, "Adult", 0, 525, (1,) * 5,
                                    EXAMPLE.caps, EXAMPLE.talents[:2], "Locked")]
                window.pets.switch("Collection")
                capture("collection")
                library.detail(library.pets[0])
                capture("detail")
                window.pets.switch("Guide")
                capture("guide")
                return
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
            window.account.back.click()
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
    parser.add_argument("--bot", choices=SECTIONS, default="Trivia")
    parser.add_argument("--theme", choices=["Dark", "Light", "Both"], default="Both")
    parser.add_argument("--output", type=Path, default=Path(tempfile.gettempdir(), "w101-preview"))
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    app = QApplication([])
    if app.platformName() == "offscreen" and "WINDIR" in os.environ:
        for font in ("segoeui.ttf", "seguisb.ttf", "segoeuib.ttf"):
            QFontDatabase.addApplicationFont(str(Path(os.environ["WINDIR"], "Fonts", font)))
    app.setStyle("Fusion")
    for theme in ("Dark", "Light") if args.theme == "Both" else (args.theme,):
        render(app, args.output, args.bot, theme)


if __name__ == "__main__":
    main()
