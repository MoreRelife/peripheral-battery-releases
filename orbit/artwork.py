"""Shared panel palette and resolution-independent device artwork."""

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QLinearGradient, QPainterPath, QPen

LIGHT = {
    "ink": "#191D22",
    "muted": "#646B75",
    "surface": "#F3F5F7",
    "control": "#FFFFFF",
    "track": "#E3E8EC",
    "line": "#E2E6EA",
    "edge": "#CFD4D9",
    "green": "#079768",
    "bright": "#32D690",
    "low": "#AD6200",
    "critical": "#CE343C",
    "hover": "#E2E7EB",
    "accent": "#067452",
    "on_accent": "#FFFFFF",
}
DARK = {
    "ink": "#F6F7F9",
    "muted": "#B4BAC5",
    "surface": "#202226",
    "control": "#2D3035",
    "track": "#494F57",
    "line": "#42454A",
    "edge": "#4D5157",
    "green": "#27C38B",
    "bright": "#6CEEAF",
    "low": "#FFC065",
    "critical": "#FF858D",
    "hover": "#42474D",
    "accent": "#66E4B0",
    "on_accent": "#12261E",
}


def latin(size, weight=550):
    font = QFont("Inter")
    font.setPixelSize(size)
    font.setVariableAxis(QFont.Tag.fromString("opsz"), min(size, 32))
    font.setVariableAxis(QFont.Tag.fromString("wght"), weight)
    return font


def stroke(color, width):
    return QPen(QColor(color), width, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)


def shell(dark, height):
    gradient = QLinearGradient(0, -height, 0, height)
    gradient.setColorAt(0, QColor("#FAFBFE" if dark else "#59616B"))
    gradient.setColorAt(1, QColor("#BDC6D0" if dark else "#282F38"))
    return gradient


def draw_device(p, kind, dark):
    """Both glyphs fit inside a 42 px circle with the origin at its centre."""
    p.save()
    p.setPen(Qt.NoPen)
    cut = QColor("#33373C" if dark else "#F9FAFB")
    if kind == "keyboard":
        p.setBrush(shell(dark, 10))
        p.drawRoundedRect(QRectF(-18, -10, 36, 20), 3.6, 3.6)
        p.setBrush(cut)
        for y in (-7, -3, 1):
            for i in range(8):
                p.drawRoundedRect(QRectF(-15.3 + 4 * i, y, 2.65, 2.55), 0.65, 0.65)
        for x, w in ((-15.3, 2.65), (-11.3, 2.65), (-7.3, 14.6), (8.65, 2.65), (12.65, 2.65)):
            p.drawRoundedRect(QRectF(x, 5, w, 2.25), 0.7, 0.7)
    else:
        body = QPainterPath(QPointF(0, -16))
        body.cubicTo(8, -16, 10.3, -12, 9.8, -4)
        body.cubicTo(9.1, 4, 11, 7, 8.5, 12)
        body.cubicTo(5.5, 17.6, -5.5, 17.6, -8.5, 12)
        body.cubicTo(-11, 7, -9.1, 4, -9.8, -4)
        body.cubicTo(-10.3, -12, -8, -16, 0, -16)
        p.fillPath(body, shell(dark, 16))
        p.setPen(stroke(cut, 1))
        p.drawLine(QPointF(0, -16), QPointF(0, -3.1))
        split = QPainterPath(QPointF(-9.8, -4.5))
        split.cubicTo(-7, -2.6, 7, -2.6, 9.8, -4.5)
        p.drawPath(split)
        p.setPen(Qt.NoPen)
        p.setBrush(cut)
        p.drawRoundedRect(QRectF(-1.45, -12.6, 2.9, 6.4), 1.45, 1.45)
    p.restore()


def marker_color(dark):
    return QColor("#7BC7FF" if dark else "#1469BC")


def draw_plug(p, color):
    """Right-facing plug on a 6 × 5 grid, with a short lead on the left."""
    p.setPen(Qt.NoPen)
    p.setBrush(color)
    p.drawRoundedRect(QRectF(-2, 2, 3, 1), 0.5, 0.5)
    for y in (1, 3):
        p.drawRoundedRect(QRectF(3, y, 3, 1), 0.45, 0.45)
    body = QPainterPath(QPointF(4, 0))
    body.lineTo(4, 5)
    body.lineTo(2.1, 5)
    body.quadTo(0, 5, 0, 2.5)
    body.quadTo(0, 0, 2.1, 0)
    body.closeSubpath()
    p.drawPath(body)


def draw_bluetooth(p, color):
    """Bluetooth rune centered at the origin, with a seven-unit cap height."""
    path = QPainterPath(QPointF(-2, -2))
    for x, y in ((2, 1.6), (0, 3.3), (0, -3.3), (2, -1.6), (-2, 2)):
        path.lineTo(x, y)
    p.setBrush(Qt.NoBrush)
    p.setPen(stroke(color, 1.05))
    p.drawPath(path)


def draw_gauge(p, center, kind, level, stale, c, connection=""):
    p.save()
    p.translate(center)
    area = QRectF(-26, -26, 52, 52)
    p.setBrush(Qt.NoBrush)
    track = stroke(c["track"], 4.5)
    if level is None:
        track.setWidthF(3)
        track.setDashPattern([0.7, 1.4])
    p.setPen(track)
    p.drawEllipse(area)
    if level:
        gradient = QLinearGradient(0, -26, 0, 26)
        gradient.setColorAt(0, QColor(c["bright"]))
        gradient.setColorAt(1, QColor(c["green"]))
        pen = QPen(gradient, 4.5, Qt.SolidLine, Qt.RoundCap)
        if stale:
            pen.setColor(QColor(c["muted"]))
        elif level <= 20:
            pen.setColor(QColor(c["critical" if level <= 10 else "low"]))
        p.setPen(pen)
        if level == 100:
            p.drawEllipse(area)
        else:
            p.drawArc(area, 90 * 16, -round(level * 57.6))
    draw_device(p, kind, c is DARK)
    if connection in ("wired", "bluetooth"):
        p.translate(19, 19)
        p.setPen(stroke(c["control"], 2))
        p.setBrush(marker_color(c is DARK))
        p.drawEllipse(QPointF(), 10, 10)
        if connection == "bluetooth":
            p.scale(1.7, 1.7)
            draw_bluetooth(p, c["control"])
        else:
            p.rotate(-45)
            p.scale(1.65, 1.65)
            p.translate(-2, -2.5)
            draw_plug(p, QColor(c["control"]))
    p.restore()
