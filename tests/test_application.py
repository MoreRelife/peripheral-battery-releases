import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ["QT_QPA_PLATFORM"] = "offscreen"
if os.environ.get("PERIPHERAL_BATTERY_RUNTIME"):
    sys.path.insert(0, os.environ["PERIPHERAL_BATTERY_RUNTIME"])
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from PySide6.QtWidgets import QApplication

from orbit.fonts import load_fonts
from orbit.instance import Instance
from orbit.settings import Preferences
from orbit.state import DeviceState, Observation, fixture
from orbit.ui import Panel
from orbit.worker import ProbeManager

APP = QApplication.instance() or QApplication([])
load_fonts()


def pump_until(condition, seconds=3):
    deadline = time.monotonic() + seconds
    while not condition() and time.monotonic() < deadline:
        APP.processEvents()
        time.sleep(0.005)
    return condition()


class StateTests(unittest.TestCase):
    def test_transient_error_retains_marked_cache_absence_clears(self):
        s = DeviceState()
        s.accept(Observation("mouse", "ok", percent=0))
        s.accept(Observation("mouse", "error"))
        self.assertEqual(s.data.percent, 0)
        self.assertTrue(s.stale)
        s.accept(Observation("mouse", "absent"))
        self.assertIsNone(s.data)

    def test_invalid_metadata_rejected(self):
        for kw in [
            {"device": "other", "status": "ok"},
            {"device": "mouse", "status": "fake"},
            {"device": "mouse", "status": "ok", "percent": True},
            {"device": "mouse", "status": "ok", "percent": 101},
        ]:
            with self.assertRaises(ValueError):
                Observation(**kw)

    def test_failed_attempt_does_not_claim_new_reply(self):
        b = fixture()
        previous = b.data.received_at
        b.accept(Observation("mouse", "timeout", model=b.current.model))
        self.assertEqual(b.data.received_at, previous)
        self.assertIn("上次读数", b.tooltip())

    def test_settings_batch_rejects_without_partial_write(self):
        with tempfile.TemporaryDirectory() as d:
            p = Preferences(Path(d) / "settings.json")
            with self.assertRaises(ValueError):
                p.update({"tray": "battery", "interval": True})
            self.assertEqual(p.data["tray"], "meter")
            self.assertFalse(p.path.exists())


class GuiTests(unittest.TestCase):
    def test_states_keep_zero_and_unknown_distinct(self):
        panel = Panel()
        for name, value in [("zero", "0%"), ("unknown", "—"), ("absent", "—"), ("full", "100%")]:
            state = fixture(name)
            panel.set_devices([state] if name != "absent" else [])
            self.assertEqual(state.value, value)
            self.assertIn(value if name != "absent" else "未检测到", panel.accessibleDescription())
        panel.deleteLater()

    def test_movement_after_timeout_recovers_single_tray(self):
        from PySide6.QtCore import QPoint
        from PySide6.QtWidgets import QSystemTrayIcon

        from orbit.application import Controller
        from orbit.validation import FixtureWorker, NoStartup

        with tempfile.TemporaryDirectory() as directory:
            c = Controller(
                APP,
                Path(directory),
                False,
                False,
                worker_factory=FixtureWorker,
                startup_service=NoStartup,
            )
            self.assertEqual(len(c.findChildren(QSystemTrayIcon)), 1)
            c.received(Observation("mouse", "timeout"))
            c.cursor_position = QPoint(-10, -10)
            with patch("orbit.application.QCursor.pos", return_value=QPoint(30, 30)):
                c.check_mouse_activity()
                self.assertTrue(pump_until(lambda: not c.worker.busy))
            self.assertEqual(c.states["mouse"].percent, 68)
            self.assertIn("68%", c.tray.toolTip())
            self.assertFalse(c.panel.devices[0].stale)
            c.shutdown()

    def test_single_instance_guard(self):
        with tempfile.TemporaryDirectory() as d:
            calls = []
            a = Instance(Path(d), lambda: calls.append(True))
            b = Instance(Path(d), lambda: None)
            try:
                self.assertTrue(a.claim())
                self.assertFalse(b.claim(show=False))
                APP.processEvents()
                self.assertFalse(calls)
                for expected in (1, 2, 3):
                    self.assertFalse(b.claim())
                    self.assertTrue(pump_until(lambda n=expected: len(calls) == n))
            finally:
                a.close()


