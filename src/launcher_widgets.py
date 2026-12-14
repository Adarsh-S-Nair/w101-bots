"""Window controls and menus for the frameless launcher."""
from PySide6.QtCore import QPoint, QSize, Qt, Signal
from PySide6.QtGui import QColor, QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QHBoxLayout, QLabel, QMenu, QPushButton, QWidget

PATHS = {
    "clock": '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
    "house": '<path d="M3 10 12 3l9 7v10H3Zm7 10v-7h4v7"/>',
    "gnome": '<path d="M5 13c1-5 4-9 10-11-1 4 3 6 4 11H5Zm1 0c0 4 2 7 6 9 4-2 6-5 6-9m-8 0a2 2 0 0 0 4 0"/>',
    "crown": '<path d="M4 16 2 6l6 4 4-7 4 7 6-4-2 10H4Zm1 4h14"/>',
    "bin": '<path d="M3 6h18M9 6V3h6v3m-10 0 1 15h12l1-15m-9 5v6m4-6v6"/>',
    "sandwich": '<path d="M2 13C3 8 6 5 12 5s9 3 10 8H2Zm1 4h5l3 3 3-3h7M10 9h.1m4 0h.1"/>',
    "spark": '<path d="M10 4q0 9 9 9-9 0-9 9 0-9-9-9 9 0 9-9Zm9-2v6m-3-3h6"/>',
    "info": '<circle cx="12" cy="12" r="9"/><path d="M12 11v5m0-9v.5"/>',
    "leaf": '<path d="M12 21v-6C12 9 16 5 22 5c0 6-4 10-10 10Zm0 2C5 17 2 13 2 8c6 0 10 4 10 9ZM6 21h12"/>',
    "older": '<path d="m15 5-7 7 7 7"/>',
    "newer": '<path d="m9 5 7 7-7 7"/>',
    "brand": '<path fill="currentColor" stroke="none" d="M0 5h4l3 10 3-10h3L9 19H5zM11 19l4.5-14h3.7l-4.6 14zM18 19l1.3-4h4L22 19z"/>',
    "minimize": '<path d="M5 12h14"/>',
    "close": '<path d="M5 5l14 14M19 5L5 19"/>',
    "settings": ('<circle cx="12" cy="12" r="3.3"/>'
                 '<path d="M10 2h4l.6 2.5 2 .9 2.3-1.3 2.9 3-1.3 2.2.9 2 2.1.7v3.8'
                 'l-2.5.7-.8 1.9 1.1 2.1-2.9 2.9-2.2-1.3-1.9.8-.7 2.4h-4l-.7-2.4'
                 '-1.9-.8-2.2 1.3-2.9-2.9 1.1-2.1-.8-1.9-2.5-.7V12l2.5-.7.9-2'
                 '-1.3-2.2 2.9-3 2.3 1.3 2-.9Z" transform="translate(2 1) scale(.83)"/>'),
    "down": '<path d="m6 9 6 6 6-6"/>',
    "up": '<path d="m6 15 6-6 6 6"/>',
    "check": '<path d="m5 12 5 5L20 7"/>',
}


def pixmap(name, color, size=18):
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" '
           f'fill="none" stroke="{color}" stroke-width="1.75" stroke-linejoin="round" '
           f'stroke-linecap="round">{PATHS[name]}</svg>').replace("currentColor", color)
    image = QPixmap(size * 2, size * 2)
    image.fill(Qt.transparent)
    painter = QPainter(image)
    QSvgRenderer(svg.encode()).render(painter)
    painter.end()
    image.setDevicePixelRatio(2)
    return image


def button(name, label, callback):
    widget = QPushButton(label, objectName=name)
    widget.setCursor(Qt.PointingHandCursor)
    widget.clicked.connect(callback)
    return widget


