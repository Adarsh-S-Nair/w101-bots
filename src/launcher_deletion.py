"""Desktop-only review for a single disposable wizard."""
from dataclasses import dataclass, field
from datetime import datetime
import json
from secrets import token_urlsafe
import time

from PySide6.QtCore import QThread, Signal

from src.automation.wizard_deletion import DeletionRequest, disposable, review_deletion
from src.run_diagnostics import capture_failure
from src.utils.garden_cursor import InputStop
from src.utils.local_ocr import OcrUnavailable
from src.wizard_profiles import Profiles, Wizard, account_folder


def available(monitor):
    # Visibility follows the saved profile. Only live screen checks authorize input.
    if monitor.can_switch():
        return disposable(monitor.profiles)


@dataclass(frozen=True)
class DeletionReview:
    target: Wizard
    token: str = field(default_factory=lambda: token_urlsafe(24))
    expires: float = field(default_factory=lambda: time.monotonic() + 60)

    def confirm(self, payload):
        if (isinstance(payload, dict) and payload.get("token") == self.token
                and payload.get("id") == self.target.key
                and isinstance(payload.get("phrase"), str)
                and payload["phrase"].upper() == "ABRACADABRA"
                and time.monotonic() < self.expires):
            # Allow time for a cold game launch. Never persist the user's input.
            return DeletionRequest(self.target, time.monotonic() + 180)


class DeletionWorker(QThread):
    step = Signal(str)

    def __init__(self, request, session, *, selection_only=False):
        super().__init__()
        self.request, self.session = request, session
        self.selection_only = selection_only
        self.returned_to_roster = False
        self.message = "Stopped. Check Wizard101 and cancel any open prompt."

    def run(self):
        stage = "Connecting to Wizard101"

        def report(message):
            nonlocal stage
            stage = message
            self.step.emit(message)

        failed = False
        try:
            self.message = review_deletion(self.request, self.session, self.isInterruptionRequested,
                                           lambda: disposable(Profiles()) == self.request.target,
                                           selection_only=self.selection_only, report=report)
            self.returned_to_roster = True
        except InputStop as error:
            self.message = str(error)
        except OcrUnavailable:
            failed = True
            self.message = "Text recognition unavailable. Cancel any open prompt."
        except RuntimeError as error:
            failed = True
            self.message = str(error)
        finally:
            # Capture while the game still has focus, before restoring the launcher.
            screenshot = None
            if failed and not self.isInterruptionRequested():
                folder = account_folder() / "wizards" / self.request.target.key
                screenshot = capture_failure(folder, "deletion", session=self.session)
            # Keep the last result separately, even if no safe image was available.
            result = dict(time=datetime.now().astimezone().isoformat(), wizard=self.request.target.key,
                          stage=stage, result=self.message, screenshot=screenshot.name if screenshot else None)
            try:
                (account_folder() / "wizard-deletion-last.json").write_text(
                    json.dumps(result, indent=2), encoding="utf-8")
            except OSError:
                pass
