"""Per-device readings and tray icons with a shared popover."""

import logging
import os
import sys
import time

from PySide6.QtCore import QAbstractNativeEventFilter, QObject, Qt, QTimer
from PySide6.QtGui import QCursor, QGuiApplication, QIcon
from PySide6.QtWidgets import QApplication, QMenu, QMessageBox, QSystemTrayIcon

from . import startup
from .fonts import available_tray_font
from .icons import battery_icon, taskbar_is_dark
from .options import SettingsDialog
from .placement import panel_position
from .profiles import RS7_PIKACHU
from .settings import Preferences
from .state import DeviceState, Observation
from .ui import Panel
from .version import VERSION
from .worker import ProbeManager

log = logging.getLogger(__name__)


class DeviceChange(QAbstractNativeEventFilter):
    def __init__(self, timer):
        super().__init__()
        self.timer = timer

    def nativeEventFilter(self, event_type, message):
        if event_type == b"windows_generic_MSG":
            from ctypes.wintypes import MSG

            msg = MSG.from_address(int(message))
            if msg.message == 0x0219 and msg.wParam in (7, 0x8000, 0x8004):
                self.timer.start(650)
            elif msg.message == 0x0218 and msg.wParam in (7, 18):
                # Give Bluetooth services time to resume after system sleep.
                log.info("power=resume")
                self.timer.start(1500)
        return False, 0


