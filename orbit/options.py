"""Preferences editor. The controller owns live preview and persistence."""

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPixmap
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialogButtonBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QStyle,
    QStyleOptionComboBox,
    QStylePainter,
    QVBoxLayout,
    QWidget,
)

from .artwork import DARK, stroke
from .fonts import available_tray_font, panel_font
from .icons import battery_icon, taskbar_is_dark
from .settings import DEFAULT_FONT, OPTIONS


class SettingsDialog(QWidget):
    previewChanged = Signal()
    saveRequested = Signal(dict)
    finished = Signal()

    def __init__(self, parent, values):
        super().__init__(parent)
        c = parent.colors
        self.face = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 12, 14, 14)
        layout.setSpacing(11)
        self.kinds = []
        self.connections = []
        self.usb_powered = []
        title = QLabel("设置")
        title.setContentsMargins(8, 0, 0, 0)
        self.title = title
        layout.addWidget(title)
        card = QFrame()
        card.setObjectName("options")
        rows = QVBoxLayout(card)
        rows.setContentsMargins(15, 4, 12, 4)
        rows.setSpacing(0)

        def add_row(layout):
            row_widget = QWidget()
            layout.setContentsMargins(0, 0, 0, 0)
            row_widget.setLayout(layout)
            rows.addWidget(row_widget, 1)

        self.boxes = {}
        for key, name, choices in OPTIONS:
            row = QHBoxLayout()
            box = Choice(self)
            for label, value in choices:
                box.addItem(label, value)
            if key == "tray_font":
                selected = available_tray_font(values.get(key, DEFAULT_FONT))
                for index in range(box.count()):
                    face = box.itemData(index)
                    if available_tray_font(face) != face:
                        box.model().item(index).setEnabled(False)
                        box.setItemText(index, box.itemText(index) + "（未安装）")
            else:
                selected = values[key]
            box.setCurrentIndex(box.findData(selected))
            box.setMinimumWidth(108)
            box.setAccessibleName(name)
            row.addWidget(QLabel(name))
            row.addStretch()
            if key == "tray":
                box.setFixedWidth(127)
                self.tray_sample = QLabel()
                self.tray_sample.setFixedSize(64, 28)
                self.tray_sample.setAlignment(Qt.AlignCenter)
                row.addWidget(self.tray_sample)
            if key in ("tray", "tray_font", "theme"):
                box.currentIndexChanged.connect(self.preview)
            row.addWidget(box)
            add_row(row)
            divider = QFrame()
            divider.setFixedHeight(1)
            divider.setObjectName("rule")
            rows.addWidget(divider)
            self.boxes[key] = box
        self.startup = StartupSwitch(c)
        self.startup.setAccessibleName("登录时启动")
        self.startup.setChecked(values["startup"])
        row = QHBoxLayout()
        row.addWidget(QLabel("登录时启动"))
        row.addStretch()
        row.addWidget(self.startup)
        add_row(row)
        layout.addWidget(card, 1)
        self.error = QLabel()
        self.error.setObjectName("error")
        self.error.hide()
        layout.addWidget(self.error)
        buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Save).setText("保存")
        buttons.button(QDialogButtonBox.Save).setObjectName("primary")
        buttons.button(QDialogButtonBox.Cancel).setText("取消")
        buttons.accepted.connect(self.save)
        buttons.rejected.connect(self.finish)
        layout.addWidget(buttons)
        self.colors = None
        self.apply_theme(c)
        self.set_devices(parent.devices, refresh=True)

    def apply_theme(self, c):
        if self.colors is c:
            return
        self.colors = c
        self.startup.colors = c
        for box in self.boxes.values():
            box.color = c["muted"]
        self.setStyleSheet(f"""
            QLabel, QCheckBox {{color:{c["ink"]};}}
            QFrame#options {{background:{c["control"]}; border-radius:14px;}}
            QComboBox {{background:transparent; color:{c["muted"]}; border:1px solid transparent;
                        border-radius:6px; padding:4px 23px 4px 8px;}}
            QComboBox::drop-down {{border:0; width:21px;}}
            QComboBox::down-arrow {{image:none;}}
            QComboBox QAbstractItemView {{background:{c["control"]};color:{c["ink"]};
                        selection-background-color:{c["track"]};selection-color:{c["ink"]};}}
            QPushButton {{background:{c["control"]};color:{c["ink"]};border:1px solid {c["line"]};
                         border-radius:10px;padding:5px 19px;min-height:22px;}}
            QPushButton#primary {{background:{c["accent"]};color:{c["on_accent"]};border-color:{c["accent"]};}}
            QPushButton#primary:hover {{background:{c["green"]};color:{c["on_accent"]};}}
            QComboBox:disabled {{color:{c["edge"]};}}
            QFrame#rule {{background:{c["line"]};}}
            QLabel#error {{color:{c["critical"]};}}
            QComboBox:hover, QPushButton:hover {{background:{c["hover"]};}}
            QPushButton:pressed {{padding-top:6px;padding-bottom:4px;}}
            QComboBox:focus,QPushButton:focus,QPushButton#primary:focus {{border:1px solid {c["accent"]};}}
        """)

    def set_devices(self, devices, refresh=False):
        kinds = [s.kind for s in devices]
        connections = [s.connection for s in devices]
        powered = [s.usb_powered for s in devices]
        if not refresh and (kinds, connections, powered) == (
            self.kinds, self.connections, self.usb_powered
        ):
            return
        self.kinds = kinds
        self.connections = connections
        self.usb_powered = powered
        if any(powered):
            text = "鼠标 68% · 有线键盘" if len(kinds) == 2 else "有线键盘 · USB 供电"
        else:
            text = "鼠标 68% · 键盘 100%" if len(kinds) == 2 else "示例电量 68% 和 100%"
        self.tray_sample.setToolTip(text)
        self.update_tray_sample()

    def preview(self):
        self.update_tray_sample()
        self.previewChanged.emit()

    def update_tray_sample(self):
        style = self.boxes["tray"].currentData()
        font_box = self.boxes["tray_font"]
        face = font_box.currentData()
        font_box.setToolTip("面板与托盘共用字体，保存后生效")
        if self.face != face:
            self.face = face
            self.setFont(panel_font(face, 14))
            self.title.setFont(panel_font(face, 17, 600))
            self.error.setFont(panel_font(face, 13))
        dark = taskbar_is_dark(self.parentWidget().colors is DARK)
        background = "#24262B" if dark else "#F4F5F8"
        self.paint_sample(self.tray_sample, style, face, dark, background)

    def paint_sample(self, label, style, face, dark, background):
        label.setStyleSheet(f"background:{background};border-radius:6px")
        # Preview the same 16 logical pixels Windows reserves per tray icon.
        ratio = self.devicePixelRatioF()
        side = round(16 * ratio)
        sample = QPixmap(round(60 * ratio), round(28 * ratio))
        sample.fill(Qt.transparent)
        painter = QPainter(sample)
        devices = self.kinds or ["mouse"]
        connections = self.connections or [""]
        slots = ((30, None, 0),) if self.usb_powered == [True] else ((15, 68, 0), (45, 100, -1))
        for center, number, i in slots:
            if self.usb_powered and self.usb_powered[i]:
                number = None
            tile = battery_icon(style, number, False, dark, face, devices[i], connections[i])
            painter.drawPixmap(round(center * ratio - side / 2), (sample.height() - side) // 2,
                               tile.pixmap(QSize(side, side), 1.0))
        painter.end()
        sample.setDevicePixelRatio(ratio)
        label.setPixmap(sample)

    def save(self):
        changes = {key: box.currentData() for key, box in self.boxes.items()}
        self.saveRequested.emit({**changes, "startup": self.startup.isChecked()})

    def finish(self):
        self.hide()
        self.finished.emit()


