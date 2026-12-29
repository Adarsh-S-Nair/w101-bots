"""Window controls, navigation and menus for the frameless launcher."""
from PySide6.QtCore import QPoint, QRectF, QSize, Qt, Signal, QVariantAnimation
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (QFrame, QGraphicsDropShadowEffect, QHBoxLayout, QLabel,
                               QMenu, QPushButton, QVBoxLayout, QWidget)

PATHS = {
    "helmet": '<path d="M4 12a8 8 0 0 1 16 0v7l-5 3v-8l4-2H5l4 2v8l-5-3ZM12 4Q12 0 5 2l2 3"/>',
    "openSlot": '<circle cx="12" cy="12" r="5"/>',
    "menu": '<path d="M3 5h18M3 12h18M3 19h18"/>',
    "quiz": '<circle cx="12" cy="12" r="9"/><path d="M9 9a3 3 0 1 1 5 2.2c-1.3 1-2 1.2-2 2.5M12 17h.01"/>',
    "repeat": '<path d="m16 2 4 4-4 4m4-4H8a5 5 0 0 0-5 5m5 11-4-4 4-4m-4 4h12a5 5 0 0 0 5-5"/>',
    "paw": ('<ellipse cx="8.5" cy="5.5" rx="1.7" ry="2.5"/><ellipse cx="15.5" cy="5.5" rx="1.7" ry="2.5"/>'
            '<ellipse cx="3.8" cy="10.5" rx="1.6" ry="2.3"/><ellipse cx="20.2" cy="10.5" rx="1.6" ry="2.3"/>'
            '<path d="M12 11c-3 0-7 5-7 7s1 3 3 3l4-1 4 1c2 0 3-1 3-3s-4-7-7-7Z"/>'),
    "clock": '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
    "history": '<path d="M3 4v5h5M3 9a9 9 0 1 1 1 8M12 7v5l3 2"/>',
    "grimoire": ('<path d="M5.5 18A2.5 2.5 0 0 0 3 20.5V5a3 3 0 0 1 3-3h14v16H5.5Z'
                 'M3 20q0 2 3 2h15m-3-4v4M7 2v16"/>'
                 '<path d="M13.5 5.5Q14 9 17 10q-3 .6-3.5 4.5Q13 11 10 10q3-.8 3.5-4.5Z" fill="currentColor" stroke="none"/>'),
    "sprout": ('<path d="M12 20v-7Q10 4 21 3q0 10-9 10Zm0 4Q3 17 3 8q9 0 9 9ZM6 21h12"/>'
               '<path d="M6 1v4M4 3h4" stroke-width="1.4"/>'),
    "quest": ('<path d="M6 3h13c-2 0-2 2-2 4v11a3 3 0 0 0 3 3H5c-2 0-3-2-3-4h11M6 3v14M19 3q3 0 3 4h-5"/>'
              '<path d="M11.5 7v4m0 2.5v.5"/>'),
    "swords": ('<path d="M16 18 4 6 3 3l3 1 12 12m-4 4 6-6m-3 3 4 4"/>'
               '<path d="M14 9l5-5 3-1-1 3-5 5M4 14l6 6m-3-3-4 4m3-5 3-3m-1 5 3-3"/>'),
    "familiar": ('<ellipse cx="8.5" cy="5" rx="1.9" ry="2.8"/><ellipse cx="15.5" cy="5" rx="1.9" ry="2.8"/>'
                 '<ellipse cx="3.7" cy="10.8" rx="1.65" ry="2.3"/><ellipse cx="20.3" cy="10.8" rx="1.65" ry="2.3"/>'
                 '<path d="M12 10c-3 0-7 5-7 8s3 4 7 2c4 2 7 1 7-2s-4-8-7-8Z"/>'
                 '<path d="m12 12 1 2.5 2.5 1-2.5 1-1 2.5-1-2.5-2.5-1 2.5-1Z" stroke="none" fill="currentColor"/>'),
    "Strength": '<path d="M5 9h14l3 12H2L5 9Zm4 0V6a3 3 0 0 1 6 0v3M12 9v12"/>',
    "Intellect": '<path d="M3 5q5-1 9 2 4-3 9-2v14q-5-1-9 2-4-3-9-2ZM12 7v14"/>',
    "Agility": '<path d="M21 3Q19 21 4 19L2 22M6 17L4 9 21 3M9 16l6-6M6 13l9-3"/>',
    "Will": '<path d="M6 22v-5a8 8 0 1 1 13-7l2 4h-3v5h-5v3M10 6v7M6.5 9.5h7"/>',
    "Power": ('<ellipse cx="12" cy="12" rx="11" ry="5" transform="rotate(45 12 12)"/>'
              '<ellipse cx="12" cy="12" rx="11" ry="5" transform="rotate(-45 12 12)"/><circle cx="12" cy="12" r="1"/>'),
    "alert": '<path d="M10.3 4a2 2 0 0 1 3.4 0l8 14a2 2 0 0 1-1.7 3H4a2 2 0 0 1-1.7-3Z M12 9v5m0 3h.01"/>',
    "house": '<path d="M3 10 12 3l9 7v10H3Zm7 10v-7h4v7"/>',
    "gnome": '<path d="M5 13c1-5 4-9 10-11-1 4 3 6 4 11H5Zm1 0c0 4 2 7 6 9 4-2 6-5 6-9m-8 0a2 2 0 0 0 4 0"/>',
    "crown": '<path d="M4 16 2 6l6 4 4-7 4 7 6-4-2 10H4Zm1 4h14"/>',
    "bin": '<path d="M3 6h18M9 6V3h6v3m-10 0 1 15h12l1-15m-9 5v6m4-6v6"/>',
    "sandwich": '<path d="M2 13C3 8 6 5 12 5s9 3 10 8H2Zm1 4h5l3 3 3-3h7M10 9h.1m4 0h.1"/>',
    "spark": '<path d="M10 4q0 9 9 9-9 0-9 9 0-9-9-9 9 0 9-9Zm9-2v6m-3-3h6"/>',
    "info": '<circle cx="12" cy="12" r="9"/><path d="M12 11v5m0-9v.5"/>',
    "leaf": '<path d="M12 21v-6C12 9 16 5 22 5c0 6-4 10-10 10Zm0 2C5 17 2 13 2 8c6 0 10 4 10 9ZM6 21h12"/>',
    "older": '<path d="m15 5-7 7 7 7"/>',
    "back": '<path d="M20 12H4m7-7-7 7 7 7"/>',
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
    "plus": '<path d="M5 12h14M12 5v14"/>',
}


