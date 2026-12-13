"""Window controls and menus for the frameless launcher."""
from PySide6.QtCore import QPoint, QSize, Qt, Signal
from PySide6.QtGui import QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QHBoxLayout, QLabel, QMenu, QPushButton, QWidget

GREEN = "#65cc98"
MUTED = "#a5a7b1"
RED = "#ff918d"
AMBER = "#ffc882"

PATHS = {
    "brand": '<path fill="currentColor" stroke="none" d="M0 5h4l3 10 3-10h3L9 19H5zM11 19l4.5-14h3.7l-4.6 14zM18 19l1.3-4h4L22 19z"/>',
    "minimize": '<path d="M5 12h14"/>',
    "close": '<path d="M5 5l14 14M19 5L5 19"/>',
    "down": '<path d="m6 9 6 6 6-6"/>',
    "up": '<path d="m6 15 6-6 6 6"/>',
    "check": '<path d="m5 12 5 5L20 7"/>',
}


def pixmap(name, color=MUTED, size=18):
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


def button(name, label, callback, icon=None, color=MUTED):
    widget = QPushButton(label, objectName=name)
    widget.setCursor(Qt.PointingHandCursor)
    widget.clicked.connect(callback)
    if icon:
        widget.setIcon(QIcon(pixmap(icon, color)))
        widget.setIconSize(QSize(17, 17))
    return widget


class TitleBar(QWidget):
    def __init__(self, window):
        super().__init__(objectName="bar")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(22, 0, 0, 0)
        layout.setSpacing(0)
        self.setFixedHeight(42)
        mark = QLabel()
        mark.setPixmap(pixmap("brand", "#e2e5eb", 19))
        layout.addWidget(mark)
        layout.addSpacing(8)
        layout.addWidget(QLabel("<b>W101</b> <span style='color:#a5a7b1'>Launcher</span>"))
        layout.addStretch()
        self.settings = button("settings", "Settings", window.toggle_settings)
        self.settings.setFixedSize(76, 32)
        layout.addWidget(self.settings)
        layout.addSpacing(6)
        for name, callback in (("minimize", window.showMinimized), ("close", window.close)):
            control = button(name, "", callback, name)
            control.setFocusPolicy(Qt.TabFocus)
            control.setAccessibleName(name.title())
            control.setFixedSize(42, 41)
            layout.addWidget(control)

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
        self.arrow.setPixmap(pixmap("down", MUTED, 20 if heading else 16))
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
            icon = QIcon(pixmap("check", "#e2e5eb")) if selected else QIcon()
            action = menu.addAction(icon, value)
            if selected:
                menu.setActiveAction(action)
        picked = menu.exec(self.mapToGlobal(QPoint(0, self.height() + 5)))
        if picked:
            self.set_value(picked.text())
            self.changed.emit(picked.text())
        menu.deleteLater()
