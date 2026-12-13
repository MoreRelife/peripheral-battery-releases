"""Tray popover. All dimensions are logical pixels."""

import math

from PySide6.QtCore import QEvent, QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QAction, QColor, QFontMetricsF, QKeySequence, QPainter
from PySide6.QtWidgets import QToolButton, QWidget

from .artwork import DARK, LIGHT, draw_gauge, latin, stroke
from .fonts import ui_font


class Tool(QToolButton):
    def __init__(self, kind, label, parent):
        super().__init__(parent)
        self.kind = kind
        self.setFixedSize(34, 34)
        self.setAccessibleName(label)
        self.setToolTip(label)
        self.setCursor(Qt.PointingHandCursor)
        self.keyboard_focus = False
        self.angle = 0
        self.spin = QTimer(self)
        self.spin.setInterval(40)
        self.spin.timeout.connect(self.advance)

    def advance(self):
        self.angle = (self.angle + 15) % 360
        self.update()

    def set_busy(self, busy):
        self.setEnabled(not busy)
        if busy and self.isVisible():
            if not self.spin.isActive():
                self.spin.start()
        else:
            self.spin.stop()
            self.angle = 0

    def hideEvent(self, event):
        self.spin.stop()
        super().hideEvent(event)

    def showEvent(self, event):
        if not self.isEnabled():
            self.spin.start()
        super().showEvent(event)

    def focusInEvent(self, event):
        self.keyboard_focus = event.reason() in (Qt.TabFocusReason, Qt.BacktabFocusReason)
        super().focusInEvent(event)

    def paintEvent(self, event):
        c = self.parentWidget().colors
        focused = self.hasFocus() and self.keyboard_focus
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing)
            p.translate(17, 17 + int(self.isDown()))
            if self.underMouse() or focused or self.isDown():
                p.setPen(stroke(c["accent"], 1.4) if focused else Qt.NoPen)
                p.setBrush(QColor(c["hover"]))
                p.drawEllipse(QPointF(), 15, 15)
            p.setBrush(Qt.NoBrush)
            p.setPen(stroke(c["accent"] if not self.isEnabled() else c["ink"], 1.65))
            if self.kind == "refresh":
                p.rotate(self.angle)
                p.drawArc(QRectF(-7, -7, 14, 14), 42 * 16, 295 * 16)
                p.drawPolyline([QPointF(1.8, -4.5), QPointF(6, -4.5), QPointF(6, -8.7)])
            else:
                points = []
                for tooth in range(8):
                    for angle, r in ((-17, 6.7), (-8, 8.5), (8, 8.5), (17, 6.7)):
                        a = math.radians(tooth * 45 + angle)
                        points.append(QPointF(math.cos(a) * r, math.sin(a) * r))
                p.drawPolygon(points)
                p.drawEllipse(QPointF(), 2.9, 2.9)


