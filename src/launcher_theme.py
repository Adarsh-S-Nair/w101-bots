"""Semantic colors shared by the stylesheet, vector icons and activity rows."""
from functools import cache
from string import Template

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QFontDatabase, QLinearGradient, QPainter, QPen
from PySide6.QtWidgets import QApplication, QFrame

from src.launcher import ROOT

DARK = dict(
    paperCenter="#1b1613", paperEdge="#2e2118", brand="#f2cd84",
    glow="#111111",
    warningField="#30281f",
    shadow="#99000000", seam="rgba(0, 0, 0, 185)", falloff="rgba(0, 0, 0, 61)",
    surface="#111111", border="#393939", text="#f7f5f0", secondary="#dedede",
    muted="#adaba7", dim="#898989", field="#202020", hover="#2d2d2d",
    focus="#393939", menu="#262626", track="#393939", log="#0e0e0e",
    primary="#ffffff", ink="#000000", over="#e5e5e5", pressed="#cacaca",
    success="#71d6a3", active="#71b5ff", warning="#ffc47d", error="#ff9898", info="#f2cd84",
)
LIGHT = dict(
    paperCenter="#fff5dc", paperEdge="#edcf99", brand="#834708",
    glow="#f5e2be",
    warningField="#fff3df",
    shadow="#40000000", seam="rgba(0, 0, 0, 48)", falloff="rgba(0, 0, 0, 15)",
    surface="#fff8ea", border="#dac7a9", text="#302034", secondary="#404040",
    muted="#705e57", dim="#816f65", field="#f5ead5", hover="#eedfc6",
    focus="#e7d4b6", menu="#fff9eb", track="#d9c6aa", log="#f9edd9",
    primary="#000000", ink="#ffffff", over="#242424", pressed="#393939",
    success="#167344", active="#1869ce", warning="#975300", error="#ae3232", info="#665398",
)


@cache
def body_font():
    """Register the desktop's bundled typeface after QApplication starts."""
    path = ROOT / "desktop" / "src" / "fonts" / "nunito.ttf"
    return "Nunito" if QFontDatabase.addApplicationFont(str(path)) >= 0 else "Segoe UI"


@cache
def heading_font():
    # Qt on Windows cannot read the compressed web font.
    path = ROOT / "desktop" / "src" / "fonts" / "skranji.ttf"
    return "Skranji" if QFontDatabase.addApplicationFont(str(path)) >= 0 else body_font()


class GoldFrame(QFrame):
    """Paint one continuous highlight around the shell and the in-game panels."""
    RADIUS = 14
    RIM = 2

    def paintEvent(self, event):
        super().paintEvent(event)
        # A stylesheet gradient restarts on each side and corner of a border.
        gold = QLinearGradient(0, 0, self.width(), self.height())
        for offset, color in ((0, "#ae651c"), (.16, "#fff1a9"), (.33, "#ffbf42"),
                              (.51, "#ae651c"), (.72, "#ffe383"), (1, "#b97624")):
            gold.setColorAt(offset, QColor(color))
        inset = self.RIM / 2
        bounds = QRectF(self.rect()).adjusted(inset, inset, -inset, -inset)
        radius = self.RADIUS - inset
        with QPainter(self) as painter:
            painter.setRenderHint(QPainter.Antialiasing)
            painter.setPen(QPen(QColor("#703810"), self.RIM))
            painter.drawRoundedRect(bounds, radius, radius)
            painter.setPen(QPen(gold, self.RIM - .5))
            painter.drawRoundedRect(bounds, radius, radius)


def colors_for(theme):
    if theme == "System":
        return LIGHT if QApplication.styleHints().colorScheme() == Qt.ColorScheme.Light else DARK
    return LIGHT if theme == "Light" else DARK


def stylesheet(colors):
    template = Template((ROOT / "assets/launcher.qss").read_text(encoding="utf-8"))
    chart = (ROOT / "assets/launcher-chart.svg").as_posix()
    return template.substitute(colors, bodyFont=body_font(), headingFont=heading_font(), rim=GoldFrame.RIM,
                               chart=f'url("{chart}")' if colors == DARK else "none")
