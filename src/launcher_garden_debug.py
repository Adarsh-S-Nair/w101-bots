"""Gardening diagnostics. The launcher never imports the input or vision stack."""
import json
from pathlib import Path
import sys

from PySide6.QtCore import QProcess, Qt, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import QGridLayout, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from src.garden_auto import local_folder
from src.launcher import ROOT
from src.launcher_activity import Event
from src.launcher_feed import ActivityPanel
from src.launcher_monitor import GameMonitor
from src.launcher_widgets import AutoSwitch, button


class GardenDebug(QWidget):
    dismissed = Signal()
    worker_changed = Signal()

    def __init__(self):
        super().__init__()
        self.worker = None
        self.monitor = GameMonitor()
        self.folder = None
        self.showing_plot = False
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)
        header = QHBoxLayout()
        self.title = QLabel(objectName="crop")
        self.fast = AutoSwitch()
        self.fast.setAccessibleName("Fast aim preview")
        self.fast.setToolTip("Use quick curved strokes scaled to distance and check the ring sooner. "
                             "Turn off for the original five-second approach. Only affects this test.")
        self.fast.setChecked(True)
        self.cycle = AutoSwitch()
        self.cycle.setAccessibleName("Full mock cycle")
        self.cycle.setToolTip("Launch or reuse Wizard101 and travel to the garden. Turn off for one manual preview.")
        self.cycle.setChecked(True)
        header.addWidget(self.title)
        header.addStretch()
        header.addWidget(QLabel("Full cycle", objectName="caption"))
        header.addWidget(self.cycle)
        header.addSpacing(12)
        header.addWidget(QLabel("Fast preview", objectName="caption"))
        header.addWidget(self.fast)
        layout.addLayout(header)
        self.hint = QLabel(objectName="muted", wordWrap=True)
        self.hint.setFixedHeight(48)
        self.hint.setAlignment(Qt.AlignTop)
        self.canvas = QLabel(alignment=Qt.AlignCenter)
        self.canvas.setFixedHeight(310)
        self.canvas.setObjectName("field")
        self.instructions = QWidget()
        self.instructions.setFixedHeight(310)
        steps = QGridLayout(self.instructions)
        steps.setContentsMargins(12, 8, 12, 8)
        steps.setHorizontalSpacing(20)
        steps.setVerticalSpacing(2)
        self.rows = []
        for i in range(4):
            steps.addWidget(QLabel(f"0{i+1}", objectName="muted"), i*2, 0, Qt.AlignBottom)
            title, detail = QLabel(objectName="plantCaption"), QLabel(objectName="muted")
            steps.addWidget(title, i*2, 1, Qt.AlignBottom)
            steps.addWidget(detail, i*2+1, 1, Qt.AlignTop)
            self.rows.append((title, detail))
        steps.setColumnStretch(1, 1)
        self.caption = QLabel(objectName="caption")
        self.caption.setFixedHeight(23)
        self.log = ActivityPanel()
        self.log.clear_button.hide()
        self.log.setFixedHeight(310)
        self.log.rows.setFixedHeight(260)
        self.log.hide()
        for widget in (self.hint, self.instructions, self.canvas, self.log, self.caption):
            layout.addWidget(widget)
        actions = QHBoxLayout()
        self.back = button("activity", "‹   Gardening", self.dismissed.emit)
        self.activity = button("activity", "Mock log", self.toggle_activity)
        self.review = button("copy", "Last result", self.last_result)
        self.toggle = button("copy", "Show plot", self.flip)
        self.next_spell = button("copy", "Next spell  ›", self.advance)
        self.start = button("launch", "Start aim test", self.run)
        self.start.setFixedHeight(36)
        actions.addWidget(self.back)
        actions.addWidget(self.activity)
        actions.addStretch()
        for widget in (self.review, self.toggle, self.next_spell, self.start):
            actions.addWidget(widget)
        layout.addLayout(actions)
        self.cycle.toggled.connect(self.intro)
        self.intro()

    def intro(self):
        self.show_activity(False)
        self.activity.setVisible(self.cycle.isChecked())
        self.fast.setEnabled(True)
        self.cycle.setEnabled(True)
        self.next_spell.hide()
        if self.cycle.isChecked():
            self.title.setText("Mock gardening run")
            self.hint.setText("Start with Wizard101 open or closed. Leave the mouse and keyboard free.\n"
                              "This test travels and aims in the game. It skips casting, harvesting and planting.")
            steps = [
                ("Enter Wizard101", "The bot uses the open session or signs in and enters the selected wizard."),
                ("Reach the garden", "It travels to Red Barn Farm, walks to the bed and opens Gardening."),
                ("Preview and cancel", "It aims each spell in the configured care plan and right-clicks to cancel it."),
                ("Test the next angle", "Between spells, it randomly taps A or D once and finds the center again."),
            ]
        else:
            self.title.setText("Test a spell without casting")
            self.hint.setText("Stand where you can see the whole bed on the wooden platform. "
                              "Keep the camera still. The test moves the pointer only after your second signal.")
            steps = [
                ("Find the plot", "Open Gardening with no spell selected. Tap Left Shift once."),
                ("Select Downpour", "After the beep, select the spell and leave the pointer on its icon."),
                ("Preview the circle", "Tap Left Shift again. Let go of the mouse and do not click the plot."),
                ("Review the result", "After the final beep, cancel targeting and return to the launcher."),
            ]
        for (title, detail), (heading, text) in zip(self.rows, steps):
            title.setText(heading)
            detail.setText(text)
        self.canvas.hide()
        self.instructions.show()
        self.caption.setText("F8 stops the test   ·   Annotated plot images are saved locally   ·   Auto-run waits here")
        self.toggle.hide()
        self.review.setVisible(sys.platform == "win32" and self.last_path().is_file())
        self.start.setText("Start mock cycle" if self.cycle.isChecked() else "Start aim test")

    def toggle_activity(self):
        if self.log.isHidden() and not self.log.history and not self.worker:
            self.log.restore(self.last_path().with_name("activity.jsonl"))
        self.show_activity(self.log.isHidden(), reviewing=not self.worker)

    def show_activity(self, opened, *, reviewing=False):
        if opened == (not self.log.isHidden()):
            return
        if opened:
            self.log_header = None
            if reviewing and self.instructions.isVisible() and self.log.history:
                self.log_header = self.title.text(), self.hint.text()
                last = json.loads(self.log.history[-1])
                self.title.setText("Last mock cycle")
                self.hint.setText(f"{last['time'][:10]}   ·   {last['time'][11:19]}\n{last['title']}")
            self.previous = [widget for widget in (self.instructions, self.canvas, self.review,
                                                    self.toggle, self.next_spell) if not widget.isHidden()]
            for widget in self.previous:
                widget.hide()
        else:
            if self.log_header:
                self.title.setText(self.log_header[0])
                self.hint.setText(self.log_header[1])
            for widget in self.previous:
                widget.show()
        self.log.setVisible(opened)
        self.activity.setText("Hide log" if opened else "Mock log")
        if opened:
            self.log.rows.scrollToBottom()

    def record(self, level, title, code, detail=""):
        if self.cycle.isChecked():
            self.log.add(Event(level, title, "mock." + code, "Gardening", detail))

    def last_path(self):
        if self.cycle.isChecked():
            return local_folder() / "probes" / "last-cycle" / "cycle.json"
        return local_folder() / "probes" / "last-aim" / "result.json"

    def last_result(self):
        try:
            self.result(json.loads(self.last_path().read_text(encoding="utf-8")))
        except (OSError, ValueError, KeyError):
            self.hint.setText("Saved result unavailable. Start a new test.")

    def result(self, report):
        if "reports" in report:
            self.summary = report
            self.index = -1
            self.next_spell.setVisible(len(report["reports"]) > 1)
            self.advance()
            return
        self.show_report(report, self.last_path().parent)

    def advance(self):
        summary = self.summary
        self.index = (self.index + 1) % len(summary["reports"])
        report = summary["reports"][self.index]
        self.show_report(report, self.last_path().parent / str(self.index))
        self.title.setText(f"{self.index+1}/{summary['count']}   ·   {report['spell']}")
        status = "Cycle complete" if summary["complete"] else "Partial cycle"
        coverage = report["title"] if report["canceled"] else "Cancellation unconfirmed"
        note = "Gold estimates the bed. Green dashes trace visible parts of the circle."
        if not report.get("measured", True):
            note = report["detail"]
        if turn := report.get("turn"):
            note = (f"Turned with {turn['key']} for {turn['ms']} ms   ·   "
                    f"Center moved {turn['dx']:+d} px horizontally, {turn['dy']:+d} px vertically")
        self.hint.setText(f"{status} in {summary['seconds']:.1f} s   ·   {coverage}\n{note}")

    def show_report(self, report, folder):
        self.instructions.hide()
        self.canvas.show()
        self.title.setText(report["title"])
        self.hint.setText(report["detail"])
        self.caption.setText(report["metrics"])
        self.folder = folder
        self.showing_plot = False
        self.toggle.show()
        self.review.hide()
        self.start.setText("Start mock cycle" if self.cycle.isChecked() else "Test again")
        self.display()

    def flip(self):
        self.showing_plot = not self.showing_plot
        self.display()

    def display(self):
        self.toggle.setText("Show preview" if self.showing_plot else "Show plot")
        image = QPixmap(str(self.folder / ("plot.png" if self.showing_plot else "preview.png")))
        if image.isNull():
            self.canvas.setText("Couldn’t load the image.")
        else:
            self.canvas.setPixmap(image.scaled(self.canvas.width(), self.canvas.height(),
                                               Qt.KeepAspectRatio, Qt.SmoothTransformation))

    def run(self):
        if self.worker:
            self.reset()
            self.hint.setText("Stopped. Cancel any selected spell in the game before continuing.")
            return
        self.intro()
        self.review.hide()
        if self.cycle.isChecked():
            self.log.start_run(self.last_path().with_name("activity.jsonl"))
            self.record("info", "Starting mock cycle", "start")
            self.show_activity(True)
        self.fast.setEnabled(False)
        self.cycle.setEnabled(False)
        self.start.setText("Stop   F8")
        self.title.setText("Waiting for the game")
        self.hint.setText("Opening or resuming Wizard101. Leave the mouse and keyboard free."
                          if self.cycle.isChecked() else
                          "Bring Wizard101 to the front. Open Gardening and tap Left Shift with no spell selected.")
        process = QProcess(self)
        self.worker = process
        self.worker_changed.emit()
        process.setWorkingDirectory(str(ROOT))
        process.readyReadStandardOutput.connect(lambda: self.read(process))
        process.finished.connect(lambda *_: self.finished(process))
        process.errorOccurred.connect(lambda error: self.failed(process, error))
        python = Path(sys.executable)
        if python.name.lower() == "pythonw.exe":
            python = python.with_name("python.exe")
        module = "tools.garden_cycle" if self.cycle.isChecked() else "tools.garden_aim"
        args = ["-u", "-m", module, "--launcher"]
        if self.fast.isChecked():
            args.append("--fast")
        process.start(str(python), args)
        self.monitor.present("Mock cycle" if self.cycle.isChecked() else "Aim test",
                             self.window().colors, self.screen())
        self.monitor.set_step(self.hint.text())

    def read(self, process):
        if process is not self.worker:
            return
        while process.canReadLine():
            try:
                event = json.loads(bytes(process.readLine()))
            except ValueError:
                continue
            if not isinstance(event, dict):
                continue
            if "step" in event:
                self.title.setText(event["step"])
                self.hint.setText(event["detail"])
                self.monitor.set_step(event["detail"])
                self.record("info", event["detail"], "step", event["step"])
            elif "error" in event:
                self.title.setText("Test stopped")
                self.hint.setText(event["error"] + " If a spell is active, cancel it in the game.")
                self.record("error", event["error"], "stopped")
            elif "metrics" in event or "reports" in event:
                self.show_activity(False)
                reports = event.get("reports", [])
                if any(r.get("far_margin_px") is None for r in reports):
                    self.record("warning", "Mock cycle complete · Some far edges unverified", "complete")
                elif any(r["far_margin_px"] < 0 for r in reports):
                    self.record("warning", "Mock cycle complete · Check far edge coverage", "complete")
                else:
                    self.record("success", "Mock cycle complete", "complete")
                self.result(event)

    def failed(self, process, error):
        if error == QProcess.FailedToStart:
            self.finished(process)

    def finished(self, process):
        if process is not self.worker:
            return
        self.read(process)
        self.worker = None
        self.worker_changed.emit()
        self.fast.setEnabled(True)
        self.cycle.setEnabled(True)
        self.monitor.dismiss()
        process.deleteLater()
        self.show_activity(False)
        if self.toggle.isHidden():
            if self.title.text() != "Test stopped":
                self.title.setText("Test unavailable")
                self.hint.setText("Check the gardening dependencies. Cancel targeting in the game.")
                self.record("error", "Mock worker stopped unexpectedly", "unavailable", self.hint.text())
            self.start.setText("Try again")
            self.review.setVisible(self.last_path().is_file())
            self.show_activity(self.cycle.isChecked())
        self.log.recording = False
        self.log.copy.setEnabled(True)

    def reset(self):
        process, self.worker = self.worker, None
        if process:
            self.record("warning", "Stopped from the launcher", "canceled")
            self.log.recording = False
            self.log.copy.setEnabled(True)
            process.write(b"x")
            process.closeWriteChannel()
            if not process.waitForFinished(1500):
                process.kill()
                process.waitForFinished(500)
            process.deleteLater()
            self.worker_changed.emit()
        self.monitor.dismiss()
        self.intro()