class AutoSwitch(QPushButton):
    def __init__(self):
        super().__init__(objectName="autoSwitch")
        self.setAccessibleName("Auto-run Gardening")
        self.setCheckable(True)
        self.setFixedSize(36, 24)
        self.setCursor(Qt.PointingHandCursor)
        self.setToolTip("Run Gardening at each next check while the launcher is open. "
                        "Requires an unlocked, idle desktop. Uses the mouse, keyboard and game energy.")

    def paintEvent(self, event):
        colors = self.window().colors
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setOpacity(1 if self.isEnabled() else .5)
        painter.setPen(QColor(colors["muted"]) if self.hasFocus() else Qt.NoPen)
        painter.setBrush(QColor(colors["primary" if self.isChecked() else "track"]))
        painter.drawRoundedRect(1, 2, 34, 20, 10, 10)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(colors["ink" if self.isChecked() else "primary"]))
        painter.drawEllipse(18 if self.isChecked() else 4, 5, 14, 14)
        painter.end()


class TitleBar(QWidget):
    def __init__(self, window):
        super().__init__(objectName="bar")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(22, 0, 0, 0)
        layout.setSpacing(0)
        self.setFixedHeight(42)
        self.mark = QLabel()
        layout.addWidget(self.mark)
        layout.addSpacing(8)
        layout.addWidget(QLabel("<b>W101</b>"))
        layout.addSpacing(4)
        layout.addWidget(QLabel("Launcher", objectName="muted"))
        layout.addStretch()
        self.controls = {}
        for name, callback in (("settings", window.toggle_settings),
                               ("minimize", window.showMinimized), ("close", window.dismiss)):
            control = button(name, "", callback)
            control.setFocusPolicy(Qt.TabFocus)
            control.setAccessibleName(name.title())
            control.setToolTip(name.title())
            control.setIconSize(QSize(18, 18))
            control.setFixedSize(42, 41)
            layout.addWidget(control)
            self.controls[name] = control
        self.settings = self.controls["settings"]

    def editing(self, opened):
        self.settings.setVisible(not opened)
        label = "Close settings" if opened else "Close launcher"
        self.controls["close"].setAccessibleName(label)
        self.controls["close"].setToolTip(label)

    def recolor(self, colors):
        self.mark.setPixmap(pixmap("brand", colors["text"], 19))
        for name, control in self.controls.items():
            control.setIcon(QIcon(pixmap(name, colors["secondary"])))

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.window().windowHandle().startSystemMove()


class Selector(QPushButton):
    """A keyboard-accessible button that opens a menu of allowed choices."""
    changed = Signal(str)

    def __init__(self, title, choices, *, heading=False):
        super().__init__(objectName="heading" if heading else "field")
        self.heading = heading
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedHeight(34 if heading else 37)
        self.setFocusPolicy(Qt.TabFocus)
        layout = QHBoxLayout(self)
        margins = (0, 0, 5, 0) if heading else (11, 0, 10, 0)
        layout.setContentsMargins(*margins)
        layout.setSpacing(9)
        self.label = QLabel()
        self.arrow = QLabel()
        layout.addWidget(self.label)
        if not heading:
            layout.addStretch()
        layout.addWidget(self.arrow)
        for label in (self.label, self.arrow):
            label.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.configure(title, choices)
        self.clicked.connect(self.open_menu)

    def configure(self, title, choices):
        self.title = title
        self.choices = choices
        self.setToolTip(title)

    def recolor(self, colors):
        self.arrow.setPixmap(pixmap("down", colors["muted"], 20 if self.heading else 16))
        self.check = QIcon(pixmap("check", colors["text"]))

    def set_value(self, value):
        self.label.setText(value)
        self.setAccessibleName(f"{self.title}, {value}")
        if self.heading:
            self.setFixedWidth(self.label.sizeHint().width() + 44)

    def open_menu(self):
        menu = QMenu(self)
        menu.setWindowFlag(Qt.NoDropShadowWindowHint)
        menu.setMinimumWidth(max(190, self.width()))
        for value in self.choices:
            selected = value == self.label.text()
            icon = self.check if selected else QIcon()
            action = menu.addAction(icon, value)
            if selected:
                menu.setActiveAction(action)
        picked = menu.exec(self.mapToGlobal(QPoint(0, self.height() + 5)))
        if picked:
            self.set_value(picked.text())
            self.changed.emit(picked.text())
        menu.deleteLater()