class Controller(QObject):
    def __init__(
        self,
        app,
        directory,
        show_trays=True,
        auto_poll=True,
        probe_timeout=5000,
        worker_factory=ProbeManager,
        startup_service=startup,
    ):
        super().__init__()
        self.app = app
        self.states = {kind: DeviceState() for kind in ("mouse", "keyboard")}

        self.show_trays = show_trays
        self.second_tray = None
        self.anchor = None
        self.last_scan = None
        self.scan_failed = False
        self.closing = False
        self.dialog = None
        self.prefs = Preferences(directory / "settings.json")
        self.saved_font = available_tray_font(self.prefs.data["tray_font"])
        self.panel = Panel()
        self.startup = startup_service
        self.worker = worker_factory(directory, self, probe_timeout)
        self.worker.readingReady.connect(self.received)
        self.worker.busyChanged.connect(self.set_busy)
        self.panel.refreshRequested.connect(self.worker.refresh)
        self.panel.settingsRequested.connect(self.show_settings)
        self.panel.focusLost.connect(self.panel.hide)
        self.panel.hideRequested.connect(self.hide_panel)
        self.panel.dismissRequested.connect(self.dismiss)
        for screen in app.screens():
            self.watch_screen(screen)
        app.screenAdded.connect(self.watch_screen)

        self.tray = QSystemTrayIcon(self)
        self.menu = QMenu()
        self.heading = self.menu.addAction("外设电量")
        self.heading.setEnabled(False)
        self.menu.addAction("显示电量", self.show_panel)
        self.refresh_action = self.menu.addAction("立即刷新", self.worker.refresh)
        self.menu.addAction("设置", self.show_settings)
        self.menu.addAction("使用帮助与版本", self.show_help)
        self.menu.addSeparator()
        self.menu.addAction("退出", self.quit_from_tray)
        self.tray.setContextMenu(self.menu)
        self.tray.activated.connect(self.activated)
        self.hotplug = QTimer(self)
        self.hotplug.setSingleShot(True)
        self.hotplug.timeout.connect(self.rescan)
        self.keyboard_retry = QTimer(self)
        self.keyboard_retry.setSingleShot(True)
        self.keyboard_retry.setTimerType(Qt.PreciseTimer)
        self.keyboard_retry.timeout.connect(self.rescan)
        self.keyboard_checks = set()
        self.hotplug_filter = None
        self.timer = QTimer(self)
        self.timer.setInterval(self.prefs.data["interval"] * 1000)
        self.timer.timeout.connect(self.worker.refresh)
        self.app.styleHints().colorSchemeChanged.connect(self.check_theme)
        self.wake_timer = QTimer(self)
        self.wake_timer.timeout.connect(self.check_mouse_activity)
        self.cursor_position = QCursor.pos()
        self.next_mouse_retry = 0
        self.partial_retry_at = None
        self.activity_until = 0
        self.next_burst = 0
        self.auto_poll = auto_poll
        self.appearance = None
        self.paint()
        if show_trays:
            if not QSystemTrayIcon.isSystemTrayAvailable():
                raise RuntimeError("系统托盘暂不可用")
            if self.prefs.data["startup"] and self.startup.is_enabled():
                try:
                    self.startup.set_enabled(True)
                except OSError:
                    log.exception("Cannot update startup path")
            self.tray.show()
        if auto_poll:
            if sys.platform == "win32":
                self.hotplug_filter = DeviceChange(self.hotplug)
                app.installNativeEventFilter(self.hotplug_filter)
            self.timer.start()
            QTimer.singleShot(0, self.worker.refresh)
        app.aboutToQuit.connect(self.shutdown)

    def show_help(self):
        box = QMessageBox()
        box.setWindowTitle("使用帮助")
        box.setText(f"外设电量  {VERSION}")
        box.setInformativeText(
            "左键查看详情，右键打开菜单。按 Ctrl+R 刷新电量。\n\n"
            "蓝牙标识和插头分别表示蓝牙和有线连接。充电请看「充电中」。\n\n"
            "支持的设备会显示当前 DPI 和回报率设置。1K 代表 1000 Hz。"
            "标称回报率来自型号规格。\n\n"
            "灰色数字是上次的读数。「—」表示没有可靠读数。"
            "请先移动鼠标或轻按键盘，再刷新。\n\n"
            "设备查询在本机完成，无需登录。\n\n"
            "使用 HarmonyOS Sans 字体和 Qt、PySide6、Shiboken6（LGPLv3）。"
            "许可与库源码见程序目录中的 THIRD_PARTY.txt。"
        )
        box.setStandardButtons(QMessageBox.Ok)
        box.button(QMessageBox.Ok).setText("关闭")
        box.exec()

    def quit_from_tray(self):
        log.info("exit_requested=tray")
        self.app.quit()

    def rescan(self):
        if not self.closing:
            if self.worker.busy:
                self.hotplug.start(500)
            else:
                self.worker.refresh()

    def visible_devices(self):
        return [s for s in self.states.values() if s.current and s.current.status != "absent"]

    def check_mouse_activity(self):
        now = time.monotonic()
        position = QCursor.pos()
        if position != self.cursor_position:
            self.cursor_position = position
            # Another mouse can move while the monitored receiver sleeps.
            # Limit retries to one short burst per 30 seconds in that case.
            if now >= self.next_burst:
                self.activity_until = now + 7
                self.next_burst = now + 30
        mouse = self.states["mouse"]
        retry_due = self.partial_retry_at is not None and now >= self.partial_retry_at
        if (
            (mouse.stale or mouse.needs_settings)
            and (retry_due or now < self.activity_until)
            and now >= self.next_mouse_retry and not self.worker.busy
        ):
            self.partial_retry_at = None
            self.next_mouse_retry = now + 2
            self.worker.refresh()

    def current_theme(self):
        system_dark = self.app.styleHints().colorScheme() == Qt.ColorScheme.Dark
        theme = (
            self.dialog.boxes["theme"].currentData() if self.dialog else self.prefs.data["theme"]
        )
        return theme == "dark" or (theme == "system" and system_dark), taskbar_is_dark(system_dark)

    def check_theme(self):
        if self.current_theme() != self.appearance:
            self.paint()

    def set_busy(self, busy):
        self.refresh_action.setEnabled(not busy)
        self.panel.refresh_button.set_busy(busy)

    def paint(self):
        if self.closing:
            return
        previous = self.appearance
        self.appearance = self.current_theme()
        dark, _ = self.appearance
        face = self.dialog.boxes["tray_font"].currentData() if self.dialog else self.saved_font
        self.panel.apply_font(face)
        self.panel.apply_theme(dark)
        devices = self.visible_devices()

        height = self.panel.height()
        self.panel.set_devices(
            devices, self.worker.busy, scanning=self.last_scan is None, failed=self.scan_failed
        )
        if self.panel.height() != height and self.panel.isVisible():
            self.position_panel()
        if self.dialog:
            self.dialog.apply_theme(self.panel.colors)
            self.dialog.set_devices(devices, refresh=previous != self.appearance)
        self.heading.setText(" · ".join(s.model for s in devices) or "外设电量")
        self.update_tray(devices)

    def update_tray(self, devices):
        if self.closing:
            return
        style, face = self.prefs.data["tray"], self.panel.face
        if self.dialog is not None:
            style = self.dialog.boxes["tray"].currentData()
        if len(devices) == 2 and self.second_tray is None:
            self.second_tray = QSystemTrayIcon(self)
            self.second_tray.setContextMenu(self.menu)
            self.second_tray.activated.connect(self.activated)
        if len(devices) < 2 and self.second_tray is not None:
            self.second_tray.hide()
            self.second_tray.deleteLater()
            self.second_tray = None
            self.anchor = None
        if not devices:
            self.tray.setIcon(QIcon(self.app.windowIcon()))
            self.tray.setToolTip(self.panel.empty_title())
        for tray, state in zip((self.tray, self.second_tray), devices):
            icon = battery_icon(
                style, state.percent, state.stale, self.appearance[1], face, state.kind, state.connection
            )
            if tray.icon().cacheKey() != icon.cacheKey():
                tray.setIcon(icon)
            tooltip = state.tooltip()
            if tray.toolTip() != tooltip:
                tray.setToolTip(tooltip)
            if self.show_trays and tray is self.second_tray and not tray.isVisible():
                tray.show()

    def check_keyboard(self, item):
        """Allow a wired keyboard to finish enumerating before removing its icon."""
        previous = self.states["keyboard"].current
        was_wired = previous and previous.connection == "wired" and previous.usb_powered
        reason = None
        if item.status == "absent" and (was_wired or item.detail == "rs7-partial"):
            reason = "presence"
        elif (item.status == "ok" and item.model == RS7_PIKACHU
              and item.usb_powered and item.polling_hz is None):
            reason = "rate"
        elif self.scan_failed and was_wired:
            # A failed probe never confirms a disconnect.
            reason = "probe"

        # Bound retries even if the driver alternates between partial and
        # failed replies. A complete reading resets the budget.
        if reason is None:
            self.keyboard_checks.clear()
            self.keyboard_retry.stop()
        elif reason not in self.keyboard_checks:
            self.keyboard_checks.add(reason)
            log.info("device=keyboard recheck=%s", reason)
            self.keyboard_retry.start(1200)
        if reason == "presence" and was_wired and self.keyboard_retry.isActive():
            return Observation("keyboard", "timeout", model=previous.model,
                               identity=previous.identity, connection="wired",
                               usb_powered=True, detail="checking-connection")
        return item

    def received(self, reading):
        if self.closing:
            return
        self.last_scan = time.monotonic()
        self.scan_failed = isinstance(reading, Observation) and reading.detail == "scan-failed"
        if isinstance(reading, list):
            batch = reading
        elif self.scan_failed:
            devices = self.visible_devices()
            if not devices:
                self.paint()
                if self.auto_poll:
                    self.hotplug.start(5000)
                return
            batch = [
                Observation(
                    s.kind,
                    reading.status,
                    model=s.current.model,
                    identity=s.current.identity,
                    connection=s.current.connection,
                    usb_powered=s.current.usb_powered,
                )
                for s in devices
            ]
        else:
            batch = [reading]
        for item in batch:
            if item.device == "keyboard" and self.auto_poll:
                item = self.check_keyboard(item)
            state = self.states[item.device]
            missing_before = state.needs_settings
            if not state.current or (state.current.status, state.current.identity) != (
                item.status,
                item.identity,
            ):
                log.info("device=%s status=%s", item.device, item.status)
            state.accept(item)
            if state.is_a7x_receiver and state.needs_settings != missing_before:
                log.info("device=mouse settings=%s", "pending" if state.needs_settings else "confirmed")
        mouse = self.states["mouse"]
        if (
            self.auto_poll
            and mouse.current
            and mouse.current.connection not in ("wired", "usb")
            and (mouse.current.status in ("timeout", "error") or mouse.needs_settings)
        ):
            if not self.wake_timer.isActive():
                # One automatic rescan per incomplete run, even when the
                # pointer is still. Never re-arm on every failed rescan.
                if mouse.is_a7x_receiver:
                    self.partial_retry_at = self.last_scan + 1.2
                self.wake_timer.start(400)
            if not mouse.is_a7x_receiver:
                self.partial_retry_at = None
        else:
            self.wake_timer.stop()
            self.partial_retry_at = None
            self.cursor_position = QCursor.pos()
            self.activity_until = self.next_burst = 0
            self.next_mouse_retry = 0
        self.paint()

    def activated(self, reason):
        if reason == QSystemTrayIcon.Trigger:
            self.anchor = self.sender()
            if self.panel.isVisible():
                self.hide_panel()
            else:
                self.show_panel()

    def watch_screen(self, screen):
        screen.availableGeometryChanged.connect(self.work_area_changed)

    def work_area_changed(self):
        if not self.closing and self.panel.isVisible() and self.panel.screen() == self.sender():
            self.position_panel()

    def position_panel(self):
        if self.panel.isVisible():
            # A delayed scan or settings change must not follow the mouse
            # to another monitor while the panel is already open.
            point = self.panel.geometry().center()
            screen = self.panel.screen()
        else:
            icon = (self.anchor or self.tray).geometry()
            point = icon.center()
            screen = None if icon.isEmpty() else QGuiApplication.screenAt(point)
            if screen is None:
                point = QCursor.pos()
                screen = QGuiApplication.screenAt(point) or self.app.primaryScreen()
        if screen:
            self.panel.move(panel_position(screen, point, self.panel.size()))

    def show_panel(self):
        self.check_theme()
        self.position_panel()
        self.panel.show()
        self.panel.raise_()
        self.panel.activateWindow()
        if not self.dialog:
            self.panel.setFocus()
        if self.last_scan is None or time.monotonic() - self.last_scan >= 3:
            self.worker.refresh()

    def hide_panel(self):
        if self.dialog:
            self.dialog.finish()
        self.panel.hide()

    def dismiss(self):
        if self.dialog:
            self.dialog.finish()
        else:
            self.panel.hide()

    def show_settings(self):
        if not self.panel.isVisible():
            self.show_panel()
        if self.dialog:
            return
        values = {**self.prefs.data, "startup": self.startup.is_enabled()}
        self.open_options(values)

    def open_options(self, values):
        self.panel.show_options(True)
        self.position_panel()
        self.dialog = SettingsDialog(self.panel, values)
        self.dialog.previewChanged.connect(self.paint)
        self.dialog.saveRequested.connect(self.save_settings)
        self.dialog.finished.connect(self.settings_closed)
        margin = self.panel.M
        self.dialog.setGeometry(self.panel.rect().adjusted(margin, margin, -margin, -margin))
        self.dialog.show()
        self.dialog.boxes["interval"].setFocus()

    def save_settings(self, changes):
        old = self.startup.is_enabled()
        changed = old != changes["startup"]
        try:
            if changed:
                self.startup.set_enabled(changes["startup"])
            self.prefs.update(changes)
        except (OSError, ValueError):
            if changed:
                try:
                    self.startup.set_enabled(old)
                except OSError:
                    log.exception("Cannot roll back startup preference")
            log.exception("Cannot save settings")
            self.dialog.error.setText("设置未保存，请检查当前用户目录的写入权限。")
            self.dialog.error.show()
            return
        self.saved_font = available_tray_font(self.prefs.data["tray_font"])
        self.timer.setInterval(changes["interval"] * 1000)
        self.dialog.finish()

    def settings_closed(self):
        self.dialog.deleteLater()
        self.dialog = None
        self.paint()
        self.panel.show_options(False)
        self.position_panel()
        self.panel.setFocus()

    def shutdown(self):
        if self.closing:
            return
        self.closing = True
        self.timer.stop()
        self.app.styleHints().colorSchemeChanged.disconnect(self.check_theme)
        self.wake_timer.stop()
        self.hotplug.stop()
        self.keyboard_retry.stop()
        if self.hotplug_filter is not None:
            self.app.removeNativeEventFilter(self.hotplug_filter)
            self.hotplug_filter = None
        if self.second_tray:
            self.second_tray.hide()
        self.worker.shutdown()
        self.tray.hide()
        self.panel.hide()


def run(directory, background=False):
    from .fonts import load_fonts
    from .instance import Instance
    from .paths import ROOT

    app = QApplication(sys.argv)
    app.setApplicationName("外设电量")
    app.setApplicationVersion(VERSION)
    app.setOrganizationName("PeripheralBattery")
    app.setWindowIcon(QIcon(str(ROOT / "assets/application.ico")))
    app.setQuitOnLastWindowClosed(False)
    load_fonts()
    instance = Instance(directory, lambda: controller.show_panel())
    if not instance.claim(show=not background):
        return 0
    try:
        log.info("app=start version=%s pid=%d background=%s", VERSION, os.getpid(), background)
        controller = Controller(app, directory)
        if not background:
            QTimer.singleShot(0, controller.show_panel)
        code = app.exec()
        log.info("app=exit pid=%d code=%d", os.getpid(), code)
        return code
    finally:
        instance.close()
