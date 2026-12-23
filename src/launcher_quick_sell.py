"""Quick Sell preferences for the native Settings page."""
from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (QGridLayout, QHBoxLayout, QLabel, QLineEdit,
                               QPushButton, QScrollArea, QVBoxLayout, QWidget)

from src.launcher_widgets import button, pixmap
from src.quick_sell_settings import DEFAULT_KEEP, load_keep, save_keep, seed_catalog


class KeepEditor(QWidget):
    done = Signal()

    def __init__(self, folder):
        super().__init__()
        self.folder = folder
        self.choices = {}
        self.original = None
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 8, 0)
        outer.setSpacing(10)
        self.title = QLabel("Seeds to keep", objectName="settingsTitle")
        outer.addWidget(self.title)
        self.hint = QLabel(wordWrap=True, objectName="muted")
        outer.addWidget(self.hint)
        tools = QHBoxLayout()
        self.search = QLineEdit(placeholderText="Search seeds")
        self.search.setAccessibleName("Search seeds")
        self.search.setClearButtonEnabled(True)
        self.search.setFixedHeight(34)
        self.search.textChanged.connect(self.filter)
        self.kept = button("seedFilter", "Kept only", self.filter)
        self.kept.setCheckable(True)
        self.kept.setFixedSize(116, 34)
        tools.addWidget(self.search)
        tools.addWidget(self.kept)
        outer.addLayout(tools)
        self.listing = QScrollArea()
        self.listing.setFrameShape(QScrollArea.NoFrame)
        self.listing.setWidgetResizable(True)
        outer.addWidget(self.listing, 1)
        self.notice = QLabel(wordWrap=True, objectName="muted")
        outer.addWidget(self.notice)
        actions = QHBoxLayout()
        self.defaults = button("copy", "Restore defaults", self.restore)
        actions.addWidget(self.defaults)
        actions.addStretch()
        self.save = button("confirm", "Save list", self.store)
        self.save.setFixedHeight(36)
        actions.addWidget(self.save)
        outer.addLayout(actions)

    def load(self):
        self.choices.clear()
        self.search.clear()
        self.kept.setChecked(False)
        content = QWidget()
        self.grid = QGridLayout(content)
        self.grid.setContentsMargins(0, 0, 6, 0)
        self.grid.setSpacing(6)
        self.grid.setAlignment(Qt.AlignTop)
        self.empty = QLabel("No matching seeds", objectName="muted")
        self.grid.addWidget(self.empty, 0, 0)
        self.listing.setWidget(content)
        try:
            catalog = seed_catalog()
        except (OSError, ValueError):
            self.defaults.setEnabled(False)
            self.save.setEnabled(False)
            self.notice.setText("Seed labels unavailable. Check the game templates before editing.")
            return
        self.defaults.setEnabled(True)
        try:
            self.original = load_keep(self.folder)
        except (OSError, ValueError):
            self.original = None
        initial = self.original if self.original is not None else frozenset(DEFAULT_KEEP)
        colors = self.window().colors
        marker = QIcon()
        marker.addPixmap(pixmap("check", colors["success"]), QIcon.Normal, QIcon.On)
        marker.addPixmap(pixmap("plus", colors["muted"]), QIcon.Normal, QIcon.Off)
        for name in sorted(catalog | set(DEFAULT_KEEP), key=lambda n: (n not in initial, n)):
            item = QPushButton(marker, name, objectName="seedChoice", checkable=True)
            item.setFixedHeight(34)
            item.setAccessibleName(name)
            item.setChecked(name in initial)
            item.setEnabled(name in catalog)
            item.setCursor(Qt.PointingHandCursor)
            item.clicked.connect(self.filter)
            self.choices[name] = item
            item.setParent(content)
        self.filter()
        self.listing.verticalScrollBar().setValue(0)
        self.search.setFocus()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        compact = self.height() < 300
        self.title.setVisible(not compact)
        self.hint.setText("Checked seeds are kept. Others may be sold." if compact else
                          "Check seeds to protect them. Gardening may sell unchecked seeds when it needs space.")
        self.layout().setSpacing(5 if compact else 10)
        if self.choices:
            self.filter()

    def selected(self):
        return frozenset(name for name, item in self.choices.items() if item.isChecked())

    def filter(self):
        if not self.choices:
            return
        query = self.search.text().strip().casefold()
        columns = 2 if self.width() >= 460 else 1
        shown = 0
        for name, item in self.choices.items():
            visible = query in name.casefold() and (not self.kept.isChecked() or item.isChecked())
            self.grid.removeWidget(item)
            item.setVisible(visible)
            if visible:
                self.grid.addWidget(item, *divmod(shown, columns))
                shown += 1
        self.empty.setVisible(not shown)
        selected = self.selected()
        self.kept.setText(f"Kept only ({len(selected)})")
        self.save.setEnabled(self.folder is not None and selected != self.original)
        if self.original is None:
            self.notice.setText("Saved list unreadable. Review the defaults and save to replace it.")
        elif self.original - selected:
            removed = sorted(self.original - selected)
            summary = removed[0] if len(removed) == 1 else f"{len(removed)} more seed types"
            self.notice.setText("Eligible for sale after saving · " + summary)
        else:
            self.notice.setText("Couch Potatoes and unrecognized items are always kept.")

    def restore(self):
        for name, item in self.choices.items():
            item.setChecked(name in DEFAULT_KEEP)
        self.search.clear()
        self.kept.setChecked(False)
        self.filter()

    def store(self):
        try:
            save_keep(self.folder, self.selected())
        except (OSError, ValueError):
            self.notice.setText("Couldn’t save the keep list. Your changes haven’t been applied.")
            return
        self.done.emit()
