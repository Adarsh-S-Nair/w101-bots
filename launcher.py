"""Windows desktop launcher. Open with Launch W101.bat or python launcher.py."""
import ctypes
from queue import Empty, Queue
import sys
import time

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QIcon, QShortcut
from PySide6.QtWidgets import (QApplication, QFrame, QGridLayout, QHBoxLayout,
                               QLabel, QVBoxLayout, QWidget)

from src.account_settings import AccountSettings
from src.launcher import (OPTIONS, ROOT, bot_command, load_settings, save_settings,
                          start_process)
from src.launcher_control import CAPTCHA_PROMPT, LOGIN_PROMPT
from src.launcher_activity import Event, parse_event
from src.launcher_feed import ActivityPanel
from src.launcher_theme import colors_for, stylesheet
from src.launcher_widgets import Selector, TitleBar, button, pixmap

TITLE = "W101 Bot Launcher"
BOTS = {"Trivia": "Answer quizzes in Chrome.",
        "Gardening": "Tend, harvest and replant crops.",
        "Farming": "Repeat battles until stopped."}
HELP = {
    "Automatic": "Use your saved Wizard101 account.",
    "Manual": "Sign in yourself in Chrome, then confirm here.",
    "Full workflow": "Open the game, sign in and run the bot.",
    "Already in game": "Focus the game window before the countdown ends.",
    "Game startup only": "Open the game and sign in without running bot tasks.",
}


def restyle(widget, key, value):
    widget.setProperty(key, value)
    widget.style().unpolish(widget)
    widget.style().polish(widget)
    widget.update()