class Panel(QWidget):
    refreshRequested = Signal()
    settingsRequested = Signal()
    focusLost = Signal()
    hideRequested = Signal()
    dismissRequested = Signal()
    M = 12
    WIDTH = 374
    HEADER = 52
    ROW = 86
    SETTINGS_HEIGHT = 382

    def __init__(self):
        super().__init__(None, Qt.Tool | Qt.FramelessWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setWindowTitle("外设电量")
        self.setAccessibleName("外设电量")
        self.colors = LIGHT
        self.settings_open = False
        self.refresh_button = Tool("refresh", "刷新电量  Ctrl+R", self)
        self.settings_button = Tool("settings", "设置", self)
        self.refresh_button.clicked.connect(self.refreshRequested)
        self.settings_button.clicked.connect(self.settingsRequested)
        self.refresh_button.move(self.M + self.WIDTH - 86, self.M + 9)
        self.settings_button.move(self.M + self.WIDTH - 48, self.M + 9)
        self.set_devices([], scanning=True)
        for shortcut, callback in (
            ("Escape", self.dismissRequested.emit),
            ("Ctrl+R", self.refresh_button.click),
        ):
            action = QAction(self)
            action.setShortcut(QKeySequence(shortcut))
            action.setShortcutContext(Qt.WidgetWithChildrenShortcut)
            action.triggered.connect(callback)
            self.addAction(action)

    def apply_theme(self, dark):
        palette = DARK if dark else LIGHT
        if self.colors is not palette:
            self.colors = palette
            self.refresh_button.update()
            self.settings_button.update()
            self.update()

    def set_devices(self, devices, busy=False, scanning=False, footer="", failed=False):
        self.devices = devices
        self.failed = failed
        self.scanning, self.note = scanning, footer
        self.refresh_button.set_busy(busy)
        self.setAccessibleDescription("\n".join(s.tooltip() for s in devices) or self.empty_title())
        self.layout_panel()

    def empty_title(self):
        if self.failed:
            return "设备查询失败"
        return "正在检测外设…" if self.scanning else "未检测到支持的设备"

    def layout_panel(self):
        height = self.HEADER + max(1, len(self.devices)) * self.ROW + 14
        self.resize(
            self.WIDTH + 2 * self.M,
            (self.SETTINGS_HEIGHT if self.settings_open else height) + 2 * self.M,
        )
        self.update()

    def show_options(self, opened):
        self.settings_open = opened
        self.refresh_button.setVisible(not opened)
        self.settings_button.setVisible(not opened)
        self.layout_panel()

    def draw_row(self, p, state, cy):
        c = self.colors
        draw_gauge(p, QPointF(58, cy), state.kind, state.percent, state.stale, c, state.connection)
        right = self.WIDTH - 33
        left = 101
        level = state.percent
        color = (
            "muted"
            if state.stale or level is None
            else ("critical" if level <= 10 else "low" if level <= 20 else "ink")
        )
        p.setPen(QColor(c[color]))
        if level is None:
            p.setPen(stroke(c["muted"], 2.6))
            p.drawLine(QPointF(right - 21, cy), QPointF(right - 2, cy))
            value_left = right - 22
        else:
            p.setFont(latin(18, 520))
            unit_width = QFontMetricsF(p.font()).horizontalAdvance("%")
            p.drawText(QPointF(right - unit_width, cy + 10), "%")
            p.setFont(latin(30, 570))
            value_left = (
                right - unit_width - 2 - QFontMetricsF(p.font()).horizontalAdvance(str(level))
            )
            p.drawText(QPointF(value_left, cy + 10), str(level))
        available = value_left - left - 10
        p.setFont(latin(16, 590))
        p.setPen(QColor(c["ink"]))
        p.drawText(
            QPointF(left, cy - 4),
            QFontMetricsF(p.font()).elidedText(state.model, Qt.ElideRight, available),
        )
        p.setFont(ui_font(13))
        p.setPen(QColor(c["muted"]))
        p.drawText(
            QPointF(left, cy + 18),
            QFontMetricsF(p.font()).elidedText(state.caption, Qt.ElideRight, available),
        )

    def paintEvent(self, event):
        with QPainter(self) as p:
            p.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing)
            p.translate(self.M, self.M)
            c = self.colors
            area = QRectF(0, 0, self.WIDTH, self.height() - 2 * self.M)
            p.setPen(Qt.NoPen)
            for r in range(10, 0, -1):
                p.setBrush(QColor(15, 21, 29, 2 + (10 - r) // 2))
                p.drawRoundedRect(area.adjusted(-r, 2 - r * 0.65, r, 2 + r * 0.92), 22 + r, 22 + r)
            p.setBrush(QColor(c["surface"]))
            p.setPen(stroke(c["edge"], 1))
            p.drawRoundedRect(area, 22, 22)
            if self.settings_open:
                return
            p.setPen(QColor(c["ink"]))
            p.setFont(ui_font(16, 600))
            p.drawText(QPointF(23, 32), "外设电量")
            if self.note:
                p.setFont(ui_font(12))
                p.setPen(QColor(c["muted"]))
                p.drawText(QPointF(100, 31), self.note)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(c["control"]))
            card = area.adjusted(14, self.HEADER, -14, -14)
            p.drawRoundedRect(card, 14, 14)
            if not self.devices:
                p.setPen(QColor(c["ink"]))
                p.setFont(ui_font(15, 500))
                p.drawText(card.translated(0, -11), Qt.AlignCenter, self.empty_title())
                p.setPen(QColor(c["muted"]))
                p.setFont(ui_font(13))
                hint = "按 Ctrl+R 重新查询" if self.failed else "接入键盘或鼠标后会自动显示"
                p.drawText(card.translated(0, 12), Qt.AlignCenter, hint)
            for i, state in enumerate(self.devices):
                y = self.HEADER + i * self.ROW
                if i:
                    p.fillRect(QRectF(101, y, self.WIDTH - 133, 1), QColor(c["line"]))
                self.draw_row(p, state, y + self.ROW / 2)

    def changeEvent(self, event):
        if (
            event.type() == QEvent.ActivationChange
            and self.isVisible()
            and not self.isActiveWindow()
            and not self.settings_open
        ):
            self.focusLost.emit()
        super().changeEvent(event)

    def closeEvent(self, event):
        self.hideRequested.emit()
        event.ignore()

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton and self.windowHandle():
            self.windowHandle().startSystemMove()
        super().mousePressEvent(event)
