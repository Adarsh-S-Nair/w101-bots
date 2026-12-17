"""Account editor. Stored passwords are never loaded into a widget."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QHBoxLayout, QLabel, QLineEdit, QVBoxLayout, QWidget

from src import account
from src.launcher import OPTIONS
from src.launcher_widgets import Selector, button


class AccountSettings(QWidget):
    def __init__(self, theme, change_theme):
        super().__init__()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 18, 24, 20)
        layout.setSpacing(8)
        appearance = QHBoxLayout()
        appearance.addWidget(QLabel("Theme", objectName="caption"))
        appearance.addStretch()
        self.theme = Selector("Theme", OPTIONS["theme"])
        self.theme.setFixedWidth(160)
        self.theme.set_value(theme)
        self.theme.changed.connect(change_theme)
        appearance.addWidget(self.theme)
        layout.addLayout(appearance)
        placement = QHBoxLayout()
        placement.addWidget(QLabel("In-game widget", objectName="caption"))
        placement.addStretch()
        self.reset_widget = button("copy", "Reset", self.reset_position)
        self.move_widget = button("field", "Move widget", self.preview_position)
        self.move_widget.setFixedSize(110, 32)
        self.move_widget.setToolTip("Drag the preview on this screen or switch to Wizard101 to position it there.")
        placement.addWidget(self.reset_widget)
        placement.addSpacing(10)
        placement.addWidget(self.move_widget)
        layout.addLayout(placement)
        layout.addSpacing(9)
        line = QWidget(objectName="divider")
        line.setFixedHeight(1)
        layout.addWidget(line)
        layout.addSpacing(9)
        layout.addWidget(QLabel("Wizard101 account", objectName="settingsTitle"))
        layout.addWidget(QLabel("Shared by Trivia, Gardening and Farming.", objectName="muted"))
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
        self.notice = QLabel(wordWrap=True, textFormat=Qt.PlainText, objectName="notice")
        self.notice.setFixedHeight(44)
        layout.addWidget(self.notice)
        actions = QHBoxLayout()
        self.remove = button("removeAccount", "Remove", self.delete)
        self.save = button("confirm", "Save account", self.store)
        self.save.setFixedHeight(36)
        actions.addWidget(self.remove)
        actions.addStretch()
        actions.addWidget(self.save)
        layout.addLayout(actions)
        self.confirming = False

    def preview_position(self):
        window = self.window()
        if window.widget_preview.isVisible():
            window.widget_preview.dismiss()
            return
        self.move_widget.setText("Cancel")
        window.widget_preview.start(window.colors, window.screen())
        window.observer.wake()

    def reset_position(self):
        window = self.window()
        window.widget_preview.dismiss()
        try:
            window.widget_position.save()
        except OSError:
            self.position_error()
        else:
            self.message("Widget position reset.", "success")

    def position_error(self):
        self.message("Couldn’t save the widget position.", "error")

    def message(self, text, color="muted"):
        self.notice.setStyleSheet(f"color: {self.window().colors[color]}")
        self.notice_color = color
        self.notice.setText(text)

    def refresh(self):
        self.reset()
        try:
            name = account.account_name()
        except account.AccountError as error:
            self.message(str(error), "error")
            self.save.setEnabled(False)
            self.remove.hide()
            return
        self.save.setEnabled(True)
        self.remove.setVisible(bool(name))
        self.username.setText(name or "")
        self.password.setPlaceholderText("Enter a new password to replace it" if name else "Password")
        if name is None:
            self.message("Windows Credential Manager will store your sign-in on this PC.")
        elif name:
            self.message("Stored in Windows Credential Manager on this PC. Saving updates the account for all bots.")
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
        self.username.setText("")
        self.password.setText("")

    def store(self):
        try:
            account.save_account(self.username.text(), self.password.text())
        except account.AccountError as error:
            self.message(str(error), "error")
        else:
            self.refresh()
            if self.save.isEnabled():
                self.message("Account saved for all bots.", "success")
        finally:
            self.password.setText("")

    def delete(self):
        if not self.confirming:
            self.confirming = True
            self.remove.setText("Confirm removal")
            self.save.setEnabled(False)
            self.message("Remove sign-in for all bots on this PC? Your Wizard101 account and .env will stay unchanged.", "error")
            return
        try:
            account.remove_account()
        except account.AccountError as error:
            self.message(str(error), "error")
        else:
            self.refresh()