class Launcher(QWidget):
    def __init__(self):
        super().__init__(None, Qt.Window | Qt.FramelessWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setWindowTitle(TITLE)
        self.setWindowIcon(QIcon(str(ROOT / "assets/launcher.ico")))
        self.settings = load_settings()
        self.colors = colors_for(self.settings["theme"])
        self.process = None
        self.waiting_on_chrome = False
        self.stopping = self.closing = False
        self.countdown = QTimer(self, interval=1000)
        self.countdown.timeout.connect(self.tick)
        self.monitor = QTimer(self, interval=60)
        self.monitor.timeout.connect(self.poll)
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

        fields = QGridLayout()
        fields.setHorizontalSpacing(14)
        fields.setVerticalSpacing(6)
        self.mode_label = QLabel(objectName="caption")
        self.mode = Selector("Sign-in method", OPTIONS["trivia"])
        self.delay = Selector("Start delay", OPTIONS["delay"])
        self.delay.set_value(self.settings["delay"])
        for i, (caption, field) in enumerate(((self.mode_label, self.mode),
                                               (QLabel("Start delay", objectName="caption"), self.delay))):
            fields.setColumnStretch(i, 1)
            fields.addWidget(caption, 0, i)
            fields.addWidget(field, 1, i)
            field.changed.connect(self.change)
        content.addLayout(fields)
        self.hint = QLabel(objectName="muted", wordWrap=True)
        content.addSpacing(8)
        content.addWidget(self.hint)
        content.addSpacing(19)

        actions = QHBoxLayout()
        actions.setSpacing(8)
        self.activity = button("activity", " Activity", self.toggle_log)
        actions.addWidget(self.activity)
        actions.addStretch()
        self.confirm = button("confirm", "I’m signed in", self.ready)
        self.confirm.hide()
        self.action = button("launch", "", self.toggle_run)
        for control in (self.confirm, self.action):
            control.setFixedHeight(36)
            actions.addWidget(control)
        content.addLayout(actions)
        self.log = ActivityPanel()
        content.addWidget(self.log)
        self.select("Trivia")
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
        if self.account.notice.text():
            self.account.message(self.account.notice.text(), self.account.notice_color)
        self.status_text(*self.current_status)
        self.set_log(not self.log.isHidden())

    def toggle_settings(self):
        if self.process or self.countdown.isActive():
            return
        opening = self.account.isHidden()
        if opening:
            self.account.refresh()
        else:
            self.account.reset()
        self.home.setVisible(not opening)
        self.account.setVisible(opening)
        self.bar.editing(opening)
        self.escape.setEnabled(opening)
        self.setFocus()
        self.fit_window()

    def select(self, name):
        self.bot = name.lower()
        self.selector.set_value(name)
        self.description.setText(BOTS[name])
        label = "Sign-in method" if name == "Trivia" else "Run mode"
        self.mode_label.setText(label)
        self.mode.configure(label, OPTIONS[self.bot])
        self.mode.set_value(self.settings[self.bot])
        self.hint.setText(HELP[self.settings[self.bot]])
        self.hint.setFixedHeight(20)
        self.action.setText(f"Launch {name}")
        self.status_text("Ready")

    def change(self):
        mode = self.mode.label.text()
        self.settings.update({self.bot: mode, "delay": self.delay.label.text()})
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
        self.setFixedSize(466, self.shell.sizeHint().height())
        if self.isVisible():
            area = self.screen().availableGeometry()
            if self.geometry().bottom() > area.bottom():
                self.move(self.x(), max(area.top(), area.bottom() - self.height()))

    def toggle_run(self):
        if self.process or self.countdown.isActive():
            self.stop()
            return
        self.lock(True)
        self.action.setText("Stop   F8")
        self.hint.setText("The bot controls your mouse and keyboard. Press F8 to stop.")
        self.log.start_run()
        self.log.add(Event("info", f"Starting {self.bot.title()}", "run.start",
                           detail=f"{self.settings[self.bot]} · {self.settings['delay']}"))
        delay = self.settings["delay"]
        self.seconds = 0 if delay == "No delay" else int(delay.split()[0])
        self.countdown.start()
        self.tick()

    def lock(self, busy):
        for widget in (self.selector, self.mode, self.delay, self.bar.settings):
            widget.setDisabled(busy)
        restyle(self.action, "busy", busy)
        if sys.platform == "win32":
            if busy:
                self.hotkey.start()
            else:
                self.hotkey.stop()

    def tick(self):
        if self.seconds:
            self.status_text(f"Starting in {self.seconds}s", "warning")
            self.seconds -= 1
            return
        self.countdown.stop()
        self.output = Queue()
        self.exited_at = None
        self.eof = False
        self.showMinimized()
        try:
            self.process = start_process(bot_command(self.bot, self.settings[self.bot]), self.output)
        except OSError as exc:
            self.log.add(Event("error", "Couldn’t start Python", "process.start",
                               detail=f"System error {exc.errno}"))
            self.finish("Launch failed", "error")
            return
        self.status_text("Running")
        self.monitor.start()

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
            elif line:
                event = parse_event(line)
                if event:
                    self.log.add(event)
                    if not self.stopping and event.code == "login.focus_wait":
                        self.waiting_on_chrome = True
                        self.status_text("Waiting for Chrome", "warning")
                        self.hint.setText("Bring the original Chrome trivia window to the front.")
                        QApplication.alert(self)
                    elif not self.stopping and self.waiting_on_chrome and event.code in (
                            "login.focus_back", "login.finish", "login.verified"):
                        self.waiting_on_chrome = False
                        self.status_text("Running")
                        self.hint.setText("Keep the Chrome trivia tab in front. Press F8 to stop.")
                        self.showMinimized()
        code = self.process.poll()
        if code is None:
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
        self.raise_()
        self.activateWindow()

    def ask_login(self, captcha=False):
        if captcha:
            self.waiting_on_chrome = True
            self.status_text("CAPTCHA", "warning")
            self.hint.setText("Complete the CAPTCHA in Chrome and leave the tab in front. "
                              "The bot will click Log in when the check clears.")
            self.log.add(Event("warning", "Waiting for you to complete the CAPTCHA", "login.captcha_prompt"))
        else:
            self.status_text("Sign in", "warning")
            self.hint.setText("Check your account in Chrome. Click “I’m signed in” here, then "
                              "focus the trivia tab within 5 seconds.")
            self.confirm.setText("I’m signed in")
            self.log.add(Event("warning", "Waiting for you to sign in", "login.prompt"))
        self.hint.setFixedHeight(38)
        self.confirm.setVisible(not captcha)
        self.reveal()
        self.fit_window()

    def send(self, command):
        try:
            self.process.stdin.write(command + "\n")
            self.process.stdin.flush()
        except OSError:
            self.log.add(Event("error", "Lost contact with the bot", "process.pipe"))
            self.set_log(True)

    def ready(self):
        self.confirm.hide()
        self.showMinimized()
        self.status_text("Running")
        self.hint.setText("Focus the Chrome trivia tab.")
        self.send("READY")

    def watch_stop_key(self):
        if ctypes.windll.user32.GetAsyncKeyState(0x77) & 0x8000:
            self.stop()

    def stop(self):
        if self.countdown.isActive():
            self.countdown.stop()
            self.finish("Canceled", "warning")
        elif self.process and not self.stopping:
            self.stopping = True
            self.confirm.hide()
            self.action.setDisabled(True)
            self.status_text("Stopping", "warning")
            self.send("STOP")

    def finish(self, status, color="success"):
        if self.closing:
            self.close()
            return
        self.stopping = False
        self.waiting_on_chrome = False
        self.confirm.hide()
        self.lock(False)
        self.action.setEnabled(True)
        self.select(self.bot.title())
        self.fit_window()
        summary = "Run failed" if status.startswith("Failed") else status
        self.status_text(summary, color)
        self.log.add(Event(color, f"{self.bot.title()} · {summary}", "run.end",
                           detail=status if summary != status else ""))
        self.log.recording = False
        self.log.copy.setEnabled(True)
        self.reveal()
        if color == "error":
            self.set_log(True)

    def closeEvent(self, event):
        if self.process:
            event.ignore()
            self.closing = True
            self.stop()
        else:
            self.countdown.stop()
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
    window = Launcher()
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
