"""Taskbar artwork rendered directly on each physical pixel grid."""

from functools import lru_cache
from math import hypot

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPainterPath, QPen, QPixmap

from .artwork import draw_bluetooth, draw_plug, marker_color
from .settings import DEFAULT_FONT, TRAY_FONTS

SIZES = (16, 20, 24, 28, 32, 36, 40, 48, 56, 64)
COMPACT_KEYS = ((0, 2), (3, 2), (6, 2))
METER_INK = ("#16824C", "#5DDD91")
METER_TRACK = ("#BFC4CB", "#646870")
INK = {
    "mouse": ("#17191D", "#F7F8FB"),
    "low": ("#885400", "#FFCA70"),
    "critical": ("#B92736", "#FF939F"),
    "stale": ("#60646D", "#BEC3CB"),
    "unknown": ("#60646D", "#BEC3CB"),
}


def taskbar_is_dark(fallback=False):
    try:
        import winreg

        key_path = r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize"
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path) as key:
            value = winreg.QueryValueEx(key, "SystemUsesLightTheme")[0]
        return value == 0 if value in (0, 1) else fallback
    except (ImportError, OSError, ValueError):
        return fallback


def tray_state(percent, stale):
    if percent is None:
        return "unknown"
    if stale:
        return "stale"
    if percent <= 10:
        return "critical"
    return "low" if percent <= 20 else "mouse"


@lru_cache(maxsize=384)
def number_path(label, small, face=DEFAULT_FONT):
    """Shape the whole label so kerning and typeface proportions survive."""
    font = QFont(TRAY_FONTS[face])
    font.setPixelSize(128)
    full = label == "100"
    if face in ("manrope", "inter"):
        font.setWeight(QFont.DemiBold)
        if face == "inter":
            font.setVariableAxis(QFont.Tag.fromString("opsz"), 14)
            weight = (690 if small else 630) if full else (680 if small else 590)
        else:
            weight = (625 if small else 615) if full else (605 if small else 590)
        font.setVariableAxis(QFont.Tag.fromString("wght"), weight)
    else:
        font.setWeight(QFont.Medium if face == "harmony" else QFont.Normal)
    if full:
        spacing = (6 if small else -2) if face == "inter" else (3 if small else 0)
        font.setLetterSpacing(QFont.AbsoluteSpacing, spacing)
    path = QPainterPath()
    path.addText(0, 0, font, label)
    path.setFillRule(Qt.WindingFill)
    return path


@lru_cache(maxsize=256)
def ink_radius(label, small, face):
    """Account for diagonal corners such as the 7 in 47."""
    path = number_path(label, small, face)
    center = path.boundingRect().center()
    return max(
        hypot(point.x() - center.x(), point.y() - center.y())
        for polygon in path.toSubpathPolygons()
        for point in polygon
    )


def number_bounds(label, size, style, face=DEFAULT_FONT):
    """Limit the ink area, with enough inset to clear the circular track."""
    path = number_path(label, size <= 20, face)
    box = path.boundingRect()
    unit = size / 16
    cap = {"ring": 7.15, "badge": 8, "meter": 7.5, "digits": 10}[style]
    limit = {"ring": 10.85, "badge": 13.25, "meter": 15, "digits": 15}[style]
    if label == "100":
        # Narrower cap height allows the zeros to sit closer to the edges.
        limit = {"ring": 11.6, "badge": 13.5}.get(style, limit)
    scale = min(round(cap * unit) / box.height(), limit * unit / box.width())
    if style == "ring":
        # Preserve a clear gap to the track, including at the diagonal corners.
        scale = min(scale, 6.2 * unit / ink_radius(label, size <= 20, face))
    width, height = box.width() * scale, box.height() * scale
    center = 5.75 * unit if style == "meter" else size / 2
    top = center - height / 2
    return QRectF(
        (size - width) / 2, top if style in ("ring", "badge") else round(top), width, height
    )