def pixmap(name, color, size=18):
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" '
           f'fill="none" stroke="{color}" stroke-width="1.75" stroke-linejoin="round" '
           f'stroke-linecap="round">{PATHS[name]}</svg>').replace("currentColor", color)
    return render_svg(svg, size)


def render_svg(svg, size):
    image = QPixmap(size * 2, size * 2)
    image.fill(Qt.transparent)
    painter = QPainter(image)
    QSvgRenderer(svg.encode()).render(painter)
    painter.end()
    image.setDevicePixelRatio(2)
    return image


def title_pixmap(name):
    top, bottom = ("#df5045", "#750f1a") if name == "close" else ("#51483e", "#1a1716")
    weight = {"settings": 2, "minimize": 3.4, "close": 3, "back": 2.8}[name]
    svg = f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32">
      <defs>
        <linearGradient id="rim" x1="0" y1="0" x2="0.25" y2="1">
          <stop stop-color="#fff2aa"/><stop offset=".34" stop-color="#ffca57"/>
          <stop offset=".58" stop-color="#ad6219"/><stop offset=".86" stop-color="#ffe481"/>
          <stop offset="1" stop-color="#b47329"/>
        </linearGradient>
        <linearGradient id="face" x1="0" y1="0" x2="0" y2="1">
          <stop stop-color="{top}"/><stop offset="1" stop-color="{bottom}"/>
        </linearGradient>
      </defs>
      <circle cx="16" cy="16" r="15" fill="url(#rim)" stroke="#542b0c"/>
      <circle cx="16" cy="16" r="12.6" fill="url(#face)" stroke="#291504"/>
      <g transform="translate(7 7) scale(.75)" fill="none" stroke="#fff3cc"
         stroke-linecap="round" stroke-linejoin="round" stroke-width="{weight}">{PATHS[name]}</g>
    </svg>"""
    return render_svg(svg, 28)


def button(name, label, callback):
    kind = SweepButton if name in ("launch", "confirm") else QPushButton
    widget = kind(label, objectName=name)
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


class SweepButton(QPushButton):
    """Trace the gold edge clockwise from twelve o'clock without moving the hit area."""
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.sweep = QVariantAnimation(self)
        self.sweep.setStartValue(0.)
        self.sweep.setEndValue(1.)
        self.sweep.valueChanged.connect(self.update_sweep)

    def update_sweep(self, _):
        self.update()

    def highlight(self, active):
        start = self.sweep.currentValue()
        self.sweep.stop()
        self.sweep.setStartValue(start)
        self.sweep.setEndValue(float(active))
        self.sweep.setDuration(round((580 if active else 170) * abs(active - start)))
        self.sweep.start()

    def enterEvent(self, event):
        super().enterEvent(event)
        self.highlight(True)

    def leaveEvent(self, event):
        super().leaveEvent(event)
        self.highlight(False)

    def progress(self):
        if not self.isEnabled():
            return 0
        if self.hasFocus() and not self.underMouse():
            return 1
        return self.sweep.currentValue()

    def paintEvent(self, event):
        super().paintEvent(event)
        progress = self.progress()
        if not progress or self.property("busy"):
            return
        with QPainter(self) as painter:
            painter.setRenderHint(QPainter.Antialiasing)
            bounds = QRectF(self.rect())
            sector = QPainterPath()
            sector.moveTo(bounds.center())
            radius = self.width()
            sector.arcTo(bounds.adjusted(-radius, -radius, radius, radius), 90, -360 * progress)
            painter.setClipPath(sector)
            painter.setPen(QPen(QColor("#fff59a"), 2))
            painter.drawRoundedRect(bounds.adjusted(1, 1, -1, -1), 10, 10)


