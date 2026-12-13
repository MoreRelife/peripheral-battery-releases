import os
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QFont, QFontDatabase, QFontMetricsF, QPainterPath, QPen
from PySide6.QtWidgets import QApplication

from .paths import ROOT
from .settings import DEFAULT_FONT, TRAY_FONTS

FAMILY = "Microsoft YaHei UI"


def load_fonts():
    global FAMILY
    QFontDatabase.addApplicationFont(str(ROOT / "assets" / "Inter.ttf"))
    QFontDatabase.addApplicationFont(str(ROOT / "assets" / "Manrope.ttf"))
    QFontDatabase.addApplicationFont(str(ROOT / "assets" / "HarmonyOS_Sans_Medium.ttf"))
    path = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts/NotoSansSC-VF.ttf"
    if path.is_file():
        idx = QFontDatabase.addApplicationFont(str(path))
        if idx >= 0:
            FAMILY = "Noto Sans SC"
    for name in ("MiSans-Regular.otf", "msyh.ttc"):
        installed = path.parent / name
        if installed.is_file():
            QFontDatabase.addApplicationFont(str(installed))
    QApplication.setFont(ui_font(14))


def available_tray_font(key):
    if TRAY_FONTS.get(key) in QFontDatabase.families():
        return key
    return DEFAULT_FONT


def screen_font(font):
    # Avoid RGB fringes on the transparent popover, including fractional scaling.
    font.setStyleStrategy(QFont.PreferAntialias | QFont.NoSubpixelAntialias)
    font.setHintingPreference(QFont.PreferVerticalHinting)
    return font


def ui_font(size, weight=400):
    f = QFont(FAMILY)
    f.setPixelSize(max(9, round(size)))
    f.setWeight(QFont.Weight(weight))
    if FAMILY == "Noto Sans SC":
        f.setVariableAxis(QFont.Tag.fromString("wght"), weight)
    return screen_font(f)


def panel_font(face, size, weight=450):
    font = QFont()
    font.setFamilies([TRAY_FONTS[face], FAMILY, "Microsoft YaHei UI"])
    font.setPixelSize(size)
    font.setWeight(QFont.Weight(weight))
    if face in ("manrope", "inter"):
        font.setVariableAxis(QFont.Tag.fromString("wght"), weight)
    if face == "inter":
        font.setVariableAxis(QFont.Tag.fromString("opsz"), min(size, 32))
    return screen_font(font)


def paint_text(painter, position, text):
    """Windows can use LCD subpixels even for a translucent widget. Fill outlines instead."""
    if not text:
        return
    outline = QPainterPath()
    font = painter.font()
    weight = font.weight()
    if font.family() == "MiSans":
        # MiSans Regular has no bold master. Avoid synthetic bold plus a second stroke.
        font.setWeight(QFont.Normal)
    color = painter.pen().color()
    outline.addText(position, font, text)
    outline.setFillRule(Qt.WindingFill)
    painter.fillPath(outline, color)
    if font.family() == "MiSans" and weight > 400:
        width = (weight - 400) * font.pixelSize() / 5100
        painter.strokePath(outline, QPen(color, width, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))


def centered_text(painter, bounds, text):
    metrics = QFontMetricsF(painter.font())
    pos = bounds.center()
    pos.setX(pos.x() - metrics.horizontalAdvance(text) / 2)
    pos.setY(pos.y() + (metrics.ascent() - metrics.descent()) / 2)
    paint_text(painter, pos, text)
