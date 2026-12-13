"""Window controls and menus for the frameless launcher."""
from PySide6.QtCore import QPoint, QSize, Qt, Signal
from PySide6.QtGui import QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QHBoxLayout, QLabel, QMenu, QPushButton, QWidget

MINT = "#70ebc0"
MUTED = "#a5a7b1"
RED = "#ff918d"
AMBER = "#ffc882"
INK = "#101715"

PATHS = {
    "brand": '<path fill="currentColor" stroke="none" d="M0 5h4l3 10 3-10h3L9 19H5zM11 19l4.5-14h3.7l-4.6 14zM18 19l1.3-4h4L22 19z"/>',
    "minimize": '<path d="M5 12h14"/>',
    "maximize": '<rect x="5" y="5" width="14" height="14" rx="2"/>',
    "restore": '<rect x="4" y="8" width="12" height="12" rx="2"/><path d="M8 5V4h12v12h-1"/>',
    "close": '<path d="M5 5l14 14M19 5L5 19"/>',
    "down": '<path d="m6 9 6 6 6-6"/>',
    "up": '<path d="m6 15 6-6 6 6"/>',
    "check": '<path d="m5 12 5 5L20 7"/>',
    "trivia": '<path d="M8 19H6a3 3 0 0 1-3-3V6a3 3 0 0 1 3-3h12a3 3 0 0 1 3 3v10a3 3 0 0 1-3 3h-5l-5 3zM9.5 9a2.55 2.55 0 1 1 4.3 1.85Q12 12 12 13M12 16h.01"/>',
    "gardening": '<path d="M12 21V10C12 5 16 3 22 3c0 6-4 9-10 9zM12 17C6 17 2 14 2 8c6 0 10 3 10 9M5 21h14"/>',
    "farming": '<path d="M3 21 17 7m-3 3C10 10 8 7 8 3c4 0 6 3 6 7zm-5 5C5 15 3 12 3 9c4 0 6 2 6 6zm0 0c0 4 3 6 6 6 0-4-2-6-6-6zm5-5c0 4 3 6 7 6 0-4-3-6-7-6zm2-2c0-4 2-6 6-6 0 4-2 6-6 6z"/>',
    "user": '<circle cx="12" cy="7" r="4"/><path d="M4 21v-2a6 6 0 0 1 6-6h4a6 6 0 0 1 6 6v2"/>',
    "clock": '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
    "mode": '<path d="M3 7h4m4 0h10M3 17h10m4 0h4"/><circle cx="9" cy="7" r="2"/><circle cx="15" cy="17" r="2"/>',
    "play": '<path fill="currentColor" d="M6 4q0-2 2-1l13 8q1.5 1 0 2L8 21q-2 1-2-1z"/>',
    "stop": '<rect x="5" y="5" width="14" height="14" rx="2" fill="currentColor"/>',
    "activity": '<path d="M2 12h5l3-8 4 16 3-8h5"/>',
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
        layout.setContentsMargins(21, 0, 10, 0)
        layout.setSpacing(3)
        self.setFixedHeight(52)
        mark = QLabel()
        mark.setPixmap(pixmap("brand", MINT, 23))
        layout.addWidget(mark)
        layout.addSpacing(5)
        layout.addWidget(QLabel("<b>W101</b> <span style='color:#a5a7b1'>Launcher</span>"))
        layout.addStretch()
        for name, callback in (("minimize", window.showMinimized),
                               ("maximize", self.toggle_size), ("close", window.close)):
            control = button(name, "", callback, name)
            control.setFocusPolicy(Qt.TabFocus)
            control.setAccessibleName(name.title())
            control.setFixedSize(34, 32)
            layout.addWidget(control)
            if name == "maximize":
                self.maximize = control

    def toggle_size(self):
        window = self.window()
        if window.isMaximized():
            window.showNormal()
        else:
            window.showMaximized()

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.toggle_size()

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.window().windowHandle().startSystemMove()


class Selector(QPushButton):
    """A keyboard-accessible button that opens a menu of allowed choices."""
    changed = Signal(str)

    def __init__(self, title, symbol, choices, *, heading=False):
        super().__init__(objectName="heading" if heading else "field")
        self.heading = heading
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedHeight(40 if heading else 44)
        self.setFocusPolicy(Qt.TabFocus)
        layout = QHBoxLayout(self)
        margins = (5, 0, 7, 0) if heading else (14, 0, 12, 0)
        layout.setContentsMargins(*margins)
        layout.setSpacing(9)
        self.symbol = QLabel()
        self.label = QLabel()
        self.arrow = QLabel()
        self.arrow.setPixmap(pixmap("down", MUTED, 20 if heading else 16))
        if not heading:
            layout.addWidget(self.symbol)
        layout.addWidget(self.label)
        if not heading:
            layout.addStretch()
        layout.addWidget(self.arrow)
        for label in (self.symbol, self.label, self.arrow):
            label.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.configure(title, symbol, choices)
        self.clicked.connect(self.open_menu)

    def configure(self, title, symbol, choices):
        self.title = title
        self.choices = choices
        if symbol:
            self.symbol.setPixmap(pixmap(symbol))
        self.setToolTip(title)

    def set_value(self, value):
        self.label.setText(value)
        self.setAccessibleName(f"{self.title}, {value}")
        if self.heading:
            self.setFixedWidth(self.label.sizeHint().width() + 44)

    def open_menu(self):
        menu = QMenu(self)
        menu.setAttribute(Qt.WA_TranslucentBackground)
        menu.setWindowFlag(Qt.NoDropShadowWindowHint)
        menu.setMinimumWidth(max(190, self.width()))
        for value in self.choices:
            selected = value == self.label.text()
            if self.heading:
                icon = QIcon(pixmap(value.lower(), MINT if selected else MUTED))
            else:
                icon = QIcon(pixmap("check", MINT)) if selected else QIcon()
            action = menu.addAction(icon, value)
            if selected:
                menu.setActiveAction(action)
        picked = menu.exec(self.mapToGlobal(QPoint(0, self.height() + 5)))
        if picked:
            self.set_value(picked.text())
            self.changed.emit(picked.text())
        menu.deleteLater()
