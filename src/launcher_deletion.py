"""Desktop-only review for a single disposable wizard."""
from PySide6.QtCore import QThread, QTimer, Qt, Signal, Slot
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import QCheckBox, QDialog, QDialogButtonBox, QLabel, QLineEdit, QVBoxLayout

from src.automation.wizard_deletion import disposable, review_deletion
from src.utils.local_ocr import OcrUnavailable
from src.wizard_profiles import Profiles


def available(monitor):
    # Visibility follows the saved profile. Only live screen checks authorize input.
    if monitor.can_switch():
        return disposable(monitor.profiles)


def confirmation(target, frame):
    dialog = QDialog()
    dialog.setAttribute(Qt.WA_QuitOnClose, False)
    dialog.setWindowTitle("Permanently delete a test wizard")
    dialog.setWindowFlag(Qt.WindowStaysOnTopHint)
    layout = QVBoxLayout(dialog)
    layout.addWidget(QLabel(f"Delete {target.name}   /   Level {target.level}   /   {target.school}"))
    for crop in (frame[8:135, 1160:2280], frame[538:605, 1280:2160]):
        pixels = crop.copy()
        image = QImage(pixels.data, pixels.shape[1], pixels.shape[0], pixels.strides[0],
                       QImage.Format_BGR888)
        preview = QLabel()
        preview.setPixmap(QPixmap.fromImage(image).scaledToWidth(560, Qt.SmoothTransformation))
        layout.addWidget(preview)
    layout.addWidget(QLabel("All progress and items left on this wizard may be lost permanently.\n"
                            "The launcher keeps its local records. This request expires in 60 seconds."))
    check = QCheckBox("I checked the wizard and moved anything I want to keep.")
    layout.addWidget(check)
    phrase = f"DELETE {target.name}"
    layout.addWidget(QLabel(f"Type {phrase} to unlock deletion."))
    field = QLineEdit()
    layout.addWidget(field)
    buttons = QDialogButtonBox(QDialogButtonBox.Cancel)
    delete = buttons.addButton("Delete permanently", QDialogButtonBox.DestructiveRole)
    delete.setEnabled(False)
    delete.setAutoDefault(False)
    buttons.button(QDialogButtonBox.Cancel).setDefault(True)

    def update():
        delete.setEnabled(check.isChecked() and field.text() == phrase)

    check.toggled.connect(update)
    field.textChanged.connect(update)
    buttons.rejected.connect(dialog.reject)
    delete.clicked.connect(dialog.accept)
    layout.addWidget(buttons)
    return dialog


class DeletionWorker(QThread):
    review = Signal(object)
    step = Signal(str)

    def __init__(self, target, session, *, selection_only=False):
        super().__init__()
        self.target, self.session = target, session
        self.selection_only = selection_only
        self.approved = False
        self.message = "Stopped. Check Wizard101 and cancel any open prompt."
        self.review.connect(self._review, Qt.BlockingQueuedConnection)

    @Slot(object)
    def _review(self, frame):
        if self.isInterruptionRequested():
            return
        dialog = confirmation(self.target, frame)
        timeout = QTimer(dialog, singleShot=True)
        timeout.timeout.connect(dialog.reject)
        timeout.start(60000)
        stop = QTimer(dialog)
        stop.timeout.connect(lambda: dialog.reject() if self.isInterruptionRequested() else None)
        stop.start(100)
        self.approved = dialog.exec() == QDialog.Accepted
        dialog.deleteLater()

    def run(self):
        def approve(frame):
            self.review.emit(frame)
            return self.approved and not self.isInterruptionRequested()

        try:
            self.message = review_deletion(self.target, self.session, approve, self.isInterruptionRequested,
                                           lambda: disposable(Profiles()) == self.target,
                                           selection_only=self.selection_only, report=self.step.emit)
        except OcrUnavailable:
            self.message = "Text recognition unavailable. Cancel any open prompt."
        except RuntimeError as error:
            self.message = str(error)
