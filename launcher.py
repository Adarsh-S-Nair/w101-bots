"""Windows desktop launcher. Open with Launch W101.bat or python launcher.py."""
import ctypes
from queue import Empty, Queue
import sys
import time

from PySide6.QtCore import QEvent, Qt, QTimer
from PySide6.QtGui import QIcon, QShortcut
from PySide6.QtWidgets import (QApplication, QFrame, QGridLayout, QHBoxLayout,
                               QLabel, QPlainTextEdit, QVBoxLayout, QWidget)

from src.launcher import (OPTIONS, ROOT, bot_command, load_settings, save_settings,
                          start_process)
from src.launcher_control import LOGIN_PROMPT
from src.launcher_widgets import (AMBER, INK, MINT, RED, Selector, TitleBar,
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
        layout.setContentsMargins(1, 1, 1, 1)
        layout.setSpacing(0)
        self.bar = TitleBar(self)
        layout.addWidget(self.bar)
        body = QWidget()
        body.setMaximumWidth(760)
        center = QHBoxLayout()
        center.addStretch(0)
        center.addWidget(body, 1)
        center.addStretch(0)
        layout.addLayout(center, 1)
        content = QVBoxLayout(body)
        content.setContentsMargins(28, 23, 28, 16)
        content.setSpacing(0)

        header = QHBoxLayout()
        self.emblem = QLabel(objectName="botIcon", alignment=Qt.AlignCenter)
        self.emblem.setFixedSize(54, 54)
        header.addWidget(self.emblem)
        header.addSpacing(10)
        details = QVBoxLayout()
        self.selector = Selector("Switch bot", None, BOTS, heading=True)
        self.selector.changed.connect(self.select)
        details.addWidget(self.selector)
        self.description = QLabel(objectName="muted")
        self.description.setContentsMargins(6, 0, 0, 0)
        details.addWidget(self.description)
        header.addLayout(details)
        header.addStretch()
        self.status = QLabel()
        header.addWidget(self.status)
        content.addLayout(header)
        content.addSpacing(25)

        fields = QGridLayout()
        fields.setHorizontalSpacing(14)
        fields.setVerticalSpacing(8)
        self.mode_label = QLabel(objectName="caption")
        self.mode = Selector("Sign-in method", "user", OPTIONS["trivia"])
        self.delay = Selector("Start delay", "clock", OPTIONS["delay"])
        self.delay.set_value(self.settings["delay"])
        for i, (caption, field) in enumerate(((self.mode_label, self.mode),
                                               (QLabel("Start delay", objectName="caption"), self.delay))):
            fields.setColumnStretch(i, 1)
            fields.addWidget(caption, 0, i)
            fields.addWidget(field, 1, i)
            field.changed.connect(self.change)
        content.addLayout(fields)
        self.hint = QLabel(objectName="muted", wordWrap=True)
        content.addSpacing(10)
        content.addWidget(self.hint)
        content.addSpacing(23)
        self.confirm = button("confirm", "I’m signed in", self.ready, "check", INK)
        self.confirm.setFixedHeight(44)
        self.confirm.hide()
        self.action = button("launch", "", self.toggle_run)
        self.action.setFixedHeight(47)
        actions = QHBoxLayout()
        actions.setSpacing(10)
        actions.addWidget(self.confirm, 2)
        actions.addWidget(self.action, 1)
        content.addLayout(actions)

        footer = QHBoxLayout()
        footer.setSpacing(6)
        self.activity = button("activity", " Activity", self.toggle_log, "activity")
        footer.addWidget(self.activity)
        self.chevron = button("chevron", "", self.toggle_log)
        self.chevron.setAccessibleName("Toggle activity")
        footer.addWidget(self.chevron)
        self.clear = button("clear", "Clear", lambda: self.log.clear())
        footer.addWidget(self.clear)
        footer.addStretch()
        footer.addWidget(QLabel("F8", objectName="key"), 0, Qt.AlignVCenter)
        footer.addWidget(QLabel("Stop bot", objectName="muted"))
        content.addSpacing(12)
        content.addLayout(footer)
        self.log = QPlainTextEdit(objectName="log", readOnly=True, maximumBlockCount=600)
        self.log.setMinimumHeight(135)
        self.log.setPlaceholderText("Run details will appear here.")
        content.addWidget(self.log, 1)
        self.set_log(False)
        self.select("Trivia")
        self.status_text("Ready")
        self.setMinimumWidth(514)
        self.resize(514, 406)

    def select(self, name):
        self.bot = name.lower()
        self.selector.set_value(name)
        self.emblem.setPixmap(pixmap(self.bot, MINT, 28))
        self.description.setText(BOTS[name])
        label, symbol = ("Sign-in method", "user") if name == "Trivia" else ("Run mode", "mode")
        self.mode_label.setText(label)
        self.mode.configure(label, symbol, OPTIONS[self.bot])
        self.mode.set_value(self.settings[self.bot])
        self.hint.setText(HELP[self.settings[self.bot]])
        self.hint.setFixedHeight(20)
        self.action.setText(f"  Launch {name}")
        self.action.setIcon(QIcon(pixmap("play", INK)))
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

    def status_text(self, text, color=MINT):
        self.status.setText(f'<span style="color:{color}">●</span> &nbsp;{text}')
        self.status.setStyleSheet("font-size: 13px; color: #c6c8ce;")

    def write(self, line):
        self.log.appendPlainText(time.strftime("%H:%M:%S  ") + line)

    def toggle_log(self):
        self.set_log(self.log.isHidden())

    def set_log(self, visible):
        self.clear.setVisible(visible)
        self.log.setVisible(visible)
        self.chevron.setIcon(QIcon(pixmap("up" if visible else "down", size=15)))
        self.activity.setAccessibleName("Hide activity" if visible else "Show activity")
        if self.isVisible() and not self.isMaximized():
            self.layout().activate()
            self.resize(self.width(), 606 if visible else 406)
            area = self.screen().availableGeometry()
            if self.geometry().bottom() > area.bottom():
                self.move(self.x(), max(area.top(), area.bottom() - self.height()))

    def toggle_run(self):
        if self.process or self.countdown.isActive():
            self.stop()
            return
        self.lock(True)
        self.action.setText("  Stop")
        self.action.setIcon(QIcon(pixmap("stop", RED)))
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

    def finish(self, status, color=MINT):
        if self.closing:
            self.close()
            return
        self.stopping = False
        self.confirm.hide()
        self.lock(False)
        self.action.setEnabled(True)
        self.select(self.bot.title())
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

    def changeEvent(self, event):
        if event.type() == QEvent.WindowStateChange:
            maximized = self.isMaximized()
            restyle(self.shell, "expanded", maximized)
            glyph = "restore" if maximized else "maximize"
            self.bar.maximize.setIcon(QIcon(pixmap(glyph)))
            self.bar.maximize.setAccessibleName(glyph.title())
            if maximized and not event.oldState() & Qt.WindowMaximized:
                self.log_before_maximize = not self.log.isHidden()
                self.set_log(True)
            elif not maximized and event.oldState() & Qt.WindowMaximized:
                self.set_log(self.log_before_maximize)
        super().changeEvent(event)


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
