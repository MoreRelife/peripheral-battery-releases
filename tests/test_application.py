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
                self.assertTrue(pump_until(lambda: not manager.busy))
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
