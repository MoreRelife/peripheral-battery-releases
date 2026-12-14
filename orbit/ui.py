"""Tray popover. All dimensions are logical pixels."""

import math

from PySide6.QtCore import QEvent, QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QAction, QColor, QFontMetricsF, QIcon, QKeySequence, QPainter
from PySide6.QtWidgets import QToolButton, QWidget

from .artwork import DARK, LIGHT, draw_gauge, stroke
from .fonts import centered_text, paint_text, panel_font
from .paths import ROOT
from .profiles import A7X_ULTRA
from .settings import DEFAULT_FONT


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
    WIDTH = 396
    HEADER = 56
    ROW = 100
    GAP = 9
    SETTINGS_HEIGHT = 382

    def __init__(self):
        super().__init__(None, Qt.Tool | Qt.FramelessWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setWindowTitle("外设电量")
        self.setAccessibleName("外设电量")
        self.colors = LIGHT
        self.face = None
        self.apply_font(DEFAULT_FONT)
        self.logo = QIcon(str(ROOT / "assets/application.ico")).pixmap(128, 128)
        self.settings_open = False
        self.refresh_button = Tool("refresh", "刷新电量  Ctrl+R", self)
        self.settings_button = Tool("settings", "设置", self)
        self.refresh_button.clicked.connect(self.refreshRequested)
        self.settings_button.clicked.connect(self.settingsRequested)
        self.refresh_button.move(self.M + self.WIDTH - 88, self.M + 11)
        self.settings_button.move(self.M + self.WIDTH - 48, self.M + 11)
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

    def apply_font(self, face):
        if self.face != face:
            self.face = face
            self.setFont(panel_font(face, 14))
            self.update()

    def typeface(self, size, weight=450):
        return panel_font(self.face, size, weight)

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
        count = max(1, len(self.devices))
        height = self.HEADER + count * self.ROW + (count - 1) * self.GAP + 14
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
        draw_gauge(p, QPointF(59, cy), state.kind, state.percent, state.stale, c,
                   state.connection, state.usb_powered)
        right = self.WIDTH - 32
        left = 104
        level = state.percent
        color = (
            "muted"
            if state.stale or level is None
            else ("critical" if level <= 10 else "low" if level <= 20 else "ink")
        )
        p.setPen(QColor(c[color]))
        if state.usb_powered:
            # Use the whole row for the model and plug badge, no battery placeholder.
            value_left = right + 10
        elif level is None:
            p.setPen(stroke(c["muted"], 2.6))
            p.drawLine(QPointF(right - 21, cy), QPointF(right - 2, cy))
            value_left = right - 22
        else:
            p.setFont(self.typeface(18, 580))
            unit_width = QFontMetricsF(p.font()).horizontalAdvance("%")
            paint_text(p, QPointF(right - unit_width, cy + 10), "%")
            p.setFont(self.typeface(32, 610))
            value_left = (
                right - unit_width - 2 - QFontMetricsF(p.font()).horizontalAdvance(str(level))
            )
            paint_text(p, QPointF(value_left, cy + 10), str(level))
        available = value_left - left - 10
        performance = state.performance
        p.setFont(self.typeface(17, 620))
        p.setPen(QColor(c["ink"]))
        name_y = cy - (17 if performance else 5)
        tag = state.transport_tag
        tag_font = self.typeface(12, 580)
        tag_width = math.ceil(QFontMetricsF(tag_font).horizontalAdvance(tag)) + 13 if tag else 0
        metrics = QFontMetricsF(p.font())
        # Keep the Ultra suffix visible next to the USB badge and percentage.
        display_name = "迈从 A7X Ultra" if state.model == A7X_ULTRA else state.model
        name_width = available - tag_width - (8 if tag else 0)
        if state.usb_powered:
            for size in (16, 15, 14):
                if metrics.horizontalAdvance(display_name) <= name_width:
                    break
                p.setFont(self.typeface(size, 620))
                metrics = QFontMetricsF(p.font())
        title = metrics.elidedText(display_name, Qt.ElideRight, name_width)
        paint_text(p, QPointF(left, name_y), title)
        if tag:
            tag_x = left + math.ceil(metrics.horizontalAdvance(title)) + 8
            capsule = QRectF(tag_x, name_y - 16, tag_width, 21)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(c["tag"]))
            p.drawRoundedRect(capsule, 6, 6)
            p.setPen(QColor(c["tag_ink"]))
            p.setFont(tag_font)
            centered_text(p, capsule, tag)
        if performance:
            p.setFont(self.typeface(14, 520))
            dim = state.cached_settings if state.is_a7x_receiver else state.stale and state.data
            p.setPen(QColor(c["muted" if dim else "ink"]))
            if QFontMetricsF(p.font()).horizontalAdvance(performance) > available:
                p.setFont(self.typeface(13, 500))
            metrics = QFontMetricsF(p.font())
            if metrics.horizontalAdvance(performance) > available:
                performance = performance.replace("回报率 ", "")
            paint_text(p, QPointF(left, cy + 6), metrics.elidedText(performance, Qt.ElideRight, available))
        p.setFont(self.typeface(13, 470))
        p.setPen(QColor(c["muted"]))
        paint_text(
            p,
            QPointF(left, cy + (28 if performance else 20)),
            QFontMetricsF(p.font()).elidedText(state.panel_status, Qt.ElideRight, right - left),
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
            p.setRenderHint(QPainter.SmoothPixmapTransform)
            p.drawPixmap(QRectF(19, 16, 24, 24), self.logo, QRectF(self.logo.rect()))
            p.setFont(self.typeface(17, 620))
            paint_text(p, QPointF(52, 34), "外设电量")
            if self.note:
                p.setFont(self.typeface(12))
                p.setPen(QColor(c["muted"]))
                paint_text(p, QPointF(134, 33), self.note)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(c["control"]))
            card = QRectF(13, self.HEADER, self.WIDTH - 26, self.ROW)
            p.setPen(stroke(c["line"], 0.8))
            p.drawRoundedRect(card, 16, 16)
            if not self.devices:
                p.setPen(QColor(c["ink"]))
                p.setFont(self.typeface(15, 500))
                centered_text(p, card.translated(0, -11), self.empty_title())
                p.setPen(QColor(c["muted"]))
                p.setFont(self.typeface(13))
                hint = "按 Ctrl+R 重新查询" if self.failed else "接入键盘或鼠标后会自动显示"
                centered_text(p, card.translated(0, 12), hint)
            for i, state in enumerate(self.devices):
                if i:
                    card.translate(0, self.ROW + self.GAP)
                    p.setBrush(QColor(c["control"]))
                    p.setPen(stroke(c["line"], 0.8))
                    p.drawRoundedRect(card, 16, 16)
                self.draw_row(p, state, card.center().y())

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
