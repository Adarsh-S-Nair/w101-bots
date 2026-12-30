"""Desktop-only review for a single disposable wizard."""
from dataclasses import dataclass, field
from secrets import token_urlsafe
import time

from PySide6.QtCore import QThread, Signal

from src.automation.wizard_deletion import DeletionRequest, disposable, review_deletion
from src.utils.local_ocr import OcrUnavailable
from src.wizard_profiles import Profiles, Wizard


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
        self.message = "Stopped. Check Wizard101 and cancel any open prompt."

    def run(self):
        try:
            self.message = review_deletion(self.request, self.session, self.isInterruptionRequested,
                                           lambda: disposable(Profiles()) == self.request.target,
                                           selection_only=self.selection_only, report=self.step.emit)
        except OcrUnavailable:
            self.message = "Text recognition unavailable. Cancel any open prompt."
        except RuntimeError as error:
            self.message = str(error)
