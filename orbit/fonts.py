import os
from pathlib import Path

from PySide6.QtGui import QFont, QFontDatabase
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


def ui_font(size, weight=400):
    f = QFont(FAMILY)
    f.setPixelSize(max(9, round(size)))
    f.setWeight(QFont.Weight(weight))
    if FAMILY == "Noto Sans SC":
        f.setVariableAxis(QFont.Tag.fromString("wght"), weight)
    return f