def paint_numerals(painter, label, size, style, color, face, bluetooth=False):
    if bluetooth and style == "digits":
        style = "meter"
    path = number_path(label, size <= 20, face)
    source = path.boundingRect()
    target = number_bounds(label, size, style, face)
    if bluetooth and style == "meter":
        # Align to the nine-pixel space above the Bluetooth symbol.
        target.moveTop(round((9 * size / 16 - target.height()) / 2))
    scale = target.height() / source.height()
    painter.save()
    painter.translate(target.topLeft())
    painter.scale(scale, scale)
    painter.translate(-source.topLeft())
    painter.fillPath(path, color)
    # The local MiSans Regular face has fine hairlines on 96 dpi displays.
    if face == "misans" and size <= 24 and style in ("meter", "digits") and label != "100":
        painter.setPen(QPen(color, 0.27 / scale, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        painter.setBrush(Qt.NoBrush)
        painter.drawPath(path)
    painter.restore()


def meter_rect(size):
    """Snap edges to physical pixels, including the 20 px icon at 125%."""
    inset = round(size / 16)
    height = round(3 * size / 16)
    return QRectF(inset, size - inset - height, size - 2 * inset, height)


def paint_level(painter, size, state, percent, dark, ring):
    unit = size / 16
    track = QColor(METER_TRACK[dark])
    accent = QColor(METER_INK[dark])
    if state in ("critical", "low"):
        accent = QColor(INK[state][int(dark)])
    if ring:
        thickness = unit * 1.25
        inset = thickness / 2
        bounds = QRectF(inset, inset, size - thickness, size - thickness)
        painter.setBrush(Qt.NoBrush)
        pen = QPen(track, thickness, Qt.SolidLine, Qt.RoundCap)
        if state == "stale":
            pen.setDashPattern([1.3, 1.6])
        painter.setPen(pen)
        painter.drawEllipse(bounds)
        if percent and state != "stale":
            pen.setColor(accent)
            painter.setPen(pen)
            painter.drawArc(bounds, 90 * 16, -round(percent * 57.6))
        return

    rect = meter_rect(size)
    radius = rect.height() / 2
    if state == "stale":
        painter.setPen(QPen(track, rect.height(), Qt.SolidLine, Qt.RoundCap))
        for center in (0.25, 0.5, 0.75):
            painter.drawPoint(QPointF(size * center, rect.center().y()))
        return
    # Clip a single pill to the actual capacity. A round pen would add two
    # caps to the fill, making an almost empty battery look much fuller.
    bar = QPainterPath()
    bar.addRoundedRect(rect, radius, radius)
    if percent != 100:
        painter.fillPath(bar, track)
    if percent:
        painter.save()
        if percent < 100:
            width = min(rect.width() - 1, max(1, round(rect.width() * percent / 100)))
            painter.setClipRect(QRectF(rect.left(), rect.top(), width, rect.height()))
        painter.fillPath(bar, accent)
        painter.restore()


def paint_badge(painter, size, color):
    """A continuous corner eases the straight edges into the rounded ends."""
    painter.save()
    painter.scale(size / 16, size / 16)
    shape = QPainterPath(QPointF(8, 0))
    shape.cubicTo(14.8, 0, 16, 1.2, 16, 8)
    shape.cubicTo(16, 14.8, 14.8, 16, 8, 16)
    shape.cubicTo(1.2, 16, 0, 14.8, 0, 8)
    shape.cubicTo(0, 1.2, 1.2, 0, 8, 0)
    painter.fillPath(shape, color)
    painter.restore()


def paint_battery(painter, percent, color, size, keyboard=False, compact=False):
    painter.save()
    painter.scale(size / 16, size / 16)
    if compact:
        painter.translate(0, -2)
    painter.setPen(QPen(color, 1.3))
    painter.setBrush(Qt.NoBrush)
    painter.drawRoundedRect(QRectF(1, 3.5, 12, 9), 2, 2)
    painter.drawLine(QPointF(15, 6.5), QPointF(15, 9.5))
    if percent:
        painter.fillRect(QRectF(3, 5.5, max(0.8, 8 * percent / 100), 5), color)
    if keyboard:
        painter.setPen(Qt.NoPen)
        painter.setBrush(color)
        bars = COMPACT_KEYS if compact else ((2, 2), (5, 4), (10, 2))
        if compact:
            painter.translate(0, 1)
        for x, w in bars:
            painter.drawRoundedRect(QRectF(x, 14, w, 1.45), 0.4, 0.4)
    painter.restore()


def device_symbol(p, size, kind, color):
    """Matching line icons for devices without a numeric reading."""
    p.save()
    p.scale(size / 16, size / 16)
    p.setPen(QPen(color, 1.3, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    p.setBrush(Qt.NoBrush)
    if kind == "keyboard":
        p.drawRoundedRect(QRectF(0.8, 2.9, 14.4, 10.2), 2.5, 2.5)
        p.setPen(Qt.NoPen)
        p.setBrush(color)
        for y in (5, 7.35):
            for x in (3, 5.85, 8.7, 11.55):
                p.drawRoundedRect(QRectF(x, y, 1.45, 1.35), 0.4, 0.4)
        p.drawRoundedRect(QRectF(4.7, 9.8, 6.6, 1.25), 0.62, 0.62)
    else:
        p.drawRoundedRect(QRectF(3, 0.85, 10, 14.3), 5, 5)
        p.drawLine(QPointF(8, 3.7), QPointF(8, 6.3))
    p.restore()


def key_outline(p, size, state, level, dark):
    unit = size / 16
    p.save()
    p.scale(unit, unit)
    path = QPainterPath()
    path.addRoundedRect(QRectF(0.65, 1.35, 14.7, 13.3), 3.45, 3.45)
    pen = QPen(QColor("#646870" if dark else "#BFC4CB"), 1.25, Qt.SolidLine, Qt.RoundCap)
    if state == "stale":
        pen.setDashPattern([1.3, 1.6])
    p.setPen(pen)
    p.setBrush(Qt.NoBrush)
    p.drawPath(path)
    if level and state != "stale":
        accent = QColor(
            INK[state][int(dark)]
            if state in ("critical", "low")
            else "#5DDD91"
            if dark
            else "#16824C"
        )
        pen.setColor(accent)
        p.setPen(pen)
        # Rotate the closed path's starting point to the top center.
        offset = 0.25 - (13.3 - 2 * 3.45) / (2 * path.length())
        end = offset + level / 100
        p.drawPath(path.trimmed(offset, min(1, end)))
        if end > 1:
            p.drawPath(path.trimmed(0, end - 1))
    p.restore()


def paint_bars(p, size, state, percent, dark, keyboard, compact, solid=None):
    """Leave the right half for the connection symbol. Keep three separate keys at 16 px."""
    unit = size / 16
    if solid is None:
        rect = meter_rect(size)
        thickness, y = rect.height(), rect.top()
    else:
        thickness = max(1.5, round(1.7 * unit))
        y = size - round(unit) - thickness
    p.save()
    p.setPen(Qt.NoPen)
    track = QColor(METER_TRACK[dark])
    accent = QColor(
        INK[state][int(dark)] if state in ("critical", "low") else METER_INK[dark]
    )
    bars = QPainterPath()
    segments = ((1, 3), (5, 6), (12, 3))
    if compact:
        segments = COMPACT_KEYS if keyboard else ((0, 8),)
    for x, w in segments:
        bars.addRoundedRect(QRectF(x * unit, y, w * unit, thickness), unit * 0.52, unit * 0.52)
    p.fillPath(bars, solid or track)
    if solid is None and percent and state != "stale":
        end = max(1, 8 * percent / 100) if compact else 1 + max(1, 14 * percent / 100)
        p.setClipRect(QRectF(0, 0, end * unit, size))
        p.fillPath(bars, accent)
    p.restore()


def wired_marker(p, size, dark, inline):
    p.save()
    p.scale(size / 16, size / 16)
    if inline:
        p.translate(10, 11)
    else:
        # Keep the knockout below the numerals on rings and filled badges.
        p.translate(10, 12)
        p.scale(1, 0.8)
        p.setCompositionMode(QPainter.CompositionMode_Clear)
        p.setPen(Qt.NoPen)
        p.setBrush(Qt.black)
        p.drawRoundedRect(QRectF(-1, -0.75, 9, 7), 2.6, 2.6)
        p.drawRoundedRect(QRectF(-3, 0.9, 4, 3.2), 1.5, 1.5)
        p.setCompositionMode(QPainter.CompositionMode_SourceOver)
    draw_plug(p, marker_color(dark))
    p.restore()


def bluetooth_marker(p, size, dark, cutout):
    p.save()
    p.scale(size / 16, size / 16)
    if cutout:
        p.setCompositionMode(QPainter.CompositionMode_Clear)
        p.setPen(Qt.NoPen)
        p.setBrush(Qt.black)
        p.drawRoundedRect(QRectF(10.1, 10.1, 8, 8), 1.25, 1.25)
        p.drawRoundedRect(QRectF(12.7, 9, 5, 7), 1, 1)
        p.setCompositionMode(QPainter.CompositionMode_SourceOver)
    color = marker_color(dark)
    if size == 16:
        # Preserve both openings in the rune at 96 dpi.
        for y, row in enumerate(("00100", "10110", "01101", "00110", "01101", "10110", "00100")):
            for x, pixel in enumerate(row):
                if pixel == "1":
                    p.fillRect(11 + x, 9 + y, 1, 1, color)
    else:
        p.translate(13.4, 13 if cutout else 12.75)
        p.scale(0.95, 0.77 if cutout else 0.83)
        draw_bluetooth(p, color)
    p.restore()


@lru_cache(maxsize=48)
def battery_icon(style, percent, stale, dark, face=DEFAULT_FONT, kind="mouse", connection=""):
    state = tray_state(percent, stale)
    foreground = QColor(INK[state][int(dark)])
    paper = QColor("#17191D" if dark else "#FFFFFF")
    keyboard = kind == "keyboard"
    bluetooth = connection == "bluetooth"
    compact = connection in ("wired", "bluetooth")
    inline = compact and percent is not None and style in ("meter", "digits", "battery")
    icon = QIcon()
    for size in SIZES:
        tile = QPixmap(size, size)
        tile.fill(Qt.transparent)
        p = QPainter(tile)
        p.setRenderHint(QPainter.Antialiasing)
        u = size / 16
        if percent is None:
            device_symbol(p, size, kind, foreground)
        elif style == "battery":
            paint_battery(p, percent, foreground, size, keyboard, compact)
        else:
            color = foreground
            if style == "badge":
                color = paper
                if keyboard:
                    p.setPen(Qt.NoPen)
                    p.setBrush(foreground)
                    p.drawRoundedRect(QRectF(0, u, 16 * u, 14 * u), 3 * u, 3 * u)
                    p.setBrush(paper)
                    x, width = (2, 4) if compact else (5, 6)
                    p.drawRoundedRect(QRectF(x * u, 12.2 * u, width * u, u), u / 2, u / 2)
                else:
                    paint_badge(p, size, foreground)
                if keyboard or compact:
                    p.translate(0, -u)
            if bluetooth and not inline:
                # Inset the label away from the badge or ring cutout.
                p.translate(7.55 * u, 7 * u)
                p.scale(0.92, 0.92)
                p.translate(-8 * u, -8 * u)
            elif inline and not bluetooth:
                p.translate(0, -round(u if style == "meter" else 2 * u))
            elif not compact and keyboard and style == "digits":
                p.translate(0, -u)
            paint_numerals(p, str(percent), size, style, color, face, bluetooth)
            p.resetTransform()
            if style == "ring":
                if keyboard:
                    key_outline(p, size, state, percent, dark)
                else:
                    paint_level(p, size, state, percent, dark, True)
            elif inline or (style == "meter" and keyboard):
                solid = foreground if style == "digits" else None
                paint_bars(p, size, state, percent, dark, keyboard, compact, solid)
            elif style == "meter":
                paint_level(p, size, state, percent, dark, False)
            elif keyboard and style == "digits":
                p.setPen(Qt.NoPen)
                p.setBrush(foreground)
                for x, w in ((3, 2), (6, 4), (11, 2)):
                    p.drawRoundedRect(QRectF(x * u, 13.4 * u, w * u, 1.45 * u), 0.4 * u, 0.4 * u)
        if bluetooth:
            bluetooth_marker(p, size, dark, not inline or style == "battery")
        elif connection == "wired":
            wired_marker(p, size, dark, inline)
        if percent is not None and state == "stale" and style not in ("meter", "ring"):
            p.setPen(Qt.NoPen)
            p.setBrush(QColor("#FFD17A" if dark else "#945000"))
            dot = max(2, round(size * 0.17))
            p.drawEllipse(QRectF(size - dot, 0, dot, dot))
        p.end()
        icon.addPixmap(tile)
    return icon
