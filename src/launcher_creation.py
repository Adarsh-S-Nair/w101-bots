"""One desktop request, scoped to a single client and independent of profiles."""
from datetime import datetime
import json
import logging

from PySide6.QtCore import QThread, Signal

from src.automation.wizard_creation import create_wizard
from src.run_diagnostics import capture_failure
from src.utils.garden_cursor import InputStop
from src.utils.local_ocr import OcrUnavailable
from src.wizard_profiles import account_folder


class CreationWorker(QThread):
    step = Signal(str)

    def __init__(self, request, session):
        super().__init__()
        self.request, self.session = request, session
        self.message = "Wizard creation stopped."
        self.level = "warning"

    def run(self):
        stage = "Connecting to Wizard101"
        steps = []

        def report(message):
            nonlocal stage
            stage = message
            steps.append(message)
            self.step.emit(message)

        interrupted = False
        try:
            self.message = create_wizard(self.request, self.session, self.isInterruptionRequested,
                                         report)
            self.level = "success"
        except InputStop as error:
            self.message = f"Wizard creation stopped. {error.reason}"
            interrupted = True
        except OcrUnavailable:
            self.message = "Text recognition unavailable. Check Wizard101."
        except RuntimeError as error:
            self.message = str(error)
        except Exception:
            logging.getLogger("w101_bot").exception("Wizard creation failed")
            self.message = "Unexpected error. Check Wizard101 before trying again."
        folder = account_folder()
        screenshot = None
        if not interrupted and self.level == "warning" and not self.isInterruptionRequested():
            screenshot = capture_failure(folder, "creation", session=self.session)
        try:
            result = dict(time=datetime.now().astimezone().isoformat(), stage=stage, steps=steps,
                          result=self.message, screenshot=screenshot.name if screenshot else None)
            (folder / "wizard-creation-last.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
        except OSError:
            pass
