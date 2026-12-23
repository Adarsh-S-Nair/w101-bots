"""The launcher's local pet build editor."""
from functools import lru_cache

from PySide6.QtCore import QPoint, QSize, Qt, Signal
from PySide6.QtGui import QIcon, QPalette
from PySide6.QtWidgets import (QComboBox, QCompleter, QFrame, QGridLayout, QHBoxLayout,
                               QLabel, QLineEdit, QMessageBox, QSizePolicy, QSpinBox,
                               QStyledItemDelegate, QStyleOptionViewItem, QVBoxLayout, QWidget)

from src.launcher import ROOT
from src.launcher_collection import PetLibrary
from src.launcher_widgets import button, pixmap, rounded_menu
from src.pet_builds import (ATTRIBUTES, BODIES, EXAMPLE, MAX_CAPS, RULES, Build,
                            bonuses, builds_path, load_builds, save_builds, summary)


STAT_ICONS = {
    **{name: "pet_" + name.lower() for name in ATTRIBUTES},
    "Resist": "resistance", "Pierce": "armor_piercing", "Block": "critical_block",
    "Healing in": "healing", "Healing out": "healing", "Power pips": "power_pip",
    "Pip conserve": "pip_conversion", "Stun resist": "stun_resistance",
}


@lru_cache(maxsize=None)
def stat_icon(effect):
    filename = STAT_ICONS.get(effect, effect.lower().replace(" ", "_"))
    return QIcon(str(ROOT / "assets" / "pet_stats" / f"{filename}.png"))


class TalentDelegate(QStyledItemDelegate):
    def initStyleOption(self, option, index):
        super().initStyleOption(option, index)
        rule = RULES.get(option.text)
        if rule:
            option.icon = stat_icon(rule.effect)
            option.features |= QStyleOptionViewItem.HasDecoration
            option.decorationSize = QSize(18, 18)


class SearchBox(QComboBox):
    def __init__(self, title, options):
        super().__init__()
        self.setAccessibleName(title)
        self.setEditable(True)
        self.setInsertPolicy(QComboBox.NoInsert)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.setFixedHeight(32)
        self.addItems(options)
        self.setMaxVisibleItems(9)
        self.lineEdit().setPlaceholderText(title)
        self.lineEdit().setMaxLength(60)
        self.completer().setCompletionMode(QCompleter.PopupCompletion)
        self.completer().setFilterMode(Qt.MatchContains)
        # The arrow menu and the type-ahead list are separate Qt popup windows.
        popup = self.view().window()
        popup.setObjectName("petPopup")
        popup.setFrameShape(QFrame.NoFrame)
        suggestions = self.completer().popup()
        suggestions.setWindowFlag(Qt.FramelessWindowHint)
        for view in (self.view(), suggestions):
            view.setObjectName("petOptions")
            view.setItemDelegate(TalentDelegate(view))
            view.window().setAttribute(Qt.WA_TranslucentBackground)
            view.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        # QCompleter paints its own top-level view. Let Qt paint the rounded
        # stylesheet background, leaving only the corners transparent.
        suggestions.setAttribute(Qt.WA_NoSystemBackground, False)
        self.arrow = QLabel(self)
        self.arrow.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.arrow.setFixedSize(16, 16)

    def recolor(self, colors):
        self.arrow.setPixmap(pixmap("down", colors["muted"], 16))
        suggestions = self.completer().popup()
        suggestions.setStyleSheet(self.window().styleSheet())
        suggestions.ensurePolished()
        palette = suggestions.palette()
        palette.setColor(QPalette.Window, Qt.transparent)
        suggestions.setPalette(palette)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.arrow.move(self.width() - 24, 8)

    def wheelEvent(self, event):
        event.ignore()

    def value(self):
        text = self.currentText().strip().replace("’", "'")
        index = self.findText(text, Qt.MatchFixedString)
        return self.itemText(index) if index >= 0 else text


