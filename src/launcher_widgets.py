"""Window controls and menus for the frameless launcher."""
from PySide6.QtCore import QPoint, QSize, Qt, Signal
from PySide6.QtGui import QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QHBoxLayout, QLabel, QMenu, QPushButton, QWidget

PATHS = {
    "leaf": '<path d="M12 21v-6C12 9 16 5 22 5c0 6-4 10-10 10Zm0 2C5 17 2 13 2 8c6 0 10 4 10 9ZM6 21h12"/>',
    "scan": '<path d="M3 9V5a2 2 0 0 1 2-2h4m6 0h4a2 2 0 0 1 2 2v4m0 6v4a2 2 0 0 1-2 2h-4m-6 0H5a2 2 0 0 1-2-2v-4M3 12h18"/>',
    "older": '<path d="m15 5-7 7 7 7"/>',
    "newer": '<path d="m9 5 7 7-7 7"/>',
    "plus": '<path d="M4 12h16M12 4v16"/>',
    "minus": '<path d="M4 12h16"/>',
    "state": '<path d="M4 20v-5m7 5V9m7 11V4" stroke-width="2.5"/>',
    "drop": '<path d="M12 2C8 8 5 11 5 14a7 7 0 1 0 14 0c0-3-3-6-7-12Z"/>',
    "pest": '<rect x="6" y="6" width="12" height="15" rx="6"/><path d="m8 3 2 3m6-3-2 3M3 9l3 2m12 0 3-2M2 15h4m12 0h4M4 21l3-3m10 0 3 3M12 14v6"/>',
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