class PanelRenderingTests(unittest.TestCase):
    def test_display_font_at_native_and_fractional_scales(self):
        from PySide6.QtGui import QFontMetricsF, QImage
        from orbit.fonts import available_tray_font
        from orbit.settings import TRAY_FONTS
        from orbit.validation import save_widget

        state = DeviceState()
        state.accept(Observation("mouse", "ok", 100, model="超长型号 Wireless Mouse " * 3,
                                 dpi=32000, dpi_y=16000, polling_hz=8000,
                                 polling_source="device", connection="bluetooth"))
        panel = Panel()
        panel.set_devices([state])
        self.addCleanup(panel.hide)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "panel.png"
            for face in TRAY_FONTS:
                selected = available_tray_font(face)
                panel.apply_font(selected)
                self.assertEqual(panel.typeface(17).family(), TRAY_FONTS[selected])
                for scale in (1, 1.25, 1.5, 2):
                    panel.apply_theme(scale >= 1.5)
                    save_widget(panel, path, scale)
                    image = QImage(str(path))
                    self.assertEqual(image.width(), round(panel.width() * scale))
                    # Model and percentage must remain separated, even at 100%.
                    x = round((panel.M + panel.WIDTH - 32) * scale)
                    y = round((panel.M + panel.HEADER + panel.ROW / 2) * scale)
                    background = image.pixelColor(x, y)
                    self.assertTrue(any(image.pixelColor(col, y) != background
                                        for col in range(x - round(60 * scale), x)))
                    width = QFontMetricsF(panel.typeface(32, 610)).horizontalAdvance("100")
                    width += QFontMetricsF(panel.typeface(18, 580)).horizontalAdvance("%") + 2
                    gap = x - round((width + 5) * scale)
                    self.assertTrue(all(image.pixelColor(gap, row) == background
                                        for row in range(y - round(30 * scale), y + round(8 * scale))))
                    self.assertIn(state.model, panel.accessibleDescription())