class PetPanel(QWidget):
    status_changed = Signal()
    resized = Signal()

    def __init__(self):
        super().__init__(objectName="petPanel")
        self.path = builds_path()
        self.loading = True
        self.read_error = False
        try:
            self.builds = load_builds(self.path)
        except (ValueError, OSError):
            self.builds = []
            self.read_error = True

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(12)
        nav = QHBoxLayout()
        nav.setSpacing(22)
        self.tabs = {}
        self.page = "Guide"
        for name in ("Guide", "Collection", "Family tree", "Goal"):
            tab = button("petTab", "Goals" if name == "Goal" else name, lambda checked, key=name: self.switch(key))
            tab.setCheckable(True)
            tab.setChecked(name == self.page)
            self.tabs[name] = tab
            nav.addWidget(tab)
        nav.addStretch()
        outer.addLayout(nav)
        self.library = PetLibrary(self.path.with_name("pet-collection.json"))
        self.library.guide_requested.connect(lambda: self.switch("Guide"))
        self.library.busy.connect(self.scan_busy)
        outer.addWidget(self.library)
        self.library.hide()
        self.editor = QWidget()
        outer.addWidget(self.editor)
        layout = QVBoxLayout(self.editor)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        identity = QGridLayout()
        identity.setSpacing(7)
        self.name = QLineEdit(placeholderText="Name your goal", maxLength=60)
        self.name.setFixedHeight(32)
        self.name.setAccessibleName("Goal name")
        self.name.textChanged.connect(self.refresh)
        self.body = SearchBox("Type any pet body", BODIES)
        self.body.currentTextChanged.connect(self.refresh)
        for col, (title, field) in enumerate((("Goal name", self.name), ("Pet body", self.body))):
            identity.addWidget(QLabel(title, objectName="caption"), 0, col)
            identity.addWidget(field, 1, col)
            identity.setColumnStretch(col, col + 2)
        layout.addLayout(identity)
        layout.addSpacing(14)

        heading = QHBoxLayout()
        heading.addWidget(QLabel("Base stats", objectName="caption"))
        heading.addStretch()
        heading.addWidget(button("petLink", "Max all", self.fill_caps))
        layout.addLayout(heading)
        layout.addSpacing(5)
        stats = QGridLayout()
        stats.setSpacing(5)
        self.caps = []
        for i, (name, cap) in enumerate(zip(ATTRIBUTES, MAX_CAPS)):
            field = QSpinBox()
            field.setRange(1, cap)
            field.setButtonSymbols(QSpinBox.NoButtons)
            field.setAccessibleName(name)
            field.setToolTip(f"{name} before talents · max {cap}")
            field.setAlignment(Qt.AlignCenter)
            field.setFixedHeight(32)
            field.valueChanged.connect(self.refresh)
            stats.addWidget(QLabel(name, objectName="muted"), 0, i, Qt.AlignCenter)
            stats.addWidget(field, 1, i)
            stats.setColumnStretch(i, 1)
            self.caps.append(field)
        layout.addLayout(stats)
        layout.addSpacing(18)

        grid = QGridLayout()
        grid.setHorizontalSpacing(8)
        grid.setVerticalSpacing(5)
        grid.setColumnStretch(0, 1)
        grid.addWidget(QLabel("Talents", objectName="caption"), 0, 0)
        grid.addWidget(QLabel("Bonus", objectName="caption"), 0, 1, Qt.AlignRight)
        self.choices, self.results, self.icons = [], [], []
        for i in range(6):
            title = f"Talent {i+1}" if i < 5 else "Optional jewel talent"
            choice = SearchBox(title, sorted(RULES))
            choice.currentTextChanged.connect(self.refresh)
            self.choices.append(choice)
            choice.setToolTip("Search stat talents or type a custom talent to save it without a calculation.")
            if i == 5:
                choice.setToolTip("Choose the talent granted by the jewel. Check item availability in game.")
                grid.addWidget(QLabel("Jewel", objectName="caption"), 6, 0)
            row = i + 1 if i < 5 else 7
            grid.addWidget(choice, row, 0)
            icon = QLabel(choice)
            icon.setAttribute(Qt.WA_TransparentForMouseEvents)
            icon.setGeometry(9, 6, 20, 20)
            self.icons.append(icon)
            bonus = QLabel()
            bonus.setFixedWidth(170)
            bonus.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
            grid.addWidget(bonus, row, 1)
            self.results.append(bonus)
        layout.addLayout(grid)
        layout.addSpacing(16)
        self.total = QLabel(objectName="petTotal")
        self.total.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.note = QLabel(objectName="muted")
        layout.addWidget(self.total)
        layout.addSpacing(3)
        layout.addWidget(self.note)
        layout.addSpacing(16)

        actions = QHBoxLayout()
        actions.setSpacing(10)
        # The launcher places this control in the shared page header.
        self.open = button("petGoal", "", self.open_menu)
        self.open.setParent(self)
        self.open.setLayoutDirection(Qt.RightToLeft)
        self.open.setFixedHeight(30)
        self.goal_check = QIcon()
        self.remove = button("petLink", "", self.delete)
        self.remove.setAccessibleName("Delete saved goal")
        self.remove.setToolTip("Delete saved goal")
        self.save = button("launch", "Save goal", self.save_current)
        self.save.setFixedHeight(36)
        self.save.setToolTip(f"Save locally to {self.path}")
        actions.addWidget(button("petLink", "New goal", self.new))
        actions.addWidget(self.remove)
        actions.addStretch()
        actions.addWidget(self.save)
        layout.addLayout(actions)
        self.show_build(self.builds[0] if self.builds else EXAMPLE)
        self.switch(self.page)

    def switch(self, name):
        if self.library.worker:
            return
        self.library.train_result = None
        for key, tab in self.tabs.items():
            tab.setChecked(key == name)
        self.page = name
        self.library.tree = name == "Family tree"
        self.editor.setVisible(name == "Goal")
        self.library.setVisible(name != "Goal")
        if name == "Goal":
            self.library.selected = None
            self.library.gallery_scroll = 0
            self.refresh()
        else:
            if name in ("Collection", "Family tree"):
                self.library.selected = None
            self.library.guide = name == "Guide"
            self.refresh_library()
        # Let the launcher measure the newly visible tab on the first switch.
        self.library.layout().activate()
        self.layout().activate()
        self.resized.emit()

    def refresh_library(self):
        goal = self.build()
        try:
            goal.validate()
            self.library.goal = goal
        except ValueError:
            self.library.goal = None
        self.library.render()
        self.scan_busy(False)

    def scan_busy(self, busy):
        for tab in self.tabs.values():
            tab.setDisabled(busy)
        self.open.setDisabled(busy)
        activity = "Finding partner" if self.library.searching else "Training" if self.library.training else "Scanning"
        idle = ("File error", "error") if self.read_error else ("", "secondary")
        self.status = (activity, "active") if busy else idle
        self.status_changed.emit()

    def recolor(self, colors):
        self.library.recolor(colors)
        for box in [self.body] + self.choices:
            box.recolor(colors)
        self.remove.setIcon(QIcon(pixmap("bin", colors["muted"], 16)))
        self.open.setIcon(QIcon(pixmap("down", colors["muted"], 15)))
        self.goal_check = QIcon(pixmap("check", colors["text"], 16))

    def fill_caps(self):
        for field, value in zip(self.caps, MAX_CAPS):
            field.setValue(value)

    def build(self):
        slots = tuple(box.value() for box in self.choices)
        return Build(self.name.text().strip(), self.body.value(),
                     tuple(s.value() for s in self.caps), slots[:5], slots[5])

    def show_build(self, build):
        self.loading = True
        self.original = build
        self.name.setText(build.name)
        for box, text in zip([self.body] + self.choices, (build.body,) + build.slots):
            box.setCurrentIndex(box.findText(text))
            box.setEditText(text)
            box.lineEdit().setCursorPosition(0)
        for field, value in zip(self.caps, build.caps):
            field.setValue(value)
        self.loading = False
        self.refresh()

    def refresh(self):
        if self.loading:
            return
        build = self.build()
        saved = self.original in self.builds
        name = build.name or "New goal"
        label = self.open.fontMetrics().elidedText(name, Qt.ElideRight, 170)
        self.open.setText(label.replace("&", "&&"))
        self.open.setAccessibleName(f"Switch pet goal, {name}")
        self.open.setToolTip(f"Switch pet goal · {name}")
        self.remove.setVisible(saved)
        dirty = build != self.original
        self.status = ("Unsaved", "warning") if dirty else (
            ("Saved locally", "success") if saved else ("Draft", "muted"))
        error = ""
        try:
            build.validate()
            if any(b != self.original and b.name.casefold() == build.name.casefold()
                   for b in self.builds):
                error = "A saved goal already uses this name."
        except ValueError as exc:
            error = str(exc)
        if self.read_error:
            error = "Couldn’t load pet-builds.json. Saving is disabled."
            self.status = ("File error", "error")
        self.save.setEnabled(not error and (dirty or not saved))
        self.status_changed.emit()

        results = bonuses(build.caps, build.slots)
        short = unknown = 0
        for actual, icon, choice, result, name in zip(self.results, self.icons, self.choices,
                                                      results, build.slots):
            choice.lineEdit().setTextMargins(25 if result else 0, 0, 0, 0)
            below = result is not None and result.value < result.maximum
            style = "petBelow" if below else "petValue" if result else "muted"
            if actual.objectName() != style:
                actual.setObjectName(style)
                actual.style().unpolish(actual)
                actual.style().polish(actual)
            if result is None:
                icon.clear()
                icon.setToolTip("")
                unknown += bool(name)
                actual.setText("Uncalculated" if name else "")
                actual.setToolTip("")
                continue
            suffix = "%" if result.rule.percent else ""
            icon.setPixmap(stat_icon(result.rule.effect).pixmap(20, 20))
            icon.setToolTip(result.rule.effect)
            text = f"+{result.value}{suffix} {result.rule.effect.lower()}"
            if below:
                text += f" · {result.maximum}{suffix} max"
            actual.setText(text)
            short += below
            actual.setToolTip(f"Before rounding · {result.raw/10000:g}{suffix} "
                              f"vs {result.limit/10000:g}{suffix} at perfect caps")
        duplicate = len({s.casefold() for s in build.slots if s}) < sum(map(bool, build.slots))
        total = "Goal preview" if duplicate else summary(results, build.body)
        self.total.setToolTip(total)
        self.total.setText(self.total.fontMetrics().elidedText(total, Qt.ElideRight, 414))
        if error:
            note = error
        elif unknown:
            note = "Partial estimate. Custom talents are excluded."
        elif short:
            note = f"{short} of {5 + bool(build.jewel)} bonuses below max."
        else:
            note = "These stats give the highest displayed bonuses."
        self.note.setText(note)

    def can_discard(self):
        if self.build() == self.original:
            return True
        return QMessageBox.question(self, "Pets", "Discard unsaved changes to this goal?",
                                    QMessageBox.Discard | QMessageBox.Cancel,
                                    QMessageBox.Cancel) == QMessageBox.Discard

    def new(self):
        if self.can_discard():
            if self.page != "Goal":
                self.switch("Goal")
            self.show_build(Build("", "", MAX_CAPS, ("",) * 5, ""))
            self.name.setFocus()

    def open_menu(self):
        if self.library.worker:
            return
        menu = rounded_menu(self)
        menu.setMinimumWidth(max(190, self.open.width()))
        entries = {}
        for build in self.builds:
            action = menu.addAction(build.name.replace("&", "&&"))
            entries[action] = build
            if build == self.original:
                action.setIcon(self.goal_check)
        if entries:
            menu.addSeparator()
        create = menu.addAction("New goal")
        offset = QPoint(self.open.width() - menu.sizeHint().width(), self.open.height() + 4)
        picked = menu.exec(self.open.mapToGlobal(offset))
        menu.deleteLater()
        if picked == create:
            self.new()
        elif picked in entries:
            self.choose_goal(entries[picked])

    def choose_goal(self, build):
        if build != self.original and self.can_discard():
            scroll = self.library.view.verticalScrollBar()
            position = scroll.value() if self.library.selected and not self.library.guide else 0
            self.show_build(build)
            self.library.gallery_scroll = 0
            if self.page != "Goal":
                if self.library.guide:
                    self.library.selected = None
                self.refresh_library()
                scroll.setValue(position)

    def save_current(self):
        if self.save.isEnabled():
            self.persist([self.build()] + [b for b in self.builds if b != self.original])

    def delete(self):
        if self.original not in self.builds:
            return
        if QMessageBox.question(self, "Pets", "Delete this saved goal and discard its edits?",
                                QMessageBox.Yes | QMessageBox.Cancel, QMessageBox.Cancel) == QMessageBox.Yes:
            self.persist([b for b in self.builds if b != self.original])

    def persist(self, builds):
        try:
            save_builds(self.path, builds)
        except OSError:
            self.note.setText("Couldn’t write pet-builds.json. Check folder permissions.")
            return
        self.builds = builds
        self.show_build(builds[0] if builds else EXAMPLE)
