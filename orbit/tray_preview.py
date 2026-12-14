"""Paired artwork from the same renderer used by both notification icons."""

from itertools import product

from PySide6.QtCore import QRect, Qt
from PySide6.QtGui import QColor, QImage, QPainter

from .fonts import available_tray_font, ui_font
from .icons import battery_icon
from .settings import OPTIONS, Preferences


def render_tray_preview(path):
    modes = (("receiver", "2.4G"), ("wired", "有线"), ("bluetooth", "蓝牙"))
    image = QImage(800, 384 * len(modes), QImage.Format_ARGB32)
    p = QPainter(image)
    face = available_tray_font(Preferences().data["tray_font"])
    styles = next(items for key, _, items in OPTIONS if key == "tray")
    rows = [(title, style, 68) for title, style in styles] + [("未读到电量", "meter", None)]
    for (index, (connection, label)), dark in product(enumerate(modes), (False, True)):
        p.resetTransform()
        p.translate(0, 384 * index)
        x = int(dark) * 400
        p.fillRect(x, 0, 400, 384, QColor("#23262C" if dark else "#F5F6F9"))
        p.setFont(ui_font(13, 500))
        p.setPen(QColor("#C5CAD4" if dark else "#585D66"))
        theme = "深色" if dark else "浅色"
        p.drawText(x + 19, 31, theme + " · " + label)
        for col, title in ((165, "鼠标"), (255, "键盘"), (345, "原尺寸")):
            p.drawText(QRect(x + col - 40, 10, 80, 31), Qt.AlignCenter, title)
        p.fillRect(x + 19, 45, 362, 1, QColor("#393C42" if dark else "#DADDE1"))
        p.setPen(QColor("#F7F8FB" if dark else "#17191D"))
        for row, (title, style, level) in enumerate(rows):
            y = 76 + 55 * row
            p.drawText(x + 19, y + 5, title)
            for j, kind in enumerate(("mouse", "keyboard")):
                icon = battery_icon(style, level, False, dark, face, kind, connection)
                for col, size in ((165 + 90 * j, 40), (330 + 30 * j, 16)):
                    p.drawPixmap(x + col - size // 2, y - size // 2, icon.pixmap(size, size))
    p.end()
    if not image.save(str(path)):
        raise OSError("Cannot save preview")
    return 0