class PreviewTests(unittest.TestCase):
    def setUp(self):
        from orbit.application import Controller
        from orbit.validation import FixtureWorker, NoStartup

        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.c = Controller(
            APP,
            Path(self.temp.name),
            False,
            False,
            worker_factory=FixtureWorker,
            startup_service=NoStartup,
        )
        self.addCleanup(self.c.shutdown)
        self.c.received(Observation("mouse", "ok", 41, identity="m"))

    def test_tray_monitor_wins_over_cursor_and_panel_keeps_its_bottom_edge(self):
        from PySide6.QtCore import QPoint, QRect

        c = self.c
        screen = APP.primaryScreen()
        area = screen.availableGeometry()
        icon = QRect(area.center().x(), area.bottom() + 1, 16, 16)
        with (
            patch.object(c.tray, "geometry", return_value=icon),
            patch("orbit.application.QCursor.pos", return_value=QPoint(-100, 30)),
            patch("orbit.application.QGuiApplication.screenAt", return_value=screen) as at,
        ):
            c.show_panel()
            at.assert_called_once_with(icon.center())
            expected = c.panel.geometry().bottomLeft()
            self.assertEqual(expected.y(), area.bottom() - 8)
            c.received(Observation("keyboard", "unsupported", model="EVO80"))
            self.assertEqual(c.panel.geometry().bottomLeft(), expected)
            c.show_settings()
            self.assertEqual(c.panel.geometry().bottomLeft(), expected)
            c.dismiss()
            self.assertEqual(c.panel.geometry().bottomLeft(), expected)
            at.assert_called_once()

    def test_a7x_retries_on_movement_after_receiver_timeout_and_stops_on_reply(self):
        from PySide6.QtCore import QPoint

        c = self.c
        c.auto_poll = True
        c.received(Observation("mouse", "timeout", model="Other mouse", connection="usb"))
        self.assertFalse(c.wake_timer.isActive())
        device = dict(model="MCHOSE A7X Ultra", connection="receiver")
        c.received(Observation("mouse", "timeout", **device))
        self.assertTrue(c.wake_timer.isActive())
        with patch.object(c.worker, "refresh") as refresh:
            c.cursor_position = QPoint(-10, -10)
            with patch("orbit.application.QCursor.pos", return_value=QPoint(10, 10)):
                c.check_mouse_activity()
            refresh.assert_called_once()
        c.received(Observation("mouse", "ok", 90, "11:10:12", dpi=1850,
                               polling_hz=1000, polling_source="device", **device))
        self.assertFalse(c.wake_timer.isActive())
        self.assertIn("90%", c.tray.toolTip())
        c.received(Observation("mouse", "timeout", **device))
        self.assertIn("上次电量", c.tray.toolTip())
        self.assertIn("上次参数", c.tray.toolTip())
        self.assertEqual(c.states["mouse"].percent, 90)
        c.received(Observation("mouse", "absent"))
        self.assertFalse(c.wake_timer.isActive())

    def test_partial_mouse_scan_retries_once_while_stationary_then_recovers(self):
        c = self.c
        c.auto_poll = True
        device = dict(model="MCHOSE A7X Ultra", connection="receiver", identity="receiver-1")
        partial = Observation("mouse", "ok", 89, "17:01:00", **device)
        good = Observation("mouse", "ok", 89, "17:01:05", dpi=1850, polling_hz=1000,
                           polling_source="device", **device)
        with (
            patch("orbit.application.QCursor.pos", return_value=c.cursor_position),
            patch("orbit.application.time.monotonic") as clock,
            patch.object(c.worker, "refresh") as refresh,
        ):
            clock.return_value = 10
            c.received(partial)
            self.assertTrue(c.wake_timer.isActive())
            self.assertIn("参数暂未读取", c.tray.toolTip())
            c.check_mouse_activity()
            refresh.assert_not_called()
            clock.return_value = 12
            c.worker.busy = True
            c.check_mouse_activity()
            refresh.assert_not_called()
            c.worker.busy = False
            c.check_mouse_activity()
            refresh.assert_called_once()
            c.received(partial)
            clock.return_value = 24
            c.check_mouse_activity()
            refresh.assert_called_once()
            c.received(good)
            self.assertFalse(c.wake_timer.isActive())
            self.assertIn("1850 DPI", c.tray.toolTip())
            c.received(partial)
            self.assertIn("上次参数", c.panel.accessibleDescription())
            c.received(Observation("mouse", "absent"))
            self.assertFalse(c.wake_timer.isActive())
            self.assertIsNone(c.partial_retry_at)

    def test_battery_only_timeout_retries_without_motion_and_does_not_refresh_stale_age(self):
        c = self.c
        c.auto_poll = True
        device = dict(model="MCHOSE A7X Ultra", connection="receiver", identity="rx",
                      dpi=1850, polling_hz=1000, polling_source="device")
        missing = Observation("mouse", "timeout", **device)
        with (
            patch("orbit.application.QCursor.pos", return_value=c.cursor_position),
            patch("orbit.application.time.monotonic") as clock,
            patch.object(c.worker, "refresh") as refresh,
        ):
            clock.return_value = 100
            c.received(Observation("mouse", "ok", 90, "12:00:00", **device))
            clock.return_value = 160
            c.received(missing)
            self.assertFalse(c.states["mouse"].needs_settings)
            self.assertIn("上次电量", c.tray.toolTip())
            self.assertIn("1850 DPI", c.tray.toolTip())
            self.assertEqual(c.states["mouse"].last_success, 100)
            clock.return_value = 162
            c.check_mouse_activity()
            refresh.assert_called_once()
            c.received(missing)
            clock.return_value = 170
            c.check_mouse_activity()
            refresh.assert_called_once()
            c.received(Observation("mouse", "ok", 89, "12:01:10", **device))
            self.assertIn("89%", c.tray.toolTip())
            self.assertNotIn("上次电量", c.tray.toolTip())
            self.assertFalse(c.wake_timer.isActive())
            self.assertIsNone(c.partial_retry_at)

    def test_wired_rs7_panel_tray_settings_and_reconnect(self):
        c = self.c
        mouse = Observation("mouse", "ok", 90, model="MCHOSE A7X Ultra", connection="receiver",
                            dpi=1850, polling_hz=1000, polling_source="device")
        keyboard = Observation("keyboard", "ok", model="RS7 Air PIKACHU Edition",
                               connection="wired", usb_powered=True, polling_hz=2000, polling_source="device")
        c.received([mouse, keyboard])
        self.assertIn("1850 DPI  ·  回报率 1K", c.tray.toolTip())
        self.assertIn("2.4G 无线接收器", c.tray.toolTip())
        self.assertIn("2.4G 无线接收器", c.panel.accessibleDescription())
        self.assertEqual(c.panel.devices[0].transport_tag, "2.4G")
        self.assertIn("回报率 2K", c.second_tray.toolTip())
        self.assertIn("回报率 2K", c.panel.accessibleDescription())
        self.assertIn("90%", c.tray.toolTip())
        self.assertIn("USB 供电", c.second_tray.toolTip())
        self.assertNotIn("未上报", c.panel.accessibleDescription())
        c.show_settings()
        self.assertNotIn("100%", c.dialog.tray_sample.toolTip())
        c.received([mouse, Observation("keyboard", "absent")])
        self.assertIsNone(c.second_tray)
        self.assertIn("90%", c.tray.toolTip())
        c.received([Observation("mouse", "absent"), keyboard])
        self.assertIsNone(c.second_tray)
        self.assertIn("RS7 Air PIKACHU Edition", c.tray.toolTip())
        self.assertNotIn("%", c.dialog.tray_sample.toolTip())
        c.received([mouse, keyboard])
        self.assertIn("90%", c.tray.toolTip())
        self.assertIn("有线连接", c.second_tray.toolTip())
        c.received(Observation("mouse", "timeout", detail="scan-failed"))
        self.assertNotIn("已连接", c.second_tray.toolTip())
        self.assertNotIn("回报率", c.second_tray.toolTip())
        c.dismiss()

    def test_continuous_motion_does_not_repeat_failed_scans_forever(self):
        from PySide6.QtCore import QPoint

        c = self.c
        c.states["mouse"].accept(Observation("mouse", "timeout", identity="m"))
        with (
            patch("orbit.application.QCursor.pos") as pos,
            patch("orbit.application.time.monotonic") as clock,
            patch.object(c.worker, "refresh") as refresh,
        ):
            for t in range(100, 130):
                pos.return_value = QPoint(-100, t)
                clock.return_value = t
                c.check_mouse_activity()
            self.assertEqual(refresh.call_count, 4)

    def test_theme_and_font_preview_survive_hotplug_then_cancel(self):
        from orbit.artwork import DARK

        c = self.c
        original_theme = c.panel.colors
        c.show_settings()
        page = c.dialog
        for name, choice in (("theme", "dark"), ("tray", "ring"), ("tray_font", "inter")):
            box = page.boxes[name]
            box.setCurrentIndex(box.findData(choice))
        self.assertIs(c.panel.colors, DARK)
        self.assertIs(page.colors, DARK)
        c.received(Observation("keyboard", "unsupported", model="EVO80"))
        self.assertIs(c.dialog, page)
        self.assertEqual(page.kinds, ["mouse", "keyboard"])
        self.assertEqual(page.boxes["tray_font"].currentData(), "inter")
        self.assertFalse(c.prefs.path.exists())
        c.dismiss()
        self.assertIs(c.panel.colors, original_theme)
        self.assertEqual(c.prefs.data["tray"], "meter")
        self.assertFalse(c.prefs.path.exists())

    def test_empty_scan_failure_is_distinct_from_an_empty_result(self):
        empty = [Observation("mouse", "absent"), Observation("keyboard", "absent")]
        c = self.c
        c.received(empty)
        c.received(Observation("mouse", "timeout", detail="scan-failed"))
        self.assertEqual(c.tray.toolTip(), "设备查询失败")
        self.assertEqual(c.panel.accessibleDescription(), "设备查询失败")
        c.received(empty)
        self.assertEqual(c.tray.toolTip(), "未检测到支持的设备")

    def test_scan_failure_keeps_devices_and_recovery_resets(self):
        self.c.received(Observation("keyboard", "ok", 75, identity="k"))
        self.c.received(Observation("mouse", "timeout", detail="scan-failed"))
        self.assertEqual([s.percent for s in self.c.visible_devices()], [41, 75])
        self.assertTrue(all(s.stale for s in self.c.visible_devices()))
        self.c.received(
            [Observation("mouse", "ok", 0, identity="m"), Observation("keyboard", "absent")]
        )
        self.assertIsNone(self.c.second_tray)
        self.assertEqual(self.c.panel.devices[0].value, "0%")

    def test_reopen_uses_recent_scan_manual_refresh_still_works(self):
        with patch.object(self.c.worker, "refresh") as refresh:
            self.c.show_panel()
            self.c.hide_panel()
            self.c.show_panel()
            refresh.assert_not_called()
        self.c.panel.refresh_button.click()
        self.assertTrue(self.c.worker.busy)
        self.assertFalse(self.c.refresh_action.isEnabled())
        self.assertTrue(pump_until(lambda: not self.c.worker.busy))
        self.assertTrue(self.c.refresh_action.isEnabled())
        self.assertFalse(self.c.panel.refresh_button.spin.isActive())

    def test_unchanged_icon_is_not_republished(self):
        with patch.object(self.c.tray, "setIcon") as publish:
            self.c.received(Observation("mouse", "ok", 41, identity="m", received_at="10:11:12"))
            publish.assert_not_called()
            self.assertIn("10:11:12", self.c.tray.toolTip())
            self.c.received(Observation("mouse", "ok", 42, identity="m"))
            publish.assert_called_once()

    def test_connection_icons_track_each_device_while_settings_are_open(self):
        c = self.c

        def snapshot(mouse, keyboard, charging=None):
            c.received([
                Observation("mouse", "ok", 41, identity="m", connection=mouse, charging=charging),
                Observation("keyboard", "unsupported", identity="k", connection=keyboard),
            ])
            return (
                c.tray.icon().pixmap(16, 16).toImage(),
                c.second_tray.icon().pixmap(16, 16).toImage(),
                c.dialog.tray_sample.pixmap().toImage(),
            )

        c.show_settings()
        base = snapshot("receiver", "receiver")
        mouse = snapshot("wired", "receiver")
        self.assertNotEqual(mouse[0], base[0])
        self.assertEqual(mouse[1], base[1])
        self.assertNotEqual(mouse[2], base[2])
        self.assertEqual(snapshot("wired", "receiver", True), mouse)
        keyboard = snapshot("receiver", "wired")
        self.assertEqual(keyboard[0], base[0])
        self.assertNotEqual(keyboard[1], base[1])
        self.assertNotEqual(keyboard[2], base[2])
        mixed = snapshot("bluetooth", "wired")
        self.assertNotIn(mixed[0], (base[0], mouse[0]))
        self.assertEqual(mixed[1], keyboard[1])
        self.assertNotEqual(mixed[2], keyboard[2])
        both = snapshot("bluetooth", "bluetooth")
        self.assertEqual(both[0], mixed[0])
        self.assertNotIn(both[1], (base[1], keyboard[1]))
        self.assertNotEqual(both[2], mixed[2])
        self.assertEqual(snapshot("wired", "receiver"), mouse)
        for link in ("usb", "", "receiver"):
            self.assertEqual(snapshot(link, link), base)
        c.dismiss()

    def test_panel_font_stays_available_with_graphical_tray_and_rolls_back(self):
        self.c.show_settings()
        boxes = self.c.dialog.boxes
        face = boxes["tray_font"].currentData()
        boxes["tray"].setCurrentIndex(boxes["tray"].findData("battery"))
        self.assertTrue(boxes["tray_font"].isEnabled())
        boxes["tray_font"].setCurrentIndex(boxes["tray_font"].findData("inter"))
        self.assertEqual(self.c.panel.face, "inter")
        self.assertEqual(self.c.dialog.face, "inter")
        boxes["tray"].setCurrentIndex(boxes["tray"].findData("meter"))
        self.assertTrue(boxes["tray_font"].isEnabled())
        self.assertEqual(boxes["tray_font"].currentData(), "inter")
        self.c.dismiss()
        self.assertEqual(self.c.panel.face, face)

    def test_successful_cache_expires_and_recovers(self):
        from orbit.state import MAX_STALE_SECONDS

        state = self.c.states["mouse"]
        with patch(
            "orbit.state.time.monotonic", return_value=state.last_success + MAX_STALE_SECONDS
        ):
            state.accept(Observation("mouse", "timeout", identity="m"))
            self.assertIsNone(state.percent)
            self.assertEqual(state.caption, "暂未回复")
            state.accept(Observation("mouse", "ok", 32, identity="m"))
            self.assertEqual(state.percent, 32)

    def test_evo80_hint_only_when_unavailable(self):
        s = DeviceState()
        for model, status, level, hint in [
            ("EVO80", "unsupported", None, True),
            ("EVO80", "ok", 0, False),
            ("URX CORE75", "unsupported", None, False),
        ]:
            s.accept(Observation("keyboard", status, level, model=model))
            self.assertEqual("Fn + D" in s.caption, hint)
            self.assertEqual("Fn + D" in s.tooltip(), hint)