class RingButton(SweepButton):
    def __init__(self, name, callback, label):
        super().__init__(objectName=name)
        self.clicked.connect(callback)
        self.face = title_pixmap(name)
        self.setIcon(QIcon(self.face))
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.TabFocus)
        self.setAccessibleName(label)
        self.setToolTip(label)
        self.setFixedSize(QSize(32, 32) if name == "back" else QSize(42, 41))

    def paintEvent(self, event):
        progress = self.progress()
        scale = .95 if self.isDown() else 1 + .11 * min(1, progress * 3)
        with QPainter(self) as painter:
            painter.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
            painter.translate(self.width() // 2, self.height() // 2)
            painter.scale(scale, scale)
            painter.setOpacity(1 if self.isEnabled() else .45)
            painter.drawPixmap(-14, -14, self.face)
            if progress:
                for color, width in (("#60ffbb33", 3.5), ("#fff59a", 1.6)):
                    painter.setPen(QPen(QColor(color), width, Qt.SolidLine, Qt.RoundCap))
                    painter.drawArc(QRectF(-12.2, -12.2, 24.4, 24.4), 90 * 16, round(-5760 * progress))


class TitleBar(QWidget):
    def __init__(self, window):
        super().__init__(objectName="bar")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(6, 0, 3, 0)
        layout.setSpacing(0)
        self.setFixedHeight(42)
        self.menu = button("menu", "", window.toggle_sidebar)
        self.menu.setCheckable(True)
        self.menu.setFixedSize(32, 32)
        self.menu.setIconSize(QSize(18, 18))
        self.menu.setAccessibleName("Toggle navigation")
        self.menu.setToolTip("Toggle navigation")
        layout.addWidget(self.menu)
        layout.addSpacing(7)
        self.mark = QLabel()
        layout.addWidget(self.mark)
        layout.addSpacing(8)
        layout.addWidget(QLabel("W101", objectName="wordmark"))
        layout.addSpacing(4)
        layout.addWidget(QLabel("Launcher", objectName="muted"))
        layout.addStretch()
        self.controls = {}
        for name, callback in (("settings", window.toggle_settings),
                               ("minimize", window.showMinimized), ("close", window.close)):
            control = RingButton(name, callback, "Close launcher" if name == "close" else name.title())
            layout.addWidget(control)
            self.controls[name] = control
        self.settings = self.controls["settings"]

    def editing(self, opened):
        self.settings.setVisible(not opened)
        self.menu.setEnabled(not opened)

    def recolor(self, colors):
        self.menu.setIcon(QIcon(pixmap("menu", colors["text"])))
        self.mark.setPixmap(pixmap("brand", colors["brand"], 19))

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            w = self.window()
            if w.overlay.active:
                w.overlay.drag = w.shell.mapFromGlobal(event.globalPosition().toPoint())
            else:
                w.windowHandle().startSystemMove()

    def mouseMoveEvent(self, event):
        if event.buttons() & Qt.LeftButton:
            self.window().overlay.drag_panel(event.globalPosition().toPoint())

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.window().overlay.drag_panel(event.globalPosition().toPoint(), release=True)

    def mouseDoubleClickEvent(self, event):
        overlay = self.window().overlay
        if event.button() == Qt.LeftButton and overlay.active:
            overlay.drag = None
            overlay.save_position(overlay.placement.DEFAULT)
            overlay.place_panel()
        else:
            super().mouseDoubleClickEvent(event)


class Sidebar(QWidget):
    """Clip the fixed-width navigation as it slides out from the main panel."""
    selected = Signal(str)
    WIDTH = 184
    INSET = 16
    GUTTER = 12
    ICONS = {"Home": "house", "Trivia": "grimoire", "Gardening": "sprout", "Questing": "quest",
             "Pets": "familiar", "Gear": "helmet"}

    def __init__(self, sections, parent):
        super().__init__(parent)
        self.exposed = 0
        self.overlay = False
        self.hide()
        self.scrim = button("sidebarScrim", "", lambda: parent.toggle_sidebar(False))
        self.scrim.setParent(self)
        self.scrim.setFocusPolicy(Qt.NoFocus)
        self.scrim.setAccessibleName("Close navigation")
        self.scrim.hide()
        self.drawer = QFrame(self, objectName="sidebar")
        self.shadow = QGraphicsDropShadowEffect(self.drawer)
        self.shadow.setBlurRadius(12)
        self.shadow.setOffset(0, 3)
        self.drawer.setGraphicsEffect(self.shadow)
        layout = QVBoxLayout(self.drawer)
        layout.setContentsMargins(10, 8, 16, 6)
        layout.setSpacing(3)
        layout.addWidget(QLabel("Sections", objectName="navTitle"))
        layout.addSpacing(4)
        self.items = {}
        for name in sections:
            item = button("navItem", "  " + name, lambda checked, key=name: self.selected.emit(key))
            item.setAccessibleName(name)
            item.setCheckable(True)
            item.setFixedHeight(34)
            item.setIconSize(QSize(18, 18))
            self.items[name] = item
            layout.addWidget(item)
        layout.addStretch()
        self.shade = QFrame(self, objectName="sidebarShade")
        self.shade.setAttribute(Qt.WA_TransparentForMouseEvents)

    def place(self, shell, title_height, overlay):
        if overlay != self.overlay:
            self.overlay = overlay
            self.drawer.setObjectName("sidebarOverlay" if overlay else "sidebar")
            self.drawer.style().unpolish(self.drawer)
            self.drawer.style().polish(self.drawer)
        top = title_height if overlay else 0
        inset = 0 if overlay else self.INSET
        self.setGeometry(shell.x() if overlay else 0, shell.y() + top,
                         shell.width() if overlay else self.WIDTH, shell.height() - top)
        self.scrim.setGeometry(self.rect())
        self.scrim.setVisible(overlay)
        self.drawer.setFixedSize(self.WIDTH - self.GUTTER, self.height() - 2 * inset)
        self.reveal(self.exposed)

    def reveal(self, width):
        self.exposed = width
        if self.overlay:
            self.drawer.move(width - self.WIDTH, 0)
            self.shade.hide()
        else:
            self.drawer.move(self.WIDTH - width + self.GUTTER, self.INSET)
            # Keep the shadow at the main panel's edge as the drawer slides.
            depth = max(0, min(22, width - self.GUTTER))
            self.shade.setGeometry(self.WIDTH - depth, self.INSET, depth, self.drawer.height())
            self.shade.setVisible(depth > 0)

    def recolor(self, colors):
        self.shadow.setColor(QColor(colors["shadow"]))
        for name, item in self.items.items():
            item.setIcon(QIcon(pixmap(self.ICONS[name], colors["secondary"])))

    def set_current(self, section):
        for name, item in self.items.items():
            item.setChecked(section == name)

    def keyPressEvent(self, event):
        items = list(self.items.values())
        current = self.focusWidget()
        if current in items:
            if event.key() in (Qt.Key_Up, Qt.Key_Down):
                step = 1 if event.key() == Qt.Key_Down else -1
                items[(items.index(current) + step) % len(items)].setFocus()
                return
            if event.key() in (Qt.Key_Enter, Qt.Key_Return):
                current.click()
                return
        super().keyPressEvent(event)


def rounded_menu(parent):
    menu = QMenu(parent)
    menu.setWindowFlag(Qt.NoDropShadowWindowHint)
    menu.setAttribute(Qt.WA_TranslucentBackground)
    return menu


class Selector(QPushButton):
    """A keyboard-accessible button that opens a menu of allowed choices."""
    changed = Signal(str)

    def __init__(self, title, choices):
        super().__init__(objectName="field")
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedHeight(37)
        self.setFocusPolicy(Qt.TabFocus)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(11, 0, 10, 0)
        layout.setSpacing(9)
        self.label = QLabel()
        self.arrow = QLabel()
        layout.addWidget(self.label)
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
        self.arrow.setPixmap(pixmap("down", colors["muted"], 16))
        self.check = QIcon(pixmap("check", colors["text"]))

    def set_value(self, value):
        self.label.setText(value)
        self.setAccessibleName(f"{self.title}, {value}")

    def open_menu(self):
        menu = rounded_menu(self)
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
