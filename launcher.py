"""Windows desktop launcher. Open with Launch W101.bat or python launcher.py."""
import ctypes
import math
import os
from queue import Empty, Queue
import sys
import time

from PySide6.QtCore import QLockFile, Qt, QTimer
from PySide6.QtGui import QIcon, QShortcut
from PySide6.QtWidgets import (QApplication, QFrame, QHBoxLayout,
                               QLabel, QVBoxLayout, QWidget)

from src.account_settings import AccountSettings
from src.launcher import (OPTIONS, ROOT, bot_command, load_settings, save_settings,
                          start_process)
from src.launcher_control import CAPTCHA_PROMPT, LOGIN_PROMPT, REWARD_PROMPT
from src.launcher_activity import Event, parse_event
from src.launcher_feed import ActivityPanel
from src.launcher_garden import GardenPanel
from src.launcher_monitor import GameMonitor
from src.garden_auto import GardenAuto, desktop_blocker, local_folder, local_time, next_visit
from src.garden_status import readings
from src.launcher_progress import RunTimer, TriviaProgress
from src.launcher_theme import colors_for, stylesheet
from src.launcher_widgets import AutoSwitch, Selector, TitleBar, button, pixmap
from src.trivia_history import Recent, launcher_recent
from src.utils.game_session import detect_game

TITLE = "W101 Bot Launcher"
BOTS = {"Trivia": "Answer quizzes in Chrome.",
        "Gardening": "Tend, harvest and replant crops.",
        "Farming": "Repeat battles until stopped."}
HELP = {
    "Full workflow": "Open the game, sign in and run the bot.",
    "Already in game": "Keep the game window in front.",
    "Game startup only": "Open the game and sign in without running bot tasks.",
}
GARDEN_STATUS = {
    "closed": "Wizard101 is closed. It will open automatically.",
    "launcher": "Wizard101 launcher open. Sign-in will resume there.",
    "client": "Wizard101 is open. Using the current session.",
    "multiple": "Multiple windows detected. Keep one game open.",
    "unknown": "Couldn’t check whether Wizard101 is open.",
}


def restyle(widget, key, value):
    widget.setProperty(key, value)
    widget.style().unpolish(widget)
    widget.style().polish(widget)
    widget.update()


