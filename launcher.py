"""Windows desktop launcher. Open with Launch W101.bat or python launcher.py."""
import ctypes
from queue import Empty, Queue
import sys
import time

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QIcon, QShortcut
from PySide6.QtWidgets import (QApplication, QFrame, QGridLayout, QHBoxLayout,
                               QLabel, QPlainTextEdit, QVBoxLayout, QWidget)

from src.launcher import (OPTIONS, ROOT, bot_command, load_settings, save_settings,
                          start_process)
from src.launcher_control import LOGIN_PROMPT
from src.launcher_widgets import (AMBER, GREEN, RED, Selector, TitleBar,
                                  button, pixmap)

TITLE = "W101 Bot Launcher"
BOTS = {"Trivia": "Answer quizzes in Chrome.",
        "Gardening": "Tend, harvest and replant crops.",
        "Farming": "Repeat battles until stopped."}
HELP = {
    "Automatic": "Uses your saved sign-in when available.",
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
        self.setStyleSheet((ROOT / "assets/launcher.qss").read_text(encoding="utf-8"))
        self.settings = load_settings()
        self.process = None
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
        content = QVBoxLayout()
        layout.addLayout(content)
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
        self.clear = button("clear", "Clear", lambda: self.log.clear())
        actions.addWidget(self.clear)
        actions.addStretch()
        self.confirm = button("confirm", "I’m signed in", self.ready)
        self.confirm.hide()
        self.action = button("launch", "", self.toggle_run)
        for control in (self.confirm, self.action):
            control.setFixedHeight(36)
            actions.addWidget(control)
        content.addLayout(actions)
        self.log = QPlainTextEdit(objectName="log", readOnly=True, maximumBlockCount=600)
        self.log.setFixedHeight(178)
        self.log.setPlaceholderText("Run details will appear here.")
        self.log_gap = QFrame()
        self.log_gap.setFixedHeight(14)
        content.addWidget(self.log_gap)
        content.addWidget(self.log)
        self.select("Trivia")
        self.set_log(False)
        self.setFocus()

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
        except OSError as exc:
            self.write(f"Couldn't save preferences. {exc}")
            self.set_log(True)

    def status_text(self, text, color=GREEN):
        self.status.setText(f'<span style="color:{color}">●</span> &nbsp;{text}')

    def write(self, line):
        self.log.appendPlainText(time.strftime("%H:%M:%S  ") + line)

    def toggle_log(self):
        self.set_log(self.log.isHidden())

    def set_log(self, visible):
        self.clear.setVisible(visible)
        self.log.setVisible(visible)
        self.log_gap.setVisible(visible)
        self.activity.setIcon(QIcon(pixmap("up" if visible else "down", size=15)))
        self.activity.setAccessibleName("Hide activity" if visible else "Show activity")
        self.fit_window()

    def fit_window(self):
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
        self.write(f"Starting {self.bot.title()} · {self.settings[self.bot]}")
        delay = self.settings["delay"]
        self.seconds = 0 if delay == "No delay" else int(delay.split()[0])
        self.countdown.start()
        self.tick()

    def lock(self, busy):
        for widget in (self.selector, self.mode, self.delay):
            widget.setDisabled(busy)
        restyle(self.action, "busy", busy)
        if sys.platform == "win32":
            if busy:
                self.hotkey.start()
            else:
                self.hotkey.stop()

    def tick(self):
        if self.seconds:
            self.status_text(f"Starting in {self.seconds}s", AMBER)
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
            self.write(str(exc))
            self.finish("Launch failed", RED)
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
            if line == LOGIN_PROMPT:
                if not self.stopping:
                    self.ask_login()
            elif line:
                self.write(line)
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
            self.finish("Stopped", AMBER)
        elif code:
            self.finish(f"Failed (exit {code})", RED)
        else:
            self.finish("Completed")

    def reveal(self):
        self.setWindowState(self.windowState() & ~Qt.WindowMinimized)
        self.raise_()
        self.activateWindow()

    def ask_login(self):
        self.status_text("Sign in", AMBER)
        self.write("Confirm the account at https://www.wizard101.com/game/trivia.")
        self.hint.setText("Check your account in Chrome. Click “I’m signed in” here, then "
                          "focus the trivia tab within 5 seconds.")
        self.hint.setFixedHeight(38)
        self.confirm.show()
        self.reveal()
        self.fit_window()

    def send(self, command):
        try:
            self.process.stdin.write(command + "\n")
            self.process.stdin.flush()
        except OSError:
            self.write("Lost contact with the bot. Waiting for it to exit.")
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
            self.finish("Canceled", AMBER)
        elif self.process and not self.stopping:
            self.stopping = True
            self.confirm.hide()
            self.action.setDisabled(True)
            self.status_text("Stopping", AMBER)
            self.send("STOP")

    def finish(self, status, color=GREEN):
        if self.closing:
            self.close()
            return
        self.stopping = False
        self.confirm.hide()
        self.lock(False)
        self.action.setEnabled(True)
        self.select(self.bot.title())
        self.fit_window()
        self.status_text(status, color)
        self.write(f"{self.bot.title()} · {status}")
        self.reveal()
        if color == RED:
            self.set_log(True)

    def closeEvent(self, event):
        if self.process:
            event.ignore()
            self.closing = True
            self.stop()
        else:
            self.countdown.stop()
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