class WiredWakeTests(unittest.TestCase):
    def setUp(self):
        from orbit.application import Controller
        from orbit.profiles import RS7_PIKACHU
        from orbit.validation import FixtureWorker, NoStartup

        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.c = Controller(APP, Path(directory.name), False, False,
                            worker_factory=FixtureWorker, startup_service=NoStartup)
        self.addCleanup(self.c.shutdown)
        self.c.auto_poll = True
        self.mouse = Observation("mouse", "ok", 90)
        self.keyboard = Observation("keyboard", "ok", model=RS7_PIKACHU, connection="wired",
                                    identity="k", usb_powered=True, polling_hz=2000,
                                    polling_source="device")
        self.missing = Observation("keyboard", "absent")

    def test_short_gap_keeps_the_same_tray_without_claiming_connected(self):
        c = self.c
        c.received([self.mouse, self.keyboard])
        icon = c.second_tray
        c.received([self.mouse, self.missing])
        self.assertIs(c.second_tray, icon)
        self.assertTrue(c.keyboard_retry.isActive())
        self.assertIn("重新检测", icon.toolTip())
        for stale in ("已连接", "2K", "USB 供电"):
            self.assertNotIn(stale, icon.toolTip())
        self.assertEqual(c.states["keyboard"].value, "确认中")
        c.received([self.mouse, self.keyboard])
        self.assertIs(c.second_tray, icon)
        self.assertIn("回报率 2K", icon.toolTip())
        self.assertFalse(c.keyboard_retry.isActive())
        self.assertFalse(c.closing)

    def test_recheck_runs_without_mouse_activity_and_confirms_real_removal(self):
        c = self.c
        c.received([self.mouse, self.keyboard])
        c.received([self.mouse, self.missing])
        self.assertEqual(c.keyboard_retry.interval(), 1200)
        with patch.object(c.worker, "refresh") as refresh:
            self.assertTrue(pump_until(lambda: refresh.called))
            refresh.assert_called_once()
        c.received([self.mouse, self.missing])
        self.assertIsNone(c.second_tray)
        self.assertFalse(c.keyboard_retry.isActive())
        self.assertEqual(c.states["mouse"].percent, 90)
        c.received([self.mouse, self.keyboard])
        self.assertIsNotNone(c.second_tray)

    def test_partial_first_scan_schedules_one_retry_without_phantom_device(self):
        c = self.c
        partial = Observation("keyboard", "absent", detail="rs7-partial")
        c.received([self.mouse, partial])
        self.assertIsNone(c.second_tray)
        self.assertTrue(c.keyboard_retry.isActive())
        c.keyboard_retry.stop()
        c.received([self.mouse, partial])
        self.assertFalse(c.keyboard_retry.isActive())
        c.received([self.mouse, self.keyboard])
        self.assertIn("2K", c.second_tray.toolTip())

    def test_retries_are_bounded_and_canceled_on_device_switch(self):
        from dataclasses import replace

        c = self.c
        c.received([self.mouse, self.keyboard])
        for attempt in range(2):
            for result in (replace(self.keyboard, polling_hz=None, polling_source=""),
                           Observation("mouse", "error", detail="scan-failed")):
                c.received(result)
                self.assertEqual(c.keyboard_retry.isActive(), attempt == 0)
                self.assertIsNotNone(c.second_tray)
                c.keyboard_retry.stop()
        c.received(self.missing)
        self.assertTrue(c.keyboard_retry.isActive())
        c.received(Observation("keyboard", "ok", 38, model="Other", connection="bluetooth"))
        self.assertFalse(c.keyboard_retry.isActive())
        self.assertIn("38%", c.second_tray.toolTip())
        self.assertNotIn("RS7", c.second_tray.toolTip())

    def test_exit_during_wake_cancels_recheck(self):
        c = self.c
        c.received(self.keyboard)
        c.received(self.missing)
        self.assertTrue(c.keyboard_retry.isActive())
        c.shutdown()
        self.assertFalse(c.keyboard_retry.isActive())