class Launcher(QWidget):
    def __init__(self, schedule=None):
        super().__init__(None, Qt.Window | Qt.FramelessWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setWindowTitle(TITLE)
        self.setWindowIcon(QIcon(str(ROOT / "assets/launcher.ico")))
        self.settings = load_settings()
        self.colors = colors_for(self.settings["theme"])
        self.process = None
        self.waiting_on_chrome = False
        self.reward_request = None
        self.stopping = self.closing = False
        self.pinned = False
        self.scan_warning = ""
        self.schedule = schedule or GardenAuto()
        self.auto_timer = QTimer(self, interval=5000)
        self.auto_timer.timeout.connect(self.check_auto)
        self.recent = Recent()
        self.reset_timer = QTimer(self, interval=1000)
        self.reset_timer.timeout.connect(self.update_reset)
        self.game_timer = QTimer(self, interval=3000)
        self.game_timer.timeout.connect(self.refresh_game)
        self.monitor = QTimer(self, interval=60)
        self.monitor.timeout.connect(self.poll)
        self.game_monitor = GameMonitor()
        if sys.platform == "win32":
            self.hotkey = QTimer(self, interval=30)
            self.hotkey.timeout.connect(self.watch_stop_key)
        else:
            QShortcut("F8", self, activated=self.stop)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        self.shell = QFrame(objectName="shell")
        outer.addWidget(self.shell)
        layout = QVBoxLayout(self.shell)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        self.bar = TitleBar(self)
        layout.addWidget(self.bar)
        self.account = AccountSettings(self.settings["theme"], self.change_theme)
        self.escape = QShortcut("Escape", self, activated=self.toggle_settings)
        self.escape.setEnabled(False)
        self.account.hide()
        layout.addWidget(self.account)
        self.home = QWidget()
        layout.addWidget(self.home)
        content = QVBoxLayout(self.home)
        content.setContentsMargins(24, 17, 24, 20)
        content.setSpacing(0)

        header = QHBoxLayout()
        self.selector = Selector("Switch bot", BOTS, heading=True)
        self.selector.changed.connect(self.select)
        header.addWidget(self.selector)
        header.addStretch()
        self.status = QLabel(objectName="status")
        header.addWidget(self.status)
        content.addLayout(header)
        self.description = QLabel(objectName="muted")
        content.addWidget(self.description)
        content.addSpacing(20)

        self.progress = TriviaProgress()
        content.addWidget(self.progress)
        self.run_timer = RunTimer()
        content.addWidget(self.run_timer)
        self.garden = GardenPanel()
        content.addWidget(self.garden)
        self.auto_row = QWidget()
        auto_row = QHBoxLayout(self.auto_row)
        auto_row.setContentsMargins(0, 7, 0, 6)
        auto_row.addWidget(QLabel("Auto-run", objectName="plantCaption"))
        auto_row.addStretch()
        self.auto_note = QLabel(objectName="muted")
        auto_row.addWidget(self.auto_note)
        self.auto_switch = AutoSwitch()
        self.auto_switch.clicked.connect(self.toggle_auto)
        auto_row.addWidget(self.auto_switch)
        content.addWidget(self.auto_row)
        self.mode = Selector("Run mode", OPTIONS["farming"])
        self.mode.changed.connect(self.change)
        content.addWidget(self.mode)
        self.hint = QLabel(objectName="muted", wordWrap=True)
        content.addSpacing(8)
        content.addWidget(self.hint)
        content.addSpacing(15)

        actions = QHBoxLayout()
        actions.setSpacing(8)
        self.activity = button("activity", " Activity", self.toggle_log)
        actions.addWidget(self.activity)
        actions.addStretch()
        self.confirm = button("confirm", "I’m signed in", self.ready)
        self.confirm.hide()
        self.action = button("launch", "", self.toggle_run)
        self.countdown = QLabel(objectName="countdown")
        self.countdown.setFixedHeight(36)
        self.countdown.hide()
        actions.addWidget(self.countdown)
        for control in (self.confirm, self.action):
            control.setFixedHeight(36)
            actions.addWidget(control)
        content.addLayout(actions)
        self.log = ActivityPanel()
        content.addWidget(self.log)
        self.garden.resized.connect(self.fit_window)
        self.select("Gardening" if self.schedule.enabled else "Trivia")
        self.show_auto()
        self.log.hide()
        self.apply_theme()
        QApplication.styleHints().colorSchemeChanged.connect(self.system_theme_changed)
        self.setFocus()

    def dismiss(self):
        if self.account.isHidden():
            self.close()
        else:
            self.toggle_settings()

    def system_theme_changed(self):
        if self.settings["theme"] == "System":
            self.apply_theme()

    def change_theme(self, theme):
        self.settings["theme"] = theme
        self.apply_theme()
        try:
            save_settings(self.settings)
        except OSError:
            self.account.message("Couldn’t save the theme preference.", "error")

    def apply_theme(self):
        self.colors = colors_for(self.settings["theme"])
        self.setStyleSheet(stylesheet(self.colors))
        self.selector.set_value(self.bot.title())
        self.bar.recolor(self.colors)
        for selector in self.findChildren(Selector):
            selector.recolor(self.colors)
        self.log.recolor(self.colors)
        self.garden.recolor(self.colors)
        for widget in (self.progress, self.run_timer):
            widget.colors = self.colors
            widget.update()
        if self.account.notice.text():
            self.account.message(self.account.notice.text(), self.account.notice_color)
        self.status_text(*self.current_status)
        self.set_log(not self.log.isHidden())

    def toggle_settings(self):
        if self.process:
            return
        opening = self.account.isHidden()
        if opening:
            self.account.refresh()
        else:
            self.account.reset()
        self.home.setVisible(not opening)
        self.account.setVisible(opening)
        if not opening and self.bot == "trivia":
            self.status_text("Ready")
            self.description.setText(BOTS["Trivia"])
            self.refresh_history()
        self.bar.editing(opening)
        self.escape.setEnabled(opening)
        self.setFocus()
        self.fit_window()

    def select(self, name, *, preserve_run=False):
        self.bot = name.lower()
        self.selector.set_value(name)
        self.description.setText(BOTS[name])
        trivia = self.bot == "trivia"
        self.progress.setVisible(trivia)
        self.game_timer.stop()
        self.mode.setVisible(self.bot == "farming")
        self.garden.setVisible(self.bot == "gardening")
        self.auto_row.setVisible(self.bot == "gardening")
        self.hint.setVisible(not trivia)
        if not trivia:
            self.run_timer.show_total(0)
        if self.bot == "gardening":
            self.refresh_game()
            self.game_timer.start()
        elif self.bot == "farming":
            self.mode.set_value(self.settings[self.bot])
            self.hint.setText(HELP[self.settings[self.bot]])
        self.hint.setFixedHeight(20)
        self.action.setText(f"Launch {name}")
        self.status_text("Ready")
        self.reset_timer.stop()
        self.countdown.hide()
        self.action.show()
        if trivia:
            self.refresh_history(preserve_run)
        self.fit_window()

    def refresh_game(self):
        if self.bot == "gardening" and not self.process and not self.home.isHidden():
            state = detect_game().kind
            self.hint.setText(GARDEN_STATUS[state])
            records = readings()
            if records != self.garden.records:
                self.garden.load(records)
                if records and self.scan_warning:
                    self.scan_warning = ""
                    self.description.setText(BOTS["Gardening"])
                    self.status_text("Ready")

    def show_auto(self):
        plan = self.schedule
        self.auto_switch.setChecked(plan.enabled)
        messages = {
            "off": "Off", "armed": "On · Keep launcher open", "running": "Running",
            "needs_scan": "Paused · Run once for a fresh scan",
            "paused": "Paused · Check Activity and run manually",
            "storage": "Couldn’t save schedule", "expired": "Missed check · Run manually",
            "locked": "Waiting for Windows to unlock", "active": "Waiting for 1 minute idle",
            "busy": "Waiting for launcher", "multiple": "Waiting for one game window",
            "unknown": "Waiting for game detection",
        }
        self.auto_note.setText("Can’t save diagnostics" if plan.log_failed
                               else messages[plan.blocker or plan.reason])
        if plan.due and not self.auto_timer.isActive():
            self.auto_timer.start()
        elif not plan.due:
            self.auto_timer.stop()

    def toggle_auto(self, enabled):
        records = readings() if enabled and not self.garden.scan_missed else []
        self.schedule.set_plan(enabled, records[0] if records else None)
        self.show_auto()

    def check_auto(self):
        plan = self.schedule
        now = time.time()
        if not plan.due:
            return
        if now < plan.due:
            plan.pending(now)
            return
        if now - plan.due > 900:
            plan.set_plan(True, reason="expired")
            self.show_auto()
            return
        records = readings()
        reading = records[0] if records else None
        if not reading or reading.observed_at != plan.observed or next_visit(reading) != plan.due:
            plan.set_plan(True, reading)
            self.show_auto()
            return
        blocker = "busy" if self.process or self.closing or not self.account.isHidden() else desktop_blocker()
        if not blocker:
            state = detect_game().kind
            if state in ("multiple", "unknown"):
                blocker = state
        if blocker:
            if blocker != plan.blocker:
                plan.blocker = blocker
                plan.record("auto.wait", reason=blocker)
                self.show_auto()
            return
        self.select("Gardening")
        self.toggle_run(automatic=True)

    def refresh_history(self, preserve_run=False):
        self.reset_timer.stop()
        try:
            self.recent = launcher_recent()
        except Exception:
            # Storage/provider errors must never expose account data in Activity.
            self.recent = Recent()
            self.log.add(Event("warning", "Couldn’t load local quiz progress", "quiz.storage"))
        recent = self.recent
        count = len(recent.completed)
        if not preserve_run or count:
            self.run_timer.show_total(recent.elapsed_seconds)
        if recent.full or not preserve_run:
            self.progress.reset(recent.total, count, recent.next_change if recent.full else None)
        self.action.setVisible(not recent.full)
        self.countdown.setVisible(recent.full)
        self.action.setText("Resume Trivia" if count else "Launch Trivia")
        if recent.full:
            self.status_text("Completed")
        if recent.next_change is not None:
            self.reset_timer.start()
            if recent.full:
                self.show_remaining(max(0, math.ceil(recent.next_change - time.time())))

    def update_reset(self):
        if self.process or self.bot != "trivia" or self.recent.next_change is None:
            return
        remaining = math.ceil(self.recent.next_change - time.time())
        if remaining <= 0:
            self.status_text("Ready")
            self.refresh_history()
            self.fit_window()
        elif self.recent.full:
            self.show_remaining(remaining)

    def show_remaining(self, remaining):
        hours, seconds = divmod(remaining, 3600)
        minutes, seconds = divmod(seconds, 60)
        self.countdown.setText(f"Next run in  {hours:02}:{minutes:02}:{seconds:02}")

    def change(self, mode):
        self.settings[self.bot] = mode
        self.hint.setText(HELP[mode])
        try:
            save_settings(self.settings)
        except OSError:
            self.log.add(Event("warning", "Couldn’t save preferences", "settings.write"))
            self.set_log(True)

    def status_text(self, text, color="success"):
        self.current_status = text, color
        self.status.setText(f'<span style="color:{self.colors[color]}">●</span> &nbsp;{text}')

    def toggle_log(self):
        self.set_log(self.log.isHidden())

    def set_log(self, visible):
        self.log.setVisible(visible)
        self.activity.setIcon(QIcon(pixmap("up" if visible else "down", self.colors["muted"], 15)))
        self.activity.setAccessibleName("Hide activity" if visible else "Show activity")
        self.fit_window()

    def fit_window(self):
        panel = self.account if self.home.isHidden() else self.home
        panel.layout().activate()
        panel.updateGeometry()
        self.shell.layout().activate()
        width = 466
        if self.pinned and self.log.isHidden() and self.confirm.isHidden():
            width = min(400, max(344, self.screen().availableGeometry().width() // 4))
        self.setFixedSize(width, self.shell.sizeHint().height())
        if self.isVisible():
            area = self.screen().availableGeometry()
            if self.geometry().right() > area.right():
                self.move(area.right() - self.width() + 1, self.y())
            if self.geometry().bottom() > area.bottom():
                self.move(self.x(), max(area.top(), area.bottom() - self.height()))

    def pin_monitor(self, enabled):
        """Keep progress visible without taking keyboard focus from the target app."""
        if self.pinned == enabled:
            return
        area = self.screen().availableGeometry()
        if enabled:
            self.saved_position = self.pos()
        self.pinned = enabled
        flags = Qt.WindowStaysOnTopHint | Qt.WindowDoesNotAcceptFocus
        self.setWindowFlag(flags, enabled)
        self.setAttribute(Qt.WA_ShowWithoutActivating, enabled)
        self.fit_window()
        if enabled:
            self.move(area.right() - self.width() - 11, area.top() + 12)
        else:
            self.move(self.saved_position)
        self.show()

    def toggle_run(self, *, automatic=False):
        if self.process:
            if not automatic:
                self.stop()
            return
        if self.bot == "trivia":
            self.refresh_history()
            if self.recent.full:
                return
            self.reset_timer.stop()
        self.scan_warning = ""
        if self.bot == "gardening":
            can_start = self.schedule.begin(automatic)
            self.show_auto()
            if not can_start:
                self.schedule.end("Storage unavailable", None)
                self.show_auto()
                return
            self.schedule.record("game.detect", state=detect_game().kind)
        self.lock(True)
        self.action.setText("Stop   F8")
        self.log.start_run()
        self.game_timer.stop()
        mode = self.settings["farming"] if self.bot == "farming" else None
        self.log.add(Event("info", f"Starting {self.bot.title()}", "run.start",
                           detail="Scheduled check" if automatic else mode or "Manual launch"))
        if self.bot == "trivia":
            self.description.setText("Starting Chrome…")
            self.run_timer.start()
            self.pin_monitor(True)
        else:
            if self.bot == "gardening":
                self.description.setText("Checking plants and tending your garden…")
                self.garden.show_index(0)
            # The main translucent shell cannot be excluded from captures on
            # all Windows versions. Use a non-interactive native surface.
            visible = self.game_monitor.present(self.bot, self.colors, self.screen())
            self.hide()
            if not visible:
                self.log.add(Event("warning", "Status panel hidden to keep screenshots clear", "monitor.hidden"))
        self.output = Queue()
        self.exited_at = None
        self.eof = False
        try:
            command = bot_command(self.bot, mode)
            if automatic:
                command.append("--garden-auto")
            self.process = start_process(command, self.output,
                                         trivia_started=self.run_timer.started)
        except OSError as exc:
            self.log.add(Event("error", "Couldn’t start Python", "process.start",
                               detail=f"System error {exc.errno}"))
            self.finish("Launch failed", "error")
            return
        self.status_text("Running")
        self.monitor.start()

    def lock(self, busy):
        for widget in (self.selector, self.mode, self.bar.settings, self.auto_switch):
            widget.setDisabled(busy)
        restyle(self.action, "busy", busy)
        if sys.platform == "win32":
            if busy:
                self.hotkey.start()
            else:
                self.hotkey.stop()

    def trivia_event(self, event):
        self.progress.consume(event)
        if self.stopping:
            return
        if event.code == "login.focus_wait":
            self.waiting_on_chrome = True
            self.status_text("Waiting for Chrome", "warning")
            self.description.setText("Bring the original trivia window to the front.")
            QApplication.alert(self)
        elif event.code in ("login.focus_back", "login.finish", "login.verified",
                             "reward.returned", "quiz.open"):
            self.reward_request = None
            self.waiting_on_chrome = False
            self.confirm.hide()
            self.hint.hide()
            self.status_text("Running")
            self.description.setText(event.title)
            self.fit_window()
        elif event.code.startswith("login.check_"):
            self.description.setText("Verifying sign-in…")
            self.hint.setText(event.title)
            self.hint.setFixedHeight(38)
            self.hint.show()
            self.fit_window()
        elif event.code in ("browser.open", "browser.loaded", "login.form", "login.submitted",
                             "quiz.resume", "reward.start", "reward.first", "reward.second"):
            self.description.setText(event.title)
        elif event.code == "quiz.question":
            self.description.setText("Answering questions in Chrome.")

    def poll(self):
        for _ in range(80):
            try:
                line = self.output.get_nowait()
            except Empty:
                break
            if line is None:
                self.eof = True
                break
            if line in (LOGIN_PROMPT, CAPTCHA_PROMPT):
                if not self.stopping:
                    self.ask_login(captcha=line == CAPTCHA_PROMPT)
            elif line.startswith(REWARD_PROMPT + " "):
                request = line[len(REWARD_PROMPT) + 1:]
                if (self.bot == "trivia" and not self.stopping
                        and request.isascii() and request.isdecimal() and len(request) <= 4):
                    self.ask_reward(request)
            elif line:
                event = parse_event(line)
                if self.bot == "gardening":
                    self.schedule.step(event, line)
                if event:
                    self.log.add(event)
                    if self.game_monitor.timer.isActive() and not self.stopping:
                        self.game_monitor.set_step(event.title, event.level)
                    if self.bot == "trivia":
                        self.trivia_event(event)
                    elif self.bot == "gardening" and event.code.startswith("garden.scan"):
                        self.scan_warning = event.title if event.level == "warning" else ""
                        self.description.setText(event.title)
                        if event.code == "garden.scan.saved":
                            self.garden.load(readings())
                        elif self.scan_warning:
                            self.garden.scan_missed = True
                            self.garden.tick()
        code = self.process.poll()
        if code is None:
            if (self.schedule.run and self.schedule.automatic and not self.stopping
                    and time.monotonic() - self.schedule.started > 1200):
                self.schedule.record("run.timeout")
                self.stop()
            return
        # Chrome or the game can inherit the output handle, delaying EOF.
        self.exited_at = self.exited_at or time.monotonic()
        if not self.eof and time.monotonic() - self.exited_at < 0.5:
            return
        self.monitor.stop()
        self.process.stdin.close()
        self.process = None
        if self.stopping:
            self.finish("Stopped", "warning")
        elif code:
            self.finish(f"Failed (exit {code})", "error")
        else:
            self.finish("Completed")

    def reveal(self):
        self.setWindowState(self.windowState() & ~Qt.WindowMinimized)
        self.show()
        self.raise_()
        self.activateWindow()

    def ask_login(self, captcha=False):
        if captcha:
            self.waiting_on_chrome = True
            self.status_text("CAPTCHA", "warning")
            self.hint.setText("Complete the CAPTCHA in Chrome. Leave the tab in front for the next Log in click.")
            self.log.add(Event("warning", "Waiting for you to complete the CAPTCHA", "login.captcha_prompt"))
        else:
            self.status_text("Sign in", "warning")
            self.hint.setText("Check your account in Chrome. Click “I’m signed in” here, then "
                              "focus the trivia tab within 5 seconds.")
            self.confirm.setText("I’m signed in")
            self.log.add(Event("warning", "Waiting for you to sign in", "login.prompt"))
        self.hint.setFixedHeight(38)
        self.hint.show()
        self.confirm.setVisible(not captcha)
        if captcha:
            self.description.setText("Waiting for human verification.")
            QApplication.alert(self)
        else:
            self.reveal()
        self.fit_window()

    def ask_reward(self, request):
        self.reward_request = request
        self.status_text("Check reward", "warning")
        self.description.setText("Waiting for reward confirmation in Chrome.")
        self.hint.setText("Complete any CAPTCHA in Chrome. If you received the reward "
                          "and the launcher is still waiting, click Reward collected.")
        self.hint.setFixedHeight(54)
        self.hint.show()
        self.confirm.setText("Reward collected")
        self.confirm.show()
        self.log.add(Event("warning", "Check your reward in Chrome", "reward.prompt",
                           detail="Waiting for the result screen or your confirmation."))
        self.fit_window()
        QApplication.alert(self)

    def send(self, command):
        try:
            self.process.stdin.write(command + "\n")
            self.process.stdin.flush()
        except OSError:
            self.log.add(Event("error", "Lost contact with the bot", "process.pipe"))
            self.set_log(True)

    def ready(self):
        self.confirm.hide()
        if self.reward_request is not None:
            self.send(f"COLLECTED {self.reward_request}")
            self.reward_request = None
            self.hint.hide()
            self.status_text("Running")
            self.description.setText("Saving quiz progress…")
            self.fit_window()
            return
        self.status_text("Running")
        self.hint.setText("Focus the Chrome trivia tab.")
        self.send("READY")

    def watch_stop_key(self):
        if ctypes.windll.user32.GetAsyncKeyState(0x77) & 0x8000:
            self.stop()

    def stop(self):
        if self.process and not self.stopping:
            self.stopping = True
            self.confirm.hide()
            self.action.setDisabled(True)
            self.status_text("Stopping", "warning")
            if self.game_monitor.timer.isActive():
                self.game_monitor.set_step("Stopping…", "warning")
            self.send("STOP")

    def finish(self, status, color="success"):
        self.game_monitor.dismiss()
        if self.schedule.run:
            records = readings() if not self.scan_warning else []
            self.schedule.end(status, records[0] if records else None)
            self.show_auto()
        if self.run_timer.started is not None:
            self.run_timer.advance()
            self.run_timer.show_total(self.run_timer.elapsed)
        if self.closing:
            self.close()
            return
        self.stopping = False
        self.waiting_on_chrome = False
        self.reward_request = None
        self.confirm.hide()
        self.pin_monitor(False)
        self.lock(False)
        self.action.setEnabled(True)
        self.select(self.bot.title(), preserve_run=True)
        summary = "Run failed" if status.startswith("Failed") else status
        if self.scan_warning and color == "success":
            summary, color = "No plant reading", "warning"
            if not self.garden.records:
                self.garden.empty.setText("No plant details saved yet. The next run will check again.")
                self.fit_window()
        self.status_text(summary, color)
        self.log.add(Event(color, f"{self.bot.title()} · {summary}", "run.end",
                           detail=status if status.startswith("Failed") else ""))
        self.log.recording = False
        self.log.copy.setEnabled(True)
        self.reveal()
        if self.scan_warning and status != "Stopped":
            self.description.setText(self.scan_warning)
        elif color == "error":
            self.description.setText("Open Activity to see what stopped the run.")

    def closeEvent(self, event):
        if self.process:
            event.ignore()
            self.closing = True
            self.stop()
        else:
            self.account.reset()
            event.accept()


def main():
    if sys.platform == "win32":
        from ctypes import wintypes
        user32 = ctypes.windll.user32
        user32.FindWindowW.restype = wintypes.HWND
        existing = user32.FindWindowW(None, TITLE)
        if existing:
            if user32.IsIconic(wintypes.HWND(existing)):
                user32.ShowWindow(wintypes.HWND(existing), 9)
            user32.SetForegroundWindow(wintypes.HWND(existing))
            return
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    folder = local_folder()
    folder.mkdir(parents=True, exist_ok=True)
    lock = QLockFile(str(folder / "launcher.lock"))
    lock.setStaleLockTime(0)
    if not lock.tryLock(0):
        return
    schedule = GardenAuto(folder)
    if "--enable-garden-auto" in sys.argv:
        records = readings()
        schedule.set_plan(True, records[0] if records else None)
    window = Launcher(schedule)
    window.show()
    schedule.record("launcher.open", pid=os.getpid(), state=schedule.reason,
                    due=local_time(schedule.due) if schedule.due else None,
                    timer_active=window.auto_timer.isActive())
    result = app.exec()
    schedule.record("launcher.close", state=schedule.reason)
    lock.unlock()
    sys.exit(result)


if __name__ == "__main__":
    main()
