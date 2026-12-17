"""Semantic colors shared by the stylesheet, vector icons and activity rows."""
from string import Template

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from src.launcher import ROOT

DARK = dict(
    warningField="#30281f",
    shadow="#99000000", seam="rgba(0, 0, 0, 185)", falloff="rgba(0, 0, 0, 61)",
    surface="#171717", border="#404040", text="#f5f5f5", secondary="#d4d4d4",
    muted="#adadad", dim="#848484", field="#252525", hover="#303030",
    focus="#393939", menu="#262626", track="#444444", log="#131313",
    primary="#ffffff", ink="#000000", over="#e5e5e5", pressed="#cacaca",
    success="#71d6a3", active="#71b5ff", warning="#ffc47d", error="#ff9898", info="#c1b8eb",
)
LIGHT = dict(
    warningField="#fff3df",
    shadow="#40000000", seam="rgba(0, 0, 0, 48)", falloff="rgba(0, 0, 0, 15)",
    surface="#ffffff", border="#d4d4d4", text="#191919", secondary="#363636",
    muted="#616161", dim="#757575", field="#f2f2f2", hover="#eaeaea",
    focus="#e2e2e2", menu="#f6f6f6", track="#c5c5c5", log="#fafafa",
    primary="#000000", ink="#ffffff", over="#242424", pressed="#393939",
    success="#167344", active="#1869ce", warning="#975300", error="#ae3232", info="#665398",
)


def colors_for(theme):
    if theme == "System":
        return LIGHT if QApplication.styleHints().colorScheme() == Qt.ColorScheme.Light else DARK
    return LIGHT if theme == "Light" else DARK


def stylesheet(colors):
    return Template((ROOT / "assets/launcher.qss").read_text(encoding="utf-8")).substitute(colors)
