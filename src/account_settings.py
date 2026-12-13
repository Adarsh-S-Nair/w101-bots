"""Account editor. Stored passwords are never loaded into a widget."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QHBoxLayout, QLabel, QLineEdit, QVBoxLayout, QWidget

from src import trivia_account as account
from src.launcher_widgets import GREEN, MUTED, RED, button


class AccountSettings(QWidget):
    def __init__(self, back):
        super().__init__()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 18, 24, 20)
        layout.setSpacing(8)
        layout.addWidget(QLabel("Trivia account", objectName="settingsTitle"))
        layout.addWidget(QLabel("Automatic sign-in  ·  Windows Credential Manager", objectName="muted"))
        layout.addSpacing(6)
        self.username = QLineEdit(placeholderText="Wizard101 username")
        self.password = QLineEdit(placeholderText="Password")
        self.password.setEchoMode(QLineEdit.Password)
        self.password.setInputMethodHints(Qt.ImhHiddenText | Qt.ImhSensitiveData | Qt.ImhNoPredictiveText)
        self.password.setContextMenuPolicy(Qt.NoContextMenu)
        for caption, widget in (("Username", self.username), ("Password", self.password)):
            widget.setFixedHeight(36)
            widget.setAccessibleName(caption)
            layout.addWidget(QLabel(caption, objectName="caption"))
            layout.addWidget(widget)
            widget.textEdited.connect(self.cancel_remove)
        self.notice = QLabel(wordWrap=True, textFormat=Qt.PlainText)
        self.notice.setFixedHeight(44)
        layout.addWidget(self.notice)
        actions = QHBoxLayout()
        self.remove = button("removeAccount", "Remove", self.delete)
        self.save = button("confirm", "Save account", self.store)
        self.save.setFixedHeight(36)
        actions.addWidget(self.remove)
        actions.addStretch()
        actions.addWidget(button("cancel", "Back", back))
        actions.addWidget(self.save)
        layout.addLayout(actions)
        self.confirming = False

    def message(self, text, color=MUTED):
        self.notice.setStyleSheet(f"color: {color}")
        self.notice.setText(text)

    def refresh(self):
        self.reset()
        try:
            name = account.account_name()
        except account.AccountError as error:
            self.message(str(error), RED)
            self.save.setEnabled(False)
            self.remove.hide()
            return
        self.save.setEnabled(True)
        self.remove.setVisible(bool(name))
        self.username.setText(name or "")
        self.password.setPlaceholderText("Enter a new password to replace it" if name else "Password")
        if name is None:
            self.message("Uses environment or .env credentials if configured. Saving here takes priority and leaves .env unchanged.")
        elif name:
            self.message("Saved for your Windows user on this PC. Changes here only update the launcher’s copy.")
        else:
            self.message("No saved account. Automatic sign-in won’t use older .env credentials.")

    def cancel_remove(self):
        if self.confirming:
            self.remove.setText("Remove")
            self.confirming = False
            self.save.setEnabled(True)
            self.message("Enter both fields to replace the saved account.")

    def reset(self):
        self.cancel_remove()
        self.username.clear()
        self.password.setText("")

    def store(self):
        try:
            account.save_account(self.username.text(), self.password.text())
        except account.AccountError as error:
            self.message(str(error), RED)
        else:
            self.refresh()
            if self.save.isEnabled():
                self.message("Account saved for automatic trivia sign-in.", GREEN)
        finally:
            self.password.setText("")

    def delete(self):
        if not self.confirming:
            self.confirming = True
            self.remove.setText("Confirm removal")
            self.save.setEnabled(False)
            self.message("Remove the saved account from this PC? This won’t change your Wizard101 account or .env.", RED)
            return
        try:
            account.remove_account()
        except account.AccountError as error:
            self.message(str(error), RED)
        else:
            self.refresh()
