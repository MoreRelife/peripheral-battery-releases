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
    meter_rect,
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
                        self.assertGreaterEqual(meter_rect(size).top() - bounds.bottom(), 1)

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

    def test_meter_cap_and_track_on_both_monitors(self):
        for size, cap, width, height in ((16, 8, 14, 3), (20, 9, 18, 4)):
            bar = meter_rect(size)
            self.assertEqual((bar.width(), bar.height()), (width, height))
            self.assertEqual(bar.center().x(), size / 2)
            for value in range(101):
                for face in ("manrope", "inter", "harmony"):
                    glyphs = number_bounds(str(value), size, "meter", face)
                    self.assertLessEqual(glyphs.height(), cap + 0.001)
                    self.assertGreaterEqual(bar.top() - glyphs.bottom(), 1.99)

    def test_a_meter_position_and_original_usb_keyboard(self):
        from PySide6.QtGui import QColor

        for size, top, height in ((16, 12, 3), (20, 15, 4)):
            self.assertEqual((meter_rect(size).top(), meter_rect(size).height()), (top, height))
            for dark in (True, False):
                mouse = battery_icon("meter", 90, False, dark, "manrope", "mouse", "receiver")
                self.assertEqual(mouse.pixmap(size, size).toImage().pixelColor(size // 2, top + 1),
                                 QColor("#5DDD91" if dark else "#16824C"))
                keyboard = battery_icon("meter", None, False, dark, "manrope", "keyboard", "wired")
                reference = battery_icon("meter", None, True, dark, "manrope", "keyboard", "wired")
                self.assertEqual(keyboard.pixmap(size, size).toImage(),
                                 reference.pixmap(size, size).toImage())

    def test_meter_fill_is_proportional_instead_of_rounding_up_to_a_full_bar(self):
        from orbit.icons import METER_TRACK
        from PySide6.QtGui import QColor
        for size in (16, 20, 24, 32):
            rect = meter_rect(size)
            row = int(rect.center().y())
            for dark in (True, False):
                track = QColor(METER_TRACK[dark])
                for level in (0, 1, 10, 15, 50, 89, 90, 99, 100):
                    image = battery_icon("meter", level, False, dark).pixmap(size, size).toImage()
                    pixels = [image.pixelColor(x, row) for x in range(int(rect.left()), int(rect.right()))]
                    filled = sum(abs(c.green()-track.green()) + abs(c.red()-track.red()) > 15 for c in pixels)
                    self.assertLessEqual(abs(filled - rect.width() * level / 100), 1)
                    if level < 100:
                        self.assertLess(filled, rect.width())

    def test_powered_keyboard_has_distinct_keys_at_small_sizes(self):
        from itertools import groupby
        for size in SIZES:
            for dark in (True, False):
                icon = battery_icon("meter", None, False, dark, "manrope", "keyboard", "wired")
                img = icon.pixmap(size, size).toImage()
                counts = []
                for y in range(size):
                    pixels = [img.pixelColor(x, y) for x in range(size)]
                    ink = (c.alpha() >= 128 and abs(c.blue()-c.red()) < 20 for c in pixels)
                    counts.append(sum(1 for present, _ in groupby(ink) if present))
                # The keyboard has two sides, two rows of four keys and a space bar.
                self.assertGreaterEqual(counts.count(6), 2, (size, counts))
                self.assertIn(3, counts, (size, counts))
                blue = [img.pixelColor(x, y) for y in range(size) for x in range(size)]
                self.assertTrue(any(c.alpha() > 200 and c.blue()-c.red() > 70 for c in blue))


if __name__ == "__main__":
    unittest.main()