class Choice(QComboBox):
    def __init__(self, parent):
        super().__init__(parent)
        self.color = parent.parentWidget().colors["muted"]
        self.setCursor(Qt.PointingHandCursor)

    def paintEvent(self, event):
        opt = QStyleOptionComboBox()
        self.initStyleOption(opt)
        p = QStylePainter(self)
        p.drawComplexControl(QStyle.CC_ComboBox, opt)
        p.setPen(QColor(self.color))
        if not self.isEnabled():
            p.setOpacity(0.55)
        text_area = self.rect().adjusted(3, 0, -28, 0)
        p.drawText(text_area, Qt.AlignRight | Qt.AlignVCenter, self.currentText())
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(stroke(self.color, 1.4))
        p.translate(self.width() - 14, self.height() / 2)
        p.drawPolyline([QPointF(-4, -2), QPointF(0, 2), QPointF(4, -2)])


class StartupSwitch(QCheckBox):
    def __init__(self, colors):
        super().__init__()
        self.colors = colors
        self.setFixedSize(48, 28)
        self.setCursor(Qt.PointingHandCursor)

    def hitButton(self, pos):
        return self.rect().contains(pos)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(stroke(self.colors["ink"], 1) if self.hasFocus() else Qt.NoPen)
        p.setBrush(QColor(self.colors["green"] if self.isChecked() else self.colors["muted"]))
        p.drawRoundedRect(QRectF(2, 2, 44, 24), 12, 12)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("white"))
        p.drawEllipse(QRectF(24 if self.isChecked() else 4, 4, 20, 20))
