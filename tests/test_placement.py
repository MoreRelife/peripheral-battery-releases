import unittest
from unittest.mock import Mock, patch

from PySide6.QtCore import QPoint, QRect, QSize

from orbit.placement import panel_position


class PlacementTests(unittest.TestCase):
    def place(self, geometry, scale, native, *, available=None, anchor=None, height=303):
        screen = Mock()
        screen.geometry.return_value = geometry
        screen.availableGeometry.return_value = available or geometry
        screen.devicePixelRatio.return_value = scale
        size = QSize(420, height)
        with (
            patch("orbit.placement.QGuiApplication.platformName", return_value="windows"),
            patch("orbit.placement._windows_bounds", return_value=native),
        ):
            return QRect(panel_position(screen, anchor or geometry.bottomRight(), size), size)

    def test_visible_bar_when_qt_and_windows_both_report_full_screen(self):
        monitor = QRect(0, 0, 2560, 1440)
        bar = QRect(0, 1390, 2560, 50)
        for height in (194, 303, 406):
            frame = self.place(QRect(0, 0, 2048, 1152), 1.25, (monitor, monitor, [bar]),
                               height=height)
            self.assertEqual((frame.bottom() + 1) * 1.25, 1380)

    def test_secondary_monitor_has_its_own_origin_and_taskbar(self):
        monitor = QRect(2560, 185, 1920, 1080)
        bars = [QRect(0, 1390, 2560, 50), QRect(2560, 1225, 1920, 40)]
        frame = self.place(monitor, 1, (monitor, monitor, bars))
        self.assertEqual(frame.bottom() + 1, 1217)
        self.assertEqual(frame.right() + 1, 4472)

    def test_work_area_and_docked_bar_do_not_count_twice(self):
        monitor = QRect(-1920, 0, 1920, 1080)
        work = QRect(-1860, 0, 1860, 1080)
        bar = QRect(-1920, 0, 60, 1080)
        frame = self.place(QRect(-1920, 0, 1280, 720), 1.5, (monitor, work, [bar]),
                           anchor=QPoint(-1910, 100))
        self.assertEqual(frame.left(), -1920 + 40 + 8)

    def test_native_work_area_when_qt_has_not_updated(self):
        monitor = QRect(0, 0, 2560, 1440)
        work = QRect(0, 0, 2560, 1389)
        frame = self.place(QRect(0, 0, 2048, 1152), 1.25, (monitor, work, []))
        self.assertLessEqual((frame.bottom() + 1) * 1.25, 1389 - 10)

    def test_fallback_to_qt_work_area_with_little_space(self):
        work = QRect(0, 48, 426, 410)
        frame = self.place(QRect(0, 0, 426, 458), 1, None, available=work, height=406)
        self.assertTrue(work.contains(frame))
