import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ["QT_QPA_PLATFORM"] = "offscreen"
if os.environ.get("PERIPHERAL_BATTERY_RUNTIME"):
    sys.path.insert(0, os.environ["PERIPHERAL_BATTERY_RUNTIME"])
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from PySide6.QtWidgets import QApplication

from orbit.fonts import load_fonts
from orbit.icons import (
    INK,
    SIZES,
    battery_icon,
    number_bounds,
    number_path,
    taskbar_is_dark,
    tray_state,
)
from orbit.settings import Preferences

APP = QApplication.instance() or QApplication([])
load_fonts()


class TrayTests(unittest.TestCase):
    def test_100_is_large_without_clipping_at_each_native_size(self):
        for size in SIZES:
            bounds = number_bounds("100", size, "meter")
            self.assertGreaterEqual(bounds.height(), 6 * size / 16)
            self.assertGreaterEqual(bounds.left(), 0)
            self.assertLessEqual(bounds.right(), size)
            self.assertAlmostEqual(bounds.center().x(), size / 2)

    def test_zero_is_red_but_unknown_is_not_zero(self):
        self.assertEqual(tray_state(0, False), "critical")
        self.assertEqual(tray_state(None, False), "unknown")
        self.assertEqual(tray_state(55, True), "stale")

    def test_normal_and_low_states_have_distinct_color(self):
        self.assertNotEqual(INK["mouse"], INK["low"])
        self.assertEqual(tray_state(20, False), "low")
        self.assertEqual(tray_state(10, False), "critical")

    def test_existing_ring_preference_is_preserved(self):
        with tempfile.TemporaryDirectory() as d:
            file = Path(d) / "settings.json"
            file.write_text(json.dumps({"tray": "ring", "interval": 60}), encoding="utf-8")
            p = Preferences(file)
            self.assertEqual(p.data["tray"], "ring")
            self.assertEqual(p.data["interval"], 60)
            self.assertEqual(json.loads(file.read_text())["tray"], "ring")

    def test_taskbar_theme_is_read_separately(self):
        with patch("winreg.OpenKey"), patch("winreg.QueryValueEx", return_value=(0, 4)):
            self.assertTrue(taskbar_is_dark(False))
        with patch("winreg.OpenKey"), patch("winreg.QueryValueEx", return_value=(1, 4)):
            self.assertFalse(taskbar_is_dark(True))

    def test_ring_has_dpi_variants(self):
        icon = battery_icon("ring", 100, False, False)
        self.assertEqual({s.width() for s in icon.availableSizes()}, set(SIZES))

    def test_stable_numeral_metrics(self):
        for size in SIZES:
            for style in ("meter", "digits", "ring", "badge"):
                for number in range(101):
                    label = str(number)
                    bounds = number_bounds(label, size, style)
                    source = number_path(label, size <= 20).boundingRect()
                    self.assertAlmostEqual(bounds.center().x(), size / 2)
                    self.assertAlmostEqual(
                        bounds.width() / bounds.height(), source.width() / source.height()
                    )
                    self.assertTrue(0 <= bounds.left() < bounds.right() <= size)
                    self.assertTrue(0 <= bounds.top() < bounds.bottom() <= size)
                    if style == "meter":
                        self.assertLess(
                            bounds.bottom(),
                            size - round(size / 16) - max(1.5, round(1.7 * size / 16)),
                        )

    def test_ring_gap_at_every_charge_level(self):
        from PySide6.QtCore import QPointF
        from PySide6.QtGui import QPainterPath, QTransform

        for size in SIZES:
            circle = QPainterPath()
            radius = 6.3 * size / 16
            circle.addEllipse(QPointF(size / 2, size / 2), radius, radius)
            for label in [str(n) for n in range(101)] + ["?"]:
                path = number_path(label, size <= 20)
                box = path.boundingRect()
                target = number_bounds(label, size, "ring")
                self.assertAlmostEqual(target.center().y(), size / 2)
                transform = QTransform()
                transform.translate(target.x(), target.y())
                transform.scale(target.width() / box.width(), target.height() / box.height())
                transform.translate(-box.x(), -box.y())
                self.assertTrue(circle.contains(transform.map(path)), (size, label))

    def test_full_charge_separate_open_zeros(self):
        from itertools import groupby

        for style in ("meter", "digits", "badge", "ring"):
            icon = battery_icon(style, 100, False, False)
            for size in SIZES:
                tile = icon.pixmap(size, size).toImage()
                row = int(number_bounds("100", size, style).center().y())
                inset = round(size / 8) if style == "ring" else 0
                pixels = [tile.pixelColor(x, row) for x in range(inset, size - inset)]
                ink = ((c.red() if style == "badge" else c.alpha()) >= 128 for c in pixels)
                # One stem for the 1, two for each 0, with visible gaps.
                self.assertEqual(sum(is_ink for is_ink, group in groupby(ink)), 5, (style, size))

    def test_ring_progress_and_stale_indicator(self):
        for dark in (False, True):
            normal = battery_icon("ring", 50, False, dark).pixmap(16, 16).toImage()
            cached = battery_icon("ring", 50, True, dark).pixmap(16, 16).toImage()
            right = normal.pixelColor(15, 8)
            left = normal.pixelColor(0, 8)
            self.assertGreater(right.green() - right.red(), 40)
            self.assertLess(abs(left.green() - left.red()), 20)
            self.assertNotEqual(normal, cached)

    def test_identical_charge_keeps_distinct_shapes(self):
        for style in ("ring", "digits", "meter", "badge", "battery"):
            for dark in (False, True):
                for value in (0, 8, 36, 68, 100, None):
                    a, b = [
                        battery_icon(style, value, False, dark, "manrope", kind)
                        for kind in ("mouse", "keyboard")
                    ]
                    for size in (16, 24, 32):
                        self.assertNotEqual(
                            a.pixmap(size, size).toImage(),
                            b.pixmap(size, size).toImage(),
                            (style, dark, value, size),
                        )

    def test_wired_plug_on_both_devices_at_every_native_size(self):
        for style in ("meter", "digits", "ring", "badge", "battery"):
            for dark in (False, True):
                for value, stale in ((0, False), (11, False), (68, False), (88, True),
                                     (100, False), (None, True)):
                    mouse, keyboard = [
                        battery_icon(style, value, stale, dark, "inter", kind, "wired")
                        for kind in ("mouse", "keyboard")
                    ]
                    for size in SIZES:
                        a, b = (icon.pixmap(size, size).toImage() for icon in (mouse, keyboard))
                        self.assertNotEqual(a, b, (style, dark, value, size))
                        for image in (a, b):
                            plug = image.pixelColor(round(12 * size / 16), round(14 * size / 16))
                            self.assertGreater(plug.blue() - plug.red(), 100)
                            self.assertEqual(plug.alpha(), 255)

    def test_bluetooth_symbol_on_both_devices_at_every_native_size(self):
        cases = ((0, False), (11, False), (68, False), (88, True), (100, False), (None, True))
        for style in ("meter", "digits", "ring", "badge", "battery"):
            for dark in (False, True):
                for value, stale in cases:
                    icons = [
                        battery_icon(style, value, stale, dark, "inter", kind, "bluetooth")
                        for kind in ("mouse", "keyboard")
                    ]
                    for size in SIZES:
                        a, b = (icon.pixmap(size, size).toImage() for icon in icons)
                        self.assertNotEqual(a, b, (style, dark, value, size))
                        for image in (a, b):
                            center = image.pixelColor(int(13.4 * size / 16), int(12.7 * size / 16))
                            self.assertGreater(center.blue() - center.red(), 100)
                            self.assertGreater(center.alpha(), 128)
                            if size == 16:
                                for y in (11, 13):
                                    self.assertEqual(image.pixelColor(14, y).alpha(), 0)
                                    self.assertEqual(image.pixelColor(15, y).alpha(), 255)

    def test_marked_meter_keeps_three_keys_separate_at_16px(self):
        for connection in ("wired", "bluetooth"):
            for kind, gaps in (("keyboard", [2, 5]), ("mouse", [])):
                tile = battery_icon("meter", 100, False, False, kind=kind, connection=connection)
                image = tile.pixmap(16, 16).toImage()
                actual = [x for x in range(8) if image.pixelColor(x, 14).alpha() < 128]
                self.assertEqual(actual, gaps)

    def test_meter_setting_round_trip(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "settings.json"
            prefs = Preferences(path)
            self.assertEqual(prefs.data["tray"], "meter")
            prefs.set("tray", "meter")
            self.assertEqual(Preferences(path).data["tray"], "meter")


if __name__ == "__main__":
    unittest.main()