class WorkerTests(unittest.TestCase):
    def test_timeout_and_overlap_use_only_one_device_worker(self):
        with tempfile.TemporaryDirectory() as directory:
            manager = ProbeManager(directory, timeout_ms=350)
            received = []
            manager.readingReady.connect(received.append)
            with patch(
                "orbit.worker.command",
                return_value=[sys.executable, "-c", "import time;time.sleep(5)"],
            ) as command:
                manager.refresh()
                manager.refresh()
                with self.assertLogs("orbit.worker", level="WARNING") as messages:
                    self.assertTrue(pump_until(lambda: not manager.busy))
                self.assertIn("scan=failed code=-2", messages.output[0])
                self.assertEqual(command.call_count, 1)
                self.assertEqual(command.call_args.args[:2], ("--probe-device", "all"))
            self.assertEqual([(r.device, r.status) for r in received], [("mouse", "timeout")])
            self.assertFalse(list((Path(directory) / "queries").glob("*.json")))
            manager.shutdown()

    def test_shutdown_cancels_pending_children(self):
        with tempfile.TemporaryDirectory() as d:

            def cmd(*args):
                return [sys.executable, "-c", "import time;time.sleep(5)"]

            m = ProbeManager(d)
            results = []
            m.readingReady.connect(results.append)
            with patch("orbit.worker.command", cmd):
                m.refresh()
            m.shutdown()
            self.assertFalse(m.active)
            self.assertFalse(results)


if __name__ == "__main__":
    unittest.main()
